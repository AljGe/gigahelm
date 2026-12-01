# -*- coding: utf-8 -*-
"""
LevelBar: a tiny non-interactive bar that visualises a 0..1 fraction.

Deliberately painted rather than styled: a QSS-based bar cannot animate a
gradient width cheaply, and this widget is redrawn on every sensor tick.
"""

from typing import Optional

from .qt import QWidget, QSizePolicy, QPainter, QColor, QRectF, QPaintEvent, Qt


class LevelBar(QWidget):
    """Rounded track plus a rounded fill proportional to `level`."""

    RADIUS = 3
    HEIGHT = 6

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._track_color = QColor("#2A2D30")
        self._fill_color = QColor("#2DD4BF")
        self._marker_color = QColor("#E6EDF6")
        self._marker_halo = QColor("#161B22")
        self._level: Optional[float] = None
        self._marker: Optional[float] = None

    def set_colors(self, track: str, fill: str) -> None:
        """Set the track and fill colours (CSS hex strings)."""
        self._track_color = QColor(track)
        self._fill_color = QColor(fill)
        self.update()

    def set_marker_colors(self, halo: str, marker: str) -> None:
        """Set the marker's halo (the surface behind the bar) and its color."""
        self._marker_halo = QColor(halo)
        self._marker_color = QColor(marker)
        self.update()

    def set_marker(self, level: Optional[float]) -> None:
        """Mark a second fraction (e.g. the charge cap); `None` hides it."""
        new_marker = None if level is None else max(0.0, min(1.0, float(level)))
        if new_marker == self._marker:
            return
        self._marker = new_marker
        self.update()

    def set_level(self, level: Optional[float]) -> None:
        """Set the fraction to draw; `None` draws the track only."""
        new_level = None if level is None else max(0.0, min(1.0, float(level)))
        if new_level == self._level:
            return
        self._level = new_level
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        rect = QRectF(self.rect())
        painter.setBrush(self._track_color)
        painter.drawRoundedRect(rect, self.RADIUS, self.RADIUS)

        if self._level:
            fill_rect = QRectF(rect.left(), rect.top(), rect.width() * self._level, rect.height())
            painter.setBrush(self._fill_color)
            painter.drawRoundedRect(fill_rect, self.RADIUS, self.RADIUS)

        if self._marker is not None:
            # Halo first so the tick reads over both the fill and the track.
            # 3 px of tick on a 110 px bar is the smallest mark that still
            # reads at a glance; the 5 px halo separates it from the fill.
            x = rect.left() + rect.width() * self._marker
            x = max(rect.left() + 2.5, min(rect.right() - 2.5, x))
            painter.setBrush(self._marker_halo)
            painter.drawRect(QRectF(x - 2.5, rect.top() - 1.0, 5.0, rect.height() + 2.0))
            painter.setBrush(self._marker_color)
            painter.drawRect(QRectF(x - 1.5, rect.top() - 1.0, 3.0, rect.height() + 2.0))
        painter.end()
