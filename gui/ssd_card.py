# -*- coding: utf-8 -*-
"""SsdCard: drive health tile for the dashboard hero row.

Built on :class:`StatCard` (caption, 24 pt value, level bar, muted 9 pt
footer) so it inherits the hero row's frame, spacing and typography.  The
single footer line is replaced by one line per drive --
``name · state · wear · temperature`` -- because drive health is per device.

* Headline: the worst state across the drives, coloured through the existing
  ``statValue`` tone property (normal / warn / danger / muted).
* Bar: the highest wear percentage (a wear gauge - fuller means more worn).
* Lines: stay muted like every other card footer (the theme tones only
  ``statValue``; colouring the lines would need a second visual convention).
  A missing wear/temperature renders as an em dash, so a controller that
  reports nothing does not make the text jump.

Pure view: the health sampler's wiring pushes ``set_drives`` results in; this
module never touches COM, AppState or a timer.
"""

from typing import Any, Dict, List, Optional, Sequence

from .qt import QVBoxLayout, QWidget
from .stat_card import StatCard, _ElidedLabel
from .tooltip_manager import tooltip_manager
from core.ssd_health import (
    HEALTH_HEALTHY, HEALTH_UNHEALTHY, HEALTH_UNKNOWN, HEALTH_WARNING,
)
from config.settings import SSD_CARD_RESERVED_ROWS
from tools.localization import tr

_TONE_BY_HEALTH = {
    HEALTH_HEALTHY: "normal",
    HEALTH_WARNING: "warn",
    HEALTH_UNHEALTHY: "danger",
    HEALTH_UNKNOWN: "muted",
}
# Worst-first, so the headline names the drive state that matters.
_SEVERITY = {
    HEALTH_UNHEALTHY: 3,
    HEALTH_WARNING: 2,
    HEALTH_UNKNOWN: 1,
    HEALTH_HEALTHY: 0,
}


def _format_value(value: Any, unit: str) -> str:
    """``"3 %"`` / ``"35 °C"``, or the shared em dash when not reported."""
    try:
        return f"{int(value)} {unit}"
    except (TypeError, ValueError):
        return tr("value_not_available")


def _format_drive(drive: Dict[str, Any]) -> str:
    return " · ".join((
        str(drive.get("name") or tr("value_not_available")),
        str(drive.get("health") or HEALTH_UNKNOWN),
        _format_value(drive.get("wear_percent"), tr("percent_unit")),
        _format_value(drive.get("temperature_c"), tr("celsius_unit")),
    ))


class SsdCard(StatCard):
    """Drive health: worst state, wear gauge and one line per drive."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("stat_ssd_caption", parent)
        self._drives: List[Dict[str, Any]] = []

        # Reserve the row slots up front: the first reading arrives from a
        # worker after the window is shown, and the hero row must not reflow
        # when it lands (an empty label still holds its line height).
        self.footer_label.setVisible(False)
        self._rows_layout = QVBoxLayout()
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(2)
        layout = self.layout()
        layout.insertLayout(layout.count() - 1, self._rows_layout)  # before the stretch
        self._rows: List[_ElidedLabel] = []
        for _ in range(max(1, SSD_CARD_RESERVED_ROWS)):
            self._add_row()

        tooltip_manager.register(self, "ssd_health_tooltip")
        self._render()

    def set_drives(self, drives: Sequence[Dict[str, Any]]) -> None:
        """Render a normalized drive list (``core.ssd_health.read_drives``)."""
        self._drives = [dict(drive) for drive in (drives or [])]
        self._render()

    def retranslate_ui(self) -> None:
        """Re-render the caption and the rows' units after a language switch."""
        self.set_caption_text(tr("stat_ssd_caption"))
        self._render()

    def _add_row(self) -> None:
        row = _ElidedLabel(self)
        row.setObjectName("statFooter")
        self._rows_layout.addWidget(row)
        self._rows.append(row)

    def _render(self) -> None:
        drives = self._drives
        while len(self._rows) < max(SSD_CARD_RESERVED_ROWS, len(drives)):
            self._add_row()
        for index, row in enumerate(self._rows):
            row.setFullText(_format_drive(drives[index]) if index < len(drives) else "")

        if not drives:
            # No reading yet (or an unreadable disk list): no verdict, no bar.
            self.set_value(tr("value_not_available"))
            self.set_unit("")
            self.set_tone("muted")
            self.set_level(None)
            return

        worst = max(drives, key=lambda drive: _SEVERITY.get(drive.get("health"), 1))
        health = worst.get("health")
        if health not in _TONE_BY_HEALTH:
            health = HEALTH_UNKNOWN
        self.set_value(health)
        self.set_unit("")
        self.set_tone(_TONE_BY_HEALTH[health])
        self.set_level(self._highest_wear())

    def _highest_wear(self) -> Optional[float]:
        wears = [
            int(drive["wear_percent"])
            for drive in self._drives
            if isinstance(drive.get("wear_percent"), int)
            and not isinstance(drive.get("wear_percent"), bool)
        ]
        if not wears:
            return None
        return max(0.0, min(1.0, max(wears) / 100.0))
