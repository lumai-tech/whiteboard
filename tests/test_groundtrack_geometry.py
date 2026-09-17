from __future__ import annotations

import math

import pytest

from analyses.astrodynamics.groundtrack import (
    descending_ground_track_azimuth_deg,
    rotate_along_cross_to_north_east,
)


def test_descending_ground_track_azimuth_matches_reference_ss0_case() -> None:
    azimuth_deg = descending_ground_track_azimuth_deg(97.5, 36.97)
    assert math.isfinite(azimuth_deg)
    assert azimuth_deg == pytest.approx(189.4, abs=2.0)


def test_rotate_along_cross_to_north_east_polar_descending_alignment() -> None:
    north_m, east_m = rotate_along_cross_to_north_east(
        alongtrack_m=500.0,
        crosstrack_m=120.0,
        track_azimuth_deg=180.0,
    )
    assert north_m == pytest.approx(-500.0)
    assert east_m == pytest.approx(120.0)


def test_rotate_along_cross_to_north_east_obeys_reference_matrix() -> None:
    along_m = 320.0
    cross_m = -90.0
    azimuth_deg = 117.5
    north_m, east_m = rotate_along_cross_to_north_east(
        alongtrack_m=along_m,
        crosstrack_m=cross_m,
        track_azimuth_deg=azimuth_deg,
    )
    az = math.radians(azimuth_deg)
    expected_north = along_m * math.cos(az) + cross_m * math.sin(az)
    expected_east = along_m * math.sin(az) - cross_m * math.cos(az)
    assert north_m == pytest.approx(expected_north)
    assert east_m == pytest.approx(expected_east)
