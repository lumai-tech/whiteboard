from __future__ import annotations

"""Tests for core.state — MissionState, OrbitalState, PowerState."""


def _make_vehicle():  # type: ignore[return]
    """Helper: construct a minimal Vehicle for testing."""
    from core.vehicle import Geometry, Payload, Vehicle

    geom = Geometry(diameter_m=0.5, length_m=0.3, Cd=1.05)
    payload = Payload(
        mass_kg=10.0,
        volume_m3=0.002,
        biology_min_duration_days=5.0,
        temperature_limits_K=(274.0, 310.0),
    )
    return Vehicle(tag="test", geometry=geom, payload=payload)


def _make_design_point():  # type: ignore[return]
    """Helper: construct a minimal DesignPoint for testing."""
    from core.mission import DesignPoint

    return DesignPoint(orbit_alt_km=500.0, inclination_deg=97.5, launch_vehicle="electron")


def test_mission_state_initial() -> None:
    """Test 9: MissionState.initial(vehicle, dp) returns correct initial state."""
    from core.state import MissionState

    vehicle = _make_vehicle()
    dp = _make_design_point()

    state = MissionState.initial(vehicle, dp)
    assert state.mass_kg == vehicle.total_dry_mass_kg()
    assert state.orbit.alt_km == dp.orbit_alt_km
    assert state.power is None
    assert state.time_elapsed_days == 0.0


def test_orbital_state_from_design_point() -> None:
    """Test 10: OrbitalState.from_design_point(dp) returns correct OrbitalState."""
    from core.state import OrbitalState

    dp = _make_design_point()
    orbit = OrbitalState.from_design_point(dp)
    assert orbit.alt_km == dp.orbit_alt_km
    assert orbit.inclination_deg == dp.inclination_deg
    assert orbit.raan_deg == 0.0
