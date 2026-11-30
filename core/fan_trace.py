# -*- coding: utf-8 -*-
"""Per-cycle fan pipeline trace: what the controller computed and applied.

Pure dataclasses with no Qt and no hardware: ``core.app_services`` fills one
per control cycle and ``AppState`` publishes it; the curve card renders it as
the dual-fan rail. Percentages are the commanded values (0..100, before the
EC minimum-spin clamp); display code maps them through
``core.fan_duty.effective_percent``.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ChannelTrace:
    """One EC channel's path from sensor temperature to written duty."""

    raw_temp: float
    """Raw sensor reading; TEMP_READ_ERROR_VALUE (-1.0) when unreadable."""
    ctrl_temp: Optional[float]
    """EMA temperature fed to the curve; None in custom mode or on fault."""
    curve_pct: Optional[int]
    """Curve lookup (GPU: at ctrl + feed-forward offset); None in custom/fault."""
    guard_pct: int
    """Thermal-guard floor for this raw temp (0 below the first anchor)."""
    shaped_pct: int
    """After selection and twin-wake/detune/assist shaping, pre-hysteresis."""
    target_pct: int
    """After next_target hysteresis / zero-release."""
    applied_pct: int
    """Duty the EC is driven with this cycle, after the ramp shaping."""
    twin_wake_delta: int = 0
    detune_delta: int = 0
    assist_delta: int = 0


@dataclass(frozen=True)
class FanCycleTrace:
    """Both channels plus the mode context of one control cycle."""

    mode: str
    split: bool
    gpu_asleep: bool
    ff_offset_c: float
    """GPU feed-forward lift in °C; 0.0 when disabled or unknown."""
    custom_speed_pct: Optional[int]
    cpu: ChannelTrace
    gpu: ChannelTrace
