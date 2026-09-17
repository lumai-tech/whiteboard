from __future__ import annotations

"""Tests for core.mission value objects."""


def test_design_point_construction_and_default() -> None:
    """Test 6: DesignPoint(orbit_alt_km=500, inclination_deg=97.5, launch_vehicle='x') constructs; .platform defaults to None."""
    from core.mission import DesignPoint

    dp = DesignPoint(orbit_alt_km=500.0, inclination_deg=97.5, launch_vehicle="x")
    assert dp.orbit_alt_km == 500.0
    assert dp.inclination_deg == 97.5
    assert dp.launch_vehicle == "x"
    assert dp.platform is None
