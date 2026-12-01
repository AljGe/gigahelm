# -*- coding: utf-8 -*-
"""Drive health from the Windows storage stack.

The app trusts the same verdict Windows shows in Storage settings and only
adds the NVMe wear/temperature detail when the process can read it.

Read tiers
----------
1. Unelevated: ``MSFT_PhysicalDisk`` (the class behind ``Get-PhysicalDisk``)
   for ``FriendlyName``, ``MediaType``, ``Size`` and ``HealthStatus``.  That
   status folds the NVMe critical-warning bits, the spare-block reserve and
   media errors into Healthy / Warning / Unhealthy / Unknown.
2. Elevated: ``MSFT_StorageReliabilityCounter`` for ``Wear`` (= NVMe
   "Percentage Used"), ``Temperature`` and the uncorrected error counters.
   The class is ACL-restricted - an unelevated query answers "Access to a
   CIM resource was not available to the client." - so those drives keep
   their tier-1 health and carry ``error="reliability_unavailable"`` instead
   of wear/temperature.

Neither tier raises.  A drive list that cannot be read at all comes back as
``[]``; the caller must treat that as "no information", never as "healthy".

Public API
----------
``read_drives(probe=None, reliability_probe=None) -> list[dict]``
    One normalized dict per physical drive (keys: ``name``, ``media_type``,
    ``size_bytes``, ``health``, ``wear_percent``, ``temperature_c``,
    ``uncorrected_errors``, ``error``).  Injected probes replace the Windows
    reads for tests.
``SsdHealthSampler(probe=None, reliability_probe=None, clock=None,
interval_s=None)``
    Cadence and warning policy.  ``sample()`` is the single entry point: it
    returns ``None`` until the interval elapses, otherwise an
    ``SsdHealthSample(drives, warning)``.  The wiring pushes ``drives`` into
    ``SystemStrip.set_drives`` and, when ``warning`` is set, surfaces it once
    (``MainWindow._show_cli_notification("stat_ssd_caption", warning,
    critical=True)``).

The module imports without PySide6 and starts no COM apartment until a
default probe actually runs, so it is safe to import from tests and from the
GUI process alike.  Both probes are COM round-trips: call ``sample()`` off
the GUI thread (the app's WMI worker owns its own MTA), never in a paint or
sensor slot.
"""

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from config.settings import SSD_HEALTH_POLL_INTERVAL_S

# ------------------------------------------------------------------ states ---
HEALTH_HEALTHY = "Healthy"
HEALTH_WARNING = "Warning"
HEALTH_UNHEALTHY = "Unhealthy"
HEALTH_UNKNOWN = "Unknown"
HEALTH_STATES = (HEALTH_HEALTHY, HEALTH_WARNING, HEALTH_UNHEALTHY, HEALTH_UNKNOWN)

# MSFT_PhysicalDisk.HealthStatus (Windows Storage Management API enum).
_HEALTH_BY_CODE = {
    0: HEALTH_HEALTHY,
    1: HEALTH_WARNING,
    2: HEALTH_UNHEALTHY,
    5: HEALTH_UNKNOWN,
}

# MSFT_PhysicalDisk.MediaType.
_MEDIA_TYPE_BY_CODE = {0: "Unknown", 3: "HDD", 4: "SSD", 5: "SCM"}

# The one non-fatal problem the merged record reports: tier 2 was denied or
# unavailable, so wear/temperature are None while health still stands.
ERROR_RELIABILITY_UNAVAILABLE = "reliability_unavailable"

STORAGE_NAMESPACE = r"root\Microsoft\Windows\Storage"

# A running drive never reads 0 degC and NVMe uses 0/0xFF as "no sensor", so
# anything outside this window is treated as "not reported" rather than data.
_MIN_PLAUSIBLE_TEMP_C = 1
_MAX_PLAUSIBLE_TEMP_C = 100

Probe = Callable[[], Optional[Iterable[Mapping[str, Any]]]]


# --------------------------------------------------------------- coercion ---
def _coerce_int(value: Any) -> Optional[int]:
    """Best-effort int, ``None`` for anything that is not a number."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_health(value: Any) -> str:
    """Map the Windows enum or an already-mapped string onto our vocabulary."""
    if isinstance(value, str):
        lowered = value.strip().lower()
        for state in HEALTH_STATES:
            if lowered == state.lower():
                return state
        return HEALTH_UNKNOWN
    code = _coerce_int(value)
    if code is None:
        return HEALTH_UNKNOWN
    return _HEALTH_BY_CODE.get(code, HEALTH_UNKNOWN)


def _normalize_media_type(value: Any) -> str:
    if isinstance(value, str):
        text = value.strip()
        return text or "Unknown"
    code = _coerce_int(value)
    if code is None:
        return "Unknown"
    return _MEDIA_TYPE_BY_CODE.get(code, "Unknown")


def _optional_wear_percent(value: Any) -> Optional[int]:
    """NVMe "Percentage Used"; over 100 is real (an over-worn drive), so only
    negatives and non-numbers become ``None``."""
    number = _coerce_int(value)
    if number is None or number < 0:
        return None
    return number


def _optional_temperature_c(value: Any) -> Optional[int]:
    number = _coerce_int(value)
    if number is None:
        return None
    if not _MIN_PLAUSIBLE_TEMP_C <= number <= _MAX_PLAUSIBLE_TEMP_C:
        return None
    return number


def _sum_optional_counts(*values: Any) -> Optional[int]:
    """Sum the counters a controller actually reported; ``None`` if it
    reported none of them (the reference NVMe drives expose no error
    counters through Windows - see TODO.md)."""
    numbers = [_coerce_int(value) for value in values]
    present = [max(0, number) for number in numbers if number is not None]
    if not present:
        return None
    return sum(present)


# ------------------------------------------------------------------ probes ---
def _open_storage_namespace():
    """Open the storage CIM namespace for the *current* thread.

    ``wmi`` needs ``pythoncom.CoInitialize`` per thread (the app's EC worker
    lives in its own MTA), and the GUI thread is already initialized by Qt -
    a second CoInitialize just bumps the per-thread count.
    """
    import pythoncom  # pywin32, shipped with the app (Gigahelm.spec hiddenimports)
    import wmi

    try:
        pythoncom.CoInitialize()
    except Exception:
        # Already initialized in an incompatible apartment: let the query
        # report the real problem instead of guessing here.
        pass
    return wmi.WMI(namespace=STORAGE_NAMESPACE)


def _probe_physical_disks() -> List[Dict[str, Any]]:
    """Tier 1: the unelevated disk list (same source as ``Get-PhysicalDisk``)."""
    namespace = _open_storage_namespace()
    rows: List[Dict[str, Any]] = []
    for disk in namespace.MSFT_PhysicalDisk():
        rows.append({
            "device_id": str(disk.DeviceId),
            "name": str(disk.FriendlyName or ""),
            "media_type": disk.MediaType,
            "size_bytes": disk.Size,
            "health": disk.HealthStatus,
        })
    return rows


def _probe_reliability_counters() -> List[Dict[str, Any]]:
    """Tier 2: wear/temperature/error counters (administrators only)."""
    namespace = _open_storage_namespace()
    rows: List[Dict[str, Any]] = []
    for counter in namespace.MSFT_StorageReliabilityCounter():
        rows.append({
            "device_id": str(counter.DeviceId),
            "wear_percent": counter.Wear,
            "temperature_c": counter.Temperature,
            "read_errors_uncorrected": counter.ReadErrorsUncorrected,
            "write_errors_uncorrected": counter.WriteErrorsUncorrected,
        })
    return rows


# ------------------------------------------------------------------- merge ---
def _call_probe(probe: Probe) -> Optional[List[Mapping[str, Any]]]:
    """Run a probe; ``None`` means "this tier produced no information".

    A raising probe (access denied, COM failure, no Windows) degrades to
    ``None`` instead of propagating: health reads must never take the app
    down, and the daily cadence means a retry tomorrow is enough.
    """
    try:
        rows = probe()
    except Exception:
        return None
    if rows is None:
        return None
    try:
        return [row for row in rows if isinstance(row, Mapping)]
    except TypeError:
        return None


def _index_counters(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Mapping[str, Any]]:
    index: Dict[str, Mapping[str, Any]] = {}
    for row in rows:
        device_id = str(row.get("device_id", "") or "")
        if device_id:
            index[device_id] = row
    return index


def _normalize_drive(
    raw: Mapping[str, Any],
    counter: Optional[Mapping[str, Any]],
    reliability_error: Optional[str],
) -> Dict[str, Any]:
    counter = counter or {}
    return {
        "name": str(raw.get("name") or ""),
        "media_type": _normalize_media_type(raw.get("media_type")),
        "size_bytes": _coerce_int(raw.get("size_bytes")) or 0,
        "health": _normalize_health(raw.get("health")),
        "wear_percent": _optional_wear_percent(counter.get("wear_percent")),
        "temperature_c": _optional_temperature_c(counter.get("temperature_c")),
        "uncorrected_errors": _sum_optional_counts(
            counter.get("read_errors_uncorrected"),
            counter.get("write_errors_uncorrected"),
        ),
        "error": reliability_error,
    }


def read_drives(
    probe: Optional[Probe] = None,
    reliability_probe: Optional[Probe] = None,
) -> List[Dict[str, Any]]:
    """Return one normalized health record per physical drive.

    ``probe`` replaces tier 1 (raw dicts with ``device_id``, ``name``,
    ``media_type``, ``size_bytes``, ``health``); ``reliability_probe``
    replaces tier 2 (``device_id``, ``wear_percent``, ``temperature_c``,
    ``read_errors_uncorrected``, ``write_errors_uncorrected``).  Both may
    raise or return ``None`` to simulate an unavailable tier.

    Never raises: a failed disk list is ``[]``.
    """
    raw_disks = _call_probe(probe or _probe_physical_disks)
    if not raw_disks:
        return []

    raw_counters = _call_probe(reliability_probe or _probe_reliability_counters)
    reliability_error = None if raw_counters is not None else ERROR_RELIABILITY_UNAVAILABLE
    counters = _index_counters(raw_counters or [])

    drives: List[Dict[str, Any]] = []
    for raw in raw_disks:
        try:
            drives.append(_normalize_drive(
                raw, counters.get(str(raw.get("device_id", ""))), reliability_error,
            ))
        except Exception:
            # One malformed row must not cost the other drives their health.
            continue
    return drives


# ----------------------------------------------------------------- sampler ---
@dataclass(frozen=True)
class SsdHealthSample:
    """One completed reading plus the one-shot degradation warning."""

    drives: List[Dict[str, Any]] = field(default_factory=list)
    warning: Optional[str] = None


class SsdHealthSampler:
    """Decide *when* to read the drives and *whether* a warning is due.

    The wiring owns the timer.  Call :meth:`sample` from a worker thread:

    * ``None`` - nothing was due; keep whatever the card already shows.
    * ``SsdHealthSample`` - feed ``drives`` to ``SystemStrip.set_drives``; if
      ``warning`` is set, surface it once (tray toast + WARN log line).

    Warning policy: a drive that *was observed Healthy earlier* and now reads
    Warning/Unhealthy/Unknown yields one warning; the next sample already saw
    the bad state, so it stays quiet until the drive recovers (Healthy) and
    degrades again.  The first sample only establishes the baseline - a drive
    that ships unwell must not toast on every app launch - and a failed read
    (``[]``) neither warns nor forgets the previous states.

    ``clock`` (monotonic seconds) and both probes are injectable, so tests
    never touch COM, a disk, or the wall clock.
    """

    def __init__(
        self,
        probe: Optional[Probe] = None,
        reliability_probe: Optional[Probe] = None,
        clock: Optional[Callable[[], float]] = None,
        interval_s: Optional[float] = None,
    ) -> None:
        self._probe = probe
        self._reliability_probe = reliability_probe
        self._clock = clock or time.monotonic
        self._interval_s = (
            SSD_HEALTH_POLL_INTERVAL_S if interval_s is None else max(0.0, float(interval_s))
        )
        self._last_sample_at: Optional[float] = None
        self._drives: List[Dict[str, Any]] = []
        self._health_by_name: Dict[str, str] = {}

    def sample(self, force: bool = False) -> Optional[SsdHealthSample]:
        """Read the drives if the interval elapsed (or ``force``), else ``None``."""
        now = self._clock()
        if not force and self._last_sample_at is not None:
            elapsed = now - self._last_sample_at
            # A clock that moved backwards must not stall the sampler.
            if 0 <= elapsed < self._interval_s:
                return None
        self._last_sample_at = now

        drives = read_drives(self._probe, self._reliability_probe)
        warning = self._track_transitions(drives)
        self._drives = drives
        return SsdHealthSample(drives=[dict(drive) for drive in drives], warning=warning)

    def get_drives(self) -> List[Dict[str, Any]]:
        """Last snapshot as copies (empty before the first reading)."""
        return [dict(drive) for drive in self._drives]

    def _track_transitions(self, drives: Sequence[Dict[str, Any]]) -> Optional[str]:
        if not drives:
            # No reading is not a healthy reading: keep the remembered states
            # so a transient failure neither warns nor hides a later change.
            return None

        previous = self._health_by_name
        current: Dict[str, str] = {}
        degraded: List[str] = []
        for drive in drives:
            name = drive.get("name") or "?"
            health = drive.get("health") or HEALTH_UNKNOWN
            current[name] = health
            if health != HEALTH_HEALTHY and previous.get(name) == HEALTH_HEALTHY:
                degraded.append(f"{name}: {health}")
        self._health_by_name = current
        if not degraded:
            return None
        return "; ".join(degraded)
