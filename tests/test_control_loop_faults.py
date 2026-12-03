# -*- coding: utf-8 -*-
"""Two field-observed control-loop defects.

1. ``_update_fan_stall`` referenced a ``percent`` name that does not exist in
   its scope, so the fourth consecutive stalled cycle raised NameError inside
   the cycle's try block. The cycle then reported "WMI Error" and never wrote
   the duty it had just computed - the fans stayed at the previous duty while
   the banner claimed a WMI failure (control_loop.log, 2026-11-17 and
   2026-12-03).

2. A transient EC stall (one 5 s timeout) latched the "WMI Error" banner until
   the next worker rebuild, so a single hiccup showed an error for hours even
   though every following cycle succeeded.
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
from core.app_services import AppServices  # noqa: E402
from config.settings import FAN_MODE_AUTO, FAN_STALL_CYCLES, WMIInternalSignal  # noqa: E402
from tools.localization import tr  # noqa: E402

CURVE = [[50, 0], [60, 15], [70, 25], [80, 40], [85, 60], [90, 80], [95, 100]]


def _fresh_services(tmp):
    state = AppState(path_manager=PathManager(
        base_dir=tmp, executable_path="python.exe", main_script_path=""))
    svc = AppServices(state=state)
    state.load_profiles_from_config(
        {"Silent": {"fan_mode": FAN_MODE_AUTO, "cpu_fan_table": CURVE}},
        ["Silent"])
    state.set_active_profile_name("Silent")
    return state, svc


class _RecordingWMI:
    """Minimal WMIInterface double that answers one control cycle."""

    def __init__(self):
        self.running = True
        self.sensor_reads = 0

    @property
    def is_running(self):
        return self.running

    def stop(self, join_timeout=None):
        self.running = False

    def start(self, init_timeout=15.0):
        self.running = True
        return True

    def set_nvml_poll_enabled(self, enabled: bool) -> None:
        pass

    def submit_async(self, signal, params=None, on_done=None):
        if signal == "_get_core_sensors":
            self.sensor_reads += 1
            on_done({"cpu_temp": 62.0, "gpu_temp": -1.0, "gpu_asleep": True,
                     "fan1_rpm": 1200, "fan2_rpm": 1200}, None)
        elif signal is WMIInternalSignal.APPLY_FAN_CONTROL:
            on_done({"applied": True}, None)
        elif on_done is not None:
            on_done(None, None)
        return True

    def execute_method(self, name, **kwargs):
        return 0


class StallWarningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-stall-")
        self.state, self.svc = _fresh_services(self.tmp)

    def test_stalled_channel_reports_its_own_duty(self):
        # CPU channel commanded 40 % with 0 RPM for FAN_STALL_CYCLES cycles.
        for _ in range(FAN_STALL_CYCLES):
            self.svc._update_fan_stall(40, 0, 0, 1200, False)
        message = self.state.get_controller_status_message()
        self.assertIn("CPU fan", message)
        self.assertIn("40%", message)

    def test_gpu_channel_stall_reports_gpu_duty(self):
        for _ in range(FAN_STALL_CYCLES):
            self.svc._update_fan_stall(0, 55, 1200, 0, False)
        message = self.state.get_controller_status_message()
        self.assertIn("GPU fan", message)
        self.assertIn("55%", message)

    def test_stall_clears_when_the_fan_spins_again(self):
        for _ in range(FAN_STALL_CYCLES):
            self.svc._update_fan_stall(40, 0, 0, 1200, False)
        self.assertTrue(self.state.get_controller_status_message())
        self.svc._update_fan_stall(40, 0, 1500, 1200, False)
        self.assertEqual(self.state.get_controller_status_message(), "")


class TransientErrorBannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-banner-")
        self.state, self.svc = _fresh_services(self.tmp)

    def test_successful_cycle_clears_the_wmi_error_banner(self):
        self.svc._on_cycle_failed(RuntimeError("WMI call timed out after 5 s"))
        self.assertEqual(self.state.get_controller_status_message(), tr("wmi_error"))
        self.svc._mark_loop_alive()
        self.assertEqual(self.state.get_controller_status_message(), "")

    def test_other_messages_survive_a_successful_cycle(self):
        # A stall warning is not ours to clear: only the wmi_error banner is.
        self.state.set_controller_status_message(tr("sustained_hot_alert", temps="96 °C"))
        self.svc._mark_loop_alive()
        self.assertEqual(self.state.get_controller_status_message(),
                         tr("sustained_hot_alert", temps="96 °C"))


class WatchdogRestartTests(unittest.TestCase):
    """A watchdog rebuild must resume the loop itself: the 15 s recovery
    timer used to be the only thing that did, so the EC sat at the last duty
    for up to 15 s after every rebuild."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-watchdog-")
        self.state, self.svc = _fresh_services(self.tmp)
        self.svc.wmi_interface = _RecordingWMI()
        self.svc.controller_timer.stop()

    def test_rebuild_restarts_the_loop_and_cycles(self):
        self.svc._cycle_in_flight = True
        self.svc._on_cycle_watchdog()
        self.assertTrue(self.svc.controller_timer.isActive())
        self.assertGreaterEqual(self.svc.wmi_interface.sensor_reads, 1)

    def test_failed_rebuild_reports_and_leaves_the_loop_stopped(self):
        self.svc.wmi_interface.start = lambda init_timeout=15.0: False
        self.svc._cycle_in_flight = True
        self.svc._on_cycle_watchdog()
        self.assertFalse(self.svc.controller_timer.isActive())
        self.assertEqual(self.state.get_controller_status_message(), tr("wmi_error"))


if __name__ == "__main__":
    unittest.main()
