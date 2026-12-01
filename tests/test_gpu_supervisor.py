# -*- coding: utf-8 -*-
"""GPU keeper supervision: restart only on the real zero-client latch.

The latch signature is P0/P3 with no VRAM in use and no client. Restarting the
keeper while a game or a training run holds the card would fight the workload
(the keeper drops its own context then anyway), and restarting while the task
is disabled would override the user.
"""
import unittest

from core.gpu_supervisor import GpuKeeperSupervisor, latch_present


class LatchSignatureTests(unittest.TestCase):
    def test_p0_with_empty_vram_and_no_client_is_the_latch(self):
        self.assertTrue(latch_present({"pstate": "P0", "vram_mb": 0, "clients": 0}))

    def test_p3_is_the_latch_on_battery(self):
        self.assertTrue(latch_present({"pstate": "P3", "vram_mb": 0, "clients": 0}))

    def test_p8_is_healthy(self):
        self.assertFalse(latch_present({"pstate": "P8", "vram_mb": 141, "clients": 0}))

    def test_live_client_is_not_a_latch(self):
        self.assertFalse(latch_present({"pstate": "P0", "vram_mb": 0, "clients": 2}))

    def test_vram_is_ignored_because_the_baseline_is_noise(self):
        # Reference machine: NVML reports ~209 MiB used with no client at all,
        # so VRAM cannot distinguish "keeper context gone" from "driver pages".
        self.assertTrue(latch_present({"pstate": "P0", "vram_mb": 209, "clients": 0}))

    def test_missing_sample_is_not_a_latch(self):
        self.assertFalse(latch_present(None))
        self.assertFalse(latch_present({}))


class SupervisorTests(unittest.TestCase):
    LATCH = {"pstate": "P0", "vram_mb": 0, "clients": 0}
    HEALTHY = {"pstate": "P8", "vram_mb": 141, "clients": 0}

    def make(self, sample, task="enabled"):
        self.starts = 0
        self.logs = []
        self.now = 1000.0

        def start():
            self.starts += 1
            return True

        sup = GpuKeeperSupervisor(
            read_gpu=lambda: (dict(sample) if sample is not None else None),
            start_task=start,
            task_state=lambda: task,
            log=self.logs.append,
            clock=lambda: self.now,
            cooldown_s=120.0,
        )
        return sup

    def test_healthy_card_does_nothing(self):
        sup = self.make(self.HEALTHY)
        self.assertEqual(sup.check(), "ok")
        self.assertEqual(self.starts, 0)

    def test_latched_card_starts_the_keeper_once(self):
        sup = self.make(self.LATCH)
        self.assertEqual(sup.check(), "restarted")
        self.assertEqual(self.starts, 1)
        self.assertEqual(sup.restarts, 1)
        self.assertIn("P0", self.logs[0])

    def test_cooldown_blocks_a_second_attempt(self):
        sup = self.make(self.LATCH)
        sup.check()
        self.now += 30
        self.assertEqual(sup.check(), "cooldown")
        self.assertEqual(self.starts, 1)

    def test_retry_after_the_cooldown(self):
        sup = self.make(self.LATCH)
        sup.check()
        self.now += 121
        self.assertEqual(sup.check(), "restarted")
        self.assertEqual(self.starts, 2)

    def test_disabled_task_is_left_alone(self):
        sup = self.make(self.LATCH, task="disabled")
        self.assertEqual(sup.check(), "skip:disabled")
        self.assertEqual(self.starts, 0)

    def test_missing_task_is_left_alone(self):
        sup = self.make(self.LATCH, task="missing")
        self.assertEqual(sup.check(), "skip:missing")
        self.assertEqual(self.starts, 0)

    def test_driver_unavailable_is_not_a_latch(self):
        sup = self.make(None)
        self.assertEqual(sup.check(), "ok")
        self.assertEqual(self.starts, 0)

    def test_failed_start_is_reported_and_counted_as_an_attempt(self):
        self.now = 5.0
        sup = GpuKeeperSupervisor(
            read_gpu=lambda: dict(self.LATCH),
            start_task=lambda: False,
            task_state=lambda: "enabled",
            log=lambda _m: None,
            clock=lambda: self.now,
            cooldown_s=120.0,
        )
        self.assertEqual(sup.check(), "start_failed")
        self.assertEqual(sup.restarts, 0)
        self.assertEqual(sup.check(), "cooldown")


if __name__ == "__main__":
    unittest.main()
