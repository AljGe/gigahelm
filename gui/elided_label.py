# -*- coding: utf-8 -*-
"""ElidedLabel: a one-line label that elides to its own width.

`setFullText` stores the untruncated string and `fullText` returns it; the
visible text is re-elided on resize/show, and the full text becomes the
tooltip whenever it was cut. A caller with richer tooltip content of its own
sets `tooltip_from_text=False` and only borrows the eliding.
"""

from typing import Optional

from .qt import QLabel, QWidget, Qt


class ElidedLabel(QLabel):
    """One-line label that elides to its own width once it is on screen."""

    def __init__(self, parent: Optional[QWidget] = None, tooltip_from_text: bool = True):
        super().__init__(parent)
        self._full_text = ""
        self._tooltip_from_text = tooltip_from_text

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
        if self._tooltip_from_text:
            self.setToolTip(text if text != self._full_text else "")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply()
