# -*- coding: utf-8 -*-
"""Dual-fan calculation rail: what the controller computed for each channel.

Sits beside the curve canvas. One row per EC channel shows the applied duty,
a stage bar (curve lookup / shaped target / applied duty / safety floor) and
the pipeline deltas that moved this cycle's target (twin wake, detune, load
assist, GPU feed-forward, dGPU sleep). Data comes from
``AppState.get_fan_cycle_trace()``, published once per control cycle by
``core.app_services``; percentages are mapped into EC-effective space through
``core.fan_duty.effective_percent`` so a 3 % request reads 25 % like the fan
actually spins.
"""

from typing import List, Optional

from .qt import (
    QColor, QFrame, QHBoxLayout, QLabel, QPainter, QPen, QPointF, QRectF,
    QSizePolicy, Qt, QVBoxLayout, QWidget,
)
from .theme import ThemeManager
from .tooltip_manager import tooltip_manager
from .flow_layout import FlowLayout
from core.fan_duty import FAN_PERCENT_MIN_SPIN, effective_percent
from core.fan_trace import ChannelTrace, FanCycleTrace
from core.state import AppState, ProfileState
from config.settings import (
    FAN_MODE_AUTO, FAN_MODE_BIOS, FAN_MODE_CUSTOM, FAN_MODE_UNKNOWN,
    TEMP_READ_ERROR_VALUE,
)
from tools.localization import tr

_EMPTY_VALUE = "\u2014"

_BAR_HEIGHT = 8
# Two pill rows: an outlier cycle can raise five deltas at once and a 200 px
# rail cannot fit them on one line at a legible size.
_PILL_STRIP_HEIGHT = 46


class DutyStageBar(QWidget):
    """Thin stage bar: where the curve asks, where the pipeline landed, and
    what the EC was actually driven with, all in effective-duty space."""

    def __init__(self, theme: ThemeManager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._theme = theme
        self._color = theme.palette().curve_cpu
        self._curve: Optional[int] = None
        self._shaped: Optional[int] = None
        self._applied: int = 0
        self._guard: int = 0
        self.setFixedHeight(_BAR_HEIGHT)
        self.setContentsMargins(0, 0, 0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        tooltip_manager.register(self, "rail_bar_tooltip")

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def set_values(self, curve: Optional[int], shaped: Optional[int],
                   applied: int, guard: int) -> None:
        self._curve, self._shaped = curve, shaped
        self._applied, self._guard = applied, guard
        self.update()

    def apply_theme(self) -> None:
        self.update()

    def _x(self, percent: int) -> float:
        span = self.width() - 1.0
        return 0.5 + span * max(0, min(100, effective_percent(percent))) / 100.0

    def paintEvent(self, event) -> None:
        palette = self._theme.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        painter.setPen(QPen(QColor(palette.border), 1))
        painter.setBrush(QColor(palette.surface))
        painter.drawRoundedRect(track, _BAR_HEIGHT / 2.0, _BAR_HEIGHT / 2.0)

        painter.save()
        clip = QRectF(track)
        painter.setClipRect(clip)

        def fill(percent: int, alpha: int) -> None:
            color = QColor(self._color)
            color.setAlphaF(alpha)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRect(QRectF(track.left(), track.top(),
                                    self._x(percent) - track.left(), track.height()))

        if self._shaped is not None:
            fill(self._shaped, 0.30)
        fill(self._applied, 0.95)

        spin_pen = QPen(QColor(palette.text_muted), 1, Qt.PenStyle.DashLine)
        spin_pen.setColor(self._alpha(palette.text_muted, 0.55))
        painter.setPen(spin_pen)
        spin_x = self._x(FAN_PERCENT_MIN_SPIN)
        painter.drawLine(QPointF(spin_x, track.top()), QPointF(spin_x, track.bottom()))

        if self._curve is not None:
            painter.setPen(QPen(self._alpha(palette.text, 0.55), 2))
            curve_x = self._x(self._curve)
            painter.drawLine(QPointF(curve_x, track.top()), QPointF(curve_x, track.bottom()))
        if self._guard > 0:
            painter.setPen(QPen(QColor(palette.danger), 2))
            guard_x = self._x(self._guard)
            painter.drawLine(QPointF(guard_x, track.top()), QPointF(guard_x, track.bottom()))

        painter.restore()
        painter.end()

    @staticmethod
    def _alpha(color: str, alpha: float) -> QColor:
        qcolor = QColor(color)
        qcolor.setAlphaF(alpha)
        return qcolor


class ChannelRow(QFrame):
    """One EC channel: name + applied duty, stage bar, pipeline detail, pills."""

    def __init__(self, theme: ThemeManager, side: str,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._theme = theme
        self._side = side
        self._name_key = "rail_cpu_fan" if side == "cpu" else "rail_gpu_fan"
        self._last: Optional[dict] = None

        self.setObjectName("railRow")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.name_label = QLabel(tr(self._name_key), self)
        self.name_label.setObjectName("railName")
        head.addWidget(self.name_label)
        head.addStretch(1)
        self.value_label = QLabel(_EMPTY_VALUE, self)
        self.value_label.setObjectName("railValue")
        self.value_label.setMinimumWidth(64)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.value_label)
        layout.addLayout(head)

        self.bar = DutyStageBar(theme, self)
        self.bar.set_color(self._channel_color())
        layout.addWidget(self.bar)

        self.detail_label = QLabel(tr("rail_no_cycle"), self)
        self.detail_label.setObjectName("railDetail")
        # 200 px rail: the pipeline line is close to the margin, so let it
        # wrap instead of clipping in the longer locales.
        self.detail_label.setWordWrap(True)
        tooltip_manager.register(self.detail_label, "rail_detail_tooltip")
        layout.addWidget(self.detail_label)

        # Fixed-height strip: pills appear and vanish every cycle, and a
        # shrinking container would make the whole rail jump. It is hidden
        # only when there is no cycle at all (BIOS / no trace), where nothing
        # can ever fill it.
        strip = QWidget(self)
        strip.setFixedHeight(_PILL_STRIP_HEIGHT)
        self._pills_strip = strip
        strip_layout = FlowLayout(strip, spacing=4)
        strip_layout.setContentsMargins(0, 0, 0, 0)
        self._pill_layout = strip_layout
        self._pills: List[QLabel] = []
        self._pill_keys = ["rail_twin_wake_pill", "rail_detune_pill", "rail_assist_pill"]
        if side == "gpu":
            self._pill_keys += ["rail_ff_pill", "rail_gpu_asleep_pill"]
        for key in self._pill_keys:
            pill = QLabel("", strip)
            pill.setObjectName("railPill")
            pill.hide()
            strip_layout.addWidget(pill)
            self._pills.append(pill)
        layout.addWidget(strip)

    def _channel_color(self) -> str:
        palette = self._theme.palette()
        return palette.curve_cpu if self._side == "cpu" else palette.curve_gpu

    # ------------------------------------------------------------- display ---
    def set_channel(self, trace: Optional[ChannelTrace], *, mode: str,
                    asleep: bool = False, ff_offset_c: float = 0.0,
                    custom_speed: Optional[int] = None) -> None:
        self._last = {"trace": trace, "mode": mode, "asleep": asleep,
                      "ff_offset_c": ff_offset_c, "custom_speed": custom_speed}
        self.name_label.setText(tr(self._name_key))
        self.detail_label.setText(self._detail_text(trace, mode, custom_speed))

        if mode in (FAN_MODE_BIOS, FAN_MODE_UNKNOWN) or trace is None:
            self.value_label.setText(_EMPTY_VALUE)
            self.bar.set_values(None, None, 0, 0)
            self._hide_pills()
            return

        self._pills_strip.show()
        self.value_label.setText(
            f"{effective_percent(trace.applied_pct)}{tr('percent_unit')}")
        self.bar.set_values(trace.curve_pct, trace.shaped_pct,
                            trace.applied_pct, trace.guard_pct)
        self._update_pills(trace, asleep, ff_offset_c)

    def _detail_text(self, trace: Optional[ChannelTrace], mode: str,
                     custom_speed: Optional[int]) -> str:
        if mode == FAN_MODE_BIOS:
            return tr("rail_bios_line")
        if mode == FAN_MODE_UNKNOWN or trace is None:
            return tr("rail_no_cycle")
        if mode == FAN_MODE_CUSTOM:
            speed = custom_speed if custom_speed is not None else 0
            return tr("rail_fixed_line", speed=int(speed), floor=int(trace.guard_pct))
        if (trace.raw_temp == TEMP_READ_ERROR_VALUE
                or trace.ctrl_temp is None or trace.curve_pct is None):
            return tr("rail_sensor_error_line", floor=int(trace.guard_pct))
        return tr("rail_pipeline_format",
                  raw=int(trace.raw_temp), ctrl=int(round(trace.ctrl_temp)),
                  curve=int(trace.curve_pct), floor=int(trace.guard_pct))

    def _update_pills(self, trace: ChannelTrace, asleep: bool, ff_offset_c: float) -> None:
        states: List[bool] = [trace.twin_wake_delta > 0,
                              trace.detune_delta > 0,
                              trace.assist_delta > 0]
        if self._side == "gpu":
            states += [ff_offset_c >= 0.5, asleep]
        for pill, visible in zip(self._pills, states):
            pill.setVisible(visible)
        self._pill_layout.activate()

        if states[0]:
            self._pills[0].setText(tr("rail_twin_wake_pill", pct=trace.twin_wake_delta))
        if states[1]:
            self._pills[1].setText(tr("rail_detune_pill", pct=trace.detune_delta))
        if states[2]:
            self._pills[2].setText(tr("rail_assist_pill", pct=trace.assist_delta))
        if self._side == "gpu":
            if states[3]:
                self._pills[3].setText(tr("rail_ff_pill", c=f"{ff_offset_c:.0f}"))
            if states[4]:
                self._pills[4].setText(tr("rail_gpu_asleep_pill"))

    def _hide_pills(self) -> None:
        for pill in self._pills:
            pill.hide()
        self._pills_strip.hide()
        self._pill_layout.activate()

    def retranslate_ui(self) -> None:
        if self._last is None:
            self.name_label.setText(tr(self._name_key))
            return
        self.set_channel(self._last["trace"], mode=self._last["mode"],
                         asleep=self._last["asleep"],
                         ff_offset_c=self._last["ff_offset_c"],
                         custom_speed=self._last["custom_speed"])

    def apply_theme(self) -> None:
        self.bar.set_color(self._channel_color())
        self.bar.apply_theme()


class ChannelRail(QWidget):
    """Right-hand rail of the curve card: title, mode pill, one row per fan."""

    def __init__(self, state: AppState, theme: ThemeManager,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.state = state
        self._theme = theme
        self.setFixedWidth(200)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        self.title_label = QLabel(tr("channel_rail_title"), self)
        self.title_label.setObjectName("railTitle")
        header.addWidget(self.title_label)
        header.addStretch(1)
        self.mode_pill = QLabel("", self)
        self.mode_pill.setObjectName("railModePill")
        header.addWidget(self.mode_pill)
        layout.addLayout(header)

        self.cpu_row = ChannelRow(theme, "cpu", self)
        self.gpu_row = ChannelRow(theme, "gpu", self)
        layout.addWidget(self.cpu_row)
        layout.addWidget(self.gpu_row)
        layout.addStretch(1)

        state.fan_cycle_trace_changed.connect(self._on_trace_changed)
        state.applied_fan_mode_changed.connect(self._on_mode_changed)
        state.active_profile_changed.connect(self._on_profile_changed)
        self.refresh()

    # ------------------------------------------------------------ plumbing ---
    def _profile_split_default(self) -> bool:
        profile: Optional[ProfileState] = self.state.get_active_profile()
        if profile is None:
            return True
        return bool(profile.get_value("split_fan_control", True))

    def _mode_pill_text(self, mode: str, split: bool) -> str:
        if mode == FAN_MODE_AUTO:
            layout_key = "rail_mode_split" if split else "rail_mode_mirrored"
            return f"{tr('mode_auto')} · {tr(layout_key)}"
        if mode == FAN_MODE_CUSTOM:
            return tr("mode_custom")
        if mode == FAN_MODE_BIOS:
            return tr("mode_bios")
        return tr("value_not_available")

    def _on_trace_changed(self, trace: Optional[FanCycleTrace]) -> None:
        self.refresh()

    def _on_mode_changed(self, mode: str) -> None:
        self.refresh()

    def _on_profile_changed(self, profile: Optional[ProfileState]) -> None:
        self.refresh()

    def refresh(self) -> None:
        mode = self.state.get_applied_fan_mode()
        trace = self.state.get_fan_cycle_trace()
        split = trace.split if trace is not None else self._profile_split_default()
        self.title_label.setText(tr("channel_rail_title"))
        self.mode_pill.setText(self._mode_pill_text(mode, split))
        self.cpu_row.set_channel(
            trace.cpu if trace is not None else None, mode=mode,
            custom_speed=trace.custom_speed_pct if trace is not None else None)
        self.gpu_row.set_channel(
            trace.gpu if trace is not None else None, mode=mode,
            asleep=trace.gpu_asleep if trace is not None else False,
            ff_offset_c=trace.ff_offset_c if trace is not None else 0.0,
            custom_speed=trace.custom_speed_pct if trace is not None else None)

    # --------------------------------------------------------------- i18n ----
    def retranslate_ui(self) -> None:
        self.refresh()
        self.cpu_row.retranslate_ui()
        self.gpu_row.retranslate_ui()

    def apply_theme(self) -> None:
        self.cpu_row.apply_theme()
        self.gpu_row.apply_theme()
        self.update()
