"""Tests for pass-through segments: DeorbitBurn, Recovery, NaturalDecay, DestructiveEntry.

Task 3 TDD RED phase: tests written before implementation.
"""
from __future__ import annotations


def _make_vehicle_and_state(mass_kg: float = 120.0, alt_km: float = 400.0):  # type: ignore[no-untyped-def]
    """Create a minimal Vehicle + MissionState fixture."""
    from core.state import MissionState, OrbitalState
    from core.vehicle import Geometry, Payload, Vehicle

    vehicle = Vehicle(
        tag="test_vehicle",
        geometry=Geometry(diameter_m=0.50, length_m=0.65, Cd=1.05),
        payload=Payload(
            mass_kg=10.0,
            volume_m3=0.001,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )
    from core.state import MissionState, OrbitalState  # noqa: PLC0415
    state = MissionState(
        mass_kg=mass_kg,
        orbit=OrbitalState(alt_km=alt_km, inclination_deg=97.5),
        power=None,
        time_elapsed_days=0.0,
    )
    return vehicle, state


def _make_analyses():  # type: ignore[no-untyped-def]
    from analyses.base import AnalysisSet
    return AnalysisSet(
        trajectory=None, thermal=None, mass=None, orbital=None,
        power=None, comms=None, deorbit=None, cost=None,
        regulatory=None, insurance=None, operations=None, launch_integration=None,
    )


# --- Test 1: All pass-through segments return (Data, MissionState) without raising ---

def test_recovery_returns_data_and_state() -> None:
    """Recovery.evaluate returns (Data, MissionState) without raising."""
    from missions.segments.recovery import Recovery

    vehicle, state = _make_vehicle_and_state()
    analyses = _make_analyses()
    seg = Recovery()
    result_data, new_state = seg.evaluate(vehicle, state, analyses, None)
    assert result_data is not None
    assert new_state is not None


def test_natural_decay_returns_data_and_state() -> None:
    """NaturalDecay.evaluate returns (Data, MissionState) without raising."""
    from missions.segments.natural_decay import NaturalDecay

    vehicle, state = _make_vehicle_and_state()
    analyses = _make_analyses()
    seg = NaturalDecay(initial_alt_km=400.0)
    result_data, new_state = seg.evaluate(vehicle, state, analyses, None)
    assert result_data is not None
    assert new_state is not None


def test_destructive_entry_returns_data_and_state() -> None:
    """DestructiveEntry.evaluate returns (Data, MissionState) without raising."""
    from missions.segments.destructive_entry import DestructiveEntry

    vehicle, state = _make_vehicle_and_state()
    analyses = _make_analyses()
    seg = DestructiveEntry()
    result_data, new_state = seg.evaluate(vehicle, state, analyses, None)
    assert result_data is not None
    assert new_state is not None


def test_deorbit_burn_returns_data_and_state() -> None:
    """DeorbitBurn.evaluate returns (Data, MissionState) without raising."""
    from missions.segments.deorbit_burn import DeorbitBurn

    vehicle, state = _make_vehicle_and_state(mass_kg=120.0, alt_km=400.0)
    analyses = _make_analyses()
    seg = DeorbitBurn(executor="contractor")
    result_data, new_state = seg.evaluate(vehicle, state, analyses, None)
    assert result_data is not None
    assert new_state is not None


# --- Test 2: recovers_samples values ---

def test_recovers_samples_flags() -> None:
    """Recovery.recovers_samples == True; the other three == False."""
    from missions.segments.deorbit_burn import DeorbitBurn
    from missions.segments.destructive_entry import DestructiveEntry
    from missions.segments.natural_decay import NaturalDecay
    from missions.segments.recovery import Recovery

    assert Recovery().recovers_samples is True
    assert NaturalDecay(initial_alt_km=400.0).recovers_samples is False
    assert DestructiveEntry().recovers_samples is False
    assert DeorbitBurn(executor="contractor").recovers_samples is False


# --- Test 3: DeorbitBurn decrements state.mass_kg via Tsiolkovsky ---

def test_deorbit_burn_decrements_mass() -> None:
    """DeorbitBurn updates state.mass_kg by subtracting propellant mass."""
    from missions.segments.deorbit_burn import DeorbitBurn

    vehicle, state = _make_vehicle_and_state(mass_kg=120.0, alt_km=400.0)
    analyses = _make_analyses()
    seg = DeorbitBurn(executor="contractor", isp_s=220.0)
    result_data, new_state = seg.evaluate(vehicle, state, analyses, None)
    # With isp_s=220.0 and a non-trivial dv, propellant > 0, so mass decreases
    assert new_state.mass_kg < 120.0
    assert result_data["propellant_mass_kg"] > 0.0


# --- Test 4: NaturalDecay returns Data with feasible=True and decay_lifetime_days=-1.0 ---

def test_natural_decay_sentinel_values() -> None:
    """NaturalDecay returns feasible=True and sentinel decay_lifetime_days=-1.0."""
    from missions.segments.natural_decay import NaturalDecay

    vehicle, state = _make_vehicle_and_state()
    analyses = _make_analyses()
    seg = NaturalDecay(initial_alt_km=400.0)
    result_data, _ = seg.evaluate(vehicle, state, analyses, None)
    assert result_data["feasible"] is True
    assert result_data["decay_lifetime_days"] == -1.0


# --- Test 5: DestructiveEntry returns Data with feasible=True and tag="destructive_entry" ---

def test_destructive_entry_tag_and_feasible() -> None:
    """DestructiveEntry returns feasible=True and tag='destructive_entry'."""
    from missions.segments.destructive_entry import DestructiveEntry

    vehicle, state = _make_vehicle_and_state()
    analyses = _make_analyses()
    seg = DestructiveEntry()
    result_data, _ = seg.evaluate(vehicle, state, analyses, None)
    assert result_data["feasible"] is True
    assert result_data["tag"] == "destructive_entry"
