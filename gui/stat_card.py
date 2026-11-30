# -*- coding: utf-8 -*-
"""
StatCard: one live metric tile for the dashboard hero row.

Pure view: it never reads AppState itself, the dashboard pushes values in.
Every setter is idempotent and cheap so it can run on each sensor tick.
"""

from typing import Optional

from .qt import (
    QFrame, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy, Qt, repolish,
)
from .theme import Palette
from .level_bar import LevelBar
from tools.localization import tr

_TONE_COLORS = ("normal", "warn", "danger", "muted")


class _ElidedLabel(QLabel):
    """One-line label that elides to its own width once it is on screen."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._full_text = ""

    def setFullText(self, text: str) -> None:
        self._full_text = text
        self._apply()

    def fullText(self) -> str:
        return self._full_text

    def _apply(self) -> None:
        text = self._full_text
        width = self.width()
        if self.isVisible() and width > 20:
            metrics = self.fontMetrics()
            if metrics.horizontalAdvance(text) > width:
                text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
        if self.text() != text:
            super().setText(text)
        self.setToolTip(text if text != self._full_text else "")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply()


class StatCard(QFrame):
    """Caption, big value plus unit, level bar and a footer line."""

    MIN_HEIGHT = 112

    def __init__(self, caption_key: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("statCard")
        # The layout's preferred height is ~123 px at the shipped fonts; a
        # fixed 112 left zero slack and clipped on any font substitution.
        self.setMinimumHeight(self.MIN_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.caption_key = caption_key
        self._tone = "normal"
        self._palette: Optional[Palette] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)

        self.caption_label = QLabel(tr(caption_key), self)
        self.caption_label.setObjectName("statCaption")
        layout.addWidget(self.caption_label)

        value_row = QHBoxLayout()
        value_row.setContentsMargins(0, 0, 0, 0)
        value_row.setSpacing(4)
        self.value_label = QLabel("", self)
        self.value_label.setObjectName("statValue")
        self.unit_label = QLabel("", self)
        self.unit_label.setObjectName("statUnit")
        self.unit_label.setAlignment(Qt.AlignmentFlag.AlignLeading | Qt.AlignmentFlag.AlignBottom)
        value_row.addWidget(self.value_label)
        value_row.addWidget(self.unit_label)
        value_row.addStretch(1)
        layout.addLayout(value_row)

        self.level_bar = LevelBar(self)
        layout.addWidget(self.level_bar)

        self.footer_label = _ElidedLabel(self)
        self.footer_label.setObjectName("statFooter")
        layout.addWidget(self.footer_label)
        layout.addStretch(1)

    def set_caption_text(self, text: str) -> None:
        """Set the small caption above the value."""
        self.caption_label.setText(text)

    def set_value(self, text: str) -> None:
        """Set the big number text."""
        if self.value_label.text() != text:
            self.value_label.setText(text)

    def set_unit(self, text: str) -> None:
        """Set the unit shown next to the big number."""
        if self.unit_label.text() != text:
            self.unit_label.setText(text)

    def set_footer(self, text: str) -> None:
        """Set the muted line under the bar (elided to the tile width)."""
        self.footer_label.setFullText(text)

    def set_tone(self, tone: str) -> None:
        """Switch the value colour between normal, warn, danger and muted."""
        if tone not in _TONE_COLORS:
            tone = "normal"
        if tone == self._tone:
            return
        self._tone = tone
        self.value_label.setProperty("tone", tone)
        repolish(self.value_label)
        self._refresh_level_colors()

    def set_level(self, level: Optional[float]) -> None:
        """Show a fraction on the level bar; `None` leaves the empty track so
        the footer does not jump while a value is unknown."""
        self.level_bar.set_level(level)

    def set_marker(self, level: Optional[float]) -> None:
        """Mark a second fraction on the bar (the battery charge cap)."""
        self.level_bar.set_marker(level)

    def apply_theme(self, palette: Palette) -> None:
        """Re-tint the level bar for the active palette."""
        self._palette = palette
        self._refresh_level_colors()

    def _refresh_level_colors(self) -> None:
        if self._palette is None:
            return
        fill = {
            "normal": self._palette.accent,
            "warn": self._palette.warn,
            "danger": self._palette.danger,
            "muted": self._palette.text_muted,
        }[self._tone]
        self.level_bar.set_colors(self._palette.surface_alt, fill)
        self.level_bar.set_marker_colors(self._palette.surface, self._palette.text)
