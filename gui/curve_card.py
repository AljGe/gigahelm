# -*- coding: utf-8 -*-
"""
CurveCard: the chart surface that owns the whole page.

The plot is the page. Its upper-left corner carries the profile chips and the
fan mode control, its lower-right corner the live readout and the encoding
legend; the header holds the curve switch, the edit history and the two panel
toggles. Profile management stays discoverable: nothing depends on hidden
click gestures.
"""

from typing import Callable, List, Optional

from .qt import (
    QFrame, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QMenu,
    QWidgetAction, QInputDialog, QLineEdit, QMessageBox, QDialog, QSizePolicy,
    QContextMenuEvent, QPoint, QShortcut, QKeySequence, Qt, Signal, Slot,
)
from .flow_layout import FlowLayout
from .segmented_control import SegmentedControl
from .lightweight_curve_canvas import LightweightCurveCanvas
from .live_readout import LiveReadout
from .fan_mode_control import FanModeControl
from .fan_advanced import FanAdvancedOptions
from .curve_history import CurveEditHistory
from .RenameProfileDialog import RenameProfileDialog
from .tooltip_manager import tooltip_manager
from .theme import ThemeManager
from core.state import AppState
from core.profile_manager import ProfileManager
from core.settings_manager import SettingsManager
from config.settings import FAN_MODE_BIOS, FAN_MODE_UNKNOWN
from tools.localization import tr

# Below this canvas height the readout drops its caption and its legend and
# keeps only the two live channel rows.
_COMPACT_CANVAS_HEIGHT = 380
_CONTROLS_PANEL_WIDTH = 340


class _ProfileChip(QPushButton):
    """Profile button that reports right clicks to its card."""

    def __init__(self, name: str, on_context_menu: Callable[["_ProfileChip", QPoint], None],
                 parent: Optional[QWidget] = None):
        super().__init__(name, parent)
        self.profile_name = name
        self._on_context_menu = on_context_menu
        self.setObjectName("profileChip")
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self._on_context_menu(self, event.globalPos())
        event.accept()


class CurveCard(QFrame):
    """The chart card: header controls, the canvas and its two overlays."""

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
        self._chips: List[_ProfileChip] = []
        self._compact = False

        self.setObjectName("curveCard")
        self._init_ui()
        self._connect_signals()

        self._on_curve_type_changed(self.state.get_active_curve_type())
        self._rebuild_profile_chips(
            self.state.get_profile_names(), self.state.get_active_profile_name()
        )
        self._refresh_hint()
        self._sync_compact()

    # ------------------------------------------------------------------ UI ---
    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)

        self.title_label = QLabel(tr("curve_card_title"), self)
        self.title_label.setObjectName("cardTitle")
        header.addWidget(self.title_label)
        header.addStretch(1)

        # Header order is the order of use: switch the curve, undo/redo the
        # edit, then the two tuning entry points.
        self.curve_switch = SegmentedControl(self)
        self.curve_switch.add_segment("cpu", tr("cpu_curve_button"), variant="cpu")
        self.curve_switch.add_segment("gpu", tr("gpu_curve_button"), variant="gpu")
        tooltip_manager.register(self.curve_switch, "curve_shared_duty_tooltip")
        # The segmented control is the tallest header item; every other control
        # matches it once it is polished (see _sync_header_heights).
        header_h = self.curve_switch.sizeHint().height()
        header.addWidget(self.curve_switch)

        self.undo_curve_button = QPushButton("\u21b6", self)
        self.undo_curve_button.setObjectName("iconGhostButton")
        self.undo_curve_button.setFixedSize(header_h, header_h)
        self.undo_curve_button.setToolTip(tr("undo_curve_tooltip"))
        self.undo_curve_button.setAccessibleName(tr("undo_curve_tooltip"))
        self.undo_curve_button.setEnabled(False)
        header.addWidget(self.undo_curve_button)

        self.redo_curve_button = QPushButton("\u21b7", self)
        self.redo_curve_button.setObjectName("iconGhostButton")
        self.redo_curve_button.setFixedSize(header_h, header_h)
        self.redo_curve_button.setToolTip(tr("redo_curve_tooltip"))
        self.redo_curve_button.setAccessibleName(tr("redo_curve_tooltip"))
        self.redo_curve_button.setEnabled(False)
        header.addWidget(self.redo_curve_button)

        header.addSpacing(16)

        self.reset_curve_button = QPushButton(tr("reset_curve_button"), self)
        self.reset_curve_button.setObjectName("resetCurveButton")
        self.reset_curve_button.setFixedHeight(header_h)
        tooltip_manager.register(self.reset_curve_button, "reset_curve_tooltip")
        header.addWidget(self.reset_curve_button)

        self.advanced_button = QPushButton(tr("advanced_options_button"), self)
        self.advanced_button.setObjectName("headerGhostButton")
        self.advanced_button.setFixedHeight(header_h)
        header.addWidget(self.advanced_button)

        layout.addLayout(header)

        # --- upper-left overlay: profile chips + fan mode control ----------
        self.controls_panel = QFrame(self)
        self.controls_panel.setObjectName("plotPanel")
        self.controls_panel.setFixedWidth(_CONTROLS_PANEL_WIDTH)
        controls_layout = QVBoxLayout(self.controls_panel)
        controls_layout.setContentsMargins(12, 10, 12, 10)
        controls_layout.setSpacing(8)

        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        self.chips_host = QWidget(self.controls_panel)
        self.profile_chips_layout = FlowLayout(self.chips_host, spacing=6)
        # A QLayout defaults to the style's 9 px layout margins; inside the
        # already-padded panel that is an 18 px empty band around the chips.
        self.profile_chips_layout.setContentsMargins(0, 0, 0, 0)
        chips_row.addWidget(self.chips_host, 1)

        self.add_profile_button = QPushButton("+", self.controls_panel)
        self.add_profile_button.setObjectName("addProfileButton")
        self.add_profile_button.setSizePolicy(QSizePolicy.Policy.Maximum,
                                              QSizePolicy.Policy.Fixed)
        tooltip_manager.register(self.add_profile_button, "add_profile_tooltip")
        chips_row.addWidget(self.add_profile_button, 0, Qt.AlignmentFlag.AlignTop)

        # Visible entry point for rename/delete/save-into: those actions used
        # to be reachable only by right-clicking a chip.
        self.profile_menu_button = QPushButton("\u22ef", self.controls_panel)
        self.profile_menu_button.setObjectName("iconGhostButton")
        self.profile_menu_button.setFixedSize(24, 24)
        self.profile_menu_button.setAccessibleName(tr("profile_actions_tooltip"))
        tooltip_manager.register(self.profile_menu_button, "profile_actions_tooltip")
        chips_row.addWidget(self.profile_menu_button, 0, Qt.AlignmentFlag.AlignTop)
        controls_layout.addLayout(chips_row)

        self.fan_control = FanModeControl(self.state, self.profile_manager,
                                          self.controls_panel)
        controls_layout.addWidget(self.fan_control)
        controls_layout.addStretch(1)
        self._fit_controls_panel()

        # --- the plot ------------------------------------------------------
        self.canvas = LightweightCurveCanvas(self.state, self.profile_manager,
                                             self.theme, self)
        layout.addWidget(self.canvas, 1)
        self.canvas.add_corner_panel("top_left", self.controls_panel)

        self.readout = LiveReadout(self.state, self.theme, self)
        self.canvas.add_corner_panel("bottom_right", self.readout)

        self.hint_label = QLabel(tr("canvas_hint"), self)
        self.hint_label.setObjectName("subtleLabel")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)
        self._sync_header_heights()

    def _sync_header_heights(self) -> None:
        """Keep every header control on the segmented control's height.

        The switch height only settles after it is polished, and a QSS font
        change (or a different DPI) moves it, so the fixed sizes are re-applied
        here rather than baked into a module constant.
        """
        self.curve_switch.ensurePolished()
        height = self.curve_switch.sizeHint().height()
        for button in (self.undo_curve_button, self.redo_curve_button):
            button.setFixedSize(height, height)
        self.reset_curve_button.setFixedHeight(height)
        self.advanced_button.setFixedHeight(height)

    def _connect_signals(self) -> None:
        self.curve_switch.valueChanged.connect(self.settings_manager.set_active_curve_type)
        self.fan_control.content_changed.connect(self._fit_controls_panel)
        self.advanced_button.clicked.connect(self._show_advanced_menu)
        self.reset_curve_button.clicked.connect(self._on_reset_clicked)
        self.undo_curve_button.clicked.connect(self._undo_curve_edit)
        self.redo_curve_button.clicked.connect(self._redo_curve_edit)
        self.add_profile_button.clicked.connect(self._handle_add_profile_clicked)
        self.profile_menu_button.clicked.connect(self._open_active_profile_menu)

        # Canvas-scoped shortcuts; StandardKey.Redo covers Ctrl+Shift+Z and
        # Ctrl+Y. Widget context keeps the native undo of text fields working.
        self._undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self.canvas)
        self._undo_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._undo_shortcut.activated.connect(self._undo_curve_edit)
        self._redo_shortcut = QShortcut(QKeySequence.StandardKey.Redo, self.canvas)
        self._redo_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._redo_shortcut.activated.connect(self._redo_curve_edit)

        self.state.active_curve_type_changed.connect(self._on_curve_type_changed)
        self.state.profiles_list_changed.connect(self._rebuild_profile_chips)
        self.state.applied_fan_mode_changed.connect(self._refresh_hint)
        self.state.active_profile_changed.connect(lambda *_: self._clear_curve_history())
        self.canvas.edit_committed.connect(self._on_curve_edit_committed)
        self.canvas.transient_status_signal.connect(self.transient_status.emit)
        self.canvas.plot_resized.connect(self._sync_compact)
        self._history = CurveEditHistory()

    # ------------------------------------------------------------ history ---
    def _on_curve_edit_committed(self, curve_type: str, before: list, after: list) -> None:
        self._history.push(curve_type, before)
        self._sync_history_buttons()

    def _undo_curve_edit(self) -> None:
        self._apply_history_snapshot(self._history.undo(self.canvas.get_curve_data))

    def _redo_curve_edit(self) -> None:
        self._apply_history_snapshot(self._history.redo(self.canvas.get_curve_data))

    def _apply_history_snapshot(self, snapshot) -> None:
        if snapshot is None:
            return
        curve_type, points = snapshot
        self.settings_manager.set_active_curve_type(curve_type)
        self.profile_manager.set_curve_data(curve_type, points)
        self.canvas.transient_status_signal.emit(tr("saving_in_progress"), 2000)
        self._sync_history_buttons()

    def _on_reset_clicked(self) -> None:
        curve_type = self.state.get_active_curve_type()
        before = self.canvas.get_curve_data(curve_type)
        self.profile_manager.reset_active_curve()
        after = self.canvas.get_curve_data(curve_type)
        if [list(p) for p in before] != [list(p) for p in after]:
            self._history.push(curve_type, [list(p) for p in before])
        self._sync_history_buttons()

    def _clear_curve_history(self) -> None:
        self._history.clear()
        self._sync_history_buttons()

    def _sync_history_buttons(self) -> None:
        self.undo_curve_button.setEnabled(self._history.can_undo)
        self.redo_curve_button.setEnabled(self._history.can_redo)

    # -------------------------------------------------------------- chips ----
    @Slot(list, str)
    def _rebuild_profile_chips(self, profile_names: List[str], active_profile_name: Optional[str]) -> None:
        """Rebuild the chip row from scratch; no index arithmetic."""
        while self.profile_chips_layout.count():
            item = self.profile_chips_layout.takeAt(0)
            widget = item.widget()
            if widget is None:
                continue
            tooltip_manager.unregister(widget)
            widget.deleteLater()
        self._chips.clear()

        for name in profile_names:
            chip = _ProfileChip(name, self._show_profile_menu, self.chips_host)
            chip.setChecked(name == active_profile_name)
            chip.clicked.connect(lambda _checked=False, profile=name: self.profile_manager.activate_profile(profile))
            tooltip_manager.register(chip, "profile_chip_tooltip")
            self._chips.append(chip)
            self.profile_chips_layout.addWidget(chip)
        self.chips_host.adjustSize()
        self._fit_controls_panel()

    @Slot()
    def _open_active_profile_menu(self) -> None:
        """The visible ⋯ button acts on the active profile's chip."""
        active_name = self.state.get_active_profile_name()
        chip = next((c for c in self._chips if c.profile_name == active_name), None)
        if chip is None:
            return
        self._show_profile_menu(
            chip,
            self.profile_menu_button.mapToGlobal(
                QPoint(0, self.profile_menu_button.height())))

    def _show_profile_menu(self, chip: _ProfileChip, global_pos: QPoint) -> None:
        name = chip.profile_name
        active_name = self.state.get_active_profile_name()

        menu = QMenu(self)
        activate_action = menu.addAction(tr("profile_menu_activate"))
        activate_action.setEnabled(name != active_name)
        save_action = menu.addAction(tr("profile_menu_save"))
        menu.addSeparator()
        manage_action = menu.addAction(tr("profile_menu_manage"))

        chosen = menu.exec(global_pos)
        if chosen is activate_action:
            self.profile_manager.activate_profile(name)
        elif chosen is save_action:
            self._save_profile_into(name)
        elif chosen is manage_action:
            self._manage_profile(name)

    def _show_advanced_menu(self) -> None:
        """Fan shaping is tuning, not everyday: it lives behind one button."""
        menu = QMenu(self)
        action = QWidgetAction(menu)
        panel = FanAdvancedOptions(self.state, self.profile_manager, menu)
        panel.setFixedWidth(300)
        action.setDefaultWidget(panel)
        menu.addAction(action)
        try:
            menu.exec(self.advanced_button.mapToGlobal(
                QPoint(0, self.advanced_button.height())))
        finally:
            # The panel holds live signal connections; destroy it with the menu.
            menu.deleteLater()

    def _save_profile_into(self, name: str) -> None:
        """Copy the active profile's settings into the clicked profile."""
        active_profile = self.profile_manager.get_active_profile()
        target_profile = self.state.get_profile(name)
        if not active_profile or not target_profile:
            return
        # Overwriting erases the target profile's saved settings; ask first.
        confirm = QMessageBox.question(
            self,
            tr("profile_overwrite_confirm_title"),
            tr("profile_overwrite_confirm_msg", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        target_profile.from_dict(active_profile.to_dict())
        self.profile_manager.save_config()
        self.transient_status.emit(tr("profile_saved_message", profile_name=name), 2000)

    def _manage_profile(self, old_name: str) -> None:
        dialog = RenameProfileDialog(old_name, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.result_action == "rename":
            new_name = dialog.new_name()
            if new_name and new_name != old_name:
                if self.state.get_profile(new_name):
                    QMessageBox.warning(
                        self,
                        tr("add_profile_error_title"),
                        tr("add_profile_duplicate_name_error", name=new_name),
                    )
                else:
                    self.profile_manager.rename_profile(old_name, new_name)
        elif dialog.result_action == "delete":
            self.profile_manager.delete_profile(old_name)

    @Slot()
    def _handle_add_profile_clicked(self) -> None:
        new_name, ok = QInputDialog.getText(
            self, tr("add_profile_title"), tr("add_profile_label"), QLineEdit.EchoMode.Normal, ""
        )
        if not ok or not new_name:
            return
        new_name = new_name.strip()
        if not new_name:
            QMessageBox.warning(self, tr("add_profile_error_title"), tr("add_profile_empty_name_error"))
            return
        if self.state.get_profile(new_name):
            QMessageBox.warning(
                self, tr("add_profile_error_title"),
                tr("add_profile_duplicate_name_error", name=new_name),
            )
            return
        self.profile_manager.create_new_profile(new_name)

    # ------------------------------------------------------------ display ----
    @Slot(str)
    def _on_curve_type_changed(self, curve_type: str) -> None:
        self.curve_switch.set_value(curve_type)

    def _refresh_hint(self, *_args) -> None:
        """The line under the plot states who owns the fans right now."""
        mode = self.state.get_applied_fan_mode()
        if mode == FAN_MODE_BIOS:
            text = tr("canvas_bios_banner")
        elif mode == FAN_MODE_UNKNOWN:
            text = tr("canvas_unknown_banner")
        else:
            text = tr("canvas_hint")
        if self.hint_label.text() != text:
            self.hint_label.setText(text)

    def _fit_controls_panel(self) -> None:
        """Hug the content: the chip flow's height depends on the host's width."""
        host = self.chips_host
        wrapped = (self.profile_chips_layout.heightForWidth(host.width())
                   if host.width() > 0 else 0)
        if wrapped > 0 and host.height() != wrapped:
            host.setFixedHeight(wrapped)
        self.controls_panel.adjustSize()

    def _sync_compact(self) -> None:
        """Short canvas: the readout keeps only its two live rows."""
        compact = self.canvas.height() < _COMPACT_CANVAS_HEIGHT
        if compact == self._compact:
            return
        self._compact = compact
        self.readout.set_compact(compact)

    # --------------------------------------------------------------- i18n ----
    def retranslate_ui(self) -> None:
        self.title_label.setText(tr("curve_card_title"))
        self.curve_switch.set_segment_text("cpu", tr("cpu_curve_button"))
        self.curve_switch.set_segment_text("gpu", tr("gpu_curve_button"))
        self.reset_curve_button.setText(tr("reset_curve_button"))
        self.advanced_button.setText(tr("advanced_options_button"))
        self._refresh_hint()
        self.undo_curve_button.setToolTip(tr("undo_curve_tooltip"))
        self.undo_curve_button.setAccessibleName(tr("undo_curve_tooltip"))
        self.redo_curve_button.setToolTip(tr("redo_curve_tooltip"))
        self.redo_curve_button.setAccessibleName(tr("redo_curve_tooltip"))
        self.profile_menu_button.setAccessibleName(tr("profile_actions_tooltip"))
        self.fan_control.retranslate_ui()
        self.readout.retranslate_ui()
        self.canvas.retranslate_ui()
        self._fit_controls_panel()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_controls_panel()
        self.canvas.reposition_corner_panels()

    def apply_theme(self) -> None:
        self.readout.apply_theme()
        self.canvas.on_theme_changed()
        self._sync_header_heights()
