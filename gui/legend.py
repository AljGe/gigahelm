# -*- coding: utf-8 -*-
"""Chart legend primitives: a painted swatch plus its caption.

The curve card's readout panel owns the legend instances; these classes only
know how to draw one glyph from the palette and how to lay out swatch+label
so a FlowLayout can wrap the row.
"""

from typing import Optional

from .qt import (
    QHBoxLayout, QLabel, QPainter, QColor, QPen, QPointF, QRectF, QWidget, Qt,
)
from .theme import ThemeManager
from tools.localization import tr


class LegendSwatch(QWidget):
    """Tiny fixed-size swatch for the curve legend: line plus draggable point
    (CPU/GPU), hollow ring (EMA operating point), dashed line (safety floor),
    applied duty dots, fixed duty (Custom), the EC min-spin band or the
    mirrored envelope. Reads the palette at paint time, so a theme change only
    needs an update()."""

    def __init__(self, kind: str, theme: ThemeManager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._kind = kind
        self._theme = theme
        self.setFixedSize(18, 10)

    def paintEvent(self, event) -> None:
        palette = self._theme.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        if self._kind in ("cpu", "gpu"):
            color = palette.curve_cpu if self._kind == "cpu" else palette.curve_gpu
            painter.setPen(QPen(QColor(color), 2))
            painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
            # The draggable control point, drawn exactly as the curve draws it
            # (filled dot, surface ring) so the legend accounts for the dots.
            painter.setPen(QPen(QColor(palette.surface), 1.5))
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(self.width() - 3, y), 2.4, 2.4)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        elif self._kind == "ema":
            painter.setPen(QPen(QColor(palette.text), 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(self.width() / 2, y), 3.2, 3.2)
        elif self._kind == "applied":
            painter.setPen(Qt.PenStyle.NoPen)
            for x, color in ((self.width() * 0.28, palette.curve_cpu),
                             (self.width() * 0.72, palette.curve_gpu)):
                painter.setBrush(QColor(color))
                painter.drawEllipse(QPointF(x, y), 2.5, 2.5)
        elif self._kind == "ec_floor":
            fill = QColor(palette.text_muted)
            fill.setAlphaF(0.15)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRect(QRectF(0, y - 3, self.width(), 8))
            painter.setPen(QPen(QColor(palette.text_muted), 1, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(0, y - 4), QPointF(self.width(), y - 4))
        elif self._kind in ("envelope", "fixed"):
            painter.setPen(QPen(QColor(palette.accent), 2.5))
            painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
        else:  # safety floor
            painter.setPen(QPen(QColor(palette.danger), 1.6, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
        painter.end()


class LegendEntry(QWidget):
    """One swatch + caption; a single widget so FlowLayout can wrap it."""

    def __init__(self, kind: str, text_key: str, theme: ThemeManager,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(LegendSwatch(kind, theme, self))
        self.label = QLabel(tr(text_key), self)
        self.label.setObjectName("legendLabel")
        layout.addWidget(self.label)
