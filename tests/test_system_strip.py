# -*- coding: utf-8 -*-
"""System strip: one battery readout and one drive line.

The charge is the big value, the applied cap is the bar's marker, the policy
control is the strip's own mode row, and the drives collapse into the worst
drive's state with every drive listed in the tooltip.
"""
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
from core.ssd_health import HEALTH_HEALTHY, HEALTH_WARNING  # noqa: E402
from gui.theme import ThemeManager  # noqa: E402
from gui.system_strip import SystemStrip  # noqa: E402
from config.settings import (  # noqa: E402
    CHARGE_POLICY_BIOS, CHARGE_POLICY_CUSTOM,
)
from tools.localization import set_language, tr  # noqa: E402


class SystemStripTests(unittest.TestCase):
    def setUp(self):
        set_language("en")
        self.addCleanup(set_language, "en")
        self.state = AppState(path_manager=PathManager(
            base_dir=tempfile.mkdtemp(prefix="gigahelm-strip-"),
            executable_path="python.exe", main_script_path=""))
        self.manager = ProfileManager(self.state)
        self.manager.load_config()
        self.strip = SystemStrip(self.state, self.manager,
                                 ThemeManager(self.state, None))
        self.strip.apply_theme()

    def _set(self, percent, policy, threshold):
        self.state.set_battery_percent(percent)
        self.state.set_applied_charge_policy(policy)
        self.state.set_applied_charge_threshold(threshold)

    def test_charge_is_the_value_and_the_cap_is_the_marker(self):
        self._set(92, CHARGE_POLICY_CUSTOM, 80)
        self.assertEqual(self.strip.battery_value_label.text(), "92")
        self.assertAlmostEqual(self.strip.bar._level, 0.92)
        self.assertAlmostEqual(self.strip.bar._marker, 0.80)
        self.assertEqual(self.strip.mode_control.segmented.value(), "custom")

    def test_firmware_policy_has_no_cap_marker(self):
        self._set(55, CHARGE_POLICY_BIOS, 80)
        self.assertIsNone(self.strip.bar._marker)
        self.assertEqual(self.strip.mode_control.segmented.value(), "bios")

    def test_unknown_charge_keeps_the_cap_marker(self):
        self._set(-1, CHARGE_POLICY_CUSTOM, 80)
        self.assertEqual(self.strip.battery_value_label.text(), tr("value_not_available"))
        self.assertIsNone(self.strip.bar._level)
        self.assertAlmostEqual(self.strip.bar._marker, 0.80)

    def test_health_line_reports_health_and_cycles(self):
        self.state.set_battery_health(94)
        self.state.set_battery_cycles(132)
        health = tr("battery_health_format", health=f"94{tr('percent_unit')}")
        self.assertEqual(
            self.strip.health_label.text(),
            f"{health} · {tr('battery_cycles_format', cycles=132)}")

    def test_health_line_marks_unknown_values(self):
        self.state.set_battery_health(-1)
        self.state.set_battery_cycles(-1)
        text = self.strip.health_label.text()
        self.assertIn(tr("value_not_available"), text)
        self.assertNotIn(f"{tr('value_not_available')}{tr('percent_unit')}", text)

    def test_bar_tooltip_names_the_cap(self):
        self._set(92, CHARGE_POLICY_CUSTOM, 80)
        self.assertIn("80", self.strip.bar.toolTip())
        self._set(55, CHARGE_POLICY_BIOS, 80)
        self.assertNotIn(tr("battery_bar_tooltip_cap", limit=80),
                         self.strip.bar.toolTip())

    def test_bios_profile_hides_the_cap_row(self):
        self._set(55, CHARGE_POLICY_BIOS, 80)
        self.strip.mode_control._on_mode_selected("bios")
        self.assertIsNone(self.strip.bar._marker)
        self.assertTrue(self.strip.mode_control.slider_row_widget.isHidden())
        self.strip.mode_control._on_mode_selected("custom")
        self.assertFalse(self.strip.mode_control.slider_row_widget.isHidden())

    def test_drives_line_names_health_wear_and_temperature(self):
        self.strip.set_drives([{
            "name": "Samsung 990 PRO", "health": HEALTH_HEALTHY,
            "wear_percent": 3, "temperature_c": 35,
        }])
        text = self.strip.drives_label.fullText()
        self.assertIn(tr("stat_ssd_caption"), text)
        self.assertIn(HEALTH_HEALTHY, text)
        self.assertIn(tr("drive_wear_format", value=f"3{tr('percent_unit')}"), text)
        self.assertIn(tr("drive_temp_format", value=f"35{tr('celsius_unit')}"), text)

    def test_drives_line_names_the_worst_drive(self):
        self.strip.set_drives([
            {"name": "A", "health": HEALTH_HEALTHY, "wear_percent": 3,
             "temperature_c": 35},
            {"name": "B", "health": HEALTH_WARNING, "wear_percent": 12,
             "temperature_c": 48},
        ])
        text = self.strip.drives_label.fullText()
        self.assertIn(HEALTH_WARNING, text)
        self.assertIn(f"12{tr('percent_unit')}", text)
        # Every drive stays reachable through the tooltip.
        self.assertIn("A", self.strip.drives_label.toolTip())
        self.assertIn("B", self.strip.drives_label.toolTip())

    def test_no_drives_reads_unavailable(self):
        self.strip.set_drives([])
        self.assertEqual(self.strip.drives_label.fullText(), tr("value_not_available"))


if __name__ == "__main__":
    unittest.main()
