# -*- coding: utf-8 -*-
"""LiveReadout: the in-plot panel with the live CPU/GPU channels and legend.

Floats in the plot's lower-right corner. Each row is one EC channel -
temperature, the duty the fans are actually driven with, that channel's RPM
and (GPU) the NVML utilization - and the row's tooltip carries the pipeline
detail the old right-hand rail spelled out.

Pure view: every value comes from `AppState`.
"""

from typing import List, Optional, Tuple

from .qt import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget, Qt
from .legend import LegendEntry, LegendSwatch
from .flow_layout import FlowLayout
from .theme import ThemeManager
from core.state import AppState
from core.fan_duty import effective_percent
from core.fan_trace import ChannelTrace, FanCycleTrace
from config.settings import (
    FAN_MODE_AUTO, FAN_MODE_BIOS, FAN_MODE_CUSTOM, FAN_MODE_UNKNOWN,
    TEMP_READ_ERROR_VALUE, RPM_READ_ERROR_VALUE,
)
from tools.localization import tr

_PANEL_WIDTH = 320

_LEGEND_BASE: Tuple[Tuple[str, str], ...] = (
    ("cpu", "legend_cpu_curve"),
    ("gpu", "legend_gpu_curve"),
    ("ema", "legend_ema_point"),
    ("floor", "legend_safety_floor"),
)


class _ReadoutRow(QWidget):
    """Swatch + channel name on the left, the live values on the right."""

    def __init__(self, side: str, theme: ThemeManager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.swatch = LegendSwatch(side, theme, self)
        layout.addWidget(self.swatch)
        self.name_label = QLabel(
            tr("cpu_curve_button") if side == "cpu" else tr("gpu_curve_button"), self)
        self.name_label.setObjectName("readoutName")
        layout.addWidget(self.name_label)
        layout.addStretch(1)
        self.value_label = QLabel("", self)
        self.value_label.setObjectName("readoutValue")
        self.value_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.value_label)


class LiveReadout(QFrame):
    """Both fan channels in one line each, with the encoding legend below."""

    def __init__(self, state: AppState, theme: ThemeManager,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.state = state
        self.theme = theme
        self.setObjectName("plotPanel")
        self.setFixedWidth(_PANEL_WIDTH)
        self._legend_specs_cache: Optional[Tuple[Tuple[str, str], ...]] = None
        self.legend_entries: List[LegendEntry] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.caption_label = QLabel(tr("readout_caption"), self)
        self.caption_label.setObjectName("plotCaption")
        layout.addWidget(self.caption_label)

        self.cpu_row = _ReadoutRow("cpu", theme, self)
        self.gpu_row = _ReadoutRow("gpu", theme, self)
        layout.addWidget(self.cpu_row)
        layout.addWidget(self.gpu_row)

        self.legend_host = QWidget(self)
        self.legend_layout = FlowLayout(self.legend_host, spacing=8)
        layout.addWidget(self.legend_host)

        self._connect_signals()
        self.refresh()
        self._rebuild_legend(force=True)

    def _connect_signals(self) -> None:
        for signal_name in ("cpu_temp_changed", "gpu_temp_changed",
                            "gpu_asleep_changed", "gpu_util_changed",
                            "fan1_rpm_changed", "fan2_rpm_changed",
                            "applied_fan_speed_percent_changed",
                            "applied_gpu_fan_percent_changed"):
            getattr(self.state, signal_name).connect(self.refresh)
        for signal_name in ("applied_fan_mode_changed", "fan_cycle_trace_changed"):
            getattr(self.state, signal_name).connect(self._on_mode_inputs_changed)

    # ------------------------------------------------------------ display ---
    def refresh(self, *_args) -> None:
        """Rewrite both channel lines; cheap enough for every sensor tick."""
        for side, row in (("cpu", self.cpu_row), ("gpu", self.gpu_row)):
            text = self._channel_text(side)
            if row.value_label.text() != text:
                row.value_label.setText(text)
            row.setToolTip(self._row_tooltip(side))

    def _channel_text(self, side: str) -> str:
        state = self.state
        mode = state.get_applied_fan_mode()
        trace = state.get_fan_cycle_trace()
        asleep = side == "gpu" and state.get_gpu_asleep()

        parts: List[str] = []
        temp = state.get_gpu_temp() if side == "gpu" else state.get_cpu_temp()
        if asleep:
            # The dGPU is in D3cold: its temperature is not readable.
            parts.append(tr("value_not_available"))
        elif temp == TEMP_READ_ERROR_VALUE:
            parts.append(tr("temp_error"))
        else:
            parts.append(f"{temp:.0f}{tr('celsius_unit')}")

        applied = (state.get_applied_gpu_fan_percent() if side == "gpu"
                   else state.get_applied_fan_speed_percent())
        if mode == FAN_MODE_BIOS:
            parts.append(tr("mode_bios"))
        elif mode == FAN_MODE_UNKNOWN or (trace is None and applied <= 0):
            parts.append(tr("value_not_available"))
        else:
            # percent_to_raw clamps 1-24 % to the EC's 25 % minimum-spin duty;
            # show the duty the fans actually get, not the requested one.
            parts.append(f"{effective_percent(applied)}{tr('percent_unit')}")

        rpm = state.get_fan2_rpm() if side == "gpu" else state.get_fan1_rpm()
        parts.append(tr("rpm_error") if rpm == RPM_READ_ERROR_VALUE
                     else f"{rpm}{tr('rpm_unit')}")

        if side == "gpu":
            util = state.get_gpu_util()
            if util >= 0:
                # "42 %" alone next to a 25 % duty reads as a second duty.
                parts.append(tr("stat_gpu_util_format", util=util))
            if asleep:
                # The EC still drives this channel while the dGPU sleeps
                # (twin wake parks it, assist lifts it): name the state, keep
                # the RPM.
                parts.append(tr("stat_gpu_asleep"))
        return " \u00b7 ".join(parts)

    def _row_tooltip(self, side: str) -> str:
        """The rail's pipeline detail, one line, on the row's own tooltip."""
        state = self.state
        mode = state.get_applied_fan_mode()
        trace = state.get_fan_cycle_trace()
        if mode == FAN_MODE_BIOS:
            return tr("rail_bios_line")
        if mode == FAN_MODE_UNKNOWN or trace is None:
            return tr("rail_no_cycle")

        channel = trace.gpu if side == "gpu" else trace.cpu
        parts = [self._pipeline_text(trace, channel, mode)]
        if channel.twin_wake_delta > 0:
            parts.append(tr("rail_twin_wake_pill", pct=channel.twin_wake_delta))
        if channel.detune_delta > 0:
            parts.append(tr("rail_detune_pill", pct=channel.detune_delta))
        if channel.assist_delta > 0:
            parts.append(tr("rail_assist_pill", pct=channel.assist_delta))
        if side == "gpu":
            if trace.ff_offset_c >= 0.5:
                parts.append(tr("rail_ff_pill", c=f"{trace.ff_offset_c:.0f}"))
            if state.get_gpu_asleep():
                parts.append(tr("rail_gpu_asleep_pill"))
        return " \u00b7 ".join(parts)

    @staticmethod
    def _pipeline_text(trace: FanCycleTrace, channel: ChannelTrace, mode: str) -> str:
        if mode == FAN_MODE_CUSTOM:
            return tr("rail_fixed_line", speed=int(trace.custom_speed_pct or 0),
                      floor=int(channel.guard_pct))
        if (channel.raw_temp == TEMP_READ_ERROR_VALUE
                or channel.ctrl_temp is None or channel.curve_pct is None):
            return tr("rail_sensor_error_line", floor=int(channel.guard_pct))
        return tr("rail_pipeline_format",
                  raw=int(channel.raw_temp), ctrl=int(round(channel.ctrl_temp)),
                  curve=int(channel.curve_pct), floor=int(channel.guard_pct))

    # ------------------------------------------------------------- legend ---
    def _legend_specs(self) -> Tuple[Tuple[str, str], ...]:
        """(kind, text key) in display order; overlays not in force are absent."""
        if self.state.get_applied_fan_mode() == FAN_MODE_CUSTOM:
            # One fixed duty drives both channels; the curves are a preview,
            # so naming them besides the fixed line would be a lie.
            return (("fixed", "legend_fixed_duty"), ("floor", "legend_safety_floor"))
        specs = list(_LEGEND_BASE)
        trace = self.state.get_fan_cycle_trace()
        if (self.state.get_applied_fan_mode() == FAN_MODE_AUTO
                and trace is not None and not trace.split):
            specs.append(("envelope", "legend_envelope"))
        return tuple(specs)

    def _rebuild_legend(self, force: bool = False) -> None:
        specs = self._legend_specs()
        if not force and specs == self._legend_specs_cache:
            return  # trace changes fire often; the filtered list rarely changes
        self._legend_specs_cache = specs
        while self.legend_layout.count():
            item = self.legend_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # deleteLater defers to the event loop; hide now so a mode
                # switch never paints the old overlay legend for a frame.
                widget.hide()
                widget.deleteLater()
        self.legend_entries = []
        for kind, key in specs:
            entry = LegendEntry(kind, key, self.theme, self.legend_host)
            self.legend_entries.append(entry)
            self.legend_layout.addWidget(entry)
        # The row may wrap or shrink: let the canvas reposition the panel.
        self.adjustSize()

    def _on_mode_inputs_changed(self, *_args) -> None:
        self.refresh()
        self._rebuild_legend()

    # ------------------------------------------------------------ compact ---
    def set_compact(self, compact: bool) -> None:
        """Short canvas: drop the caption and the legend, keep the live rows."""
        self.caption_label.setVisible(not compact)
        self.legend_host.setVisible(not compact)
        self.adjustSize()

    def retranslate_ui(self) -> None:
        self.caption_label.setText(tr("readout_caption"))
        self.cpu_row.name_label.setText(tr("cpu_curve_button"))
        self.gpu_row.name_label.setText(tr("gpu_curve_button"))
        self._rebuild_legend(force=True)
        self.refresh()

    def apply_theme(self) -> None:
        self.cpu_row.swatch.update()
        self.gpu_row.swatch.update()
        self._rebuild_legend(force=True)
