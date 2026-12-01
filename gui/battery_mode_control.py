# -*- coding: utf-8 -*-
"""BatteryModeControl: firmware policy versus a custom charge cap."""

from typing import Optional

from .qt import QWidget
from .mode_control import ModeControl
from core.state import AppState
from core.profile_manager import ProfileManager
from config.settings import (
    CHARGE_POLICY_CUSTOM, MIN_CHARGE_PERCENT, MAX_CHARGE_PERCENT,
)

BATTERY_MODE_CONFIG = {
    "radio_configs": [("bios", "charge_mode_bios"), ("custom", "charge_mode_custom")],
    "slider_label_key": "charge_threshold_label",
    "slider_range": (MIN_CHARGE_PERCENT, MAX_CHARGE_PERCENT),
    "custom_mode_name": CHARGE_POLICY_CUSTOM,
    # Desired state (written to the profile)
    "profile_mode_attr": "battery_charge_policy",
    "profile_value_attr": "battery_charge_threshold",
    # Applied state (read for display and enablement)
    "app_state_mode_attr": "applied_charge_policy",
    "mode_tooltip_key": "charge_policy_tooltip",
    "slider_tooltip_key": "charge_threshold_tooltip",
}


class BatteryModeControl(ModeControl):
    """Dedicated view component for the charge policy and its cap."""

    def __init__(self, state: AppState, profile_manager: ProfileManager,
                 parent: Optional[QWidget] = None, horizontal: bool = False):
        super().__init__(BATTERY_MODE_CONFIG, state, profile_manager, parent, horizontal)
