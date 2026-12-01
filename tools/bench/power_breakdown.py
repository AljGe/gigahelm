# -*- coding: utf-8 -*-
"""Battery idle breakdown: where the watts actually go on DC.

Why: the reference machine idles at ~42 W on battery (capacity-delta over
10 min), and its 12 W dGPU at P8 is known - the other ~30 W is not. Windows'
DischargeRate under-reports by ~2x on this EC, so the only trustworthy total is
the RemainingCapacity delta over a long window. Everything else here is
attribution, not accounting:

  * per-process CPU-seconds   (Win32_PerfRawData_PerfProc_Process deltas)
  * dGPU power                (NVML, when the driver is up)
  * EC fan duty + CPU temp    (elevated only)
  * WSL / RAIL holders        (explicitly named - they also block idle sleep)

Run elevated for the EC and the full process list. Sampling never sleeps the
machine and never writes anything: read-only.

    python tools/bench/power_breakdown.py --minutes 12
    python tools/bench/power_breakdown.py --minutes 12 --wait-unplug 3600

The second form waits for the AC to be unplugged (the EC flaps, so 3
consecutive DC samples are required) before it starts measuring.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import statistics
import sys
import time
from ctypes import wintypes
from typing import Any, Dict, List, Optional

import pythoncom
import wmi

# Win32_PerfRawData_PerfProc_Process on this build exposes no cumulative
# UserModeTime/KernelModeTime, so CPU-seconds come from GetProcessTimes.
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD),
                ("dwHighDateTime", wintypes.DWORD)]


def _proc_cpu_100ns(pid: int) -> Optional[int]:
    handle = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        created, exited = _FILETIME(), _FILETIME()
        kernel, user = _FILETIME(), _FILETIME()
        ok = _k32.GetProcessTimes(handle, ctypes.byref(created),
                                  ctypes.byref(exited), ctypes.byref(kernel),
                                  ctypes.byref(user))
        if not ok:
            return None
        pair = ((kernel.dwHighDateTime << 32) | kernel.dwLowDateTime,
                (user.dwHighDateTime << 32) | user.dwLowDateTime)
        return pair[0] + pair[1]
    finally:
        _k32.CloseHandle(handle)

POWER_HOLDERS = ("omp-real", "msrdc", "vmmem", "vmwp")


def _open_wmi() -> "wmi.WMI":
    pythoncom.CoInitialize()
    return wmi.WMI()


def _open_wmi_root() -> "wmi.WMI":
    """BatteryStatus / GB_WMIACPI_Get live in root\\WMI, not CIMV2."""
    pythoncom.CoInitialize()
    return wmi.WMI(namespace=r"root\WMI")


def _battery(root: "wmi.WMI", cimv2: "wmi.WMI") -> Dict[str, Any]:
    try:
        status = root.BatteryStatus()[0]
        try:
            percent = int(cimv2.Win32_Battery()[0].EstimatedChargeRemaining)
        except Exception:
            percent = None
        return {
            "online": bool(status.PowerOnline),
            "charging": bool(status.Charging),
            "remaining_mwh": int(status.RemainingCapacity),
            "rate_mw": int(status.DischargeRate or 0),
            "percent": percent,
        }
    except Exception as exc:  # noqa: BLE001 - diagnostic tool
        return {"error": repr(exc)}


def _ec(root: Optional["wmi.WMI"] = None) -> Optional[Any]:
    try:
        source = root if root is not None else _open_wmi_root()
        return source.GB_WMIACPI_Get()[0]
    except Exception:
        return None


def _process_times(w: "wmi.WMI") -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}
    for p in w.Win32_Process():
        try:
            pid = int(p.ProcessId)
        except (TypeError, ValueError):
            continue
        cpu = _proc_cpu_100ns(pid)
        if cpu is None:
            continue  # gone, or not queryable (protected process)
        out[pid] = {
            "name": p.Name or f"pid{pid}",
            "cpu_100ns": cpu,
            "ws": int(p.WorkingSetSize or 0),
        }
    return out


def _gpu() -> Dict[str, Any]:
    try:
        import pynvml as nvml
        nvml.nvmlInit()
        handle = nvml.nvmlDeviceGetHandleByIndex(0)
        draw = nvml.nvmlDeviceGetPowerUsage(handle) / 1000.0
        mem = nvml.nvmlDeviceGetMemoryInfo(handle).used // (1024 * 1024)
        try:
            clients = nvml.nvmlDeviceGetComputeRunningProcesses(handle)
        except Exception:
            clients = []
        return {"power_w": round(draw, 2), "vram_mb": mem,
                "clients": [c.pid for c in clients]}
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)}


def _wait_for_unplug(root: "wmi.WMI", cimv2: "wmi.WMI", limit_s: float) -> bool:
    deadline = time.time() + limit_s
    dc_streak = 0
    failures = 0
    while time.time() < deadline:
        batt = _battery(root, cimv2)
        if "error" in batt:
            failures += 1
            if failures > 30:
                print(f"battery query keeps failing: {batt['error']}", flush=True)
                return False
        elif batt.get("online"):
            dc_streak = 0
        else:
            dc_streak += 1
            if dc_streak >= 3:
                return True
        time.sleep(2)
    return False


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--minutes", type=float, default=12.0)
    ap.add_argument("--interval", type=float, default=60.0)
    ap.add_argument("--wait-unplug", type=float, default=0.0,
                    help="seconds to wait for battery power before starting")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)

    cimv2 = _open_wmi()
    root = _open_wmi_root()
    if args.wait_unplug > 0:
        print(f"waiting up to {args.wait_unplug:.0f}s for the AC to be removed...",
              flush=True)
        if not _wait_for_unplug(root, cimv2, args.wait_unplug):
            print("still on AC - nothing measured")
            return 2

    ec = _ec(root)
    t0 = time.time()
    end = t0 + args.minutes * 60
    first_batt = _battery(root, cimv2)
    prev_procs = _process_times(cimv2)
    cpu_deltas: Dict[int, Dict[str, Any]] = {}
    samples: List[Dict[str, Any]] = []
    gpu_draws: List[float] = []
    cfan: List[int] = []
    gfan: List[int] = []
    temps: List[int] = []

    while time.time() < end:
        time.sleep(max(5.0, args.interval))
        now = _battery(root, cimv2)
        cur_procs = _process_times(cimv2)
        for pid, row in cur_procs.items():
            prev = prev_procs.get(pid)
            if prev:
                delta = row["cpu_100ns"] - prev["cpu_100ns"]
                if delta > 0:
                    rec = cpu_deltas.setdefault(
                        pid, {"name": row["name"], "cpu_100ns": 0, "ws": 0})
                    rec["cpu_100ns"] += delta
                    rec["ws"] = max(rec["ws"], row["ws"])
        prev_procs = cur_procs
        g = _gpu()
        if "power_w" in g:
            gpu_draws.append(g["power_w"])
        if ec is not None:
            try:
                cfan.append(int(ec.GetCPUFanDuty()))
                gfan.append(int(ec.GetGPUFanDuty()))
                temps.append(int(ec.getCpuTemp()))
            except Exception:
                pass
        samples.append({"t": round(time.time() - t0, 1), **now, "gpu": g})
        print(f"  {samples[-1]['t']:6.0f}s online={now.get('online')} "
              f"rem={now.get('remaining_mwh')} rate={now.get('rate_mw')}mW "
              f"gpu={g.get('power_w')}W", flush=True)

    elapsed_h = (time.time() - t0) / 3600.0
    last_batt = _battery(root, cimv2)
    used_mwh = (first_batt.get("remaining_mwh", 0)
                - last_batt.get("remaining_mwh", 0))
    # mWh / h = mW, so divide by 1000 for watts (the first run printed 42562 W).
    draw_w = (used_mwh / 1000.0 / elapsed_h
              if elapsed_h > 0 and used_mwh > 0 else 0.0)

    report: Dict[str, Any] = {
        "minutes": round(elapsed_h * 60, 1),
        "capacity_delta_mwh": used_mwh,
        "average_draw_w": round(draw_w, 1),
        "gpu_mean_w": round(statistics.mean(gpu_draws), 1) if gpu_draws else None,
        "platform_w_estimate": (round(draw_w - statistics.mean(gpu_draws), 1)
                                if gpu_draws and draw_w else None),
        "cpu_fan_pct": round(100 * statistics.mean(cfan) / 255) if cfan else None,
        "gpu_fan_pct": round(100 * statistics.mean(gfan) / 255) if gfan else None,
        "cpu_temp_mean_c": round(statistics.mean(temps), 1) if temps else None,
        "online_start": first_batt.get("online"),
        "online_end": last_batt.get("online"),
        "samples": samples,
    }

    total_cpu_s = sum(r["cpu_100ns"] for r in cpu_deltas.values()) / 1e7
    report["cpu_seconds_total"] = round(total_cpu_s, 1)
    top = sorted(cpu_deltas.values(), key=lambda r: -r["cpu_100ns"])[:15]
    report["top_cpu"] = [
        {"name": r["name"], "cpu_s": round(r["cpu_100ns"] / 1e7, 2),
         "share_pct": round(100 * (r["cpu_100ns"] / 1e7) / total_cpu_s, 1)
         if total_cpu_s else 0,
         "ws_mb": round(r["ws"] / 1048576)}
        for r in top
    ]

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        print(f"report written to {args.json}")

    print("\n=== battery idle breakdown ===")
    print(f"window            : {report['minutes']} min")
    print(f"capacity delta    : {used_mwh} mWh -> {report['average_draw_w']} W average")
    print(f"dGPU (NVML mean)  : {report['gpu_mean_w']} W")
    print(f"platform estimate : {report['platform_w_estimate']} W (screen, CPU, fans, rest)")
    print(f"EC: cpu fan {report['cpu_fan_pct']}% gpu fan {report['gpu_fan_pct']}% "
          f"cpu {report['cpu_temp_mean_c']} C")
    print(f"CPU-seconds       : {total_cpu_s} s over {report['minutes']} min")
    print("\ntop CPU consumers:")
    for row in report["top_cpu"]:
        print(f"  {row['name'][:28]:28s} {row['cpu_s']:7.2f}s "
              f"{row['share_pct']:5.1f}%  {row['ws_mb']:5d} MB")
    holders = [r for r in report["top_cpu"]
               if any(h in r["name"].lower() for h in POWER_HOLDERS)]
    if holders:
        print("\npower/sleep holders present: "
              + ", ".join(f"{h['name']}({h['cpu_s']}s)" for h in holders))
    return 0


if __name__ == "__main__":
    sys.exit(main())
