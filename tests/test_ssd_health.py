# -*- coding: utf-8 -*-
"""Drive health reads and sampler policy: no hardware, no Qt, no wall clock.

Both read tiers and the clock are injected, so every case is deterministic:
the suite never enumerates a real disk, opens a COM resource or waits.
"""

import os
import subprocess
import sys
import unittest

from core.ssd_health import (
    ERROR_RELIABILITY_UNAVAILABLE, HEALTH_HEALTHY, HEALTH_UNHEALTHY, HEALTH_UNKNOWN,
    HEALTH_WARNING, SsdHealthSampler, read_drives,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INTERVAL = 60.0


class FakeClock:
    """Monotonic seconds under test control."""

    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _disk(name="ESR", health=HEALTH_HEALTHY, device_id="0", media_type=4,
          size_bytes=1_000_000):
    return {
        "device_id": device_id,
        "name": name,
        "media_type": media_type,
        "size_bytes": size_bytes,
        "health": health,
    }


def _counter(device_id="0", wear=0, temperature=35, read_uncorrected=0,
             write_uncorrected=0):
    return {
        "device_id": device_id,
        "wear_percent": wear,
        "temperature_c": temperature,
        "read_errors_uncorrected": read_uncorrected,
        "write_errors_uncorrected": write_uncorrected,
    }


def _boom():
    raise PermissionError("Access to a CIM resource was not available to the client.")


def _sampler(probe, reliability_probe=None, interval_s=INTERVAL):
    return SsdHealthSampler(
        probe=probe, reliability_probe=reliability_probe,
        clock=FakeClock(), interval_s=interval_s,
    )


# ------------------------------------------------------------- read tiers ---
def test_read_drives_merges_health_tier_and_counters():
    drives = read_drives(
        probe=lambda: [_disk("KIOXIA", HEALTH_WARNING, device_id="1")],
        reliability_probe=lambda: [_counter(device_id="1", wear=3, temperature=29)],
    )
    assert drives == [{
        "name": "KIOXIA",
        "media_type": "SSD",
        "size_bytes": 1_000_000,
        "health": "Warning",
        "wear_percent": 3,
        "temperature_c": 29,
        "uncorrected_errors": 0,
        "error": None,
    }]


def test_reliability_denied_keeps_health_and_blanks_wear_and_temperature():
    """Tier 2 is ACL-restricted: denial must cost the counters, not the health."""
    drives = read_drives(
        probe=lambda: [_disk("KIOXIA", HEALTH_WARNING, device_id="1")],
        reliability_probe=_boom,
    )
    assert len(drives) == 1
    assert drives[0]["health"] == HEALTH_WARNING
    assert drives[0]["wear_percent"] is None
    assert drives[0]["temperature_c"] is None
    assert drives[0]["error"] == ERROR_RELIABILITY_UNAVAILABLE


def test_reliability_probe_returning_none_also_degrades():
    drives = read_drives(
        probe=lambda: [_disk()],
        reliability_probe=lambda: None,
    )
    assert drives[0]["health"] == HEALTH_HEALTHY
    assert drives[0]["wear_percent"] is None
    assert drives[0]["error"] == ERROR_RELIABILITY_UNAVAILABLE


def test_counters_for_another_device_are_not_reused():
    drives = read_drives(
        probe=lambda: [_disk("ESR", device_id="0")],
        reliability_probe=lambda: [_counter(device_id="9", wear=40)],
    )
    assert drives[0]["wear_percent"] is None
    # Nothing failed - this drive simply reported no counters.
    assert drives[0]["error"] is None


def test_unreadable_disk_list_is_empty_not_an_exception():
    assert read_drives(probe=_boom) == []
    assert read_drives(probe=lambda: None) == []
    assert read_drives(probe=lambda: []) == []


def test_windows_status_codes_map_onto_the_vocabulary():
    def health_of(code):
        return read_drives(probe=lambda: [_disk(health=code)],
                           reliability_probe=lambda: [])[0]["health"]

    assert health_of(0) == HEALTH_HEALTHY
    assert health_of(1) == HEALTH_WARNING
    assert health_of(2) == HEALTH_UNHEALTHY
    assert health_of(5) == HEALTH_UNKNOWN
    assert health_of("warning") == HEALTH_WARNING
    assert health_of(99) == HEALTH_UNKNOWN
    assert health_of(None) == HEALTH_UNKNOWN


def test_zero_temperature_and_negative_wear_read_as_unreported():
    """A drive never runs at 0 degC and NVMe uses 0 as "no sensor"."""
    drives = read_drives(
        probe=lambda: [_disk(media_type=3, size_bytes=None)],
        reliability_probe=lambda: [_counter(wear=-1, temperature=0)],
    )
    assert drives[0]["media_type"] == "HDD"
    assert drives[0]["size_bytes"] == 0
    assert drives[0]["wear_percent"] is None
    assert drives[0]["temperature_c"] is None


def test_uncorrected_error_counters_are_summed_when_exposed():
    drives = read_drives(
        probe=lambda: [_disk()],
        reliability_probe=lambda: [_counter(read_uncorrected=2, write_uncorrected=3)],
    )
    assert drives[0]["uncorrected_errors"] == 5


# ---------------------------------------------------------- warning policy ---
def test_healthy_drive_never_warns():
    sampler = _sampler(
        probe=lambda: [_disk()],
        reliability_probe=lambda: [_counter()],
    )
    first = sampler.sample()
    assert first is not None and first.warning is None
    second = sampler.sample(force=True)
    assert second is not None and second.warning is None


def test_transition_to_warning_warns_once_with_fresh_data():
    health = {"value": HEALTH_HEALTHY}
    sampler = _sampler(
        probe=lambda: [_disk(health=health["value"])],
        reliability_probe=lambda: [_counter()],
    )
    assert sampler.sample().warning is None

    health["value"] = HEALTH_WARNING
    warned = sampler.sample(force=True)
    assert warned.warning == "ESR: Warning"
    # The warning rides along with the reading that caused it.
    assert warned.drives[0]["health"] == HEALTH_WARNING

    again = sampler.sample(force=True)
    assert again.warning is None


def test_first_sample_that_is_already_unhealthy_does_not_warn():
    """Pin: the first reading is a baseline, not a transition.

    A drive that is already Warning/Unhealthy when Gigahelm starts has a
    pre-existing condition; toasting it on every launch would train the user
    to dismiss the alert. Only a drive observed Healthy earlier warns, and
    the same rule re-arms after a recovery (see the next test).
    """
    sampler = _sampler(
        probe=lambda: [_disk(health=HEALTH_UNHEALTHY)],
        reliability_probe=_boom,
    )
    first = sampler.sample()
    assert first is not None and first.warning is None
    second = sampler.sample(force=True)
    assert second is not None and second.warning is None


def test_warning_rearms_after_the_drive_recovers():
    health = {"value": HEALTH_HEALTHY}
    sampler = _sampler(probe=lambda: [_disk(health=health["value"])])

    assert sampler.sample().warning is None
    health["value"] = HEALTH_UNHEALTHY
    assert sampler.sample(force=True).warning == "ESR: Unhealthy"
    health["value"] = HEALTH_HEALTHY
    assert sampler.sample(force=True).warning is None
    health["value"] = HEALTH_UNHEALTHY
    assert sampler.sample(force=True).warning == "ESR: Unhealthy"


def test_unknown_counts_as_leaving_healthy():
    """Pin: Windows "Unknown" is a lost verdict, not a healthy drive, so the
    transition out of Healthy warns - the operator sees it in the tray."""
    health = {"value": HEALTH_HEALTHY}
    sampler = _sampler(probe=lambda: [_disk(health=health["value"])])
    assert sampler.sample().warning is None
    health["value"] = HEALTH_UNKNOWN
    assert sampler.sample(force=True).warning == "ESR: Unknown"


def test_empty_reading_is_not_a_warning_and_not_a_forget():
    health = {"value": HEALTH_HEALTHY, "readable": True}

    def probe():
        if not health["readable"]:
            raise OSError("storage stack unavailable")
        return [_disk(health=health["value"])]

    sampler = _sampler(probe=probe)
    assert sampler.sample().warning is None

    health["readable"] = False
    failed = sampler.sample(force=True)
    assert failed is not None and failed.drives == [] and failed.warning is None

    # The baseline survived the failed read: a real degradation still warns.
    health["readable"] = True
    health["value"] = HEALTH_UNHEALTHY
    assert sampler.sample(force=True).warning == "ESR: Unhealthy"


def test_only_upgraded_drives_are_named_in_the_warning():
    states = {("ESR", "0"): HEALTH_HEALTHY, ("KIOXIA", "1"): HEALTH_HEALTHY}

    def probe():
        return [_disk(name, state, device_id=device_id)
                for (name, device_id), state in states.items()]

    sampler = _sampler(probe=probe)
    assert sampler.sample().warning is None

    states[("KIOXIA", "1")] = HEALTH_WARNING
    assert sampler.sample(force=True).warning == "KIOXIA: Warning"
    assert sampler.sample(force=True).warning is None


# --------------------------------------------------------------- cadence ---
def test_interval_gates_reads_and_force_bypasses_it():
    calls = {"n": 0}

    def probe():
        calls["n"] += 1
        return [_disk()]

    clock = FakeClock()
    sampler = SsdHealthSampler(probe=probe, clock=clock, interval_s=INTERVAL)

    assert sampler.sample() is not None
    assert sampler.sample() is None          # too early: no read, no sample
    assert calls["n"] == 1
    clock.advance(INTERVAL)
    assert sampler.sample() is not None
    assert calls["n"] == 2
    assert sampler.sample(force=True) is not None
    assert calls["n"] == 3


def test_backwards_clock_does_not_stall_the_sampler():
    clock = FakeClock()
    sampler = SsdHealthSampler(probe=lambda: [_disk()], clock=clock, interval_s=INTERVAL)
    assert sampler.sample() is not None
    clock.advance(-5_000)
    assert sampler.sample() is not None


def test_get_drives_returns_copies_of_the_last_snapshot():
    sampler = _sampler(probe=lambda: [_disk()], reliability_probe=lambda: [_counter()])
    sampler.sample()
    snapshot = sampler.get_drives()
    assert snapshot[0]["health"] == HEALTH_HEALTHY
    snapshot[0]["health"] = "tampered"
    assert sampler.get_drives()[0]["health"] == HEALTH_HEALTHY


# --------------------------------------------------------------- imports ---
def test_module_imports_without_pyside6():
    """The acceptance contract: core logic must not drag in Qt."""
    code = "import sys, core.ssd_health; assert 'PySide6' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, check=True)


# ------------------------------------------------------------- gate adapter ---
class SsdHealthTests(unittest.TestCase):
    """``unittest`` adapter for the plain functions above.

    The build gate is ``python -m unittest discover -s tests`` (tools/
    build_gfb.ps1) and unittest does not collect module-level functions, so
    every ``test_*`` callable is mirrored onto this TestCase.  pytest still
    collects the functions themselves; nothing is duplicated.
    """


for _name, _func in list(globals().items()):
    if _name.startswith("test_") and callable(_func):
        setattr(SsdHealthTests, _name, (lambda f: (lambda self: f()))(_func))


if __name__ == "__main__":
    unittest.main()
