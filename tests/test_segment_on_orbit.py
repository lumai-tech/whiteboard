"""Tests for OnOrbit segment — orbital convergence loop parity.

Task 1 TDD RED phase: tests written before implementation.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml


def _load_catalogues() -> dict[str, Any]:
    """Load the three orbital subsystem catalogues exactly as run.py does."""
    adcs_catalogue: list[dict[str, Any]] = yaml.safe_load(
        Path("data/adcs_components.yaml").read_text()
    )["adcs_components"]
    comms_catalogue: list[dict[str, Any]] = yaml.safe_load(
        Path("data/comms_components.yaml").read_text()
    )["comms_components"]
    power_modes: list[dict[str, Any]] = yaml.safe_load(
        Path("data/power_modes.yaml").read_text()
    )["power_modes"]
    return {
        "adcs": adcs_catalogue,
        "comms": comms_catalogue,
        "power": power_modes,
    }


def _load_stage_ride_mission() -> Any:
    """Load and return the Stage_Ride MissionConcept via validate_mission."""
    from process.validate import validate_mission

    mission = validate_mission("MISSION.yaml")
    concepts = {mc.name: mc for mc in mission.missions}
    return concepts["Stage_Ride"]


def _build_stage_ride_params(concept: Any, catalogues: dict[str, Any]) -> dict[str, Any]:
    """Build params dict for Stage_Ride as run.py does."""
    from pathlib import Path

    import yaml

    traj_classes = {
        tc["name"]: tc
        for tc in yaml.safe_load(Path("data/trajectory_classes.yaml").read_text())[
            "trajectory_classes"
        ]
    }
    tps_cands = {
        tc["name"]: tc
        for tc in yaml.safe_load(Path("data/tps_candidates.yaml").read_text())[
            "tps_candidates"
        ]
    }
    return {
        "scenario_name": concept.name,
        "dry_mass_initial_kg": float(concept.dry_mass_initial_kg),
        "payload_mass_kg": float(concept.payload_mass_kg),
        "avionics_mass_kg": float(getattr(concept, "avionics_mass_kg", 0.0) or 0.0),
        "struct_mass_frac": float(getattr(concept, "struct_mass_frac", 0.18) or 0.18),
        "mass_growth_frac": float(getattr(concept, "mass_growth_frac", 0.15) or 0.15),
        "trajectory_class": traj_classes[concept.trajectory_class],
        "material": tps_cands[concept.tps_material],
        "constraints": {},
        "atmosphere": {"rho0_kg_m3": 1.226, "hd_km": 7.256, "T_env_K": 300.0},
        "diameter_m": float(concept.diameter_m),
        "orbit_alt_km": 400.0,  # nominal test altitude
        "entry_mass_kg": float(concept.entry_mass_kg),
        "payload_avg_power_W": 15.0,
    }


def test_on_orbit_is_mission_segment() -> None:
    """OnOrbit is a MissionSegment subclass."""
    from missions.segments.base import MissionSegment
    from missions.segments.on_orbit import OnOrbit

    assert issubclass(OnOrbit, MissionSegment)


def test_on_orbit_recovers_samples_false() -> None:
    """OnOrbit.recovers_samples == False (orbital phase does not recover samples)."""
    from missions.segments.on_orbit import OnOrbit

    seg = OnOrbit(
        duration_days=7.0,
        adcs_type="spin",
        comms_link_type="uhf",
        power_architecture="primary_battery",
    )
    assert seg.recovers_samples is False


def test_on_orbit_evaluate_returns_data_and_state() -> None:
    """OnOrbit.evaluate returns (Data, MissionState) with orbital_converged=True and subsystem_mass_kg > 0."""
    from core.state import MissionState, OrbitalState
    from core.vehicle import Geometry, Payload, Vehicle
    from missions.segments.on_orbit import OnOrbit
    from analyses.base import AnalysisSet

    vehicle = Vehicle(
        tag="stage_ride_test",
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

    seg = OnOrbit(
        duration_days=7.0,
        adcs_type="spin",
        comms_link_type="uhf",
        power_architecture="primary_battery",
        payload_avg_power_W=15.0,
    )

    # Stub AnalysisSet — not used by OnOrbit in Phase 18
    analyses = AnalysisSet(
        trajectory=None, thermal=None, mass=None, orbital=None,
        power=None, comms=None, deorbit=None, cost=None,
        regulatory=None, insurance=None, operations=None, launch_integration=None,
    )

    result_data, new_state = seg.evaluate(vehicle, state, analyses, None)

    assert result_data["orbital_converged"] is True
    assert result_data["subsystem_mass_kg"] > 0.0
    assert new_state.time_elapsed_days == pytest.approx(7.0)


def test_on_orbit_numerical_parity_with_legacy_loop() -> None:
    """OnOrbit.evaluate produces subsystem masses identical to _solve_orbital_loop (rel=1e-9).

    This is the canary for Plan 05's SHA-256 gate — if this test fails,
    make verify-repro will also fail.
    """
    from process.mda_kernel import _solve_orbital_loop
    from core.state import MissionState, OrbitalState
    from core.vehicle import Geometry, Payload, Vehicle
    from missions.segments.on_orbit import OnOrbit
    from analyses.base import AnalysisSet

    catalogues = _load_catalogues()
    concept = _load_stage_ride_mission()
    params = _build_stage_ride_params(concept, catalogues)

    # Run legacy loop
    legacy_results = _solve_orbital_loop(concept, params, catalogues)

    # Build v4 inputs
    vehicle = Vehicle(
        tag="stage_ride",
        geometry=Geometry(
            diameter_m=float(concept.diameter_m),
            length_m=float(getattr(concept, "height_m", 0.65)),
            Cd=float(concept.cd),
        ),
        payload=Payload(
            mass_kg=float(concept.payload_mass_kg),
            volume_m3=0.001,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )
    state = MissionState(
        mass_kg=float(concept.dry_mass_initial_kg),
        orbit=OrbitalState(alt_km=400.0, inclination_deg=97.5),
        power=None,
        time_elapsed_days=0.0,
    )
    analyses = AnalysisSet(
        trajectory=None, thermal=None, mass=None, orbital=None,
        power=None, comms=None, deorbit=None, cost=None,
        regulatory=None, insurance=None, operations=None, launch_integration=None,
    )

    seg = OnOrbit(
        duration_days=float(concept.mission_duration_days),
        adcs_type=concept.subsystems.adcs_type,
        comms_link_type=concept.subsystems.comms_link_type,
        power_architecture=concept.subsystems.power_architecture,
        payload_avg_power_W=15.0,
    )

    result_data, _ = seg.evaluate(vehicle, state, analyses, None)

    # Numerical parity: same inputs → same outputs within 1e-9 relative tolerance
    assert result_data["subsystem_mass_kg"] == pytest.approx(
        legacy_results["subsystem_mass_kg"], rel=1e-9
    )
    assert result_data["battery_mass_kg"] == pytest.approx(
        legacy_results["battery_mass_kg"], rel=1e-9
    )
    assert result_data["solar_mass_kg"] == pytest.approx(
        legacy_results["solar_mass_kg"], rel=1e-9
    )
    assert result_data["adcs_mass_kg"] == pytest.approx(
        legacy_results["adcs_mass_kg"], rel=1e-9
    )
    assert result_data["comms_mass_kg"] == pytest.approx(
        legacy_results["comms_mass_kg"], rel=1e-9
    )
    assert result_data["thermal_ctrl_mass_kg"] == pytest.approx(
        legacy_results["thermal_ctrl_mass_kg"], rel=1e-9
    )
