# -*- coding: utf-8 -*-
"""Fan tile: the big value is the CPU channel's applied duty and the footer
names the GPU channel, so the same number never appears twice in one tile and
the GPU fan (which keeps spinning while the dGPU sleeps) stays visible."""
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
from config.settings import FAN_MODE_AUTO, FAN_MODE_BIOS, FAN_MODE_CUSTOM  # noqa: E402
from tools.localization import tr  # noqa: E402


def make_dashboard(tmp_name):
    state = AppState(path_manager=PathManager(
        base_dir=tmp_name, executable_path="python.exe", main_script_path=""))
    manager = ProfileManager(state)
    manager.load_config()
    settings = SettingsManager(state, manager)
    return state, Dashboard(state, manager, settings, ThemeManager(state, settings))


class FanChannelFooterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-fanchannels-")
        self.state, self.dashboard = make_dashboard(self.tmp)
        # One control cycle so the tile leaves its "unknown" state.
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)

    def _footer(self):
        return self.dashboard.fan_card.footer_label.text()

    def _value(self):
        return self.dashboard.fan_card.value_label.text()

    def test_footer_names_the_gpu_channel_only(self):
        self.state.set_applied_fan_speed_percent(39)
        self.state.set_applied_gpu_fan_percent(29)
        self.assertEqual(self._footer(), f"GPU fan 29{tr('percent_unit')}")
        self.assertNotIn("CPU", self._footer())

    def test_tile_value_is_the_cpu_channel(self):
        self.state.set_applied_fan_speed_percent(39)
        self.state.set_applied_gpu_fan_percent(29)
        self.assertEqual(self._value(), "39")

    def test_gpu_channel_change_refreshes_footer(self):
        self.state.set_applied_fan_speed_percent(72)
        self.state.set_applied_gpu_fan_percent(33)
        self.state.set_applied_gpu_fan_percent(50)
        self.assertEqual(self._footer(), f"GPU fan 50{tr('percent_unit')}")

    def test_custom_mode_reports_the_shared_gpu_duty(self):
        self.state.set_applied_fan_mode(FAN_MODE_CUSTOM)
        self.state.set_applied_fan_speed_percent(30)
        self.state.set_applied_gpu_fan_percent(30)
        self.assertEqual(self._footer(), f"GPU fan 30{tr('percent_unit')}")

    def test_ec_floor_clamp_shows_effective_duty(self):
        # 1-24 % all reach the EC as the 25 % minimum-spin duty.
        self.state.set_applied_fan_speed_percent(15)
        self.state.set_applied_gpu_fan_percent(1)
        self.assertEqual(self._footer(), f"GPU fan 25{tr('percent_unit')}")

    def test_bios_mode_names_the_firmware_owner(self):
        # The fans still spin and the CPU temp is live; the tile must say who
        # drives them instead of going blank.
        self.state.set_applied_fan_speed_percent(39)
        self.state.set_applied_gpu_fan_percent(29)
        self.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.assertEqual(self._footer(), tr("mode_bios"))
        self.assertEqual(self._value(), tr("value_not_available"))


class FanSpeedRowTests(unittest.TestCase):
    """The Custom speed row is the user's stored setting, not the EC's
    applied duty: in Auto it used to show the auto duty and then jump to the
    stored value when Custom was selected."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-fanrow-")
        self.state, self.dashboard = make_dashboard(self.tmp)
        self.panel = self.dashboard.fan_control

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


if __name__ == "__main__":
    unittest.main()
