# -*- coding: utf-8 -*-
"""
一个轻量级、基于QPainter的画布，用于显示和编辑风扇曲线。

绘图对象被缓存到一张背景 pixmap 里，只有曲线/指示器在每次重绘时画出来。
所有颜色来自 `ThemeManager` 的调色板：本控件不再读取 profile 里的颜色设置。
拖拽仍然会自动联动相邻点（速度单调、温度点保持最小间距）。
"""

from .qt import *
from typing import List, Optional, Any, Dict, Tuple, cast

from core.interpolation import PchipInterpolator, linspace, clip, interp
from core.profile_manager import ProfileManager
from core.fan_target import THERMAL_GUARDS, guard_floor
from core.fan_duty import FAN_PERCENT_MIN_SPIN, effective_percent
from core.fan_trace import FanCycleTrace
from config.settings import (
    MAX_TEMP_C, MIN_FAN_PERCENT, MAX_FAN_PERCENT,
    MIN_CURVE_POINTS, MIN_POINTS_FOR_INTERPOLATION, TEMP_READ_ERROR_VALUE,
    DEFAULT_MIN_DISPLAY_TEMP_C,
    FAN_MODE_AUTO, FAN_MODE_BIOS, FAN_MODE_CUSTOM, FAN_MODE_UNKNOWN,
)
from tools.localization import tr
from core.state import AppState, ProfileState
from .theme import ThemeManager
from .tooltip_manager import tooltip_manager

# 类型提示
FanTable = List[List[int]]
CurveType = str  # 'cpu' 或 'gpu'

_PLOT_RADIUS = 10


class LightweightCurveCanvas(QWidget):
    """基于QPainter的交互式风扇曲线编辑画布。"""

    transient_status_signal = Signal(str, int)
    # (curve_type, before_points, after_points) fired once per user edit
    # (drag release, add, delete); after is what was written to the profile.
    edit_committed = Signal(str, list, list)

    def __init__(
        self,
        state: AppState,
        profile_manager: ProfileManager,
        theme: ThemeManager,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.state = state
        self.profile_manager = profile_manager
        self.theme = theme
        self._current_profile: Optional[ProfileState] = None
        # 340 px (not 400): the 200 px rail shares the curve card, and the
        # dashboard must still fit a 1000 px window without the plot being
        # clipped out of the layout's minimum.
        # 280 px: the card may drop the 200 px rail below its own threshold,
        # and the axis labels thin out instead of colliding.
        self.setMinimumSize(280, 250)
        # Focusable so the canvas-scoped undo/redo shortcuts can actually fire
        # (a WidgetShortcut needs its widget to hold focus).
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("canvas_accessible_name"))
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.cpu_curve_data: FanTable = []
        self.gpu_curve_data: FanTable = []
        self.active_curve_type: CurveType = 'cpu'
        self._appearance_settings: Dict[str, Any] = {}
        self._dragging_point_index: Optional[int] = None
        self._drag_before_data: Optional[FanTable] = None
        self._hovered_point_index: Optional[int] = None
        self._plot_area = QRectF()
        # Top gutter: the live CPU/GPU chips sit above the plot instead of
        # covering it; right margin holds the applied-duty labels.
        self._margins = {'left': 52, 'top': 44, 'right': 64, 'bottom': 34}

        # 缓存绘图对象
        self._background_pixmap: Optional[QPixmap] = None
        self._cached_cpu_curve_poly: Optional[QPolygonF] = None
        self._cached_gpu_curve_poly: Optional[QPolygonF] = None
        self._last_cpu_indicator_region = QRegion()
        self._last_gpu_indicator_region = QRegion()
        # EMA-smoothed control temps (published by app_services; None until
        # the first control cycle). Drawn as a hollow operating-point ring.
        self._cpu_ema_temp: Optional[float] = None
        self._gpu_ema_temp: Optional[float] = None
        self._last_cpu_ema_region = QRegion()
        self._last_gpu_ema_region = QRegion()

        self._cpu_interpolator: Optional[PchipInterpolator] = None
        self._gpu_interpolator: Optional[PchipInterpolator] = None

        # Mode / pipeline overlays: what the controller is doing right now.
        self._mode: str = self.state.get_applied_fan_mode()
        self._trace: Optional[FanCycleTrace] = self.state.get_fan_cycle_trace()
        self._custom_speed: int = 0
        self._hover_temp_c: Optional[float] = None
        self._cached_envelope_poly: Optional[QPolygonF] = None

        tooltip_manager.register(self, "canvas_tooltip")
        self._connect_signals()

        self._on_active_profile_changed(self.state.get_active_profile())
        self.set_active_curve(self.state.get_active_curve_type())
        self.update_temp_indicators(self.state.get_cpu_temp(), self.state.get_gpu_temp())
        self.update_ema_indicators(self.state.get_cpu_ctrl_temp(), self.state.get_gpu_ctrl_temp())

    # ---------------------------------------------------------------- setup ---
    def _connect_signals(self):
        """订阅AppState和ProfileState的信号。Enablement is owned by CurveCard
        (curve editing edits the profile, so it stays available in BIOS mode);
        this widget deliberately does not hook is_fan_control_panel_enabled."""
        self.state.active_profile_changed.connect(self._on_active_profile_changed)
        self.state.active_curve_type_changed.connect(self.set_active_curve)
        self.state.cpu_temp_changed.connect(lambda t: self.update_temp_indicators(cpu_temp=t))
        self.state.gpu_temp_changed.connect(lambda t: self.update_temp_indicators(gpu_temp=t))
        self.state.cpu_ctrl_temp_changed.connect(lambda t: self.update_ema_indicators(cpu_temp=t))
        self.state.gpu_ctrl_temp_changed.connect(lambda t: self.update_ema_indicators(gpu_temp=t))
        self.state.applied_fan_mode_changed.connect(self._on_mode_changed)
        self.state.fan_cycle_trace_changed.connect(self._on_trace_changed)

    @Slot(str)
    def _on_mode_changed(self, mode: str) -> None:
        if mode == self._mode:
            return
        self._mode = mode
        # The idle-curve treatment and the applied markers depend on the
        # control mode, not on the curve data.
        self.update()

    @Slot(object)
    def _on_trace_changed(self, trace: Optional[FanCycleTrace]) -> None:
        self._trace = trace
        self.update()

    @Slot(int)
    def _on_custom_speed_changed(self, speed: int) -> None:
        self._custom_speed = int(speed)
        self.update()

    @Slot(ProfileState)
    def _on_active_profile_changed(self, profile: Optional[ProfileState]):
        """当活动配置文件改变时，安全地重新连接信号。"""
        if self._current_profile and self._current_profile != profile:
            try:
                self._current_profile.cpu_fan_table_changed.disconnect(self._on_cpu_curve_data_changed)
                self._current_profile.gpu_fan_table_changed.disconnect(self._on_gpu_curve_data_changed)
                self._current_profile.appearance_changed.disconnect(self._on_appearance_changed)
                self._current_profile.custom_fan_speed_changed.disconnect(self._on_custom_speed_changed)
            except (AttributeError, RuntimeError): pass

        self._current_profile = profile
        if not profile:
            self._custom_speed = 0
            self.update()
            return

        profile.cpu_fan_table_changed.connect(self._on_cpu_curve_data_changed)
        profile.gpu_fan_table_changed.connect(self._on_gpu_curve_data_changed)
        profile.appearance_changed.connect(self._on_appearance_changed)
        profile.custom_fan_speed_changed.connect(self._on_custom_speed_changed)
        self._custom_speed = int(profile.get_custom_fan_speed())

        self._on_cpu_curve_data_changed(profile.cpu_fan_table)
        self._on_gpu_curve_data_changed(profile.gpu_fan_table)
        self._on_appearance_changed()

    @Slot(list)
    def _on_cpu_curve_data_changed(self, data: FanTable):
        self.cpu_curve_data = self._validate_and_sort(data)
        self._cpu_interpolator = None
        self._recache_curves()
        self.update()

    @Slot(list)
    def _on_gpu_curve_data_changed(self, data: FanTable):
        self.gpu_curve_data = self._validate_and_sort(data)
        self._gpu_interpolator = None
        self._recache_curves()
        self.update()

    @Slot()
    def _on_appearance_changed(self):
        profile = self.state.get_active_profile()
        if profile:
            self._appearance_settings = profile.to_dict()
            self._background_pixmap = None
            self._recache_curves()
            self.update()

    def _get_setting(self, key: str, default_override: Any = None) -> Any:
        return self._appearance_settings.get(key, default_override)

    # ------------------------------------------------------------ geometry ---
    def _update_plot_area(self):
        rect = self.rect()
        self._plot_area = QRectF(
            self._margins['left'], self._margins['top'],
            rect.width() - self._margins['left'] - self._margins['right'],
            rect.height() - self._margins['top'] - self._margins['bottom']
        )

    def _plot_clip_path(self) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(self._plot_area, _PLOT_RADIUS, _PLOT_RADIUS)
        return path

    def _data_to_widget_coords(self, temp: float, speed: float) -> QPointF:
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        temp_range = MAX_TEMP_C - min_temp

        if temp_range <= 0: x_ratio = 0.0
        else: x_ratio = (clip(temp, min_temp, MAX_TEMP_C) - min_temp) / temp_range

        x = self._plot_area.left() + x_ratio * self._plot_area.width()
        y = self._plot_area.bottom() - ((speed - MIN_FAN_PERCENT) / (MAX_FAN_PERCENT - MIN_FAN_PERCENT)) * self._plot_area.height()
        return QPointF(x, y)

    def _percent_to_widget_y(self, percent: float) -> float:
        span = MAX_FAN_PERCENT - MIN_FAN_PERCENT
        ratio = (clip(percent, MIN_FAN_PERCENT, MAX_FAN_PERCENT) - MIN_FAN_PERCENT) / span
        return self._plot_area.bottom() - ratio * self._plot_area.height()

    def _widget_to_data_coords(self, point: QPointF) -> Tuple[float, float]:
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        temp_range = MAX_TEMP_C - min_temp

        if self._plot_area.width() == 0: temp = min_temp
        else: temp = min_temp + ((point.x() - self._plot_area.left()) / self._plot_area.width()) * temp_range

        speed = MIN_FAN_PERCENT + ((self._plot_area.bottom() - point.y()) / self._plot_area.height()) * (MAX_FAN_PERCENT - MIN_FAN_PERCENT)
        return temp, speed

    def resizeEvent(self, event: QResizeEvent):
        self._update_plot_area()
        self._background_pixmap = None # 尺寸变化时，所有缓存失效
        self._recache_curves()
        super().resizeEvent(event)

    # -------------------------------------------------------------- painting ---
    def paintEvent(self, event: QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        entries = self._indicator_entries()
        self._sync_gutters(entries)

        if self._background_pixmap is None or self._background_pixmap.size() != self.size():
            self._background_pixmap = QPixmap(self.size())
            self._background_pixmap.fill(Qt.GlobalColor.transparent)
            bg_painter = QPainter(self._background_pixmap)
            bg_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._draw_background(bg_painter)
            self._draw_grid_and_labels(bg_painter)
            self._draw_ec_floor_band(bg_painter)
            self._draw_guard_floor(bg_painter)
            bg_painter.end()

        painter.drawPixmap(0, 0, self._background_pixmap)

        self._draw_single_curve(painter, self.gpu_curve_data, 'gpu', self._cached_gpu_curve_poly)
        self._draw_single_curve(painter, self.cpu_curve_data, 'cpu', self._cached_cpu_curve_poly)

        self._draw_mode_overlay(painter)
        self._draw_temp_indicators(painter)
        self._draw_ema_markers(painter)
        self._draw_applied_markers(painter)
        self._draw_indicator_badges(painter, entries)
        self._draw_probe(painter)
        self._draw_point_badge(painter)
        self._draw_focus_ring(painter)
        painter.end()

    def _desired_gutters(self, entries) -> Tuple[int, int]:
        """Reserve room for the stacked live chips (top) and the applied-duty
        labels (right) instead of letting either overlap the plot."""
        metrics = QFontMetrics(self._chip_font())
        top = 44
        if entries:
            chip_height = metrics.height() + 6
            top = max(top, 6 + len(entries) * chip_height + (len(entries) - 1) * 4 + 4)
        right = 64
        applied = self._applied_marker_entries()
        if applied:
            widest = max(metrics.horizontalAdvance(text) for _pct, text, _color in applied)
            right = max(right, widest + 14)
        return int(top), int(right)

    def _sync_gutters(self, entries) -> None:
        top, right = self._desired_gutters(entries)
        if top == self._margins['top'] and right == self._margins['right']:
            return
        self._margins['top'] = top
        self._margins['right'] = right
        self._update_plot_area()
        self._background_pixmap = None
        self._recache_curves()

    def _draw_background(self, painter: QPainter):
        """The card already paints the outer surface; only the plot area is filled here."""
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.theme.palette().surface_alt))
        painter.drawRoundedRect(self._plot_area, _PLOT_RADIUS, _PLOT_RADIUS)

    def _draw_guard_floor(self, painter: QPainter):
        """Dashed floor line the EC controller enforces no matter what the
        drawn curve promises (core/fan_target.THERMAL_GUARDS). Cached into
        the background pixmap: it only moves with palette/geometry changes.
        """
        if not THERMAL_GUARDS:
            return
        palette = self.theme.palette()
        pen = QPen(QColor(palette.danger), 1.5, Qt.PenStyle.DashLine)
        painter.save()
        painter.setClipPath(self._plot_clip_path())
        painter.setPen(pen)
        # Below the first threshold the floor is 0 %, so the line starts there.
        points = [self._data_to_widget_coords(t, m) for t, m in THERMAL_GUARDS]
        points.append(self._data_to_widget_coords(MAX_TEMP_C, THERMAL_GUARDS[-1][1]))
        painter.drawPolyline(QPolygonF(points))
        painter.restore()

    @staticmethod
    def _alpha(color: str, alpha: float) -> QColor:
        out = QColor(color)
        out.setAlphaF(alpha)
        return out

    def _draw_ec_floor_band(self, painter: QPainter):
        """Tint 0..25 %: every request in that band reaches the EC as the
        25 % minimum-spin duty, so the shaded strip is the range where the
        commanded percent is fiction. Cached with the background."""
        palette = self.theme.palette()
        top = self._percent_to_widget_y(FAN_PERCENT_MIN_SPIN)
        band = QRectF(self._plot_area.left(), top,
                      self._plot_area.width(), self._plot_area.bottom() - top)
        painter.save()
        painter.setClipPath(self._plot_clip_path())
        painter.setPen(Qt.PenStyle.NoPen)
        # Informational, not an alarm: red is reserved for the safety floor.
        painter.setBrush(self._alpha(palette.text_muted, 0.12))
        painter.drawRect(band)
        painter.setPen(QPen(self._alpha(palette.text_muted, 0.40), 1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(band.left(), top), QPointF(band.right(), top))
        painter.restore()

        if band.height() < 14:
            return
        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)
        painter.setPen(self._alpha(palette.text_muted, 0.85))
        painter.drawText(QRectF(band.left() + 8, top + 2, band.width() - 16, 14),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                         tr("canvas_ec_band_label"))

    def _axis_temperatures(self) -> List[int]:
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        aligned = ((min_temp + 9) // 10) * 10
        temps = list(range(aligned, MAX_TEMP_C + 1, 10))
        if min_temp % 10 != 0:
            temps.insert(0, min_temp)
        return temps

    def _draw_grid_and_labels(self, painter: QPainter):
        palette = self.theme.palette()
        grid_color = QColor(palette.grid)
        label_color = QColor(palette.text_muted)
        pen = QPen(grid_color)
        pen.setStyle(Qt.PenStyle.DashLine)

        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)

        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)

        painter.save()
        painter.setClipPath(self._plot_clip_path())
        painter.setPen(pen)
        for speed in range(MIN_FAN_PERCENT, MAX_FAN_PERCENT + 1, 10):
            p = self._data_to_widget_coords(min_temp, speed)
            painter.drawLine(QPointF(self._plot_area.left(), p.y()), QPointF(self._plot_area.right(), p.y()))
        for temp in self._axis_temperatures():
            p = self._data_to_widget_coords(temp, MIN_FAN_PERCENT)
            painter.drawLine(QPointF(p.x(), self._plot_area.top()), QPointF(p.x(), self._plot_area.bottom()))
        painter.restore()

        painter.setPen(label_color)
        # 25 % steps: the lowest label then sits on the band edge instead of a
        # 20 % tick that appears to annotate the 25 % dashed line.
        for speed in range(MIN_FAN_PERCENT, MAX_FAN_PERCENT + 1, 25):
            p = self._data_to_widget_coords(min_temp, speed)
            painter.drawText(
                QRectF(self._plot_area.left() - 46, p.y() - 10, 42, 20),
                Qt.AlignmentFlag.AlignRight,
                f"{speed}{tr('percent_unit')}",
            )
        temps = self._axis_temperatures()
        pitch = self._plot_area.width() / max(1, len(temps) - 1)
        # 40 px label boxes: 10 °C steps collide below ~34 px of pitch.
        label_step = 10 if pitch >= 34 else 20
        for temp in temps:
            if temp % label_step:
                continue
            p = self._data_to_widget_coords(temp, MIN_FAN_PERCENT)
            painter.drawText(
                QRectF(p.x() - 20, self._plot_area.bottom() + 5, 40, 20),
                Qt.AlignmentFlag.AlignCenter,
                f"{temp}{tr('celsius_unit')}",
            )

    def _curve_color(self, curve_type: CurveType) -> QColor:
        palette = self.theme.palette()
        return QColor(palette.curve_cpu if curve_type == 'cpu' else palette.curve_gpu)

    def _draw_curve_fill(self, painter: QPainter, cached_poly: Optional[QPolygonF], color: QColor):
        """Gradient wash under the active curve, clipped to the rounded plot."""
        if not cached_poly or cached_poly.count() < 2:
            return
        gradient = QLinearGradient(0, self._plot_area.top(), 0, self._plot_area.bottom())
        top_color = QColor(color)
        top_color.setAlpha(60)
        bottom_color = QColor(color)
        bottom_color.setAlpha(0)
        gradient.setColorAt(0.0, top_color)
        gradient.setColorAt(1.0, bottom_color)

        path = QPainterPath(cached_poly.at(0))
        for index in range(1, cached_poly.count()):
            path.lineTo(cached_poly.at(index))
        path.lineTo(cached_poly.at(cached_poly.count() - 1).x(), self._plot_area.bottom())
        path.lineTo(cached_poly.at(0).x(), self._plot_area.bottom())
        path.closeSubpath()

        painter.save()
        painter.setClipPath(self._plot_clip_path())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(gradient))
        painter.drawPath(path)
        painter.restore()

    def _draw_single_curve(self, painter: QPainter, data: FanTable, curve_type: CurveType, cached_poly: Optional[QPolygonF]):
        if not data: return
        if self._mode == FAN_MODE_CUSTOM:
            # Custom mode drives one fixed duty; the curves are a dim
            # preview, not the thing in force.
            painter.setPen(QPen(self._alpha(self.theme.palette().text_muted, 0.20), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if cached_poly:
                painter.drawPolyline(cached_poly)
            return
        is_active = (self.active_curve_type == curve_type)
        base_color = self._curve_color(curve_type)
        line_width = self._get_setting("line_width_active") if is_active else self._get_setting("line_width_inactive")
        alpha = self._get_setting("alpha_active") if is_active else self._get_setting("alpha_inactive")
        point_size = self._get_setting("point_size_active")

        if is_active:
            self._draw_curve_fill(painter, cached_poly, base_color)

        line_color = QColor(base_color)
        line_color.setAlphaF(alpha)
        painter.setPen(QPen(line_color, line_width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if cached_poly:
            painter.drawPolyline(cached_poly)

        if is_active:
            ring_pen = QPen(QColor(self.theme.palette().surface), 2)
            for i, p_data in enumerate(data):
                p_widget = self._data_to_widget_coords(p_data[0], p_data[1])
                size = point_size * 1.5 if i == self._hovered_point_index else point_size
                painter.setPen(ring_pen)
                painter.setBrush(QBrush(base_color))
                painter.drawEllipse(p_widget, size / 2, size / 2)

    # ------------------------------------------------------- mode overlays ----
    def _split_active(self) -> bool:
        """Split vs mirrored. The trace is authoritative; before the first
        cycle (or without one) fall back to the profile toggle, which is
        what the next cycle will use."""
        if self._trace is not None:
            return self._trace.split
        profile = self.state.get_active_profile()
        if profile is None:
            return True
        return bool(profile.get_value("split_fan_control", True))

    def _draw_mode_overlay(self, painter: QPainter):
        """What the controller is really running: the mirrored envelope, the
        custom fixed duty, or a scrim over curves firmware owns."""
        if self._mode == FAN_MODE_AUTO:
            if not self._split_active():
                self._draw_envelope(painter)
        elif self._mode == FAN_MODE_CUSTOM:
            self._draw_fixed_duty_line(painter)
        elif self._mode in (FAN_MODE_BIOS, FAN_MODE_UNKNOWN):
            self._draw_mode_scrim(painter)

    def _draw_envelope(self, painter: QPainter):
        poly = self._cached_envelope_poly
        if not poly or poly.count() < 2:
            return
        palette = self.theme.palette()
        painter.save()
        painter.setClipPath(self._plot_clip_path())
        painter.setPen(QPen(QColor(palette.accent), 2.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(poly)
        painter.restore()

        font = self._chip_font()
        metrics = QFontMetrics(font)
        text = tr("canvas_envelope_label")
        width = metrics.horizontalAdvance(text) + 10
        y = poly.at(poly.count() - 1).y()
        y = min(max(y - metrics.height() / 2.0 - 4,
                    self._plot_area.top() + 10),
                self._plot_area.bottom() - metrics.height() / 2.0 - 10)
        rect = QRectF(self._plot_area.right() - width - 6, y - metrics.height() / 2.0,
                      width, metrics.height())
        painter.setFont(font)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._alpha(palette.surface, 0.85))
        painter.drawRoundedRect(rect.adjusted(-2, -1, 2, 1), 5, 5)
        painter.setPen(QColor(palette.accent))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_fixed_duty_line(self, painter: QPainter):
        """Custom mode's one slider drives both channels; draw the duty the
        EC is really driven with (the effective percent, not the raw ask)."""
        palette = self.theme.palette()
        speed = effective_percent(self._custom_speed)
        y = self._percent_to_widget_y(speed)
        painter.save()
        painter.setClipPath(self._plot_clip_path())
        painter.setPen(QPen(QColor(palette.accent), 2.5))
        painter.drawLine(QPointF(self._plot_area.left(), y),
                         QPointF(self._plot_area.right(), y))
        painter.restore()

        font = self._chip_font()
        metrics = QFontMetrics(font)
        text = tr("canvas_fixed_duty_label", speed=speed)
        width = metrics.horizontalAdvance(text) + 8
        box_y = y - metrics.height() - 2
        if box_y - self._plot_area.top() < 14:
            box_y = y + 2
        rect = QRectF(self._plot_area.right() - width - 8, box_y,
                      width, metrics.height())
        painter.setFont(font)
        painter.setPen(QColor(palette.accent))
        painter.drawText(rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)

    def _draw_mode_scrim(self, painter: QPainter):
        palette = self.theme.palette()
        painter.save()
        painter.setClipPath(self._plot_clip_path())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._alpha(palette.bg, 0.55))
        painter.drawRect(self._plot_area)
        painter.restore()

        key = "canvas_bios_banner" if self._mode == FAN_MODE_BIOS else "canvas_unknown_banner"
        text = tr(key)
        font = QFont(self.font())
        font.setPointSizeF(8.5)
        metrics = QFontMetrics(font)
        width = min(metrics.horizontalAdvance(text) + 32,
                    self._plot_area.width() - 12)
        text_rect = metrics.boundingRect(
            QRect(0, 0, int(width) - 24, 1000),
            int(Qt.TextFlag.TextWordWrap), text)
        height = text_rect.height() + 12
        rect = QRectF(self._plot_area.center().x() - width / 2.0,
                      self._plot_area.center().y() - height / 2.0,
                      width, height)
        painter.setFont(font)
        painter.setPen(QPen(QColor(palette.border), 1))
        painter.setBrush(self._alpha(palette.surface, 0.95))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setPen(QColor(palette.text))
        painter.drawText(rect,
                         int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap),
                         text)

    # ----------------------------------------------------- applied markers ----
    def _applied_marker_entries(self) -> List[Tuple[float, str, str]]:
        """(y_percent, text, colour) per channel's applied duty, effective
        percent. Empty when the EC is not ours or no cycle has run."""
        if self._mode in (FAN_MODE_BIOS, FAN_MODE_UNKNOWN) or self._trace is None:
            return []
        palette = self.theme.palette()
        entries: List[Tuple[float, str, str]] = []
        for label, channel, color in (
            ("CPU", self._trace.cpu, palette.curve_cpu),
            ("GPU", self._trace.gpu, palette.curve_gpu),
        ):
            if channel.applied_pct < 0:
                continue
            duty = effective_percent(channel.applied_pct)
            entries.append((float(duty),
                            f"{label} {duty}{tr('percent_unit')}", color))
        return entries

    def _draw_applied_markers(self, painter: QPainter):
        entries = self._applied_marker_entries()
        if not entries:
            return
        palette = self.theme.palette()
        font = self._chip_font()
        metrics = QFontMetrics(font)
        top = self._plot_area.top() + 6
        bottom = self._plot_area.bottom() - 6
        placed = [[min(max(self._percent_to_widget_y(pct), top), bottom), text, color]
                  for pct, text, color in entries]
        if len(placed) == 2 and abs(placed[0][0] - placed[1][0]) < 12:
            upper, lower = placed if placed[0][0] <= placed[1][0] else placed[::-1]
            upper[0] = max(top, upper[0] - 12)
            lower[0] = min(bottom, lower[0] + 12)

        right = self._plot_area.right()
        painter.save()
        painter.setClipPath(self._plot_clip_path())
        for y, _text, color in placed:
            painter.setPen(QPen(QColor(color), 1.5))
            painter.drawLine(QPointF(right - 16, y), QPointF(right, y))
        painter.restore()

        painter.setFont(font)
        for y, text, color in placed:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(right, y), 2.5, 2.5)
            painter.setPen(QColor(color))
            painter.drawText(
                QRectF(right + 8, y - metrics.height() / 2.0,
                       self._margins['right'] - 12, metrics.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

    # ------------------------------------------------------------- probe ----
    def _probe_text(self, temperature: float) -> Optional[str]:
        if self._mode in (FAN_MODE_BIOS, FAN_MODE_UNKNOWN):
            return None
        dash = "\u2014"
        cpu = self._get_target_speed_for_indicator(temperature, 'cpu')
        gpu = self._get_target_speed_for_indicator(temperature, 'gpu')
        return tr("canvas_probe_format",
                  temp=int(round(temperature)),
                  cpu=cpu if cpu != -1 else dash,
                  gpu=gpu if gpu != -1 else dash,
                  floor=int(guard_floor(temperature)))

    def _draw_probe(self, painter: QPainter):
        temperature = self._hover_temp_c
        if temperature is None:
            return
        text = self._probe_text(temperature)
        if text is None:
            return
        palette = self.theme.palette()
        x = self._data_to_widget_coords(temperature, MIN_FAN_PERCENT).x()
        painter.save()
        painter.setClipPath(self._plot_clip_path())
        painter.setPen(QPen(self._alpha(palette.text, 0.20), 1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(x, self._plot_area.top()),
                         QPointF(x, self._plot_area.bottom()))
        painter.restore()

        font = self._chip_font()
        metrics = QFontMetrics(font)
        width = metrics.horizontalAdvance(text) + 16
        height = metrics.height() + 8
        rect = QRectF(self._plot_area.left() + 8, self._plot_area.top() + 8,
                      width, height)
        if rect.right() > self._plot_area.right() - 8:
            rect.moveRight(self._plot_area.right() - 8)
        painter.setFont(font)
        painter.setPen(QPen(QColor(palette.border), 1))
        painter.setBrush(QColor(palette.surface))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QColor(palette.text))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    # -------------------------------------------------------------- badges ----
    def _chip_font(self) -> QFont:
        font = QFont(self.font())
        font.setPointSize(9)
        return font

    def _indicator_entries(self) -> List[Tuple[str, str]]:
        """(text, border colour) for each live CPU/GPU temperature marker."""
        palette = self.theme.palette()
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        entries: List[Tuple[str, str]] = []
        pairs = (
            ('cpu', 'CPU', self.state.get_cpu_temp(), palette.curve_cpu),
            ('gpu', 'GPU', self.state.get_gpu_temp(), palette.curve_gpu),
        )
        for curve_type, label, temp, color in pairs:
            # Same guard as the crosshair lines: no badge for temps the
            # plot does not cover, so the two never disagree.
            if temp == TEMP_READ_ERROR_VALUE or temp < min_temp or not self.get_curve_data(curve_type):
                continue
            speed = self._get_target_speed_for_indicator(temp, curve_type)
            if speed == -1:
                continue
            # The rail and the hover probe own the percent numbers; the chip
            # states sensor temp and the EMA the controller acts on.
            text = f"{label} {int(temp)}{tr('celsius_unit')}"
            ema_temp = self._cpu_ema_temp if curve_type == 'cpu' else self._gpu_ema_temp
            if ema_temp is not None and ema_temp != TEMP_READ_ERROR_VALUE and ema_temp >= min_temp:
                # Spell the EMA out numerically: the ring sits at the
                # crosshair junction once the filter converges, and is easy
                # to miss there.
                text += f" · EMA {int(round(ema_temp))}{tr('celsius_unit')}"
            entries.append((text, color))
        return entries

    def _indicator_badge_rects(self, entries: List[Tuple[str, str]]) -> List[Tuple[QRectF, str, str]]:
        metrics = QFontMetrics(self._chip_font())
        rects: List[Tuple[QRectF, str, str]] = []
        y = 6.0
        right = self._plot_area.right()
        for text, color in entries:
            width = metrics.horizontalAdvance(text) + 16
            height = metrics.height() + 6
            rects.append((QRectF(right - width, y, width, height), text, color))
            y += height + 4
        return rects

    def _badge_area_rect(self) -> QRect:
        """Top gutter reserved for the stacked indicator chips; repaint region
        only, the plot itself is never covered."""
        return QRect(0, 0, self.width(), int(self._margins['top']))

    def _draw_indicator_badges(self, painter: QPainter, entries: List[Tuple[str, str]]):
        palette = self.theme.palette()
        painter.setFont(self._chip_font())
        for rect, text, border_color in self._indicator_badge_rects(entries):
            painter.setPen(QPen(QColor(border_color), 1))
            painter.setBrush(QColor(palette.surface))
            painter.drawRoundedRect(rect, 6, 6)
            painter.setPen(QColor(palette.text))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_focus_ring(self, painter: QPainter) -> None:
        """Keyboard focus is otherwise invisible on a painted canvas; the ring
        also signals that Ctrl+Z/Ctrl+Shift+Z will act on the curve."""
        if not self.hasFocus():
            return
        painter.save()
        painter.setPen(QPen(QColor(self.theme.palette().accent), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(self._plot_area.adjusted(-1.5, -1.5, 1.5, 1.5),
                                _PLOT_RADIUS + 1.5, _PLOT_RADIUS + 1.5)
        painter.restore()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update()

    def _draw_point_badge(self, painter: QPainter):
        index = self._dragging_point_index
        if index is None:
            index = self._hovered_point_index
        if index is None:
            return
        data = self.get_curve_data(self.active_curve_type)
        if index >= len(data):
            return

        palette = self.theme.palette()
        font = self._chip_font()
        metrics = QFontMetrics(font)
        temp, speed = data[index]
        text = tr("curve_point_badge_format", temp=int(temp), speed=int(speed))
        width = metrics.horizontalAdvance(text) + 16
        height = metrics.height() + 8

        anchor = self._data_to_widget_coords(temp, speed)
        x = anchor.x() + 12
        y = anchor.y() - height - 8
        if x + width > self.width() - 4:
            x = anchor.x() - width - 12
        if y < 4:
            y = anchor.y() + 12

        rect = QRectF(x, y, width, height)
        painter.setFont(font)
        painter.setPen(QPen(QColor(palette.border), 1))
        painter.setBrush(QColor(palette.surface))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QColor(palette.text))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    @Slot(str)
    def set_active_curve(self, curve_type: CurveType):
        if self.active_curve_type != curve_type:
            self.active_curve_type = curve_type
            self._hovered_point_index = None
            self.update()

    # ---------------------------------------------------------- indicators ---
    @Slot()
    def update_ema_indicators(self, cpu_temp: Optional[float] = None, gpu_temp: Optional[float] = None):
        """Same partial-update pattern as update_temp_indicators, for the
        EMA operating-point markers."""
        update_region = QRegion()
        if cpu_temp is not None:
            update_region += self._last_cpu_ema_region
            self._cpu_ema_temp = cpu_temp
            new_region = self._calculate_ema_region(cpu_temp, 'cpu')
            update_region += new_region
            self._last_cpu_ema_region = new_region
        if gpu_temp is not None:
            update_region += self._last_gpu_ema_region
            self._gpu_ema_temp = gpu_temp
            new_region = self._calculate_ema_region(gpu_temp, 'gpu')
            update_region += new_region
            self._last_gpu_ema_region = new_region
        if not update_region.isEmpty():
            self.update(update_region)

    @Slot()
    def update_temp_indicators(self, cpu_temp: Optional[float] = None, gpu_temp: Optional[float] = None):
        update_region = QRegion()

        if cpu_temp is not None:
            update_region += self._last_cpu_indicator_region
            new_region = self._calculate_indicator_region(cpu_temp, 'cpu')
            update_region += new_region
            self._last_cpu_indicator_region = new_region

        if gpu_temp is not None:
            update_region += self._last_gpu_indicator_region
            new_region = self._calculate_indicator_region(gpu_temp, 'gpu')
            update_region += new_region
            self._last_gpu_indicator_region = new_region

        if not update_region.isEmpty():
            # the stacked top-right chips change with every reading
            update_region += QRegion(self._badge_area_rect())
            self.update(update_region)

    def _calculate_indicator_region(self, temp: float, curve_type: CurveType) -> QRegion:
        if temp == TEMP_READ_ERROR_VALUE or not self.get_curve_data(curve_type):
            return QRegion()

        speed = self._get_target_speed_for_indicator(temp, curve_type)
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)

        if speed != -1 and temp >= min_temp:
            p = self._data_to_widget_coords(temp, speed)
            horiz_rect = QRect(int(self._plot_area.left()), int(p.y() - 1), int(p.x() - self._plot_area.left()), 3)
            vert_rect = QRect(int(p.x() - 1), int(p.y()), 3, int(self._plot_area.bottom() - p.y()))
            return QRegion(horiz_rect).united(QRegion(vert_rect))

        return QRegion()

    def _calculate_ema_region(self, temp: Optional[float], curve_type: CurveType) -> QRegion:
        """Vertical strip covering the EMA guide line + ring for repaints."""
        if temp is None or temp == TEMP_READ_ERROR_VALUE or not self.get_curve_data(curve_type):
            return QRegion()
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        if temp < min_temp:
            return QRegion()
        speed = self._get_target_speed_for_indicator(temp, curve_type)
        if speed == -1:
            return QRegion()
        p = self._data_to_widget_coords(temp, speed)
        return QRegion(QRect(int(p.x()) - 6, int(self._plot_area.top()), 12, int(self._plot_area.height())))

    def _draw_temp_indicators(self, painter: QPainter):
        palette = self.theme.palette()
        cpu_temp = self.state.get_cpu_temp()
        gpu_temp = self.state.get_gpu_temp()
        # Dotted guides in a dimmed shade of their curve's colour: ties each
        # measurement to the curve it drives (blue CPU, green GPU) without
        # reading as an alarm — red crosses spawned 'why are there red
        # points' confusion, plain grey felt disconnected from the curves.
        for curve_type, temp in (('cpu', cpu_temp), ('gpu', gpu_temp)):
            if temp == TEMP_READ_ERROR_VALUE or not self.get_curve_data(curve_type):
                continue
            speed = self._get_target_speed_for_indicator(temp, curve_type)
            color = QColor(palette.curve_cpu if curve_type == 'cpu' else palette.curve_gpu)
            color.setAlphaF(0.45)
            self._draw_indicator_lines(painter, temp, speed, color)

    def _draw_indicator_lines(self, painter: QPainter, temp: float, speed: int, color: QColor):
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        if speed != -1 and temp >= min_temp:
            p = self._data_to_widget_coords(temp, speed)
            pen = QPen(color, 1.5, Qt.PenStyle.DotLine); painter.setPen(pen)
            painter.drawLine(int(p.x()), int(self._plot_area.bottom()), int(p.x()), int(p.y()))
            painter.drawLine(int(self._plot_area.left()), int(p.y()), int(p.x()), int(p.y()))

    def _draw_ema_markers(self, painter: QPainter):
        """Hollow ring at the EMA-smoothed control temperature on each curve
        (the value the controller actually acts on) with a faint vertical
        guide. Deliberately distinct from the raw-temp dotted crosshairs."""
        palette = self.theme.palette()
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        for curve_type, temp in (('cpu', self._cpu_ema_temp), ('gpu', self._gpu_ema_temp)):
            if temp is None or temp == TEMP_READ_ERROR_VALUE or temp < min_temp:
                continue
            if not self.get_curve_data(curve_type):
                continue
            speed = self._get_target_speed_for_indicator(temp, curve_type)
            if speed == -1:
                continue
            p = self._data_to_widget_coords(temp, speed)
            painter.save()
            painter.setClipPath(self._plot_clip_path())
            guide = QColor(palette.text)
            guide.setAlphaF(0.22)
            painter.setPen(QPen(guide, 1))
            painter.drawLine(QPointF(p.x(), self._plot_area.bottom()), p)
            # Surface disc first: blanks the dotted crosshair junction under
            # the ring so the hollow marker reads as one clean shape.
            disc = QColor(palette.surface)
            disc.setAlphaF(0.9)
            painter.setPen(QPen(disc, 4))
            painter.setBrush(disc)
            painter.drawEllipse(p, 5.5, 5.5)
            painter.setPen(QPen(QColor(palette.text), 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(p, 5.5, 5.5)
            painter.restore()

    def _get_target_speed_for_indicator(self, temperature: float, curve_type: CurveType) -> int:
        table = self.get_curve_data(curve_type)
        if not table: return -1
        interpolator = self._get_cached_interpolator(curve_type)
        if interpolator:
            return int(round(cast(float, clip(cast(float, interpolator(temperature)), MIN_FAN_PERCENT, MAX_FAN_PERCENT))))
        return int(round(interp(temperature, [p[0] for p in table], [p[1] for p in table])))

    # --------------------------------------------------------------- curves ---
    def _get_cached_interpolator(self, curve_type: CurveType) -> Optional[PchipInterpolator]:
        attr_name = f"_{curve_type}_interpolator"
        if getattr(self, attr_name): return getattr(self, attr_name)

        table = self.get_curve_data(curve_type)
        unique_points = sorted(list({tuple(p) for p in table}), key=lambda x: x[0])
        if len(unique_points) < MIN_POINTS_FOR_INTERPOLATION: return None

        try:
            interpolator = PchipInterpolator([float(p[0]) for p in unique_points], [float(p[1]) for p in unique_points], extrapolate=False)
            setattr(self, attr_name, interpolator)
            return interpolator
        except Exception: return None

    def _recache_curves(self):
        self._cached_cpu_curve_poly = self._create_curve_polygon(self.cpu_curve_data, 'cpu')
        self._cached_gpu_curve_poly = self._create_curve_polygon(self.gpu_curve_data, 'gpu')
        self._cached_envelope_poly = self._create_envelope_polygon()

    def _recache_active_curve(self, data: FanTable):
        """Per-mouse-move path: only the dragged curve's geometry changed,
        so rebuilding the other 100-point spline would be pure waste."""
        if self.active_curve_type == 'cpu':
            self._cached_cpu_curve_poly = self._create_curve_polygon(data, 'cpu')
        else:
            self._cached_gpu_curve_poly = self._create_curve_polygon(data, 'gpu')
        self._cached_envelope_poly = self._create_envelope_polygon()

    def _create_envelope_polygon(self) -> Optional[QPolygonF]:
        """Duty the mirrored (split-off) controller actually follows: the max
        of both curves and the safety floor at every temperature."""
        if not self.cpu_curve_data and not self.gpu_curve_data:
            return None
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        points: List[QPointF] = []
        for temp in linspace(min_temp, MAX_TEMP_C, 100):
            speeds = [self._get_target_speed_for_indicator(temp, 'cpu'),
                      self._get_target_speed_for_indicator(temp, 'gpu')]
            speeds = [s for s in speeds if s != -1]
            if not speeds:
                return None
            speed = max(max(speeds), guard_floor(temp))
            points.append(self._data_to_widget_coords(temp, speed))
        return QPolygonF(points)

    def _create_curve_polygon(self, data: FanTable, curve_type: CurveType) -> Optional[QPolygonF]:
        if not data: return None
        interpolator = self._get_cached_interpolator(curve_type)
        if not interpolator: return None

        spline_points = self._get_setting("spline_points", 100)
        # Full axis, not just the table's extent: PCHIP clamps flat past the
        # endpoints (extrapolate=False), so the preview line reaches both
        # plot edges exactly like AutoTemperatureController's lookup does.
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        temps_smooth = linspace(min_temp, MAX_TEMP_C, spline_points)
        speeds_smooth = clip(cast(List[float], interpolator(temps_smooth)), MIN_FAN_PERCENT, MAX_FAN_PERCENT)
        points = [self._data_to_widget_coords(t, s) for t, s in zip(temps_smooth, cast(List[float], speeds_smooth))]
        return QPolygonF(points)

    def get_curve_data(self, curve_type: CurveType) -> FanTable:
        return self.cpu_curve_data if curve_type == 'cpu' else self.gpu_curve_data

    # ----------------------------------------------------------------- i18n ---
    def retranslate_ui(self):
        self.setAccessibleName(tr("canvas_accessible_name"))
        self._background_pixmap = None
        self.update()

    def on_theme_changed(self):
        """Palette changed: drop the cached background and the cached polygons."""
        self._background_pixmap = None
        self._recache_curves()
        self.update()

    def _validate_and_sort(self, table: FanTable) -> FanTable:
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C) if self._appearance_settings else 0
        valid = [[max(min_temp, min(MAX_TEMP_C, p[0])), max(MIN_FAN_PERCENT, min(MAX_FAN_PERCENT, p[1]))] for p in table if isinstance(p, list) and len(p) == 2]
        valid.sort(key=lambda x: x[0])
        # Merge same-temperature points, keeping the higher speed (more
        # cooling). Duplicates render as two stacked dots and hand
        # PchipInterpolator a zero x-gap (h=0 -> ZeroDivisionError -> silent
        # piecewise-linear fallback for the whole curve).
        deduped: FanTable = []
        for point in valid:
            if deduped and deduped[-1][0] == point[0]:
                deduped[-1][1] = max(deduped[-1][1], point[1])
            else:
                deduped.append(point)
        return deduped

    def _update_curve_in_state(self, curve_type: CurveType, data: FanTable):
        self.profile_manager.set_curve_data(curve_type, data)
        self.transient_status_signal.emit(tr("saving_in_progress"), 2000)

    def _commit_edit(self, curve_type: CurveType, before: Optional[FanTable], after: FanTable):
        """Persist one user edit and announce it for undo history; no-ops
        (no history entry, no write) when nothing actually changed."""
        if before is not None and [list(p) for p in before] == [list(p) for p in after]:
            return
        if before is not None:
            self.edit_committed.emit(curve_type, [list(p) for p in before], [list(p) for p in after])
        self._update_curve_in_state(curve_type, after)

    # ----------------------------------------------------------- interaction ---
    def mousePressEvent(self, event: QMouseEvent):
        pos = event.position()
        if not self._plot_area.contains(pos): return
        # Focus on click so the canvas-scoped undo/redo shortcuts arm.
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        point_info = self._get_point_at_event(pos)
        if event.button() == Qt.MouseButton.LeftButton and point_info:
            self._dragging_point_index = point_info[1]
            self._drag_before_data = [list(p) for p in self.get_curve_data(self.active_curve_type)]
        elif event.button() == Qt.MouseButton.RightButton and point_info:
            self._show_point_menu(point_info, event.globalPosition().toPoint())

    def _show_point_menu(self, point_info, global_pos) -> None:
        """Deleting is destructive; it goes through a menu, not a bare click."""
        menu = QMenu(self)
        delete_action = menu.addAction(tr("canvas_delete_point"))
        if menu.exec(global_pos) is delete_action:
            self._delete_point(*point_info)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        pos = event.position()
        if self._plot_area.contains(pos) and event.button() == Qt.MouseButton.LeftButton and self._get_point_at_event(pos) is None:
            self._add_point(pos)

    def mouseMoveEvent(self, event: QMouseEvent):
        pos = event.position()
        if self._dragging_point_index is not None:
            self._drag_point(pos)
            return
        point_info = self._get_point_at_event(pos)
        new_hover = point_info[1] if point_info else None
        if new_hover != self._hovered_point_index:
            self._hovered_point_index = new_hover
            self.update()
        self._update_probe(pos, over_point=new_hover is not None)

    def leaveEvent(self, event):
        if self._hover_temp_c is not None:
            self._hover_temp_c = None
            self.update()
        super().leaveEvent(event)

    def _update_probe(self, pos: QPointF, over_point: bool) -> None:
        """Hover readout: repaint only when the temperature actually moved a
        quarter degree, so a slow sweep is smooth and a jittery mouse is not
        a repaint storm."""
        new_temp: Optional[float] = None
        if not over_point and self._plot_area.contains(pos):
            new_temp, _speed = self._widget_to_data_coords(pos)
            new_temp = float(clip(new_temp, self._minimum_temp(), MAX_TEMP_C))
        old_temp = self._hover_temp_c
        if new_temp is None or old_temp is None:
            changed = new_temp != old_temp
        else:
            changed = abs(new_temp - old_temp) >= 0.25
        if changed:
            self._hover_temp_c = new_temp
            self.update()

    def _minimum_temp(self) -> float:
        return float(self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C))

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self._dragging_point_index is not None and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_point_index = None
            data = self.get_curve_data(self.active_curve_type)
            data.sort(key=lambda p: p[0])
            before, self._drag_before_data = self._drag_before_data, None
            self._commit_edit(self.active_curve_type, before, data)
            self.update()

    def _get_point_at_event(self, pos: QPointF) -> Optional[Tuple[CurveType, int]]:
        data = self.get_curve_data(self.active_curve_type)
        radius = self._get_setting("curve_point_picker_radius", 8.0)
        for i, p_data in enumerate(data):
            p_widget = self._data_to_widget_coords(p_data[0], p_data[1])
            if (pos.x() - p_widget.x())**2 + (pos.y() - p_widget.y())**2 < radius**2:
                return (self.active_curve_type, i)
        return None

    def _add_point(self, pos: QPointF):
        temp, speed = self._widget_to_data_coords(pos)
        before = [list(p) for p in self.get_curve_data(self.active_curve_type)]
        data = [list(p) for p in before]
        occupied = {p[0] for p in data}
        new_temp = int(round(temp))
        if new_temp in occupied:
            # A double-click just outside the pick radius can round onto an
            # existing temperature; snap to the nearest free one instead of
            # stacking a second dot (and breaking the spline) on top of it.
            min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
            new_temp = next((c for d in range(1, MAX_TEMP_C)
                             for c in (new_temp - d, new_temp + d)
                             if min_temp <= c <= MAX_TEMP_C and c not in occupied), None)
            if new_temp is None:
                self.transient_status_signal.emit(tr("curve_no_room_for_point"), 2000)
                return
        data.append([new_temp, int(round(speed))])
        data.sort(key=lambda p: p[0])
        for i in range(1, len(data)):
            if data[i][1] < data[i-1][1]:
                data[i][1] = data[i-1][1]

        setattr(self, f"_{self.active_curve_type}_interpolator", None)
        self._commit_edit(self.active_curve_type, before, data)
        self.update()

    def _delete_point(self, curve_type: CurveType, index: int):
        data = [list(p) for p in self.get_curve_data(curve_type)]
        if len(data) <= MIN_CURVE_POINTS:
            # Right-clicking a minimum-size curve is a no-op: say so instead
            # of silently ignoring the click.
            self.transient_status_signal.emit(
                tr("curve_min_points_reached", n=MIN_CURVE_POINTS), 2000)
            return
        before = data
        del data[index]
        setattr(self, f"_{curve_type}_interpolator", None)
        self._commit_edit(curve_type, before, data)
        self.update()

    def _drag_point(self, pos: QPointF):
        """实现水平和垂直方向的完全自由、智能联动的拖拽。"""
        data = self.get_curve_data(self.active_curve_type)
        idx = self._dragging_point_index
        if idx is None: return

        temp, speed = self._widget_to_data_coords(pos)

        # 1. 应用画布边界限制
        min_temp = self._get_setting('min_display_temp_c', DEFAULT_MIN_DISPLAY_TEMP_C)
        temp = max(min_temp, min(MAX_TEMP_C, temp))
        speed = max(MIN_FAN_PERCENT, min(MAX_FAN_PERCENT, speed))

        # 2. Keep 1 °C distance to the direct neighbours; they stay put.
        #    The old push-away chain teleported every overtaken point onto
        #    dragged_temp + 1 and, clamped at the 40/100 °C plot edges,
        #    collapsed two points onto the SAME temperature: two stacked
        #    dots plus a zero-x-gap spline failure.
        if idx > 0:
            temp = max(temp, data[idx - 1][0] + 1)
        if idx < len(data) - 1:
            temp = min(temp, data[idx + 1][0] - 1)

        # 3. 更新当前点的位置
        data[idx] = [int(round(temp)), int(round(speed))]

        # 4. 实时强制垂直方向的联动（速度只能增加或持平）
        self._enforce_speed_monotonicity_during_drag(data, idx)

        # 5. 更新状态并重绘
        setattr(self, f"_{self.active_curve_type}_interpolator", None)
        self._recache_active_curve(data)
        self.update()

    def _enforce_speed_monotonicity_during_drag(self, data: FanTable, dragged_index: int):
        """实时强制风扇速度的单调性（只能增加或持平）。"""
        # 向前连锁（处理向下拖动）
        for i in range(dragged_index, 0, -1):
            if data[i][1] < data[i-1][1]:
                data[i-1][1] = data[i][1]

        # 向后连锁（处理向上拖动）
        for i in range(dragged_index, len(data) - 1):
            if data[i][1] > data[i+1][1]:
                data[i+1][1] = data[i][1]
