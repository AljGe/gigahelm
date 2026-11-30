# -*- coding: utf-8 -*-
"""
Dashboard: the entire single-page interface below the title bar.

Composition only - the live stat cards over a control column plus the curve
card, with a footer holding the version and the start-with-Windows switch.
All values are pushed in from `AppState`; no business logic lives here.
"""

from typing import Optional

from .qt import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy, Signal, Slot,
)
from .stat_card import StatCard
from .FanControlPanel import FanControlPanel
from .BatteryControlPanel import BatteryControlPanel
from .curve_card import CurveCard
from .ssd_card import SsdCard
from .theme import ThemeManager
from .tooltip_manager import tooltip_manager
from core.state import AppState
from core.profile_manager import ProfileManager
from core.settings_manager import SettingsManager
from core.fan_duty import effective_percent
from tools.localization import tr
from config.settings import (
    APP_VERSION, MAX_TEMP_C, TEMP_READ_ERROR_VALUE, RPM_READ_ERROR_VALUE,
    FAN_MODE_AUTO, FAN_MODE_BIOS, FAN_MODE_CUSTOM,
    CHARGE_POLICY_CUSTOM,
)

_TEMP_WARN_C = 70.0
_TEMP_DANGER_C = 85.0
_CONTROL_COLUMN_WIDTH = 340
_CONTROL_COLUMN_MIN_WIDTH = 300


class Dashboard(QWidget):
    """The whole page: hero cards, control column, curve card, footer."""

    transient_status = Signal(str, int)

    def __init__(
        self,
        state: AppState,
        profile_manager: ProfileManager,
        settings_manager: SettingsManager,
        theme: ThemeManager,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.state = state
        self.profile_manager = profile_manager
        self.settings_manager = settings_manager
        self.theme = theme

        self._init_ui()
        self._connect_signals()
        self._refresh_all()

    # ------------------------------------------------------------------ UI ---
    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        hero = QHBoxLayout()
        hero.setContentsMargins(0, 0, 0, 0)
        hero.setSpacing(16)
        self.cpu_card = StatCard("stat_cpu_caption", self)
        self.gpu_card = StatCard("stat_gpu_caption", self)
        self.fan_card = StatCard("stat_fan_caption", self)
        self.battery_card = StatCard("stat_battery_caption", self)
        for card in (self.cpu_card, self.gpu_card, self.fan_card, self.battery_card):
            hero.addWidget(card, 1)
        # Wider than its siblings: a drive line carries a long model name plus
        # three values, and an elided-away wear/temperature would defeat it.
        self.ssd_card = SsdCard(self)
        hero.addWidget(self.ssd_card, 2)
        layout.addLayout(hero)

        main_row = QHBoxLayout()
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(16)

        controls = QWidget(self)
        controls.setMinimumWidth(_CONTROL_COLUMN_MIN_WIDTH)
        controls.setMaximumWidth(_CONTROL_COLUMN_WIDTH)
        controls.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(16)
        self.fan_control = FanControlPanel(self.state, self.profile_manager, controls)
        self.battery_control = BatteryControlPanel(self.state, self.profile_manager, controls)
        tooltip_manager.register(self.battery_control, "battery_health_tooltip")
        controls_layout.addWidget(self.fan_control)
        controls_layout.addWidget(self.battery_control)
        controls_layout.addStretch(1)
        main_row.addWidget(controls)

        self.curve_card = CurveCard(
            self.state, self.profile_manager, self.settings_manager, self.theme, self
        )
        main_row.addWidget(self.curve_card, 1)
        layout.addLayout(main_row, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)
        self.brand_label = QLabel(f"v{APP_VERSION}", self)
        self.brand_label.setObjectName("subtleLabel")
        footer.addWidget(self.brand_label)
        footer.addStretch(1)
        layout.addLayout(footer)

    def _connect_signals(self) -> None:
        self.state.cpu_temp_changed.connect(self._on_cpu_temp_changed)
        self.state.gpu_temp_changed.connect(self._on_gpu_temp_changed)
        self.state.gpu_asleep_changed.connect(self._on_gpu_asleep_changed)
        self.state.gpu_util_changed.connect(lambda *_: self._update_gpu_card_footer())
        self.state.fan1_rpm_changed.connect(self._on_fan1_rpm_changed)
        self.state.fan2_rpm_changed.connect(self._on_fan2_rpm_changed)

        self.state.applied_fan_speed_percent_changed.connect(self._update_fan_card)
        self.state.applied_fan_mode_changed.connect(self._update_fan_card)
        self.state.auto_fan_target_speed_percent_changed.connect(self._update_fan_card)
        self.state.fan_cycle_trace_changed.connect(self._update_fan_card)
        self.state.applied_gpu_fan_percent_changed.connect(self._update_fan_footer)

        self.state.applied_charge_threshold_changed.connect(self._update_battery_tile)
        self.state.applied_charge_policy_changed.connect(self._update_battery_tile)
        self.state.battery_percent_changed.connect(self._update_battery_tile)

        self.curve_card.transient_status.connect(self.transient_status.emit)

    # --------------------------------------------------------------- cards ---
    def _refresh_all(self) -> None:
        self._apply_theme_to_cards()
        self._on_cpu_temp_changed(self.state.get_cpu_temp())
        self._on_gpu_temp_changed(self.state.get_gpu_temp())
        self._on_fan1_rpm_changed(self.state.get_fan1_rpm())
        self._on_fan2_rpm_changed(self.state.get_fan2_rpm())
        self._update_fan_card()
        self._update_battery_tile()

    def _apply_theme_to_cards(self) -> None:
        palette = self.theme.palette()
        for card in (self.cpu_card, self.gpu_card, self.fan_card, self.battery_card,
                     self.ssd_card):
            card.apply_theme(palette)

    @Slot(float)
    def _on_cpu_temp_changed(self, temp: float) -> None:
        self._update_temp_card(self.cpu_card, temp)

    @Slot(float)
    def _on_gpu_temp_changed(self, temp: float) -> None:
        self._update_temp_card(self.gpu_card, temp, asleep=self.state.get_gpu_asleep())

    @Slot(bool)
    def _on_gpu_asleep_changed(self, asleep: bool) -> None:
        self._update_temp_card(self.gpu_card, self.state.get_gpu_temp(), asleep=asleep)
        if not asleep:
            self._update_gpu_card_footer()

    def _update_temp_card(self, card: StatCard, temp: float, asleep: bool = False) -> None:
        if asleep:
            card.set_value(tr("value_not_available"))
            card.set_unit("")
            card.set_tone("muted")
            card.set_level(None)
            card.set_footer(self._asleep_footer())
            return

        if temp == TEMP_READ_ERROR_VALUE:
            card.set_value(tr("temp_error"))
            card.set_unit("")
            card.set_tone("muted")
            card.set_level(None)
            # Don't pair ERR with the stale last-good RPM line.
            card.set_footer(tr("value_not_available"))
            return

        card.set_value(f"{temp:.1f}")
        card.set_unit(tr("celsius_unit"))
        card.set_level(max(0.0, min(1.0, temp / MAX_TEMP_C)))
        if temp >= _TEMP_DANGER_C:
            card.set_tone("danger")
        elif temp >= _TEMP_WARN_C:
            card.set_tone("warn")
        else:
            card.set_tone("normal")

    @Slot(int)
    def _on_fan1_rpm_changed(self, rpm: int) -> None:
        self._update_fan_rpm(self.cpu_card, rpm)

    @Slot(int)
    def _on_fan2_rpm_changed(self, rpm: int) -> None:
        if self.state.get_gpu_asleep():
            # The EC still drives this channel while the dGPU sleeps
            # (twin_wake parks it, assist lifts it); its RPM must stay
            # visible instead of freezing behind the "asleep" label.
            self._update_temp_card(self.gpu_card, self.state.get_gpu_temp(),
                                   asleep=True)
            return
        self._update_gpu_card_footer()

    def _asleep_footer(self) -> str:
        """Asleep footer: the GPU fan's live RPM plus the state label.

        The GPU fan spins at 25-50 % with the dGPU in D3cold (twin wake
        park + load assist), so hiding its RPM would hide a running fan.
        Unknown RPM falls back to the bare label.
        """
        label = tr("stat_gpu_asleep")
        rpm = self.state.get_fan2_rpm()
        if rpm == RPM_READ_ERROR_VALUE:
            return label
        return f"{rpm}{tr('rpm_unit')} · {label}"

    def _update_gpu_card_footer(self) -> None:
        """GPU fan RPM plus NVML utilization when known (sleep guard may
        pause polling -> -1 shows as RPM-only)."""
        if self.state.get_gpu_asleep():
            return  # _update_temp_card owns the asleep footer
        rpm = self.state.get_fan2_rpm()
        if rpm == RPM_READ_ERROR_VALUE:
            self.gpu_card.set_footer(tr("rpm_error"))
            return
        footer = f"{rpm}{tr('rpm_unit')}"
        util = self.state.get_gpu_util()
        if util >= 0:
            # "42 %" alone next to "GPU fan 25 %" reads as two duties; name it.
            footer += f" · {tr('stat_gpu_util_format', util=util)}"
        self.gpu_card.set_footer(footer)

    def _update_fan_rpm(self, card: StatCard, rpm: int) -> None:
        if rpm == RPM_READ_ERROR_VALUE:
            card.set_footer(tr("rpm_error"))
        else:
            card.set_footer(f"{rpm}{tr('rpm_unit')}")

    @Slot()
    def _update_fan_card(self, *_args) -> None:
        """Big value: the CPU channel's applied duty. Footer: the GPU channel.
        The card above mirrors the target, the rail names both channels."""
        mode = self.state.get_applied_fan_mode()
        applied = self.state.get_applied_fan_speed_percent()
        trace = self.state.get_fan_cycle_trace()
        if mode not in (FAN_MODE_AUTO, FAN_MODE_CUSTOM) or (trace is None and applied <= 0):
            self.fan_card.set_value(tr("value_not_available"))
            self.fan_card.set_unit("")
            self.fan_card.set_tone("muted")
            self.fan_card.set_level(None)
            # BIOS still spins the fans; name the owner instead of leaving the
            # tile blank next to a red CPU temperature.
            self.fan_card.set_footer(tr("mode_bios") if mode == FAN_MODE_BIOS else "")
            return
        # percent_to_raw clamps 1-24 % to the EC's 25 % minimum-spin duty;
        # display the duty the fans actually get, not the requested one.
        duty = effective_percent(applied)
        self.fan_card.set_tone("normal")
        self.fan_card.set_value(f"{duty}")
        self.fan_card.set_unit(tr("percent_unit"))
        self.fan_card.set_level(max(0.0, min(1.0, duty / 100)))
        self._update_fan_footer()

    @Slot()
    def _update_fan_footer(self, *_args) -> None:
        """GPU channel duty: the big value already covers the CPU channel.
        BIOS/unknown applies nothing, so there is no duty to report."""
        mode = self.state.get_applied_fan_mode()
        if mode not in (FAN_MODE_AUTO, FAN_MODE_CUSTOM):
            self.fan_card.set_footer(tr("mode_bios") if mode == FAN_MODE_BIOS else "")
            return
        self.fan_card.set_footer(tr(
            "stat_fan_footer_format",
            gpu=effective_percent(self.state.get_applied_gpu_fan_percent()),
        ))

    @Slot()
    def _update_battery_tile(self, *_args) -> None:
        """Big value, bar and marker all describe the battery; the applied cap
        is the marker and the footer. The old pairing (cap in the big slot,
        charge in the bar) read as a contradiction at 80 % cap / 92 % charge."""
        percent = self.state.get_battery_percent()
        if percent < 0:
            self.battery_card.set_value(tr("value_not_available"))
            self.battery_card.set_unit("")
            self.battery_card.set_tone("muted")
            self.battery_card.set_level(None)
        else:
            self.battery_card.set_tone("normal")
            self.battery_card.set_value(f"{percent}")
            self.battery_card.set_unit(tr("percent_unit"))
            self.battery_card.set_level(max(0.0, min(1.0, percent / 100.0)))

        threshold = self.state.get_applied_charge_threshold()
        if (self.state.get_applied_charge_policy() == CHARGE_POLICY_CUSTOM
                and threshold >= 0):
            self.battery_card.set_marker(max(0.0, min(1.0, threshold / 100.0)))
            self.battery_card.set_footer(tr("stat_battery_limit_format", n=threshold))
        else:
            self.battery_card.set_marker(None)
            self.battery_card.set_footer(tr("charge_mode_bios"))

    # --------------------------------------------------------------- i18n ----
    def retranslate_ui(self) -> None:
        self.cpu_card.set_caption_text(tr("stat_cpu_caption"))
        self.gpu_card.set_caption_text(tr("stat_gpu_caption"))
        self.fan_card.set_caption_text(tr("stat_fan_caption"))
        self.battery_card.set_caption_text(tr("stat_battery_caption"))
        self.ssd_card.retranslate_ui()
        self.brand_label.setText(f"v{APP_VERSION}")
        self.fan_control.retranslate_ui()
        self.battery_control.retranslate_ui()
        self.curve_card.retranslate_ui()
        self._refresh_all()

    def apply_theme(self) -> None:
        self._apply_theme_to_cards()
        self.curve_card.apply_theme()
