# -*- coding: utf-8 -*-
"""FanAdvancedOptions: the six per-profile fan/power checkboxes.

Split fan control, GPU power feed-forward, anti-beat detune, load assist,
twin wake and GPU Dynamic Boost used to sit at the bottom of the fan control
card. They are tuning options, not part of the everyday flow, so they live in
a header popover.

Pure view over `ProfileManager`: reads the active profile, writes through
`set_profile_value`, and re-gates itself from the applied mode.
"""

from typing import Dict, Optional, Tuple

from .qt import QCheckBox, QLabel, QVBoxLayout, QWidget, Slot, Qt
from .tooltip_manager import tooltip_manager
from core.state import AppState
from core.profile_manager import ProfileManager
from config.settings import FAN_MODE_AUTO
from tools.localization import tr

# (profile attribute, checkbox label key, tooltip key) in display order.
_BOXES: Tuple[Tuple[str, str, str], ...] = (
    ("split_fan_control", "split_fan_checkbox_label", "split_fan_checkbox_tooltip"),
    ("gpu_power_feedforward", "ff_checkbox_label", "ff_checkbox_tooltip"),
    ("anti_beat_detune", "detune_checkbox_label", "detune_checkbox_tooltip"),
    ("fan_load_assist", "assist_checkbox_label", "assist_checkbox_tooltip"),
    ("fan_twin_wake", "twin_wake_checkbox_label", "twin_wake_checkbox_tooltip"),
    ("gpu_boost_enabled", "gpu_boost_checkbox_label", "gpu_boost_checkbox_tooltip"),
)


class FanAdvancedOptions(QWidget):
    """The six per-profile toggles plus the inline reason they are disabled."""

    def __init__(self, state: AppState, profile_manager: ProfileManager,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.state = state
        self.profile_manager = profile_manager
        self.setObjectName("advancedPanel")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(6)

        self.advanced_header = QLabel(tr("advanced_options_label"), self)
        self.advanced_header.setObjectName("groupHeader")
        layout.addWidget(self.advanced_header)

        self.advanced_hint = QLabel("", self)
        self.advanced_hint.setObjectName("groupHint")
        self.advanced_hint.setWordWrap(True)
        layout.addWidget(self.advanced_hint)

        self.split_checkbox = QCheckBox(tr("split_fan_checkbox_label"), self)
        self.ff_checkbox = QCheckBox(tr("ff_checkbox_label"), self)
        self.detune_checkbox = QCheckBox(tr("detune_checkbox_label"), self)
        self.assist_checkbox = QCheckBox(tr("assist_checkbox_label"), self)
        self.twin_wake_checkbox = QCheckBox(tr("twin_wake_checkbox_label"), self)
        self.gpu_boost_checkbox = QCheckBox(tr("gpu_boost_checkbox_label"), self)
        boxes: Dict[str, QCheckBox] = {
            "split_fan_control": self.split_checkbox,
            "gpu_power_feedforward": self.ff_checkbox,
            "anti_beat_detune": self.detune_checkbox,
            "fan_load_assist": self.assist_checkbox,
            "fan_twin_wake": self.twin_wake_checkbox,
            "gpu_boost_enabled": self.gpu_boost_checkbox,
        }
        self._boxes: Tuple[Tuple[QCheckBox, str], ...] = tuple(
            (boxes[attribute], attribute) for attribute, _l, _t in _BOXES)
        self._tooltips: Dict[QCheckBox, str] = {}
        toggles = {
            "split_fan_control": self._on_split_toggled,
            "gpu_power_feedforward": self._on_ff_toggled,
            "anti_beat_detune": self._on_detune_toggled,
            "fan_load_assist": self._on_assist_toggled,
            "fan_twin_wake": self._on_twin_wake_toggled,
            "gpu_boost_enabled": self._on_gpu_boost_toggled,
        }
        for attribute, _label_key, tooltip_key in _BOXES:
            box = boxes[attribute]
            self._tooltips[box] = tooltip_key
            tooltip_manager.register(box, tooltip_key)
            box.toggled.connect(toggles[attribute])
            self.state.active_profile_changed.connect(lambda *_: self._refresh())
            layout.addWidget(box)

        self.state.is_fan_control_panel_enabled_changed.connect(self._apply_enablement)
        self.state.applied_fan_mode_changed.connect(self._apply_enablement)
        self.state.gpu_boost_supported_changed.connect(self._apply_enablement)
        self._refresh()
        self._apply_enablement()

    # ------------------------------------------------------------ intent ---
    @Slot(bool)
    def _on_ff_toggled(self, checked: bool) -> None:
        self.profile_manager.set_profile_value("gpu_power_feedforward", checked)

    @Slot(bool)
    def _on_split_toggled(self, checked: bool) -> None:
        self.profile_manager.set_profile_value("split_fan_control", checked)
        # Detune/assist act only under split control; refresh their gating.
        self._apply_enablement()

    @Slot(bool)
    def _on_detune_toggled(self, checked: bool) -> None:
        self.profile_manager.set_profile_value("anti_beat_detune", checked)

    @Slot(bool)
    def _on_assist_toggled(self, checked: bool) -> None:
        self.profile_manager.set_profile_value("fan_load_assist", checked)

    @Slot(bool)
    def _on_twin_wake_toggled(self, checked: bool) -> None:
        self.profile_manager.set_profile_value("fan_twin_wake", checked)

    @Slot(bool)
    def _on_gpu_boost_toggled(self, checked: bool) -> None:
        self.profile_manager.set_profile_value("gpu_boost_enabled", checked)

    # ------------------------------------------------------------ display ---
    def _refresh(self) -> None:
        """Mirror the active profile; no profile means nothing is in force."""
        profile = self.state.get_active_profile()
        for box, attribute in self._boxes:
            checked = bool(profile.get_value(attribute, False)) if profile else False
            box.blockSignals(True)
            box.setChecked(checked)
            box.blockSignals(False)

    def _set_enabled(self, checkbox: QCheckBox, enabled: bool, disabled_text: str) -> None:
        """Disabled widgets only show tooltips with WA_AlwaysShowToolTips, so
        the reason replaces the description while the box is off."""
        checkbox.setEnabled(enabled)
        if enabled:
            checkbox.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, False)
            checkbox.setToolTip("")
            tooltip_manager.register(checkbox, self._tooltips[checkbox])
        else:
            tooltip_manager.unregister(checkbox)
            checkbox.setToolTip(disabled_text)
            checkbox.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)

    def _apply_enablement(self, *_args) -> None:
        # The cycle only applies the offset in auto mode.
        auto = self.state.get_applied_fan_mode() == FAN_MODE_AUTO
        self._set_enabled(self.ff_checkbox, auto, tr("ff_disabled_not_auto"))
        # Split control is auto-mode-only: custom mode drives both channels
        # with one slider, BIOS owns the fans.
        self._set_enabled(self.split_checkbox, auto, tr("split_disabled_not_auto"))
        # Detune/assist only act in split auto mode: custom mode drives both
        # channels with one slider, mirrored mode couples them.
        shaping_enabled = auto and self.split_checkbox.isChecked()
        for checkbox in (self.detune_checkbox, self.assist_checkbox,
                         self.twin_wake_checkbox):
            self._set_enabled(checkbox, shaping_enabled,
                              tr("shaping_disabled_not_split"))

        # GPU Dynamic Boost is independent of fan mode and split control: it
        # is an EC power setting, gated only on the EC reporting a mode.
        self._set_enabled(self.gpu_boost_checkbox,
                          self.state.get_gpu_boost_supported(),
                          tr("gpu_boost_unsupported"))

        # Inline reason instead of a tooltip-only one.
        if not auto:
            hint = tr("advanced_hint_auto_only")
        elif not self.split_checkbox.isChecked():
            hint = tr("advanced_hint_split_only")
        else:
            hint = ""
        self.advanced_hint.setText(hint)
        self.advanced_hint.setVisible(bool(hint))

    # ------------------------------------------------------------- i18n ----
    def retranslate_ui(self) -> None:
        self.advanced_header.setText(tr("advanced_options_label"))
        self.split_checkbox.setText(tr("split_fan_checkbox_label"))
        self.ff_checkbox.setText(tr("ff_checkbox_label"))
        self.detune_checkbox.setText(tr("detune_checkbox_label"))
        self.assist_checkbox.setText(tr("assist_checkbox_label"))
        self.twin_wake_checkbox.setText(tr("twin_wake_checkbox_label"))
        self.gpu_boost_checkbox.setText(tr("gpu_boost_checkbox_label"))
        self._apply_enablement()
