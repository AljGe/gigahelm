# -*- coding: utf-8 -*-
"""FanModeControl: BIOS/Auto/Custom plus the custom speed row."""

from typing import Optional

from .qt import QWidget
from .mode_control import ModeControl
from core.state import AppState
from core.profile_manager import ProfileManager
from core.fan_duty import FAN_PERCENT_MIN_SPIN
from config.settings import FAN_MODE_CUSTOM

FAN_MODE_CONFIG = {
    "radio_configs": [("bios", "mode_bios"), ("auto", "mode_auto"),
                      ("custom", "mode_custom")],
    "slider_label_key": "custom_speed_label",
    "slider_range": (0, 100),
    "custom_mode_name": FAN_MODE_CUSTOM,
    # Desired state (written to the profile)
    "profile_mode_attr": "fan_mode",
    "profile_value_attr": "custom_fan_speed",
    # Applied state (read for display and enablement)
    "app_state_mode_attr": "applied_fan_mode",
    "mode_tooltip_key": "fan_mode_tooltip",
    "slider_tooltip_key": "custom_fan_speed_tooltip",
}


class FanModeControl(ModeControl):
    """Dedicated view component for fan mode and custom speed."""

    def __init__(self, state: AppState, profile_manager: ProfileManager,
                 parent: Optional[QWidget] = None, horizontal: bool = False):
        super().__init__(FAN_MODE_CONFIG, state, profile_manager, parent, horizontal)

    def _normalize_value(self, value: int) -> int:
        """Requests of 1-24 % reach the EC as the 25 % minimum-spin duty, so
        the control snaps them instead of storing a speed the fans never get."""
        if 0 < value < FAN_PERCENT_MIN_SPIN:
            return FAN_PERCENT_MIN_SPIN
        return value
