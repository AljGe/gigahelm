# -*- coding: utf-8 -*-
"""gpu-battery: disable the Optimus dGPU on battery so it costs 0 W.

Under Optimus with no MUX the dGPU has no display of its own, so its only
battery cost is the PCIe device itself: measured 11-17 W in P8, 30-33 W when
the P0 latch is active, done for as long as the device is enabled. Disabling
it takes the card off the bus entirely (0 W) and is proven reversible on this
platform (`Disable-PnpDevice` / `Enable-PnpDevice`, back as `Status: OK`).

Guard: a second desktop-attached display means a monitor is plugged into the
dGPU's outputs, so the device stays enabled. With the device disabled its
connectors cannot report a hot-plug, which is why `--gpu-on` exists: it forces
the enabled state once and leaves the keeper running.

Entry point: `Gigahelm.exe --gpu-battery` (early-exit path in main.py, behind
the elevation gate - device state changes need admin). Stop it by ending the
process; the state it leaves behind is "enabled" only if the loop was on AC.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import threading
import time
from typing import Callable, Optional

#: Poll interval of the power-source loop.
POLL_S: float = 2.0
#: Consecutive identical power-source samples before acting (the EC flaps).
DEBOUNCE_SAMPLES: int = 3
#: How long Enable-PnpDevice may take before the device counts as missing.
ENABLE_TIMEOUT_S: float = 15.0
#: How long the keeper gets to park the card at P8 before we log a warning.
P8_TIMEOUT_S: float = 60.0

#: Scheduled task that holds the idle CUDA context (see core/gpu_keeper.py).
KEEPER_TASK_NAME: str = "GpuKeeper"

_DISPLAY_CLASS_GUID: str = "{4d36e968-e325-11ce-bfc1-08002be10318}"
_NVIDIA_VENDOR: str = "VEN_10DE"
_CM_PROB_DISABLED: int = 22
_DISPLAY_DEVICE_ATTACHED_TO_DESKTOP: int = 0x00000001
_CREATE_NO_WINDOW: int = 0x08000000


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


class _DISPLAY_DEVICE(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("DeviceName", ctypes.c_wchar * 32),
        ("DeviceString", ctypes.c_wchar * 128),
        ("StateFlags", ctypes.c_ulong),
        ("DeviceID", ctypes.c_wchar * 128),
        ("DeviceKey", ctypes.c_wchar * 128),
    ]


def ac_online() -> bool:
    """True when the machine is on AC. Unknown (255) counts as AC on purpose:
    a wrong "battery" guess would disable the GPU in the middle of a session."""
    if os.name != "nt":
        return True
    status = _SYSTEM_POWER_STATUS()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return True
    except Exception:
        return True
    return status.ACLineStatus != 0


def external_displays_attached() -> int:
    """Desktop-attached displays beyond the internal panel, 0 when none.

    Adapter level is enough: the internal panel is one adapter, an HDMI/mini-DP
    monitor makes the dGPU adapter appear as a second one. A USB display also
    counts, which errs towards leaving the dGPU enabled.
    """
    if os.name != "nt":
        return 0
    total = 0
    index = 0
    try:
        while True:
            device = _DISPLAY_DEVICE()
            device.cb = ctypes.sizeof(device)
            if not ctypes.windll.user32.EnumDisplayDevicesW(None, index, ctypes.byref(device), 0):
                break
            if device.StateFlags & _DISPLAY_DEVICE_ATTACHED_TO_DESKTOP:
                total += 1
            index += 1
    except Exception:
        return 0
    return max(0, total - 1)


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("ClassGuid", _GUID),
        ("DevInst", ctypes.c_ulong),
        ("Reserved", ctypes.c_void_p),
    ]


_GUID_DEVCLASS_DISPLAY = _GUID(0x4d36E968, 0xE325, 0x11CE,
                               (ctypes.c_ubyte * 8)(0xBF, 0xC1, 0x08, 0x00,
                                                    0x2B, 0xE1, 0x03, 0x18))
_DIGCF_PRESENT = 0x00000002


def _display_devnodes() -> list:
    """[(instance_id, devinst)] for every present display device.

    SetupAPI rather than the registry: the class GUID is not readable from
    the PCI enum keys without elevation, and this is the same enumeration the
    Device Manager uses.
    """
    if os.name != "nt":
        return []
    try:
        setupapi = ctypes.windll.setupapi
        cfgmgr = ctypes.windll.cfgmgr32
        setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        setupapi.SetupDiGetClassDevsW.argtypes = [
            ctypes.POINTER(_GUID), ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_ulong]
        setupapi.SetupDiEnumDeviceInfo.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_SP_DEVINFO_DATA)]
        setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
        cfgmgr.CM_Get_Device_IDW.argtypes = [
            ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong]
        handle = setupapi.SetupDiGetClassDevsW(
            ctypes.byref(_GUID_DEVCLASS_DISPLAY), None, None, _DIGCF_PRESENT)
    except Exception:
        return []
    if not handle or handle == ctypes.c_void_p(-1).value:
        return []
    found = []
    try:
        index = 0
        while True:
            info = _SP_DEVINFO_DATA()
            info.cbSize = ctypes.sizeof(info)
            if not setupapi.SetupDiEnumDeviceInfo(handle, index, ctypes.byref(info)):
                break
            index += 1
            buffer = ctypes.create_unicode_buffer(256)
            if cfgmgr.CM_Get_Device_IDW(info.DevInst, buffer, 256, 0) == 0:
                found.append((buffer.value, info.DevInst))
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(handle)
    return found


def nvidia_instance_id() -> Optional[str]:
    """The dGPU's device instance id, or None when there is no NVIDIA display
    device. Found by enumeration so no model-specific id is hard-coded."""
    for instance_id, _devinst in _display_devnodes():
        if _NVIDIA_VENDOR in instance_id.upper():
            return instance_id
    return None


def _devinst_of(instance_id: str) -> Optional[int]:
    try:
        cfgmgr = ctypes.windll.cfgmgr32
        cfgmgr.CM_Locate_DevNodeW.argtypes = [ctypes.POINTER(ctypes.c_ulong),
                                              ctypes.c_wchar_p, ctypes.c_ulong]
        cfgmgr.CM_Locate_DevNodeW.restype = ctypes.c_ulong
        devinst = ctypes.c_ulong()
        if cfgmgr.CM_Locate_DevNodeW(ctypes.byref(devinst), instance_id, 0) != 0:
            return None
        return int(devinst.value)
    except Exception:
        return None


def device_enabled(instance_id: Optional[str]) -> Optional[bool]:
    """True when the device is started, False when disabled, None when unknown.

    Asks the PnP manager directly: a disabled devnode reports
    CM_PROB_DISABLED, which is exactly what pnputil leaves behind.
    """
    if os.name != "nt" or not instance_id:
        return None
    try:
        cfgmgr = ctypes.windll.cfgmgr32
        cfgmgr.CM_Get_DevNode_Status.argtypes = [ctypes.POINTER(ctypes.c_ulong),
                                                 ctypes.POINTER(ctypes.c_ulong),
                                                 ctypes.c_ulong, ctypes.c_ulong]
        cfgmgr.CM_Get_DevNode_Status.restype = ctypes.c_ulong
        devinst = _devinst_of(instance_id)
        if devinst is None:
            return None
        status = ctypes.c_ulong()
        problem = ctypes.c_ulong()
        if cfgmgr.CM_Get_DevNode_Status(ctypes.byref(status), ctypes.byref(problem),
                                        devinst, 0) != 0:
            return None
        return problem.value != _CM_PROB_DISABLED
    except Exception:
        return None


def _run(command) -> tuple:
    try:
        proc = subprocess.run(command, capture_output=True, text=True,
                              creationflags=_CREATE_NO_WINDOW)
    except OSError as error:
        return 1, str(error)
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def set_device_enabled(instance_id: str, enabled: bool) -> bool:
    """Disable/enable the device through pnputil; verified by read-back."""
    action = "/enable-device" if enabled else "/disable-device"
    _run(["pnputil", action, instance_id])
    deadline = time.monotonic() + ENABLE_TIMEOUT_S
    while True:
        state = device_enabled(instance_id)
        if state is enabled:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def stop_keeper() -> None:
    """End the GpuKeeper task; a missing task is not an error."""
    _run(["schtasks", "/end", "/tn", KEEPER_TASK_NAME])


def start_keeper() -> bool:
    code, _ = _run(["schtasks", "/run", "/tn", KEEPER_TASK_NAME])
    return code == 0


def current_pstate() -> Optional[int]:
    """NVML p-state number (8 = P8), None when NVML cannot answer."""
    try:
        import pynvml
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        return int(pynvml.nvmlDeviceGetPerformanceState(handle))
    except Exception:
        return None


def plan_action(power_online: bool, external_displays: int, enabled: bool) -> str:
    """'enable', 'disable' or 'none' for the current (AC, displays, state)."""
    want_enabled = power_online or external_displays > 0
    if want_enabled and not enabled:
        return "enable"
    if not want_enabled and enabled:
        return "disable"
    return "none"


def apply_state(want_enabled: bool, instance_id: str,
                log: Callable[[str], None] = print) -> bool:
    """Drive the device and the keeper to `want_enabled`, verifying the result.

    Ordering matters: the keeper must not be started before the device is back
    (it creates its CUDA context once and never retries a missing device), and
    it must be stopped before the device goes away.
    """
    if not want_enabled:
        stop_keeper()
        if set_device_enabled(instance_id, False):
            log("gpu-battery: dGPU disabled (0 W)")
            return True
        log("gpu-battery: could not disable the dGPU")
        return False

    if not set_device_enabled(instance_id, True):
        log("gpu-battery: could not enable the dGPU")
        return False
    start_keeper()
    deadline = time.monotonic() + P8_TIMEOUT_S
    while time.monotonic() < deadline:
        if current_pstate() == 8:
            log("gpu-battery: dGPU enabled, parked at P8")
            return True
        time.sleep(5.0)
    start_keeper()      # a keeper started too early never creates a context
    time.sleep(10.0)
    state = current_pstate()
    if state == 8:
        log("gpu-battery: dGPU enabled, parked at P8 after keeper restart")
        return True
    log(f"gpu-battery: dGPU enabled but not at P8 (state={state})")
    return False


def run_battery_mode(stop_event: Optional[threading.Event] = None,
                     poll_s: float = POLL_S,
                     log: Callable[[str], None] = print) -> int:
    """Console entry for `--gpu-battery`: follow the power source forever.

    Returns 0 on a clean stop, 1 when there is no NVIDIA display device to
    manage (a plain Intel machine keeps the task harmless).
    """
    instance_id = nvidia_instance_id()
    if instance_id is None:
        log("gpu-battery: no NVIDIA display device, nothing to manage")
        return 0

    log(f"gpu-battery: following the power source for {instance_id}")
    stable: Optional[bool] = None
    pending: Optional[bool] = None
    streak = 0

    while True:
        if stop_event is not None and stop_event.is_set():
            return 0
        power = ac_online()
        if power != pending:
            pending = power
            streak = 1
        else:
            streak += 1
        if streak >= DEBOUNCE_SAMPLES and stable is not pending:
            stable = pending
            enabled = device_enabled(instance_id)
            if enabled is None:
                log("gpu-battery: device state unreadable, skipping")
            else:
                action = plan_action(stable, external_displays_attached(), enabled)
                if action == "enable":
                    apply_state(True, instance_id, log=log)
                elif action == "disable":
                    apply_state(False, instance_id, log=log)
        if stop_event is None:
            time.sleep(poll_s)
        elif stop_event.wait(poll_s):
            return 0


def run_force_on(log: Callable[[str], None] = print) -> int:
    """Console entry for `--gpu-on`: re-enable the dGPU and start the keeper."""
    instance_id = nvidia_instance_id()
    if instance_id is None:
        log("gpu-on: no NVIDIA display device")
        return 1
    return 0 if apply_state(True, instance_id, log=log) else 1
