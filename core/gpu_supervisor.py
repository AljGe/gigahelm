# -*- coding: utf-8 -*-
"""Keep the dGPU out of its zero-client P0 latch by supervising the keeper.

Background (see README, *GPU idle helper*): on NVIDIA 621.x with no client
holding the card, an Optimus dGPU with no attached display never demotes - it
latches P0 at ~32 W and +3-5 degC. `Gigahelm --gpu-keeper` holds one idle CUDA
context to keep it at P8 (~12 W). If that process dies, the latch returns
within ~3 s and nothing brings the process back: Task Scheduler's
"restart on failure" did not fire on the reference machine (measured
2026-11-30: killed keeper, task stayed `Ready` for 3 minutes with
`RestartCount 999`), so the supervisor has to live in the app that owns the
feature.

The supervisor watches the *symptom*, not the process, which also covers the
"keeper alive but its context was never created" case the README warns about:
P0/P3 with no VRAM in use and no compute or graphics client is the latch, and
in that state the keeper is by definition not doing its job. A real workload
(game, training run) is excluded by the VRAM/client test, so the supervisor
never fights one.

Pure decision logic lives in :func:`latch_present` and
:class:`GpuKeeperSupervisor`; the NVML and schtasks I/O is injected, so tests
never touch a driver or the task database.
"""
from __future__ import annotations

import subprocess
import time
from typing import Any, Callable, Dict, Mapping, Optional

#: P-states that mean "the card is awake and paying" - P8 is the idle state.
LATCH_PSTATES = ("P0", "P3")
#: VRAM is NOT a usable discriminator on the reference machine: NVML reports
#: ~209 MiB `used` with no client at all while `nvidia-smi` prints 0 MiB, and
#: the keeper's own context is ~141 MiB - i.e. both numbers sit in the same
#: noise band. The client lists are authoritative; keep the field for logging.
DEFAULT_COOLDOWN_S = 120.0
KEEPER_TASK_NAME = "GpuKeeper"
#: schtasks.exe is a console-subsystem child of this windowed (GUI-subsystem)
#: process: without CREATE_NO_WINDOW every spawn flashes a conhost window.
_CREATE_NO_WINDOW: int = 0x08000000

LogFn = Callable[[str], None]
ReaderFn = Callable[[], Optional[Mapping[str, Any]]]
StarterFn = Callable[[], bool]
TaskStateFn = Callable[[], str]


def latch_present(sample: Optional[Mapping[str, Any]]) -> bool:
    """True when the sample matches the zero-client latch signature.

    P0/P3 with no compute *and* no graphics client. P-state alone would fire
    during a game (which legitimately sits at P0), and VRAM alone is unusable:
    the reference card reports ~209 MiB used with nothing attached.
    """
    if not sample:
        return False
    pstate = str(sample.get("pstate") or "").upper()
    if pstate not in LATCH_PSTATES:
        return False
    return not sample.get("clients")


class GpuKeeperSupervisor:
    """Restart the keeper task when the dGPU latches with no client."""

    def __init__(
        self,
        read_gpu: ReaderFn,
        start_task: StarterFn,
        task_state: TaskStateFn,
        log: Optional[LogFn] = None,
        clock: Callable[[], float] = time.monotonic,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
    ) -> None:
        self._read_gpu = read_gpu
        self._start_task = start_task
        self._task_state = task_state
        self._log = log or (lambda _msg: None)
        self._clock = clock
        self._cooldown_s = max(0.0, float(cooldown_s))
        self._last_attempt: Optional[float] = None
        self._restarts = 0

    @property
    def restarts(self) -> int:
        return self._restarts

    def check(self) -> str:
        """One supervision pass. Returns a short outcome tag."""
        state = self._task_state()
        if state != "enabled":
            # Missing or disabled = someone does not want the keeper here
            # (gpu-battery mode, or a deliberate opt-out). Never fight that.
            return f"skip:{state}"
        sample = self._read_gpu()
        if not latch_present(sample):
            return "ok"
        now = self._clock()
        if self._last_attempt is not None and now - self._last_attempt < self._cooldown_s:
            return "cooldown"
        self._last_attempt = now
        started = self._start_task()
        if started:
            self._restarts += 1
            self._log(
                f"GPU keeper restart #{self._restarts}: dGPU latched "
                f"{sample.get('pstate')} {sample.get('vram_mb')} MiB, no client")
            return "restarted"
        self._log(f"GPU keeper restart failed: dGPU latched {sample.get('pstate')}")
        return "start_failed"


# --------------------------------------------------------------------- I/O ---
def read_gpu_nvml(index: int = 0) -> Optional[Dict[str, Any]]:
    """One NVML snapshot, or ``None`` when the driver/card is unavailable."""
    try:
        import pynvml as nvml
        nvml.nvmlInit()
        handle = nvml.nvmlDeviceGetHandleByIndex(index)
        pstate = f"P{nvml.nvmlDeviceGetPerformanceState(handle)}"
        vram = nvml.nvmlDeviceGetMemoryInfo(handle).used // (1024 * 1024)
        clients = 0
        for getter in (nvml.nvmlDeviceGetComputeRunningProcesses,
                       nvml.nvmlDeviceGetGraphicsRunningProcesses):
            try:
                clients += len(getter(handle))
            except Exception:  # older drivers / no permission
                continue
        return {"pstate": pstate, "vram_mb": int(vram), "clients": int(clients)}
    except Exception:
        return None


def keeper_task_state(task_name: str = KEEPER_TASK_NAME) -> str:
    """'enabled' | 'disabled' | 'missing' - from schtasks, no elevation needed."""
    try:
        result = subprocess.run(["schtasks", "/query", "/tn", task_name, "/xml"],
                                capture_output=True, timeout=10,
                                creationflags=_CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return "missing"
    if result.returncode != 0:
        return "missing"
    xml = result.stdout.decode("utf-16", errors="ignore") or ""
    if not xml:
        xml = result.stdout.decode("utf-8", errors="ignore")
    if "<Enabled>false</Enabled>" in xml or "<Enabled>False</Enabled>" in xml:
        return "disabled"
    return "enabled"


def start_keeper_task(task_name: str = KEEPER_TASK_NAME) -> bool:
    try:
        result = subprocess.run(["schtasks", "/run", "/tn", task_name],
                                capture_output=True, timeout=15,
                                creationflags=_CREATE_NO_WINDOW)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
