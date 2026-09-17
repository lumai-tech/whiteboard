"""Shared ground-track geometry helpers for descending-pass entry analysis."""
from __future__ import annotations

import math


def descending_ground_track_azimuth_deg(inclination_deg: float, latitude_deg: float) -> float:
    """Return descending-pass ground-track azimuth in degrees from north.

    Uses:
        az = 180° - asin(cos(i) / cos(lat))
    with the ratio clamped to [-1, 1] for numerical stability.
    """
    cos_lat = math.cos(math.radians(latitude_deg))
    if abs(cos_lat) < 1e-12:
        return 180.0
    ratio = max(-1.0, min(1.0, math.cos(math.radians(inclination_deg)) / cos_lat))
    return 180.0 - math.degrees(math.asin(ratio))


def descending_ground_track_azimuth_rad(inclination_deg: float, latitude_deg: float) -> float:
    """Return descending-pass ground-track azimuth in radians from north."""
    return math.radians(descending_ground_track_azimuth_deg(inclination_deg, latitude_deg))


def rotate_along_cross_to_north_east(
    alongtrack_m: float,
    crosstrack_m: float,
    track_azimuth_deg: float,
) -> tuple[float, float]:
    """Rotate along/cross-track offsets into local north/east offsets."""
    az = math.radians(track_azimuth_deg)
    north_m = alongtrack_m * math.cos(az) + crosstrack_m * math.sin(az)
    east_m = alongtrack_m * math.sin(az) - crosstrack_m * math.cos(az)
    return north_m, east_m
