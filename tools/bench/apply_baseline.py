# -*- coding: utf-8 -*-
"""One-shot: put the installed Silent profile on the paired-blower baseline.

Measured 2026-11-29 (Silent, split control, dGPU asleep): a desktop CPU does
most of the work while the GPU fan sits on its 25 % park, so a lone CPU fan
did the whole job and swept 30 -> 72 -> 30 on every burst (72 % is the guard
floor at 88 degC). The shipped Silent table now holds a 38-40 % CPU baseline
from cold, and fan_load_assist tracks the GPU channel to hot - 10 (50 %
ceiling): two steady blowers share the work instead of one fan peaking.

EXISTING configs keep their stored tables by design, so this rewrites the
target profile's CPU table to the shipped one. Default target: ``Silent``
(``--profile NAME`` or ``--active`` to pick another; the active profile is
always printed, since a change to an inactive profile is invisible). Only a
table that still equals a factory Silent table is replaced; a hand-tuned
table needs --force (the timestamped backup is written either way).

Run elevated; stops the app, edits atomically (timestamped backup),
restarts via the startup task and waits for a fresh heartbeat.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from typing import Optional

BENCH_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(BENCH_DIR)))

from config.settings import SILENT_CPU_FAN_TABLE  # noqa: E402

from apply_park import restart_and_verify  # noqa: E402

CONFIG = os.path.join(os.environ.get("GIGAHELM_HOME", r"C:\Tools\Gigahelm"),
                      "control_config.json")
PROFILE = "Silent"

#: Factory Silent CPU tables this tool may replace (pre-2026-11-29 ships).
LEGACY_SILENT_CPU_TABLES = (
    [[50, 30], [70, 30], [80, 44], [85, 60], [90, 80], [95, 100]],
    [[50, 30], [70, 30], [80, 44], [85, 59], [90, 80], [95, 100]],
)


def _shipped() -> list:
    return [list(point) for point in SILENT_CPU_FAN_TABLE]


def _is_factory(table) -> bool:
    if not isinstance(table, list):
        return False
    return any(table == [list(p) for p in legacy]
               for legacy in LEGACY_SILENT_CPU_TABLES)


def apply_baseline(cfg: dict, force: bool = False, profile: str = PROFILE) -> list:
    """Rewrite ``profile``'s CPU table in ``cfg``; return the rows changed.

    Empty list = nothing to do (already shipped, custom table without
    --force, or no such profile). In-memory edit only; the caller writes.
    """
    target = cfg.get("profiles", {}).get(profile)
    if not isinstance(target, dict):
        return []
    table = target.get("cpu_fan_table")
    shipped = _shipped()
    if table == shipped or not isinstance(table, list):
        return []
    if not force and not _is_factory(table):
        return []
    target["cpu_fan_table"] = shipped
    return [(profile, "cpu_fan_table", table, shipped)]


def resolve_target(cfg: dict, profile: Optional[str]) -> Optional[str]:
    """CLI target: an explicit name, or the profile the app is running."""
    if profile:
        return profile
    active = cfg.get("active_profile_name")
    return active if isinstance(active, str) and active else None


def _parse_args(argv):
    """(force, profile or None for --active); hand-rolled, no argparse."""
    force = "--force" in argv
    profile: Optional[str] = None if "--active" in argv else PROFILE
    if "--profile" in argv:
        index = argv.index("--profile")
        if index + 1 >= len(argv):
            raise SystemExit("--profile needs a profile name")
        profile = argv[index + 1]
    return force, profile


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        force, requested = _parse_args(argv)
    except SystemExit as exc:
        print(exc)
        return 2
    try:
        probe = os.path.join(os.path.dirname(CONFIG), ".wtest")
        with open(probe, "w") as fh:
            fh.write("x")
        os.remove(probe)
    except PermissionError:
        print("cannot write the installed config - run from an elevated terminal")
        return 2

    with open(CONFIG, encoding="utf-8") as fh:
        cfg = json.load(fh)

    active = cfg.get("active_profile_name")
    profile = resolve_target(cfg, requested)
    if profile is None:
        print(f"no --profile given and {CONFIG} has no active profile - "
              f"pass --profile NAME")
        return 2
    print(f"active profile: {active!r}; target: {profile!r}")
    if active != profile:
        print("note: the target is not the profile the app is running - the "
              "change stays invisible until that profile is activated "
              "(use --active to target the running profile)")

    shipped = _shipped()
    target = cfg.get("profiles", {}).get(profile)
    old_table = target.get("cpu_fan_table") if isinstance(target, dict) else None
    if not isinstance(old_table, list):
        print(f"no {profile} profile with a CPU table in {CONFIG} - nothing to do")
        return 0
    if old_table == shipped:
        print(f"{profile} already on the shipped baseline - nothing to do")
        return 0
    if not force and not _is_factory(old_table):
        print(f"{profile} CPU table is not a factory table; re-run with --force "
              f"to overwrite it anyway:")
        print(f"  stored:  {old_table}")
        return 3

    subprocess.run(["taskkill", "/IM", "Gigahelm.exe", "/F"],
                   capture_output=True)
    time.sleep(2.0)

    backup = f"{CONFIG}.baseline-bak-{time.strftime('%Y%m%d-%H%M%S')}"
    with open(CONFIG, "rb") as src, open(backup, "wb") as dst:
        dst.write(src.read())

    changes = apply_baseline(cfg, force=True, profile=profile)
    if not changes:
        print("nothing changed")
        return 0

    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(CONFIG),
                               prefix="control_config_", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=4)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, CONFIG)

    restarted = restart_and_verify()

    print(f"backup: {backup}")
    for name, key, old, new in changes:
        print(f"  {name} {key}: {old} -> {new}")

    if not restarted:
        print("WARNING: app did not produce a fresh heartbeat - relaunch via "
              "'schtasks /Run /TN \"Gigahelm Startup Task\"' and re-apply the "
              "profile")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
