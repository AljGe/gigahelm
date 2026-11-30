# -*- coding: utf-8 -*-
"""Contract tests for the --gpu-keeper hold loop.

It runs as a hidden logon task, so the failure modes that matter are: exit
non-zero when the driver refuses (the task then shows a failed run instead of
silently leaving the dGPU latched at P0), stay interruptible, yield the card to
real clients, and re-create a context that a driver restart killed.
"""
import threading
import unittest
from unittest import mock

from core import gpu_keeper


class GpuKeeperHoldTest(unittest.TestCase):

    def setUp(self):
        gpu_keeper._context = None

    def test_stop_event_ends_the_hold(self):
        stop = threading.Event()
        stop.set()
        with mock.patch.object(gpu_keeper, "ensure_context") as ensure, \
                mock.patch.object(gpu_keeper, "other_client_pids",
                                  return_value=set()), \
                mock.patch.object(gpu_keeper, "release_context") as release:
            rc = gpu_keeper.hold_forever(stop_event=stop, poll_s=0.01)
        self.assertEqual(rc, 0)
        ensure.assert_called_once_with()
        release.assert_called_once_with()

    def test_yields_to_another_client_then_returns_when_idle(self):
        stop = threading.Event()
        created = []
        sequence = [{4242}, set()]

        def fake_ensure():
            created.append(1)

        def fake_pids():
            return sequence.pop(0) if sequence else set()

        timer = threading.Timer(0.05, stop.set)
        timer.start()
        try:
            with mock.patch.object(gpu_keeper, "ensure_context",
                                   side_effect=fake_ensure), \
                    mock.patch.object(gpu_keeper, "other_client_pids",
                                      side_effect=fake_pids), \
                    mock.patch.object(gpu_keeper, "release_context") as release:
                rc = gpu_keeper.hold_forever(stop_event=stop, poll_s=0.01)
        finally:
            timer.cancel()
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(release.call_count, 1,
                                "must drop the context while another client runs")
        self.assertGreaterEqual(len(created), 2,
                                "must re-create the context once idle again")

    def test_driver_failure_returns_nonzero_and_does_not_raise(self):
        with mock.patch.object(gpu_keeper, "ensure_context",
                               side_effect=RuntimeError("cuInit failed: 1")), \
                mock.patch("sys.stdout"):
            rc = gpu_keeper.hold_forever(stop_event=threading.Event())
        self.assertEqual(rc, 1)

    def test_ensure_context_recreates_a_dead_context(self):
        with mock.patch.object(gpu_keeper, "create_context",
                               return_value="ctx") as create, \
                mock.patch.object(gpu_keeper, "context_alive",
                                  return_value=False):
            gpu_keeper.ensure_context()
            gpu_keeper.ensure_context()
        self.assertEqual(create.call_count, 2)

    def test_ensure_context_keeps_a_live_context(self):
        gpu_keeper._context = "ctx"
        with mock.patch.object(gpu_keeper, "create_context") as create, \
                mock.patch.object(gpu_keeper, "context_alive",
                                  return_value=True):
            gpu_keeper.ensure_context()
        create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
