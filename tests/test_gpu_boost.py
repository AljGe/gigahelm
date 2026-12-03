# -*- coding: utf-8 -*-
"""GPU Dynamic Boost: the per-profile switch drives the EC mode, the firmware
mode is captured once, and shutdown restores it."""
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
from config.settings import (  # noqa: E402
    GET_DYNAMIC_BOOST_STATUS, SET_DYNAMIC_BOOST_STATUS, WMIInternalSignal,
)
from tools.localization import tr  # noqa: E402

CURVE = [[50, 0], [60, 15], [70, 25], [80, 40], [85, 60], [90, 80], [95, 100]]
PROFILES = {
    "Silent": {"fan_mode": "auto", "cpu_fan_table": CURVE,
               "battery_charge_policy": "bios", "gpu_boost_enabled": True},
}


class FakeWMI:
    """Dynamic-Boost-focused WMIInterface double: the EC mode is scriptable,
    boost writes are captured, and execute_method records the shutdown path."""

    def __init__(self, mode=2, ignore_writes=False):
        self.running = True
        self.mode = mode
        self.ignore_writes = ignore_writes
        self.writes = []
        self.reads = 0
        self.executed = []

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
        if signal == "_get_gpu_boost_mode":
            self.reads += 1
            on_done(self.mode, None)
        elif signal is WMIInternalSignal.APPLY_GPU_BOOST:
            self.writes.append(dict(params))
            if not self.ignore_writes:
                self.mode = int(params.get("mode", 0))
            on_done(self.mode, None)
        elif signal == "_get_core_sensors":
            on_done({"cpu_temp": 62.0, "gpu_temp": -1.0, "gpu_asleep": True,
                     "fan1_rpm": 1200, "fan2_rpm": 1200}, None)
        else:
            raise AssertionError(f"unexpected signal {signal!r}")
        return True

    def execute_method(self, name, **kwargs):
        self.executed.append((name, dict(kwargs)))
        if name == GET_DYNAMIC_BOOST_STATUS:
            return self.mode
        if name == SET_DYNAMIC_BOOST_STATUS:
            self.mode = int(kwargs.get("Data", 0))
            return 0
        return 0


class GpuBoostTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-boost-")
        self.state = AppState(path_manager=PathManager(
            base_dir=self.tmp, executable_path="python.exe", main_script_path=""))
        self.svc = AppServices(state=self.state)
        self.state.load_profiles_from_config(PROFILES, ["Silent"])
        self.state.set_active_profile_name("Silent")

    def _profile(self):
        return self.state.get_active_profile()

    def test_boost_on_captures_firmware_mode_without_writing(self):
        fake = FakeWMI(mode=2)
        self.svc.wmi_interface = fake
        self.svc.refresh_gpu_boost_state()
        self.assertTrue(self.state.get_gpu_boost_supported())
        self.assertEqual(self.state.get_gpu_boost_firmware_mode(), 2)
        self.assertEqual(fake.writes, [])

    def test_profile_off_writes_boost_off(self):
        fake = FakeWMI(mode=2)
        self.svc.wmi_interface = fake
        self.svc.refresh_gpu_boost_state()
        self._profile().set_value("gpu_boost_enabled", False)
        self.svc._sync_gpu_boost()
        self.assertEqual(fake.writes, [{"mode": 0}])
        self.assertEqual(self.svc._last_gpu_boost_target, 0)

    def test_switch_back_on_restores_firmware_mode(self):
        fake = FakeWMI(mode=2)
        self.svc.wmi_interface = fake
        self.svc.refresh_gpu_boost_state()
        self._profile().set_value("gpu_boost_enabled", False)
        self.svc._sync_gpu_boost()
        self._profile().set_value("gpu_boost_enabled", True)
        self.svc._sync_gpu_boost()
        self.assertEqual(fake.writes, [{"mode": 0}, {"mode": 2}])
        self.assertEqual(self.svc._last_gpu_boost_target, 2)

    def test_off_without_stored_mode_is_unsupported(self):
        fake = FakeWMI(mode=0)
        self.svc.wmi_interface = fake
        self.svc.refresh_gpu_boost_state()
        self.assertFalse(self.state.get_gpu_boost_supported())
        self.assertEqual(fake.writes, [])

    def test_ejector_mode_is_unsupported(self):
        fake = FakeWMI(mode=3)
        self.svc.wmi_interface = fake
        self.svc.refresh_gpu_boost_state()
        self.assertFalse(self.state.get_gpu_boost_supported())
        self.assertEqual(fake.writes, [])

    def test_shutdown_restores_firmware_mode(self):
        fake = FakeWMI(mode=2)
        self.svc.wmi_interface = fake
        self.svc.refresh_gpu_boost_state()
        self._profile().set_value("gpu_boost_enabled", False)
        self.svc._sync_gpu_boost()
        self.assertEqual(fake.mode, 0)
        self.svc.shutdown()
        self.assertIn((SET_DYNAMIC_BOOST_STATUS, {"Data": 2.0}), fake.executed)
        self.assertEqual(fake.mode, 2)

    def test_readback_mismatch_reports_failure(self):
        fake = FakeWMI(mode=2, ignore_writes=True)
        self.svc.wmi_interface = fake
        self.svc.refresh_gpu_boost_state()
        self._profile().set_value("gpu_boost_enabled", False)
        self.svc._sync_gpu_boost()
        self.assertEqual(self.state.get_controller_status_message(),
                         tr("gpu_boost_apply_failed"))
        # The failed write leaves the last applied target untouched.
        self.assertEqual(self.svc._last_gpu_boost_target, 2)


if __name__ == "__main__":
    unittest.main()
