# -*- coding: utf-8 -*-
"""
SettingsDialog: the single surface for every global preference.

Language, theme, Windows startup, action notifications, display refresh and
the power-source profile bindings used to be scattered between the title bar,
the dashboard footer and the battery card. They live here now; the dashboard
keeps only live values and per-profile controls.
"""

from typing import Dict, Optional

from .qt import (
    QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QVBoxLayout, QWidget, Qt, Slot,
)
from .segmented_control import SegmentedControl
from .theme import ThemeManager
from core.state import AppState
from core.settings_manager import SettingsManager
from config.settings import THEME_MODE_SYSTEM, THEME_MODE_DARK, THEME_MODE_LIGHT
from tools.localization import tr, get_available_languages, get_current_language

_REFRESH_CHOICES = (
    (250, "refresh_speed_fast"),
    (500, "refresh_speed_normal"),
    (1000, "refresh_speed_relaxed"),
    (2000, "refresh_speed_saver"),
)
_THEME_MODES = (THEME_MODE_SYSTEM, THEME_MODE_DARK, THEME_MODE_LIGHT)
_PROFILE_BINDINGS = (
    ("profile_on_ac", "power_source_ac_label"),
    ("profile_on_battery", "power_source_battery_label"),
)


class SettingsDialog(QDialog):
    """Modal settings window; every control writes through a manager."""

    def __init__(
        self,
        state: AppState,
        settings_manager: SettingsManager,
        theme: ThemeManager,
        app_services,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.state = state
        self.settings_manager = settings_manager
        self.theme = theme
        # Duck-typed: the dialog only needs the USB charge entry points, and
        # importing AppServices here would drag the whole backend into the UI.
        self.app_services = app_services
        self._binding_combos: Dict[str, QComboBox] = {}

        self.setModal(True)
        self.setMinimumWidth(460)
        # Top-level window: it does not inherit the main window's stylesheet.
        self.setStyleSheet(theme.stylesheet())
        self._build_ui()
        self._connect_signals()
        self.retranslate_ui()
        self.app_services.refresh_usb_charge_settings()

    # ------------------------------------------------------------------ UI ---
    def _section(self, layout: QVBoxLayout, header: QLabel) -> None:
        header.setObjectName("sectionHeader")
        layout.addSpacing(6)
        layout.addWidget(header)

    @staticmethod
    def _row_label(label: QLabel) -> QLabel:
        """Form labels right-align against their control, closing the gap the
        widest label used to leave under every other row."""
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return label

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        # Every control writes through a manager the moment it changes; say so
        # once instead of letting each section imply a Save step.
        self.apply_hint = QLabel(self)
        self.apply_hint.setObjectName("subtleLabel")
        self.apply_hint.setWordWrap(True)
        layout.addWidget(self.apply_hint)

        # -- appearance ----------------------------------------------------
        self.appearance_header = QLabel(self)
        self.language_label = self._row_label(QLabel(self))
        self.language_combo = QComboBox(self)
        self.language_combo.setMinimumWidth(180)
        self.language_combo.setMaximumWidth(260)
        self.theme_label = self._row_label(QLabel(self))
        self.theme_control = SegmentedControl(self)
        self.theme_control.setMaximumWidth(260)
        for mode in _THEME_MODES:
            self.theme_control.add_segment(mode, tr(f"theme_mode_{mode}"))

        self._section(layout, self.appearance_header)
        appearance = QGridLayout()
        appearance.setHorizontalSpacing(12)
        appearance.setVerticalSpacing(8)
        appearance.setColumnStretch(1, 1)
        appearance.addWidget(self.language_label, 0, 0)
        appearance.addWidget(self.language_combo, 0, 1)
        appearance.addWidget(self.theme_label, 1, 0)
        appearance.addWidget(self.theme_control, 1, 1)
        layout.addLayout(appearance)

        # -- behavior ------------------------------------------------------
        self.behavior_header = QLabel(self)
        self.start_on_boot_checkbox = QCheckBox(self)
        self.notifications_checkbox = QCheckBox(self)
        self.refresh_label = self._row_label(QLabel(self))
        self.refresh_combo = QComboBox(self)
        self.refresh_combo.setMinimumWidth(180)
        self.refresh_combo.setMaximumWidth(260)

        self._section(layout, self.behavior_header)
        behavior = QGridLayout()
        behavior.setHorizontalSpacing(12)
        behavior.setVerticalSpacing(8)
        behavior.setColumnStretch(1, 1)
        behavior.addWidget(self.start_on_boot_checkbox, 0, 1)
        behavior.addWidget(self.notifications_checkbox, 1, 1)
        behavior.addWidget(self.refresh_label, 2, 0)
        behavior.addWidget(self.refresh_combo, 2, 1)
        layout.addLayout(behavior)

        # -- battery -------------------------------------------------------
        self.battery_header = QLabel(self)
        self.usb_charge_sleep_checkbox = QCheckBox(self)
        self.usb_charge_hibernate_checkbox = QCheckBox(self)
        self.usb_charge_hint = QLabel(self)
        self.usb_charge_hint.setObjectName("groupHint")
        self.usb_charge_hint.setWordWrap(True)

        self._section(layout, self.battery_header)
        battery = QGridLayout()
        battery.setHorizontalSpacing(12)
        battery.setVerticalSpacing(8)
        battery.setColumnStretch(1, 1)
        battery.addWidget(self.usb_charge_sleep_checkbox, 0, 1)
        battery.addWidget(self.usb_charge_hibernate_checkbox, 1, 1)
        layout.addLayout(battery)
        layout.addWidget(self.usb_charge_hint)

        # -- power-source profiles ----------------------------------------
        self.profiles_header = QLabel(self)
        self.binding_hint = QLabel(self)
        self.binding_hint.setObjectName("groupHint")
        self.binding_hint.setWordWrap(True)
        self.ac_label = self._row_label(QLabel(self))
        self.ac_combo = self._make_binding_combo("profile_on_ac")
        self.battery_label = self._row_label(QLabel(self))
        self.battery_combo = self._make_binding_combo("profile_on_battery")

        self._section(layout, self.profiles_header)
        layout.addWidget(self.binding_hint)
        profiles = QGridLayout()
        profiles.setHorizontalSpacing(12)
        profiles.setVerticalSpacing(8)
        profiles.setColumnStretch(1, 1)
        profiles.addWidget(self.ac_label, 0, 0)
        profiles.addWidget(self.ac_combo, 0, 1)
        profiles.addWidget(self.battery_label, 1, 0)
        profiles.addWidget(self.battery_combo, 1, 1)
        layout.addLayout(profiles)

        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_button = QPushButton(self)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

    def _make_binding_combo(self, attr: str) -> QComboBox:
        combo = QComboBox()
        combo.setMaximumWidth(260)
        combo.activated.connect(
            lambda _index, attr=attr: self._on_binding_selected(attr))
        self._binding_combos[attr] = combo
        return combo

    # ------------------------------------------------------------- wiring ---
    def _connect_signals(self) -> None:
        self.language_combo.activated.connect(self._on_language_selected)
        self.theme_control.valueChanged.connect(self._on_theme_selected)
        self.start_on_boot_checkbox.toggled.connect(
            self.settings_manager.set_start_on_boot)
        self.settings_manager.start_on_boot_task_finished.connect(
            self._on_boot_task_finished)
        self.notifications_checkbox.toggled.connect(
            self.settings_manager.set_notifications_enabled)
        self.refresh_combo.activated.connect(self._on_refresh_selected)

        self.usb_charge_sleep_checkbox.toggled.connect(
            lambda checked: self.app_services.set_usb_charge("sleep", checked))
        self.usb_charge_hibernate_checkbox.toggled.connect(
            lambda checked: self.app_services.set_usb_charge("hibernate", checked))

        self.state.language_changed.connect(self._on_language_changed)
        self.state.theme_mode_changed.connect(self._refresh_theme)
        self.state.start_on_boot_changed.connect(self._refresh_start_on_boot)
        self.state.notifications_enabled_changed.connect(
            self._refresh_notifications)
        self.state.gui_update_interval_ms_changed.connect(self._refresh_interval)
        self.state.usb_charge_sleep_changed.connect(self._refresh_usb_charge)
        self.state.usb_charge_hibernate_changed.connect(self._refresh_usb_charge)
        self.state.profiles_list_changed.connect(self._refresh_binding_combos)
        self.theme.changed.connect(self._on_theme_changed)

    @Slot()
    def _on_theme_changed(self) -> None:
        self.setStyleSheet(self.theme.stylesheet())

    # ------------------------------------------------------------- writes ---
    def _on_language_selected(self, index: int) -> None:
        code = self.language_combo.itemData(index)
        if code:
            self.settings_manager.set_language(code)

    def _on_language_changed(self, *_args) -> None:
        self.retranslate_ui()

    @Slot(str)
    def _on_theme_selected(self, mode: str) -> None:
        self.theme.set_mode(mode)

    def _on_refresh_selected(self, index: int) -> None:
        ms = self.refresh_combo.itemData(index)
        if ms:
            self.settings_manager.set_gui_update_interval_ms(int(ms))

    def _on_binding_selected(self, attr: str) -> None:
        combo = self._binding_combos[attr]
        getattr(self.state, f"set_{attr}")(combo.currentData() or "")
        self.settings_manager.profile_manager.save_config()

    # ------------------------------------------------------------- display ---
    def _refresh_theme(self, *_args) -> None:
        self.theme_control.set_value(self.theme.mode())

    @Slot(bool)
    def _refresh_start_on_boot(self, enabled: bool) -> None:
        self.start_on_boot_checkbox.blockSignals(True)
        try:
            self.start_on_boot_checkbox.setChecked(enabled)
        finally:
            self.start_on_boot_checkbox.blockSignals(False)

    @Slot(bool, bool, bool, str)
    def _on_boot_task_finished(self, is_current: bool, enabled: bool,
                               ok: bool, error: str) -> None:
        """A failed schtasks change used to only print to stderr; the checkbox
        stayed checked while no task existed. Re-sync it and say so."""
        if not is_current:
            return
        if not ok:
            self._refresh_start_on_boot(self.state.get_start_on_boot())
            QMessageBox.warning(
                self, tr("start_on_boot_error_title"),
                tr("start_on_boot_error_msg", error=error))

    @Slot(bool)
    def _refresh_notifications(self, enabled: bool) -> None:
        self.notifications_checkbox.blockSignals(True)
        try:
            self.notifications_checkbox.setChecked(enabled)
        finally:
            self.notifications_checkbox.blockSignals(False)

    def _refresh_interval(self, *_args) -> None:
        interval = self.state.get_gui_update_interval_ms()
        index = self.refresh_combo.findData(interval)
        if index >= 0:
            self.refresh_combo.blockSignals(True)
            self.refresh_combo.setCurrentIndex(index)
            self.refresh_combo.blockSignals(False)

    def _refresh_usb_charge(self, *_args) -> None:
        """Mirror the EC's read-back; -1 (unsupported) disables both boxes."""
        sleep = self.state.get_usb_charge_sleep()
        hibernate = self.state.get_usb_charge_hibernate()
        for checkbox, value in ((self.usb_charge_sleep_checkbox, sleep),
                                (self.usb_charge_hibernate_checkbox, hibernate)):
            checkbox.blockSignals(True)
            try:
                checkbox.setChecked(value == 1)
                checkbox.setEnabled(value in (0, 1))
            finally:
                checkbox.blockSignals(False)
        unsupported = sleep == -1 and hibernate == -1
        self.usb_charge_hint.setText(tr("usb_charge_unsupported") if unsupported else "")
        self.usb_charge_hint.setVisible(unsupported)

    def _fill_profile_combo(self, combo: QComboBox, selected: str) -> None:
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem(tr("power_source_off"), "")
            for name in self.state.get_profile_names():
                combo.addItem(name, name)
            index = combo.findData(selected)
            combo.setCurrentIndex(index if index >= 0 else 0)
        finally:
            combo.blockSignals(False)

    def _refresh_binding_combos(self, *_args) -> None:
        for attr, combo in self._binding_combos.items():
            self._fill_profile_combo(combo, combo.currentData() or "")

    def _fill_refresh_combo(self) -> None:
        combo = self.refresh_combo
        combo.blockSignals(True)
        try:
            combo.clear()
            for ms, name_key in _REFRESH_CHOICES:
                combo.addItem(
                    tr("refresh_speed_format", name=tr(name_key), ms=ms), ms)
        finally:
            combo.blockSignals(False)
        self._refresh_interval()

    def _fill_language_combo(self) -> None:
        combo = self.language_combo
        combo.blockSignals(True)
        try:
            combo.clear()
            current = get_current_language()
            for code, name in sorted(get_available_languages().items()):
                combo.addItem(name, code)
            index = combo.findData(current)
            combo.setCurrentIndex(index if index >= 0 else 0)
        finally:
            combo.blockSignals(False)

    # --------------------------------------------------------------- i18n ---
    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("settings_title"))
        self.apply_hint.setText(tr("settings_apply_hint"))
        self.appearance_header.setText(tr("settings_section_appearance"))
        self.behavior_header.setText(tr("settings_section_behavior"))
        self.battery_header.setText(tr("settings_section_battery"))
        self.profiles_header.setText(tr("settings_section_profiles"))
        self.language_label.setText(tr("language_label"))
        self.theme_label.setText(tr("theme_label"))
        self.refresh_label.setText(tr("display_refresh_label"))
        self.start_on_boot_checkbox.setText(tr("start_on_boot_label"))
        self.start_on_boot_checkbox.setToolTip(tr("start_on_boot_tooltip"))
        self.notifications_checkbox.setText(tr("notifications_label"))
        self.notifications_checkbox.setToolTip(tr("notifications_tooltip"))
        self.refresh_combo.setToolTip(tr("display_refresh_tooltip"))
        self.usb_charge_sleep_checkbox.setText(tr("usb_charge_sleep_label"))
        self.usb_charge_sleep_checkbox.setToolTip(tr("usb_charge_sleep_tooltip"))
        self.usb_charge_hibernate_checkbox.setText(tr("usb_charge_hibernate_label"))
        self.usb_charge_hibernate_checkbox.setToolTip(tr("usb_charge_hibernate_tooltip"))
        self.binding_hint.setText(tr("power_source_hint"))
        self.ac_label.setText(tr("power_source_ac_label"))
        self.battery_label.setText(tr("power_source_battery_label"))
        self.close_button.setText(tr("close_button"))
        for mode in _THEME_MODES:
            self.theme_control.set_segment_text(mode, tr(f"theme_mode_{mode}"))

        self._fill_language_combo()
        self._fill_refresh_combo()
        self._refresh_theme()
        self._refresh_start_on_boot(self.state.get_start_on_boot())
        self._refresh_notifications(self.state.get_notifications_enabled())
        self._refresh_usb_charge()
        for attr, _label_key in _PROFILE_BINDINGS:
            self._fill_profile_combo(
                self._binding_combos[attr], getattr(self.state, f"get_{attr}")())


__all__ = ["SettingsDialog"]
