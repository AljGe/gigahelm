# -*- coding: utf-8 -*-
"""gpu-keeper: hold one idle CUDA context so the dGPU parks at P8.

Workaround for the NVIDIA 621.x zero-client latch on this platform (Optimus,
no display attached to the dGPU). Measured on the AORUS 15P YD, 2026-11-30:

* with no GPU client at all the card sits at P0 / 1545 MHz / 7001 MHz, ~32 W,
  at 0 % utilisation and 0 MiB VRAM, and never demotes;
* a live but completely idle client (a CUDA context, no work) keeps it at
  P8 / 210 MHz / 405 MHz, ~12.5 W for as long as the client lives;
* the card snaps back to P0 within ~3 s of the last client exiting;
* a 20 s sustained load walks it down P0 -> P3 -> P5 -> P8, but again only
  while that client lives.

So the only user-space way to reach the idle state is to keep a client alive.
`nvidia-smi` / NVML are not clients and do not count.

Smart behaviour: the keeper is only useful while *nobody else* wants the GPU,
so it watches NVML's process lists every SMART_POLL_S and
* releases its context as soon as any other process holds a GPU context
  (model loading, training, a game - no VRAM is stolen during real work),
* re-creates it once that list is empty again (the moment the latch would
  otherwise latch P0).
NVML reads create no context and do not disturb the P8 state; if pynvml is
unavailable the keeper degrades to always-hold.

Deliberate trade-off, do not flip it without re-measuring:
* the card stays powered (D0) while the keeper holds, so D3cold is
  impossible. That is fine on AC and only acceptable on DC if the platform
  refuses D3cold there anyway (it does on this machine).
* ~140 MiB VRAM while holding, no CPU.
* a driver restart (`nvidia-smi -r`), a TDR or a driver install invalidates
  the context; it is detected on the next poll and re-created.

Entry point: `Gigahelm.exe --gpu-keeper` (early-exit path in main.py, before
Qt and before the elevation gate - a CUDA context needs no admin rights).
Stop it by terminating the process; the context dies with it.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from typing import Any, Optional, Set

#: Poll interval once a context is held / while yielded.
SMART_POLL_S: float = 10.0

_driver: Optional[Any] = None
_context: Optional[ctypes.c_void_p] = None


def _load_driver() -> Any:
    """Load nvcuda.dll and pin the signatures we use. Cached after success."""
    global _driver
    if _driver is not None:
        return _driver
    if os.name != "nt":
        raise RuntimeError("gpu-keeper needs Windows and the NVIDIA driver")
    dll = ctypes.WinDLL("nvcuda.dll")  # OSError when no driver is installed
    dll.cuInit.argtypes = [ctypes.c_uint]
    dll.cuInit.restype = ctypes.c_int
    dll.cuDeviceGet.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_int]
    dll.cuDeviceGet.restype = ctypes.c_int
    dll.cuCtxCreate_v2.argtypes = [ctypes.POINTER(ctypes.c_void_p),
                                   ctypes.c_uint, ctypes.c_int]
    dll.cuCtxCreate_v2.restype = ctypes.c_int
    dll.cuCtxDestroy_v2.argtypes = [ctypes.c_void_p]
    dll.cuCtxDestroy_v2.restype = ctypes.c_int
    dll.cuCtxSynchronize.argtypes = []
    dll.cuCtxSynchronize.restype = ctypes.c_int
    _driver = dll
    return dll


def create_context() -> ctypes.c_void_p:
    """cuInit + cuDeviceGet(0) + cuCtxCreate_v2. Raises RuntimeError on failure."""
    dll = _load_driver()
    rc = dll.cuInit(0)
    if rc != 0:
        raise RuntimeError(f"cuInit failed: {rc}")
    device = ctypes.c_int(0)
    rc = dll.cuDeviceGet(ctypes.byref(device), 0)
    if rc != 0:
        raise RuntimeError(f"cuDeviceGet failed: {rc}")
    context = ctypes.c_void_p()
    rc = dll.cuCtxCreate_v2(ctypes.byref(context), 0, device.value)
    if rc != 0:
        raise RuntimeError(f"cuCtxCreate failed: {rc}")
    return context


def context_alive() -> bool:
    """True while the held context still answers. A driver restart
    (`nvidia-smi -r`), a TDR or a driver install invalidates it."""
    return _load_driver().cuCtxSynchronize() == 0


def ensure_context() -> None:
    """(Re)create the context when it is missing or was killed."""
    global _context
    if _context is not None and context_alive():
        return
    _context = None                      # a dead handle must not be reused
    _context = create_context()


def release_context() -> None:
    """Drop the context so the GPU is nobody's client but ours-is-gone."""
    global _context
    if _context is None:
        return
    try:
        _load_driver().cuCtxDestroy_v2(_context)
    except Exception:
        pass
    _context = None


def other_client_pids() -> Optional[Set[int]]:
    """PIDs (other than ours) holding a GPU context, or None when NVML cannot
    tell us - callers then keep holding rather than guess."""
    try:
        import pynvml  # bundled with the app; absent in script-mode tests
    except Exception:
        return None
    try:
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
    except Exception:
        return None
    pids: Set[int] = set()
    for name in ("nvmlDeviceGetComputeRunningProcesses",
                 "nvmlDeviceGetGraphicsRunningProcesses"):
        getter = getattr(pynvml, name, None)
        if getter is None:
            continue
        try:
            processes = getter(handle)
        except Exception:
            continue
        pids.update(proc.pid for proc in processes)
    pids.discard(os.getpid())
    return pids


def hold_forever(stop_event: Optional[threading.Event] = None,
                 poll_s: float = SMART_POLL_S) -> int:
    """Keep the dGPU parked at P8 whenever no other client holds the card.

    Returns 0 on a clean stop, 1 when no context can be created at all (the
    logon task then shows a failed run instead of silently leaving the card
    latched at P0). A context lost later - driver restart, TDR, install - or
    a temporary NVML failure never ends the process; both are retried.
    """
    try:
        ensure_context()
    except Exception as error:
        print(f"gpu-keeper: {error}", flush=True)
        return 1
    while True:
        if stop_event is None:
            time.sleep(poll_s)
        elif stop_event.wait(poll_s):
            release_context()
            return 0
        others = other_client_pids()
        if others:
            release_context()
            continue
        try:
            ensure_context()
        except Exception as error:
            print(f"gpu-keeper: re-establish failed: {error}", flush=True)


def run_gpu_keeper(stop_event: Optional[threading.Event] = None) -> int:
    """Console entry for `--gpu-keeper`: hold until killed, exit code 0/1."""
    return hold_forever(stop_event=stop_event)
