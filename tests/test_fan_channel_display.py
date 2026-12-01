# -*- coding: utf-8 -*-
"""Fan control row: the custom speed is the user's stored setting, not the
EC's applied duty, and the row only exists while the profile asks for it."""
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
from config.settings import FAN_MODE_AUTO, FAN_MODE_CUSTOM  # noqa: E402


def make_dashboard(tmp_name):
    state = AppState(path_manager=PathManager(
        base_dir=tmp_name, executable_path="python.exe", main_script_path=""))
    manager = ProfileManager(state)
    manager.load_config()
    settings = SettingsManager(state, manager)
    return state, Dashboard(state, manager, settings, ThemeManager(state, settings))


class FanSpeedRowTests(unittest.TestCase):
    """The Custom speed row is the user's stored setting, not the EC's."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-fanrow-")
        self.state, self.dashboard = make_dashboard(self.tmp)
        self.panel = self.dashboard.curve_card.fan_control

    def test_auto_mode_shows_the_stored_custom_speed(self):
        profile = self.state.get_active_profile()
        profile.set_custom_fan_speed(40)
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_applied_fan_speed_percent(80)
        self.assertEqual(self.panel.slider.value(), 40)
        self.assertEqual(self.panel.value_label.value(), 40)

    def test_applied_readback_does_not_move_the_row(self):
        profile = self.state.get_active_profile()
        profile.set_custom_fan_speed(40)
        self.state.set_applied_fan_mode(FAN_MODE_CUSTOM)
        self.state.set_applied_fan_speed_percent(80)
        self.assertEqual(self.panel.slider.value(), 40)

    def test_row_follows_the_active_profile(self):
        profile = self.state.get_active_profile()
        profile.set_custom_fan_speed(35)
        second = profile.__class__()
        second.set_custom_fan_speed(70)
        self.state.add_profile("Second", second)
        self.assertEqual(self.panel.slider.value(), 35)
        self.dashboard.profile_manager.activate_profile("Second")
        self.assertEqual(self.panel.slider.value(), 70)

    def test_row_only_exists_in_custom_mode(self):
        # The shipped default profile is Auto: no custom value to edit.
        self.assertTrue(self.panel.slider_row_widget.isHidden())
        self.panel._on_mode_selected("custom")
        self.assertFalse(self.panel.slider_row_widget.isHidden())
        self.panel._on_mode_selected("auto")
        self.assertTrue(self.panel.slider_row_widget.isHidden())

    def test_mode_written_elsewhere_updates_the_row(self):
        profile = self.state.get_active_profile()
        profile.set_fan_mode("custom")
        self.assertFalse(self.panel.slider_row_widget.isHidden())


if __name__ == "__main__":
    unittest.main()
