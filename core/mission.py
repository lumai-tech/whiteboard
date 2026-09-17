from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from missions.segments.base import MissionSegment


@dataclass
class DesignPoint:
    """v4.0 design-point input (not to be confused with knowledge/types.py DesignPoint which is MDA output)."""
    orbit_alt_km: float
    inclination_deg: float
    launch_vehicle: str
    platform: str | None = None  # None for Arch 0 (Hosted IOD) and Arch 1 (Stage Ride)


@dataclass
class Mission:
    """A named mission concept composed of an ordered sequence of segments."""
    tag: str
    architecture: str
    segments: list["MissionSegment"]
    design_point: DesignPoint
