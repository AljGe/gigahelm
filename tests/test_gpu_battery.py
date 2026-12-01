# -*- coding: utf-8 -*-
"""Contract tests for --gpu-battery.

The failure modes that matter: the card must not be disabled while a monitor
is plugged into it (its connectors cannot report a hot-plug once the device is
gone), the keeper must be stopped before the device disappears and started
only after it is back, and a flapping power source must not thrash the device.
"""
import unittest
from unittest import mock

from core import gpu_battery


class PlanActionTest(unittest.TestCase):

    def test_ac_wants_enabled(self):
        self.assertEqual(gpu_battery.plan_action(True, 0, False), "enable")
        self.assertEqual(gpu_battery.plan_action(True, 0, True), "none")

    def test_battery_without_display_wants_disabled(self):
        self.assertEqual(gpu_battery.plan_action(False, 0, True), "disable")
        self.assertEqual(gpu_battery.plan_action(False, 0, False), "none")

    def test_battery_with_external_display_stays_enabled(self):
        self.assertEqual(gpu_battery.plan_action(False, 1, False), "enable")
        self.assertEqual(gpu_battery.plan_action(False, 1, True), "none")


class ApplyStateTest(unittest.TestCase):

    def setUp(self):
        self.calls = []

    def _record(self, name, result=True):
        def fake(*args, **kwargs):
            self.calls.append(name)
            return result
        return fake

    def test_disable_stops_keeper_before_touching_the_device(self):
        with mock.patch.object(gpu_battery, "stop_keeper",
                               side_effect=self._record("stop")), \
             mock.patch.object(gpu_battery, "set_device_enabled",
                               side_effect=self._record("set")) as set_enabled, \
             mock.patch.object(gpu_battery, "start_keeper") as start:
            ok = gpu_battery.apply_state(False, "PCI\\x", log=lambda _: None)
        self.assertTrue(ok)
        self.assertEqual(self.calls, ["stop", "set"])
        set_enabled.assert_called_once_with("PCI\\x", False)
        start.assert_not_called()

    def test_enable_restarts_keeper_only_after_the_device_is_back(self):
        with mock.patch.object(gpu_battery, "set_device_enabled",
                               side_effect=self._record("set")), \
             mock.patch.object(gpu_battery, "start_keeper",
                               side_effect=self._record("start")), \
             mock.patch.object(gpu_battery, "current_pstate", return_value=8), \
             mock.patch.object(gpu_battery.time, "sleep", lambda _s: None):
            ok = gpu_battery.apply_state(True, "PCI\\x", log=lambda _: None)
        self.assertTrue(ok)
        self.assertEqual(self.calls, ["set", "start"])

    def test_enable_failure_is_reported(self):
        with mock.patch.object(gpu_battery, "set_device_enabled", return_value=False), \
             mock.patch.object(gpu_battery, "start_keeper") as start:
            ok = gpu_battery.apply_state(True, "PCI\\x", log=lambda _: None)
        self.assertFalse(ok)
        start.assert_not_called()

    def test_disable_failure_is_reported(self):
        with mock.patch.object(gpu_battery, "stop_keeper"), \
             mock.patch.object(gpu_battery, "set_device_enabled", return_value=False):
            self.assertFalse(gpu_battery.apply_state(False, "PCI\\x", log=lambda _: None))


class RunBatteryModeTest(unittest.TestCase):

    class _Stop:
        """Stand-in for threading.Event so the loop's wait() can bound itself."""

        def __init__(self):
            self._flag = False
            self.waits = 0

        def is_set(self):
            return self._flag

        def set(self):
            self._flag = True

        def wait(self, _timeout=None):
            self.waits += 1
            if self.waits > 50:
                self._flag = True
            return self._flag

    def _run(self, powers, enabled=True, displays=0):
        stop = self._Stop()
        actions = []
        sequence = list(powers)

        def fake_ac():
            return sequence.pop(0) if sequence else True

        def fake_apply(want, instance_id, log=print):
            actions.append(want)
            stop.set()
            return True

        with mock.patch.object(gpu_battery, "nvidia_instance_id", return_value="PCI\\x"), \
             mock.patch.object(gpu_battery, "ac_online", side_effect=fake_ac), \
             mock.patch.object(gpu_battery, "external_displays_attached", return_value=displays), \
             mock.patch.object(gpu_battery, "device_enabled", return_value=enabled), \
             mock.patch.object(gpu_battery, "apply_state", side_effect=fake_apply):
            rc = gpu_battery.run_battery_mode(stop_event=stop, poll_s=0.01, log=lambda _: None)
        return rc, actions

    def test_three_battery_samples_disable_the_device(self):
        rc, actions = self._run([False, False, False])
        self.assertEqual(rc, 0)
        self.assertEqual(actions, [False])

    def test_single_sample_does_not_act(self):
        rc, actions = self._run([False, True, True, True])
        self.assertEqual(rc, 0)
        self.assertEqual(actions, [])

    def test_external_display_keeps_the_device_enabled(self):
        rc, actions = self._run([False, False, False], enabled=False, displays=1)
        self.assertEqual(rc, 0)
        self.assertEqual(actions, [True])

    def test_flapping_power_source_is_debounced(self):
        rc, actions = self._run([False, True, False, True, False, True])
        self.assertEqual(rc, 0)
        self.assertEqual(actions, [])

    def test_no_nvidia_device_exits_cleanly(self):
        with mock.patch.object(gpu_battery, "nvidia_instance_id", return_value=None):
            rc = gpu_battery.run_battery_mode(log=lambda _: None)
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
