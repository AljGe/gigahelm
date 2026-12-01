# -*- coding: utf-8 -*-
"""SystemStrip: battery care and drive health in one bottom band.

Replaces the battery card and the drive tile of the old hero row. The
battery half carries the live charge, the level bar with the applied cap as a
marker, the policy control and the health line; the drive half is one elided
line naming the worst drive, with one line per drive in its tooltip.

Pure view: the health sampler's wiring pushes ``set_drives`` results in; this
module never touches COM, AppState or a timer.
"""

from typing import Any, Dict, List, Optional, Sequence

from .qt import QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget, Qt
from .battery_mode_control import BatteryModeControl
from .elided_label import ElidedLabel
from .level_bar import LevelBar
from .theme import ThemeManager
from core.state import AppState
from core.profile_manager import ProfileManager
from core.ssd_health import (
    HEALTH_HEALTHY, HEALTH_UNHEALTHY, HEALTH_UNKNOWN, HEALTH_WARNING,
)
from config.settings import CHARGE_POLICY_CUSTOM
from tools.localization import tr

_STRIP_HEIGHT = 72
_BAR_WIDTH = 110

# Worst-first, so the headline names the drive state that matters.
_SEVERITY = {
    HEALTH_UNHEALTHY: 3,
    HEALTH_WARNING: 2,
    HEALTH_UNKNOWN: 1,
    HEALTH_HEALTHY: 0,
}


def _format_drive(drive: Dict[str, Any]) -> str:
    """``"Samsung 990 PRO · Healthy · wear 3% · temp 35°C"``; readings the
    drive does not report are left out instead of printed as a dash."""
    parts: List[str] = [
        str(drive.get("name") or tr("value_not_available")),
        str(drive.get("health") or HEALTH_UNKNOWN),
    ]
    wear = _optional_reading(drive.get("wear_percent"), tr("percent_unit"))
    if wear is not None:
        parts.append(tr("drive_wear_format", value=wear))
    temperature = _optional_reading(drive.get("temperature_c"), tr("celsius_unit"))
    if temperature is not None:
        parts.append(tr("drive_temp_format", value=temperature))
    return " · ".join(parts)


def _optional_reading(value: Any, unit: str) -> Optional[str]:
    """``"3 %"`` when reported, ``None`` when the drive does not report it."""
    try:
        return f"{int(value)}{unit}"
    except (TypeError, ValueError):
        return None


class SystemStrip(QFrame):
    """Battery care on the left, drive health on the right."""

    def __init__(self, state: AppState, profile_manager: ProfileManager,
                 theme: ThemeManager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.state = state
        self.profile_manager = profile_manager
        self.theme = theme
        self._drives: Sequence[Dict[str, Any]] = ()

        self.setObjectName("systemStrip")
        self.setFixedHeight(_STRIP_HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(12)

        self.caption_label = QLabel(tr("stat_battery_caption"), self)
        self.caption_label.setObjectName("stripCaption")
        layout.addWidget(self.caption_label)

        # Value and unit share one widget: laid out as separate strip items
        # the 12 px strip spacing opened a hole on each side of the "%".
        value_group = QWidget(self)
        value_layout = QHBoxLayout(value_group)
        value_layout.setContentsMargins(0, 0, 0, 0)
        value_layout.setSpacing(4)
        self.battery_value_label = QLabel("", value_group)
        self.battery_value_label.setObjectName("stripValue")
        value_layout.addWidget(self.battery_value_label)
        self.battery_unit_label = QLabel(tr("percent_unit"), value_group)
        self.battery_unit_label.setObjectName("stripUnit")
        value_layout.addWidget(self.battery_unit_label)
        layout.addWidget(value_group)

        self.bar = LevelBar(self)
        self.bar.setFixedWidth(_BAR_WIDTH)
        layout.addWidget(self.bar)

        # Health sits left of the policy control, so hiding the custom-value
        # row in firmware mode moves nothing but the elastic drive line.
        self.health_label = QLabel("", self)
        self.health_label.setObjectName("stripSecondary")
        layout.addWidget(self.health_label)

        self.mode_control = BatteryModeControl(state, profile_manager, self, horizontal=True)
        self.mode_control.setSizePolicy(QSizePolicy.Policy.Preferred,
                                        QSizePolicy.Policy.Maximum)
        layout.addWidget(self.mode_control, 0, Qt.AlignmentFlag.AlignVCenter)

        # The drive line owns every remaining pixel and elides into them; a
        # stretch item beside it would leave it truncated next to empty space.
        self.drives_label = ElidedLabel(self, tooltip_from_text=False)
        self.drives_label.setObjectName("stripSecondary")
        self.drives_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.drives_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                        QSizePolicy.Policy.Preferred)
        layout.addWidget(self.drives_label, 1)

        self._connect_signals()
        self._refresh_battery()
        self.set_drives(())

    def _connect_signals(self) -> None:
        for signal_name in ("battery_percent_changed", "applied_charge_policy_changed",
                            "applied_charge_threshold_changed", "battery_health_changed",
                            "battery_cycles_changed"):
            getattr(self.state, signal_name).connect(self._refresh_battery)

    # ------------------------------------------------------------- battery ---
    def _refresh_battery(self, *_args) -> None:
        percent = self.state.get_battery_percent()
        if percent < 0:
            self.battery_value_label.setText(tr("value_not_available"))
            self.battery_unit_label.hide()
            self.bar.set_level(None)
        else:
            self.battery_value_label.setText(str(percent))
            self.battery_unit_label.show()
            self.bar.set_level(max(0.0, min(1.0, percent / 100.0)))

        threshold = self.state.get_applied_charge_threshold()
        if (self.state.get_applied_charge_policy() == CHARGE_POLICY_CUSTOM
                and threshold >= 0):
            self.bar.set_marker(max(0.0, min(1.0, threshold / 100.0)))
            self.bar.setToolTip(tr("battery_bar_tooltip_cap", limit=threshold))
        else:
            self.bar.set_marker(None)
            self.bar.setToolTip(tr("battery_bar_tooltip"))

        # Two segments, not one template: a battery that reports no cycle
        # count must read "Health —", never "Health —% · — cycles".
        health_parts = [tr("battery_health_format",
                           health=self._optional_percent(self.state.get_battery_health()))]
        cycles = self.state.get_battery_cycles()
        if cycles >= 0:
            health_parts.append(tr("battery_cycles_format", cycles=cycles))
        self.health_label.setText(" · ".join(health_parts))

    @staticmethod
    def _optional_percent(value: int) -> str:
        """Format an optional percentage that uses -1 for 'unknown'."""
        return tr("value_not_available") if value < 0 else f"{value}{tr('percent_unit')}"

    # -------------------------------------------------------------- drives ---
    def set_drives(self, drives: Sequence[Dict[str, Any]]) -> None:
        """One line for the worst drive; the tooltip keeps every drive."""
        self._drives = tuple(drives or ())
        if not self._drives:
            self.drives_label.setFullText(tr("value_not_available"))
            self.drives_label.setToolTip("")
            return
        worst = max(self._drives, key=lambda drive: _SEVERITY.get(
            drive.get("health") or HEALTH_UNKNOWN, 1))
        parts: List[str] = [
            f"{tr('stat_ssd_caption')}: {worst.get('health') or HEALTH_UNKNOWN}"]
        wear = _optional_reading(worst.get("wear_percent"), tr("percent_unit"))
        if wear is not None:
            parts.append(tr("drive_wear_format", value=wear))
        temperature = _optional_reading(worst.get("temperature_c"), tr("celsius_unit"))
        if temperature is not None:
            parts.append(tr("drive_temp_format", value=temperature))
        self.drives_label.setFullText(" · ".join(parts))
        self.drives_label.setToolTip("\n".join(_format_drive(d) for d in self._drives))

    # -------------------------------------------------------------- theme ---
    def apply_theme(self) -> None:
        palette = self.theme.palette()
        self.bar.set_colors(palette.surface_alt, palette.accent)
        self.bar.set_marker_colors(palette.surface, palette.text)

    # --------------------------------------------------------------- i18n ---
    def retranslate_ui(self) -> None:
        self.caption_label.setText(tr("stat_battery_caption"))
        self.battery_unit_label.setText(tr("percent_unit"))
        self.mode_control.retranslate_ui()
        self._refresh_battery()
        self.set_drives(self._drives)
