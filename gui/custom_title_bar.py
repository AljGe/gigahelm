# -*- coding: utf-8 -*-
"""
The frameless window's title bar: brand, status text, the settings button and
the three window controls.
"""

from typing import Optional

from .qt import (
    QWidget, QHBoxLayout, QLabel, QPushButton, QSize, Qt, QIcon, QPixmap,
    QPainter, QSvgRenderer, QByteArray, QMainWindow, Signal,
)
from .app_icon import load_app_icon
from .theme import ThemeManager
from config.settings import APP_VERSION
from core.state import AppState
from tools.localization import tr

ICON_SIZE = 10
WINDOW_BUTTON_SIZE = 32
ICON_BUTTON_SIZE = 28
LOGO_SIZE = 22

SVG_MINIMIZE = """
<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">
  <path stroke="{color}" stroke-width="2" d="M2 6h8"/>
</svg>
"""
SVG_MAXIMIZE = """
<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">
  <path fill-opacity="0" stroke="{color}" stroke-width="2" d="M2 2h8v8H2z"/>
</svg>
"""
SVG_RESTORE = """
<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">
  <path fill-opacity="0" stroke="{color}" stroke-width="1.6" d="M4.2 4.2h5.6v5.6H4.2z"/>
  <path fill-opacity="0" stroke="{color}" stroke-width="1.6" d="M2.2 7.8V2.2h5.6"/>
</svg>
"""
SVG_CLOSE = """
<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">
  <path stroke="{color}" stroke-width="2.5" d="M2.5 2.5l7 7M2.5 9.5l7-7"/>
</svg>
"""


class CustomTitleBar(QWidget):
    """Custom title bar with brand, status, settings and window controls."""

    settings_requested = Signal()


    def __init__(
        self,
        state: AppState,
        theme: ThemeManager,
        parent: Optional[QMainWindow] = None,
    ):
        super().__init__(parent)
        self.state = state
        self.theme = theme

        self.setObjectName("customTitleBar")
        self.setFixedHeight(56)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 8, 0)
        layout.setSpacing(12)

        self.icon_label = QLabel(self)
        self.icon_label.setFixedSize(QSize(LOGO_SIZE, LOGO_SIZE))
        self.icon_label.setScaledContents(True)
        self.icon_label.setPixmap(load_app_icon(self.state.paths.app_icon).pixmap(QSize(LOGO_SIZE, LOGO_SIZE)))

        self.title_label = QLabel(tr("window_title"), self)
        self.title_label.setObjectName("titleBarLabel")

        # The version lives here instead of on a dedicated footer row.
        self.version_label = QLabel(f"v{APP_VERSION}", self)
        self.version_label.setObjectName("subtleLabel")

        self.status_label = QLabel("", self)
        self.status_label.setObjectName("statusLabel")
        self.status_label.setProperty("level", "info")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.settings_button = QPushButton("\u2699", self)
        self.settings_button.setObjectName("iconGhostButton")
        self.settings_button.setFixedSize(QSize(ICON_BUTTON_SIZE, ICON_BUTTON_SIZE))
        self.settings_button.setToolTip(tr("settings_tooltip"))
        self.settings_button.setAccessibleName(tr("settings_tooltip"))
        self.settings_button.clicked.connect(self.settings_requested.emit)

        self.minimize_button = QPushButton(self)
        self.maximize_button = QPushButton(self)
        self.close_button = QPushButton(self)
        self.minimize_button.setObjectName("windowControlButton")
        self.maximize_button.setObjectName("windowControlButton")
        self.close_button.setObjectName("windowControlButton_close")
        for button in (self.minimize_button, self.maximize_button, self.close_button):
            button.setFixedSize(QSize(WINDOW_BUTTON_SIZE, WINDOW_BUTTON_SIZE))
            button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))

        layout.addWidget(self.icon_label)
        layout.addWidget(self.title_label)
        layout.addWidget(self.version_label)
        layout.addStretch(1)
        layout.addWidget(self.status_label)
        layout.addStretch(1)
        layout.addWidget(self.settings_button)
        layout.addSpacing(4)
        layout.addWidget(self.minimize_button)
        layout.addWidget(self.maximize_button)
        layout.addWidget(self.close_button)

        self.update_window_state(False)
        self.apply_theme()

    # ------------------------------------------------------------- icons ----
    def _create_svg_icon(self, svg_data: str, color: str, size: int = ICON_SIZE) -> QIcon:
        if not QSvgRenderer:
            return QIcon()
        renderer = QSvgRenderer(QByteArray(svg_data.format(color=color).encode("utf-8")))
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        return QIcon(pixmap)

    def apply_theme(self) -> None:
        """Re-render every icon and tooltip for the active palette."""
        text_color = self.theme.palette().text
        self.minimize_button.setIcon(self._create_svg_icon(SVG_MINIMIZE, text_color))
        self.close_button.setIcon(self._create_svg_icon(SVG_CLOSE, text_color))
        self.update_window_state(self._is_maximized())
        self.settings_button.setToolTip(tr("settings_tooltip"))
        self.settings_button.setAccessibleName(tr("settings_tooltip"))

    def update_window_state(self, is_maximized: bool) -> None:
        color = self.theme.palette().text
        if is_maximized:
            self.maximize_button.setIcon(self._create_svg_icon(SVG_RESTORE, color))
            self.maximize_button.setToolTip(tr("restore_button_tooltip"))
        else:
            self.maximize_button.setIcon(self._create_svg_icon(SVG_MAXIMIZE, color))
            self.maximize_button.setToolTip(tr("maximize_button_tooltip"))

    def _main_window(self):
        """Nearest QMainWindow above this bar (the layout reparents it to the container)."""
        window = self.window()
        return window if isinstance(window, QMainWindow) else None

    def _is_maximized(self) -> bool:
        window = self._main_window()
        return bool(window.isMaximized()) if window else False

    def retranslate_ui(self) -> None:
        self.title_label.setText(tr("window_title"))
        self.update_window_state(self._is_maximized())
        self.apply_theme()


__all__ = ["CustomTitleBar", "ICON_SIZE", "WINDOW_BUTTON_SIZE", "ICON_BUTTON_SIZE", "LOGO_SIZE"]
