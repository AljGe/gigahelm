# -*- coding: utf-8 -*-
"""Fan card per-channel line: the dashboard reports the CPU and the GPU EC
channel separately, so the GPU fan (which keeps spinning while the dGPU
sleeps) is never invisible behind a single combined number."""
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

    def _footer(self):
        return self.dashboard.fan_card.footer_label.text()

    def test_auto_mode_names_both_channels(self):
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_applied_fan_speed_percent(39)
        self.state.set_applied_gpu_fan_percent(29)
        self.assertEqual(
            self._footer(),
            f"CPU 39{tr('percent_unit')} · GPU 29{tr('percent_unit')}")

    def test_gpu_channel_change_refreshes_footer(self):
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_applied_fan_speed_percent(72)
        self.state.set_applied_gpu_fan_percent(33)
        self.state.set_applied_gpu_fan_percent(50)
        self.assertEqual(
            self._footer(),
            f"CPU 72{tr('percent_unit')} · GPU 50{tr('percent_unit')}")

    def test_custom_mode_shows_the_shared_duty_twice(self):
        self.state.set_applied_fan_mode(FAN_MODE_CUSTOM)
        self.state.set_applied_fan_speed_percent(30)
        self.state.set_applied_gpu_fan_percent(30)
        self.assertEqual(
            self._footer(),
            f"CPU 30{tr('percent_unit')} · GPU 30{tr('percent_unit')}")

    def test_ec_floor_clamp_shows_effective_duty(self):
        # 1-24 % all reach the EC as the 25 % minimum-spin duty.
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_applied_fan_speed_percent(15)
        self.state.set_applied_gpu_fan_percent(1)
        self.assertEqual(
            self._footer(),
            f"CPU 25{tr('percent_unit')} · GPU 25{tr('percent_unit')}")

    def test_bios_mode_has_no_channel_line(self):
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_applied_fan_speed_percent(39)
        self.state.set_applied_gpu_fan_percent(29)
        self.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.assertEqual(self._footer(), "")


if __name__ == "__main__":
    unittest.main()
