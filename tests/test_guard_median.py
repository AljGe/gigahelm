# -*- coding: utf-8 -*-
"""Guard-input median: single EC spikes must not move the thermal floor.

Context (2026-11-30, reference machine): the EC CPU temperature steps
57 <-> 87 degC between 1.5 s control ticks while per-core load never passes
25 %, and THERMAL_GUARDS (80 -> 40, 85 -> 60, 90 -> 80) turn that input into
36-68 % duty hunting.  ``GuardInputMedian`` sits between the raw sample and
``guard_floor`` and rejects the isolated spike while keeping a one-tick
attack on a sustained rise.
"""
import unittest

from config.settings import TEMP_READ_ERROR_VALUE
from core.fan_target import GuardInputMedian, guard_floor


class SingleSpikeRejectionTests(unittest.TestCase):
    def test_isolated_hot_sample_does_not_move_the_floor(self):
        window = GuardInputMedian()
        window.push(57.0)
        window.push(57.0)
        self.assertEqual(window.push(87.0), 57.0)
        self.assertEqual(guard_floor(window.push(57.0)), 0)

    def test_raw_spike_would_have_moved_the_floor(self):
        # The defect this replaces: 87 degC straight into the anchors.
        self.assertEqual(guard_floor(87.0), 68)

    def test_isolated_cold_sample_does_not_hide_a_hot_plateau(self):
        window = GuardInputMedian()
        for _ in range(3):
            window.push(88.0)
        # A lone cool sample must not release the floor while the die is hot.
        self.assertEqual(window.push(57.0), 88.0)
        self.assertEqual(guard_floor(window.push(88.0)), 72)


class SustainedRiseTests(unittest.TestCase):
    def test_warmup_never_sits_below_the_raw_sample(self):
        window = GuardInputMedian()
        self.assertEqual(window.push(60.0), 60.0)
        self.assertEqual(window.push(70.0), 70.0)
        # Window is full on the third sample: median, i.e. one tick of lag.
        self.assertEqual(window.push(80.0), 70.0)

    def test_sustained_rise_followed_with_one_tick_of_lag(self):
        window = GuardInputMedian()
        for value in (60.0, 70.0, 80.0):
            window.push(value)
        self.assertEqual(window.push(85.0), 80.0)
        self.assertEqual(window.push(90.0), 85.0)
        # One more tick converges on the real reading.
        self.assertEqual(window.push(90.0), 90.0)

    def test_two_consecutive_hot_samples_raise_the_floor(self):
        window = GuardInputMedian()
        window.push(57.0)
        window.push(57.0)
        window.push(88.0)
        window.push(88.0)          # second hot sample wins the median
        self.assertEqual(guard_floor(window.push(88.0)), 72)


class FaultSemanticsTests(unittest.TestCase):
    def test_error_passes_through_unchanged(self):
        window = GuardInputMedian()
        window.push(60.0)
        self.assertEqual(window.push(TEMP_READ_ERROR_VALUE), TEMP_READ_ERROR_VALUE)

    def test_error_does_not_pollute_the_window(self):
        window = GuardInputMedian()
        for _ in range(3):
            window.push(60.0)
        window.push(TEMP_READ_ERROR_VALUE)
        window.push(None)
        self.assertEqual(window.push(60.0), 60.0)

    def test_non_numeric_and_negative_inputs_are_errors(self):
        window = GuardInputMedian()
        self.assertEqual(window.push("nope"), TEMP_READ_ERROR_VALUE)
        self.assertEqual(window.push(-5.0), TEMP_READ_ERROR_VALUE)

    def test_reset_clears_history(self):
        window = GuardInputMedian()
        for _ in range(3):
            window.push(88.0)
        window.reset()
        self.assertEqual(window.push(57.0), 57.0)


if __name__ == "__main__":
    unittest.main()
