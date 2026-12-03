# -*- coding: utf-8 -*-
"""USB charge-while-asleep/off: one-shot EC read, write + read-back, and the
failure paths that must never leave the UI showing a guessed value."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gui.qt import QApplication  # noqa: E402

# QTimer.singleShot / timers need an event dispatcher; CI runs offscreen.
_APP = QApplication.instance() or QApplication([])

from core.path_manager import PathManager  # noqa: E402
from core.state import AppState  # noqa: E402
from core.app_services import AppServices  # noqa: E402
from config.settings import WMIInternalSignal  # noqa: E402
from tools.localization import tr  # noqa: E402

CURVE = [[50, 0], [60, 15], [70, 25], [80, 40], [85, 60], [90, 80], [95, 100]]
PROFILES = {
    "Silent": {"fan_mode": "auto", "cpu_fan_table": CURVE,
               "battery_charge_policy": "bios"},
}


class FakeWMI:
    """USB-charge-focused WMIInterface double: the EC flags are scriptable and
    writes are captured instead of sent to the EC."""

    def __init__(self, sleep=1, hibernate=0, read_error=None, ignore_writes=False):
        self.running = True
        self.sleep = sleep
        self.hibernate = hibernate
        self.read_error = read_error
        self.ignore_writes = ignore_writes
        self.writes = []
        self.reads = 0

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
        if signal == "_get_usb_charge":
            self.reads += 1
            if self.read_error is not None:
                on_done(None, self.read_error)
            else:
                on_done({"usb_charge_sleep": self.sleep,
                         "usb_charge_hibernate": self.hibernate}, None)
        elif signal is WMIInternalSignal.APPLY_USB_CHARGE:
            self.writes.append(dict(params))
            if not self.ignore_writes:
                value = 1 if params.get("enabled") else 0
                if params.get("kind") == "sleep":
                    self.sleep = value
                else:
                    self.hibernate = value
            on_done({"usb_charge_sleep": self.sleep,
                     "usb_charge_hibernate": self.hibernate}, None)
        elif signal == "_get_core_sensors":
            on_done({"cpu_temp": 62.0, "gpu_temp": -1.0, "gpu_asleep": True,
                     "fan1_rpm": 1200, "fan2_rpm": 1200}, None)
        else:
            raise AssertionError(f"unexpected signal {signal!r}")
        return True

    def execute_method(self, name, **kwargs):
        return 0


class UsbChargeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gigahelm-usb-svc-")
        self.state = AppState(path_manager=PathManager(
            base_dir=self.tmp, executable_path="python.exe", main_script_path=""))
        self.svc = AppServices(state=self.state)
        self.state.load_profiles_from_config(PROFILES, ["Silent"])
        self.state.set_active_profile_name("Silent")

    def test_refresh_pushes_both_flags(self):
        self.svc.wmi_interface = FakeWMI(sleep=1, hibernate=0)
        self.svc.refresh_usb_charge_settings()
        self.assertEqual(self.state.get_usb_charge_sleep(), 1)
        self.assertEqual(self.state.get_usb_charge_hibernate(), 0)

    def test_set_writes_and_applies_readback(self):
        fake = FakeWMI(sleep=1, hibernate=0)
        self.svc.wmi_interface = fake
        self.svc.set_usb_charge("sleep", False)
        self.assertEqual(fake.writes, [{"kind": "sleep", "enabled": False}])
        self.assertEqual(self.state.get_usb_charge_sleep(), 0)

    def test_read_error_marks_both_unknown(self):
        self.svc.wmi_interface = FakeWMI(read_error=RuntimeError("EC gone"))
        self.svc.refresh_usb_charge_settings()
        self.assertEqual(self.state.get_usb_charge_sleep(), -1)
        self.assertEqual(self.state.get_usb_charge_hibernate(), -1)

    def test_readback_mismatch_reports_failure(self):
        # The EC accepts the write but keeps reporting the old value.
        fake = FakeWMI(sleep=1, hibernate=0, ignore_writes=True)
        self.svc.wmi_interface = fake
        self.svc.set_usb_charge("sleep", False)
        self.assertEqual(self.state.get_controller_status_message(),
                         tr("usb_charge_apply_failed"))
        self.assertEqual(self.state.get_usb_charge_sleep(), 1)

    def test_out_of_range_value_is_unknown(self):
        self.svc.wmi_interface = FakeWMI(sleep=7, hibernate=0)
        self.svc.refresh_usb_charge_settings()
        self.assertEqual(self.state.get_usb_charge_sleep(), -1)
        self.assertEqual(self.state.get_usb_charge_hibernate(), 0)

    def test_unknown_kind_is_ignored(self):
        fake = FakeWMI()
        self.svc.wmi_interface = fake
        self.svc.set_usb_charge("usb-c", True)
        self.assertEqual(fake.writes, [])


if __name__ == "__main__":
    unittest.main()
