# -*- coding: utf-8 -*-
"""apply_baseline.py guards the user's installed Silent curve.

A regression here silently rewrites a real fan table, so the transform rule
is pinned: a factory Silent table is upgraded to the shipped paired-blower
baseline, a hand-tuned table is left alone unless --force is passed, and
other profiles are never touched."""
import sys
import unittest
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parents[1] / "tools" / "bench"
sys.path.insert(0, str(BENCH_DIR))

import apply_baseline  # noqa: E402
from config.settings import SILENT_CPU_FAN_TABLE  # noqa: E402


def cfg_with(table, name="Silent"):
    return {"profiles": {name: {"cpu_fan_table": table}}}


class ApplyBaselineTests(unittest.TestCase):
    def test_every_legacy_factory_table_is_upgraded(self):
        for legacy in apply_baseline.LEGACY_SILENT_CPU_TABLES:
            cfg = cfg_with([list(p) for p in legacy])
            self.assertEqual(len(apply_baseline.apply_baseline(cfg)), 1)
            self.assertEqual(cfg["profiles"]["Silent"]["cpu_fan_table"],
                             SILENT_CPU_FAN_TABLE)

    def test_shipped_table_is_a_no_op(self):
        cfg = cfg_with([list(p) for p in SILENT_CPU_FAN_TABLE])
        self.assertEqual(apply_baseline.apply_baseline(cfg), [])
        self.assertEqual(cfg["profiles"]["Silent"]["cpu_fan_table"],
                         SILENT_CPU_FAN_TABLE)

    def test_custom_table_left_alone(self):
        custom = [[50, 45], [90, 100]]
        cfg = cfg_with(custom)
        self.assertEqual(apply_baseline.apply_baseline(cfg), [])
        self.assertIs(cfg["profiles"]["Silent"]["cpu_fan_table"], custom)

    def test_force_overwrites_custom_table(self):
        cfg = cfg_with([[50, 45], [90, 100]])
        self.assertEqual(len(apply_baseline.apply_baseline(cfg, force=True)), 1)
        self.assertEqual(cfg["profiles"]["Silent"]["cpu_fan_table"],
                         SILENT_CPU_FAN_TABLE)

    def test_other_profiles_never_touched(self):
        gaming = [list(p) for p in apply_baseline.LEGACY_SILENT_CPU_TABLES[0]]
        cfg = cfg_with(gaming, name="Gaming")
        self.assertEqual(apply_baseline.apply_baseline(cfg), [])
        self.assertEqual(cfg["profiles"]["Gaming"]["cpu_fan_table"], gaming)

    def test_missing_profile_is_a_no_op(self):
        self.assertEqual(apply_baseline.apply_baseline({"profiles": {}}), [])

    def test_profile_argument_targets_that_profile_only(self):
        custom = [[50, 25], [78, 40], [85, 60], [90, 80], [95, 100]]
        cfg = {"profiles": {
            "Silent": {"cpu_fan_table": [list(p) for p in SILENT_CPU_FAN_TABLE]},
            "silent2": {"cpu_fan_table": [list(p) for p in custom]},
        }}
        self.assertEqual(apply_baseline.apply_baseline(cfg, profile="silent2"), [])
        self.assertEqual(cfg["profiles"]["silent2"]["cpu_fan_table"], custom)
        self.assertEqual(len(apply_baseline.apply_baseline(
            cfg, force=True, profile="silent2")), 1)
        self.assertEqual(cfg["profiles"]["silent2"]["cpu_fan_table"],
                         SILENT_CPU_FAN_TABLE)
        self.assertEqual(cfg["profiles"]["Silent"]["cpu_fan_table"],
                         SILENT_CPU_FAN_TABLE)

    def test_factory_table_in_a_copied_profile_needs_no_force(self):
        legacy = [list(p) for p in apply_baseline.LEGACY_SILENT_CPU_TABLES[1]]
        cfg = {"profiles": {"silent2": {"cpu_fan_table": legacy}}}
        self.assertEqual(len(apply_baseline.apply_baseline(
            cfg, profile="silent2")), 1)
        self.assertEqual(cfg["profiles"]["silent2"]["cpu_fan_table"],
                         SILENT_CPU_FAN_TABLE)


class TargetResolutionTests(unittest.TestCase):
    """The tool must be able to aim at the profile the app actually runs;
    rewriting an inactive profile is the silent no-op that misled the
    2026-11-29 baseline run."""

    def test_active_resolves_to_the_running_profile(self):
        cfg = {"active_profile_name": "silent2", "profiles": {}}
        self.assertEqual(apply_baseline.resolve_target(cfg, None), "silent2")

    def test_explicit_profile_wins(self):
        cfg = {"active_profile_name": "silent2", "profiles": {}}
        self.assertEqual(apply_baseline.resolve_target(cfg, "Silent"), "Silent")

    def test_no_active_profile_has_no_target(self):
        self.assertIsNone(apply_baseline.resolve_target({"profiles": {}}, None))

    def test_argv_defaults_to_the_shipped_silent_profile(self):
        self.assertEqual(apply_baseline._parse_args([]), (False, "Silent"))
        self.assertEqual(apply_baseline._parse_args(["--active"]), (False, None))
        self.assertEqual(
            apply_baseline._parse_args(["--force", "--profile", "silent2"]),
            (True, "silent2"))


if __name__ == "__main__":
    unittest.main()
