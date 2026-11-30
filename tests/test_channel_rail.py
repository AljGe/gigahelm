# -*- coding: utf-8 -*-
"""Dual-fan rail: the curve card must state what the controller computed and
applied per EC channel, in the same effective-duty space as the fan card."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gui.qt import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core.path_manager import PathManager  # noqa: E402
from core.state import AppState  # noqa: E402
from core.fan_trace import ChannelTrace, FanCycleTrace  # noqa: E402
from core.fan_duty import effective_percent  # noqa: E402
from gui.theme import ThemeManager  # noqa: E402
from gui.channel_rail import ChannelRail  # noqa: E402
from config.settings import (  # noqa: E402
    FAN_MODE_AUTO, FAN_MODE_BIOS, FAN_MODE_CUSTOM,
)
from tools.localization import set_language, tr  # noqa: E402

_EMPTY = "\u2014"


def channel(raw, ctrl, curve, guard, shaped, target, applied, twin=0, detune=0, assist=0):
    return ChannelTrace(raw_temp=raw, ctrl_temp=ctrl, curve_pct=curve,
                        guard_pct=guard, shaped_pct=shaped, target_pct=target,
                        applied_pct=applied, twin_wake_delta=twin,
                        detune_delta=detune, assist_delta=assist)


def make_rail():
    state = AppState(path_manager=PathManager(
        base_dir=".", executable_path="python.exe", main_script_path=""))
    theme = ThemeManager(state, None)
    return state, ChannelRail(state, theme)


class ChannelRailTests(unittest.TestCase):
    def setUp(self):
        set_language("en")
        self.addCleanup(set_language, "en")
        self.state, self.rail = make_rail()

    def _set_trace(self, mode, trace):
        self.state.set_applied_fan_mode(mode)
        self.state.set_fan_cycle_trace(trace)

    def test_split_trace_fills_values_stages_and_pills(self):
        trace = FanCycleTrace(
            mode=FAN_MODE_AUTO, split=True, gpu_asleep=False, ff_offset_c=3.0,
            custom_speed_pct=None,
            cpu=channel(75, 74.2, 45, 0, 55, 55, 55, assist=10),
            gpu=channel(60, 59.4, 40, 0, 44, 44, 44, twin=25),
        )
        self._set_trace(FAN_MODE_AUTO, trace)

        self.assertEqual(self.rail.cpu_row.value_label.text(),
                         f"55{tr('percent_unit')}")
        self.assertEqual(self.rail.cpu_row.detail_label.text(),
                         tr("rail_pipeline_format", raw=75, ctrl=74,
                            curve=45, floor=0))
        self.assertIn(tr("rail_mode_split"), self.rail.mode_pill.text())

        assist_pill = self.rail.cpu_row._pills[2]
        self.assertFalse(assist_pill.isHidden())
        self.assertIn("+10", assist_pill.text())
        # The CPU row never claims the GPU's feed-forward / sleep state.
        self.assertFalse(self.rail.gpu_row._pills[0].isHidden())
        self.assertIn("+25", self.rail.gpu_row._pills[0].text())
        self.assertIn("+3", self.rail.gpu_row._pills[3].text())
        self.assertTrue(self.rail.gpu_row._pills[4].isHidden())

    def test_sub_minimum_duty_shows_the_effective_percent(self):
        trace = FanCycleTrace(
            mode=FAN_MODE_AUTO, split=True, gpu_asleep=False, ff_offset_c=0.0,
            custom_speed_pct=None,
            cpu=channel(50, 50, 3, 0, 3, 3, 3),
            gpu=channel(50, 50, 3, 0, 3, 3, 3),
        )
        self._set_trace(FAN_MODE_AUTO, trace)
        expected = f"{effective_percent(3)}{tr('percent_unit')}"
        self.assertEqual(expected, f"25{tr('percent_unit')}")
        self.assertEqual(self.rail.cpu_row.value_label.text(), expected)
        self.assertEqual(self.rail.gpu_row.value_label.text(), expected)

    def test_bios_mode_states_firmware_and_hides_pills(self):
        self._set_trace(FAN_MODE_AUTO, FanCycleTrace(
            mode=FAN_MODE_AUTO, split=True, gpu_asleep=False, ff_offset_c=0.0,
            custom_speed_pct=None,
            cpu=channel(75, 74, 45, 0, 55, 55, 55, assist=10),
            gpu=channel(60, 59, 40, 0, 44, 44, 44, twin=25),
        ))
        self.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.assertEqual(self.rail.cpu_row.value_label.text(), _EMPTY)
        self.assertEqual(self.rail.cpu_row.detail_label.text(), tr("rail_bios_line"))
        self.assertTrue(all(pill.isHidden() for pill in self.rail.cpu_row._pills))
        self.assertIn(tr("mode_bios"), self.rail.mode_pill.text())

    def test_custom_trace_reports_the_fixed_duty(self):
        self._set_trace(FAN_MODE_CUSTOM, FanCycleTrace(
            mode=FAN_MODE_CUSTOM, split=False, gpu_asleep=True, ff_offset_c=0.0,
            custom_speed_pct=30,
            cpu=channel(75, None, None, 0, 30, 30, 30),
            gpu=channel(60, None, None, 0, 30, 30, 30),
        ))
        self.assertEqual(self.rail.cpu_row.detail_label.text(),
                         tr("rail_fixed_line", speed=30, floor=0))
        self.assertIn("fixed 30", self.rail.cpu_row.detail_label.text())
        self.assertFalse(self.rail.gpu_row._pills[4].isHidden())

    def test_missing_trace_waits_for_a_cycle(self):
        self.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.assertIsNone(self.state.get_fan_cycle_trace())
        self.assertEqual(self.rail.cpu_row.detail_label.text(), tr("rail_no_cycle"))


if __name__ == "__main__":
    unittest.main()
