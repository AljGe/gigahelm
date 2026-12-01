# -*- coding: utf-8 -*-
"""Live readout: the in-plot panel states both channels and their encoding.

One line per EC channel - temperature, the duty the fans are actually driven
with, that channel's RPM and (GPU) the NVML utilization - with the pipeline
detail in the row tooltip. The legend names every glyph the plot draws.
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
from core.fan_trace import ChannelTrace, FanCycleTrace  # noqa: E402
from gui.theme import ThemeManager  # noqa: E402
from gui.live_readout import LiveReadout  # noqa: E402
from config.settings import (  # noqa: E402
    FAN_MODE_AUTO, FAN_MODE_BIOS, FAN_MODE_CUSTOM,
)
from tools.localization import set_language, tr  # noqa: E402


def channel(raw, ctrl, curve, guard, shaped, target, applied,
            twin=0, detune=0, assist=0):
    return ChannelTrace(raw_temp=raw, ctrl_temp=ctrl, curve_pct=curve,
                        guard_pct=guard, shaped_pct=shaped, target_pct=target,
                        applied_pct=applied, twin_wake_delta=twin,
                        detune_delta=detune, assist_delta=assist)


def make_readout():
    state = AppState(path_manager=PathManager(
        base_dir=tempfile.mkdtemp(prefix="gigahelm-readout-"),
        executable_path="python.exe", main_script_path=""))
    return state, LiveReadout(state, ThemeManager(state, None))


class LiveChannelTests(unittest.TestCase):
    def setUp(self):
        set_language("en")
        self.addCleanup(set_language, "en")
        self.state, self.readout = make_readout()
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_cpu_temp(62.0)
        self.state.set_gpu_temp(47.0)
        self.state.set_fan1_rpm(2400)
        self.state.set_fan2_rpm(1500)
        self.state.set_applied_fan_speed_percent(39)
        self.state.set_applied_gpu_fan_percent(29)
        self.state.set_fan_cycle_trace(FanCycleTrace(
            mode=FAN_MODE_AUTO, split=True, gpu_asleep=False, ff_offset_c=0.0,
            custom_speed_pct=None,
            cpu=channel(75, 74.2, 45, 0, 55, 55, 39),
            gpu=channel(60, 59.4, 40, 0, 44, 44, 29),
        ))

    def _cpu(self):
        return self.readout.cpu_row.value_label.text()

    def _gpu(self):
        return self.readout.gpu_row.value_label.text()

    def test_cpu_line_is_temp_duty_rpm(self):
        self.assertEqual(
            self._cpu(),
            f"62{tr('celsius_unit')} · 39{tr('percent_unit')} · 2400{tr('rpm_unit')}")

    def test_gpu_line_is_temp_duty_rpm(self):
        self.assertEqual(
            self._gpu(),
            f"47{tr('celsius_unit')} · 29{tr('percent_unit')} · 1500{tr('rpm_unit')}")

    def test_sub_minimum_duty_shows_the_effective_duty(self):
        # 1-24 % all reach the EC as the 25 % minimum-spin duty.
        self.state.set_applied_gpu_fan_percent(3)
        self.assertIn(f"25{tr('percent_unit')}", self._gpu())

    def test_bios_mode_names_the_firmware_owner(self):
        self.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.assertIn(tr("mode_bios"), self._cpu())
        # The fans still spin: the RPM column survives the mode switch.
        self.assertIn(f"2400{tr('rpm_unit')}", self._cpu())

    def test_custom_mode_without_trace_still_reports_the_duty(self):
        self.state.set_applied_fan_mode(FAN_MODE_CUSTOM)
        self.state.set_fan_cycle_trace(None)
        self.assertIn(f"39{tr('percent_unit')}", self._cpu())

    def test_no_cycle_and_no_duty_reads_unavailable(self):
        self.state.set_applied_fan_speed_percent(0)
        self.state.set_fan_cycle_trace(None)
        self.assertIn(tr("value_not_available"), self._cpu())

    def test_gpu_asleep_keeps_the_parked_fan_rpm(self):
        self.state.set_gpu_asleep(True)
        self.state.set_fan2_rpm(1700)
        text = self._gpu()
        self.assertIn(f"1700{tr('rpm_unit')}", text)
        self.assertIn(tr("stat_gpu_asleep"), text)

    def test_gpu_utilization_is_appended_when_known(self):
        self.state.set_gpu_util(42)
        self.assertIn(tr("stat_gpu_util_format", util=42), self._gpu())

    def test_row_tooltip_carries_the_pipeline(self):
        expected = tr("rail_pipeline_format", raw=75, ctrl=74, curve=45, floor=0)
        self.assertIn(expected, self.readout.cpu_row.toolTip())

    def test_tooltip_deltas_name_the_shaping_offsets(self):
        self.state.set_fan_cycle_trace(FanCycleTrace(
            mode=FAN_MODE_AUTO, split=True, gpu_asleep=False, ff_offset_c=3.0,
            custom_speed_pct=None,
            cpu=channel(75, 74.2, 45, 0, 55, 55, 39, assist=10),
            gpu=channel(60, 59.4, 40, 0, 44, 44, 29, twin=25),
        ))
        self.assertIn(tr("rail_assist_pill", pct=10), self.readout.cpu_row.toolTip())
        self.assertIn(tr("rail_ff_pill", c="3"), self.readout.gpu_row.toolTip())


class LegendTests(unittest.TestCase):
    def setUp(self):
        set_language("en")
        self.addCleanup(set_language, "en")
        self.state, self.readout = make_readout()

    def _labels(self):
        return [entry.label.text() for entry in self.readout.legend_entries]

    def test_split_auto_legend_has_four_entries(self):
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_fan_cycle_trace(FanCycleTrace(
            mode=FAN_MODE_AUTO, split=True, gpu_asleep=False, ff_offset_c=0.0,
            custom_speed_pct=None,
            cpu=channel(75, 74.2, 45, 0, 55, 55, 39),
            gpu=channel(60, 59.4, 40, 0, 44, 44, 29),
        ))
        self.assertEqual(self._labels(), [
            tr("legend_cpu_curve"), tr("legend_gpu_curve"),
            tr("legend_ema_point"), tr("legend_safety_floor"),
        ])

    def test_mirrored_auto_adds_the_envelope(self):
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_fan_cycle_trace(FanCycleTrace(
            mode=FAN_MODE_AUTO, split=False, gpu_asleep=False, ff_offset_c=0.0,
            custom_speed_pct=None,
            cpu=channel(75, 74.2, 45, 0, 55, 55, 39),
            gpu=channel(60, 59.4, 40, 0, 44, 44, 39),
        ))
        self.assertIn(tr("legend_envelope"), self._labels())

    def test_custom_mode_legend_is_fixed_duty_and_floor(self):
        self.state.set_applied_fan_mode(FAN_MODE_CUSTOM)
        self.assertEqual(self._labels(), [
            tr("legend_fixed_duty"), tr("legend_safety_floor"),
        ])

    def test_bios_drops_the_envelope(self):
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.state.set_fan_cycle_trace(FanCycleTrace(
            mode=FAN_MODE_AUTO, split=False, gpu_asleep=False, ff_offset_c=0.0,
            custom_speed_pct=None,
            cpu=channel(75, 74.2, 45, 0, 55, 55, 39),
            gpu=channel(60, 59.4, 40, 0, 44, 44, 39),
        ))
        self.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.assertNotIn(tr("legend_envelope"), self._labels())


if __name__ == "__main__":
    unittest.main()
