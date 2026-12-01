# -*- coding: utf-8 -*-
"""
Dashboard: the entire single-page interface below the title bar.

Composition only. The curve card owns the page - its plot carries the fan
controls in the upper-left corner and the live readout in the lower-right -
with a battery/drive strip underneath and a footer holding the version.
All values are pushed in from `AppState`; no business logic lives here.
"""

from typing import Optional

from .qt import QWidget, QVBoxLayout, QHBoxLayout, QLabel, Signal
from .curve_card import CurveCard
from .system_strip import SystemStrip
from .theme import ThemeManager
from core.state import AppState
from core.profile_manager import ProfileManager
from core.settings_manager import SettingsManager
from config.settings import APP_VERSION


class Dashboard(QWidget):
    """The whole page: curve card, system strip, footer."""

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
        self.apply_theme()

    # ------------------------------------------------------------------ UI ---
    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 12)
        layout.setSpacing(12)

        self.curve_card = CurveCard(
            self.state, self.profile_manager, self.settings_manager, self.theme, self
        )
        layout.addWidget(self.curve_card, 1)

        self.system_strip = SystemStrip(
            self.state, self.profile_manager, self.theme, self)
        layout.addWidget(self.system_strip)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)
        self.brand_label = QLabel(f"v{APP_VERSION}", self)
        self.brand_label.setObjectName("subtleLabel")
        footer.addWidget(self.brand_label)
        footer.addStretch(1)
        layout.addLayout(footer)

    def _connect_signals(self) -> None:
        self.curve_card.transient_status.connect(self.transient_status.emit)

    # --------------------------------------------------------------- i18n ---
    def retranslate_ui(self) -> None:
        self.brand_label.setText(f"v{APP_VERSION}")
        self.curve_card.retranslate_ui()
        self.system_strip.retranslate_ui()

    def apply_theme(self) -> None:
        self.curve_card.apply_theme()
        self.system_strip.apply_theme()
