from __future__ import annotations

"""Tests for core.vehicle — Vehicle, Geometry, Payload."""

import math


def test_geometry_aref_computed() -> None:
    """Test 7: Geometry(diameter_m=0.5, length_m=0.3, Cd=1.05) sets Aref_m2 = pi*(0.25)**2."""
    from core.vehicle import Geometry

    g = Geometry(diameter_m=0.5, length_m=0.3, Cd=1.05)
    expected = math.pi * (0.25) ** 2
    assert abs(g.Aref_m2 - expected) < 1e-9


def test_vehicle_total_dry_mass_no_subsystems() -> None:
    """Test 8: Vehicle.total_dry_mass_kg() returns payload.mass_kg when subsystems is empty."""
    from core.vehicle import Geometry, Payload, Vehicle

    geom = Geometry(diameter_m=0.5, length_m=0.3, Cd=1.05)
    payload = Payload(
        mass_kg=10.0,
        volume_m3=0.002,
        biology_min_duration_days=5.0,
        temperature_limits_K=(274.0, 310.0),
    )
    vehicle = Vehicle(tag="test", geometry=geom, payload=payload)
    assert vehicle.total_dry_mass_kg() == 10.0
