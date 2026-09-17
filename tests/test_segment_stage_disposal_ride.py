"""Tests for StageDisposalRide segment — EIP derivation from launch vehicle catalogue.

Task 2 TDD RED phase: tests written before implementation.
"""
from __future__ import annotations

import pytest


def test_stage_disposal_ride_loads_catalogue_and_computes_eip() -> None:
    """StageDisposalRide loads rocketlab_electron.yaml and computes EIP via vis-viva.

    eip_velocity_ms must be positive and finite.
    eip_fpa_deg == -1.5 (from catalogue nominal_disposal_fpa_deg).
    eip_alt_km == 120.0 (standard EIP altitude).
    """
    from core.state import MissionState, OrbitalState
    from core.vehicle import Geometry, Payload, Vehicle
    from missions.segments.stage_disposal_ride import StageDisposalRide
    from analyses.base import AnalysisSet

    vehicle = Vehicle(
        tag="stage_ride",
        geometry=Geometry(diameter_m=0.50, length_m=0.65, Cd=1.05),
        payload=Payload(
            mass_kg=10.0,
            volume_m3=0.001,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )
    state = MissionState(
        mass_kg=45.0,
        orbit=OrbitalState(alt_km=400.0, inclination_deg=97.5),
        power=None,
        time_elapsed_days=0.0,
    )
    analyses = AnalysisSet(
        trajectory=None, thermal=None, mass=None, orbital=None,
        power=None, comms=None, deorbit=None, cost=None,
        regulatory=None, insurance=None, operations=None, launch_integration=None,
    )

    seg = StageDisposalRide(
        launch_vehicle_tag="rocketlab_electron",
        trajectory_class="LEO_Nominal",
        tps_material="PICA_family",
    )
    from pathlib import Path
    from supply.registry import SupplyRegistry
    reg = SupplyRegistry(Path("data/catalogue"))
    entry_data, _ = seg.evaluate(vehicle, state, analyses, reg)

    # EIP conditions from vis-viva derivation
    assert entry_data["eip_velocity_ms"] > 0.0
    import math
    assert math.isfinite(entry_data["eip_velocity_ms"])
    assert entry_data["eip_fpa_deg"] == pytest.approx(-1.5)
    assert entry_data["eip_alt_km"] == pytest.approx(120.0)


def test_stage_disposal_ride_recovers_samples_false() -> None:
    """StageDisposalRide.recovers_samples == False (Stage Ride is destructive entry)."""
    from missions.segments.stage_disposal_ride import StageDisposalRide

    seg = StageDisposalRide(
        launch_vehicle_tag="rocketlab_electron",
        trajectory_class="LEO_Nominal",
        tps_material="PICA_family",
    )
    assert seg.recovers_samples is False


def test_stage_disposal_ride_nonexistent_vehicle_raises() -> None:
    """StageDisposalRide with bogus launch_vehicle_tag raises KeyError (CO-01: via registry)."""
    from pathlib import Path
    from core.state import MissionState, OrbitalState
    from core.vehicle import Geometry, Payload, Vehicle
    from missions.segments.stage_disposal_ride import StageDisposalRide
    from analyses.base import AnalysisSet
    from supply.registry import SupplyRegistry

    vehicle = Vehicle(
        tag="test",
        geometry=Geometry(diameter_m=0.50, length_m=0.65, Cd=1.05),
        payload=Payload(
            mass_kg=10.0,
            volume_m3=0.001,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )
    state = MissionState(
        mass_kg=45.0,
        orbit=OrbitalState(alt_km=400.0, inclination_deg=97.5),
        power=None,
        time_elapsed_days=0.0,
    )
    analyses = AnalysisSet(
        trajectory=None, thermal=None, mass=None, orbital=None,
        power=None, comms=None, deorbit=None, cost=None,
        regulatory=None, insurance=None, operations=None, launch_integration=None,
    )
    reg = SupplyRegistry(Path("data/catalogue"))
    seg = StageDisposalRide(
        launch_vehicle_tag="nonexistent_vehicle_xyz",
        trajectory_class="LEO_Nominal",
        tps_material="PICA_family",
    )
    with pytest.raises(KeyError):
        seg.evaluate(vehicle, state, analyses, reg)
