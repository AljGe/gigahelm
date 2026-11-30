# -*- coding: utf-8 -*-
"""Battery tile: the big value, the bar and the footer describe one battery.
The applied cap is a marker on the bar plus the footer value; the big number
is the current charge (the old layout showed the cap there and the charge in
the bar, which read as a contradiction at 80 % cap / 92 % charge)."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gui.qt import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core.path_manager import PathManager  # noqa: E402
from core.state import AppState  # noqa: E402
from core.profile_manager import ProfileManager  # noqa: E402
from core.settings_manager import SettingsManager  # noqa: E402
from gui.theme import ThemeManager  # noqa: E402
from gui.dashboard import Dashboard  # noqa: E402
from config.settings import (  # noqa: E402
    CHARGE_POLICY_BIOS, CHARGE_POLICY_CUSTOM,
)
from tools.localization import tr  # noqa: E402


class BatteryTileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-batterytile-")
        state = AppState(path_manager=PathManager(
            base_dir=self.tmp, executable_path="python.exe", main_script_path=""))
        manager = ProfileManager(state)
        manager.load_config()
        settings = SettingsManager(state, manager)
        self.state = state
        self.card = Dashboard(
            state, manager, settings, ThemeManager(state, settings)).battery_card

    def _set(self, percent, policy, threshold):
        self.state.set_battery_percent(percent)
        self.state.set_applied_charge_policy(policy)
        self.state.set_applied_charge_threshold(threshold)

    def test_charge_is_the_value_and_the_cap_is_the_marker(self):
        self._set(92, CHARGE_POLICY_CUSTOM, 80)
        self.assertEqual(self.card.value_label.text(), "92")
        self.assertAlmostEqual(self.card.level_bar._level, 0.92)
        self.assertAlmostEqual(self.card.level_bar._marker, 0.80)
        self.assertEqual(self.card.footer_label.text(),
                         tr("stat_battery_limit_format", n=80))

    def test_firmware_policy_has_no_cap_marker(self):
        self._set(55, CHARGE_POLICY_BIOS, 80)
        self.assertIsNone(self.card.level_bar._marker)
        self.assertEqual(self.card.footer_label.text(), tr("charge_mode_bios"))

    def test_unknown_charge_keeps_the_cap_cap_footer(self):
        self._set(-1, CHARGE_POLICY_CUSTOM, 80)
        self.assertEqual(self.card.value_label.text(), tr("value_not_available"))
        self.assertIsNone(self.card.level_bar._level)
        self.assertEqual(self.card.footer_label.text(),
                         tr("stat_battery_limit_format", n=80))


if __name__ == "__main__":
    unittest.main()
