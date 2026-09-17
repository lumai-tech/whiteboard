"""Tests for Entry segment — entry convergence loop parity.

Task 2 TDD RED phase: tests written before implementation.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml


def _load_data() -> dict[str, Any]:
    """Load all required data files as run.py does."""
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
        "trajectory_classes": traj_classes,
        "tps_candidates": tps_cands,
        "adcs_catalogue": adcs_catalogue,
        "comms_catalogue": comms_catalogue,
        "power_modes": power_modes,
    }


def _build_free_flyer_fixtures() -> tuple[Any, Any, Any, Any, Any]:
    """Build all fixtures for Free_Flyer_Inhouse numerical parity test.

    Free_Flyer was retired in Plan 19b-05. Free_Flyer_Inhouse carries the same
    physics characteristics and is used as the replacement fixture.

    Returns: (concept, params, methods, catalogues, orbital_results)
    """
    from process.mda_kernel import _solve_orbital_loop
    from process.validate import validate_mission

    mission = validate_mission("MISSION.yaml")
    concepts = {mc.name: mc for mc in mission.missions}
    concept = concepts["Free_Flyer_Inhouse"]

    data = _load_data()
    catalogues: dict[str, list[dict[str, Any]]] = {
        "adcs": data["adcs_catalogue"],
        "comms": data["comms_catalogue"],
        "power": data["power_modes"],
    }

    params: dict[str, Any] = {
        "scenario_name": concept.name,
        "dry_mass_initial_kg": float(concept.dry_mass_initial_kg),
        "payload_mass_kg": float(concept.payload_mass_kg),
        "avionics_mass_kg": float(getattr(concept, "avionics_mass_kg", 0.0) or 0.0),
        "struct_mass_frac": float(getattr(concept, "struct_mass_frac", 0.18) or 0.18),
        "mass_growth_frac": float(getattr(concept, "mass_growth_frac", 0.15) or 0.15),
        "trajectory_class": data["trajectory_classes"][concept.trajectory_class],
        "material": data["tps_candidates"][concept.tps_material],
        "constraints": {},
        "atmosphere": {"rho0_kg_m3": 1.226, "hd_km": 7.256, "T_env_K": 300.0},
        "diameter_m": float(concept.diameter_m),
        "orbit_alt_km": 400.0,
        "entry_mass_kg": float(concept.entry_mass_kg),
        "payload_avg_power_W": 15.0,
        # scenario_config fields — passed through for Entry parity (legacy merges these in run_mda)
        "cd": float(concept.cd),
        "nose_radius_ratio": float(concept.nose_radius_ratio) if concept.nose_radius_ratio is not None else 0.16,
        "backshell_tps_frac": float(concept.backshell_tps_frac) if concept.backshell_tps_frac is not None else 0.08,
    }

    methods = {
        "trajectory": {"entry_integrator": mission.methods.trajectory.entry_integrator},
        "thermal": {
            "heating_relation": mission.methods.thermal.heating_relation,
            "tps_sizing_method": mission.methods.thermal.tps_sizing_method,
        },
        "mass": {
            "structural_method": mission.methods.mass.structural_method,
            "recovery_method": mission.methods.mass.recovery_method,
            "closure_method": mission.methods.mass.closure_method,
        },
    }

    orbital_results = _solve_orbital_loop(concept, params, catalogues)
    return concept, params, methods, catalogues, orbital_results


def test_entry_is_mission_segment() -> None:
    """Entry is a MissionSegment subclass."""
    from missions.segments.base import MissionSegment
    from missions.segments.entry import Entry

    assert issubclass(Entry, MissionSegment)


def test_entry_recovers_samples_false() -> None:
    """Entry.recovers_samples == False."""
    from missions.segments.entry import Entry

    seg = Entry(trajectory_class="LEO_Nominal", tps_material="PICA_family")
    assert seg.recovers_samples is False


def test_entry_evaluate_numerical_parity_with_legacy() -> None:
    """Entry.evaluate produces results byte-identical to _solve_entry_loop (rel=1e-9).

    This is the canary for Plan 05's SHA-256 gate — entry-loop parity.
    """
    from process.mda_kernel import _solve_entry_loop
    from core.state import MissionState, OrbitalState
    from core.vehicle import Geometry, Payload, Vehicle
    from missions.segments.entry import Entry
    from analyses.base import AnalysisSet

    concept, params, methods, catalogues, orbital_results = _build_free_flyer_fixtures()

    # Legacy path
    scenario_config: dict[str, Any] = {
        "diameter_m": params["diameter_m"],
        "cd": float(concept.cd),
        "nose_radius_ratio": float(concept.nose_radius_ratio) if concept.nose_radius_ratio is not None else 0.16,
        "backshell_tps_frac": float(concept.backshell_tps_frac) if concept.backshell_tps_frac is not None else 0.08,
        "entry_mass_kg": params.get("entry_mass_kg") or float(concept.entry_mass_kg),
        "name": concept.name,
    }
    legacy_dp = _solve_entry_loop(scenario_config, params, methods, orbital_results)

    # v4 path
    vehicle = Vehicle(
        tag="free_flyer",
        geometry=Geometry(
            diameter_m=float(concept.diameter_m),
            length_m=float(getattr(concept, "height_m", 0.95)),
            Cd=float(concept.cd),
        ),
        payload=Payload(
            mass_kg=float(concept.payload_mass_kg),
            volume_m3=0.002,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )
    # Entry mass: the dry_mass_initial_kg + subsystem mass (as passed by run_mda)
    entry_mass_kg = float(params.get("entry_mass_kg") or concept.entry_mass_kg)
    state = MissionState(
        mass_kg=float(params["dry_mass_initial_kg"]),
        orbit=OrbitalState(alt_km=400.0, inclination_deg=97.5),
        power=None,
        time_elapsed_days=0.0,
    )
    analyses = AnalysisSet(
        trajectory=None, thermal=None, mass=None, orbital=None,
        power=None, comms=None, deorbit=None, cost=None,
        regulatory=None, insurance=None, operations=None, launch_integration=None,
    )

    seg = Entry(
        trajectory_class=concept.trajectory_class,
        tps_material=concept.tps_material,
    )
    entry_data, _ = seg.evaluate(
        vehicle, state, analyses, None,
        orbital_results=orbital_results,
        params_override=params,
        methods_override=methods,
    )

    assert entry_data["feasible"] == legacy_dp.feasible
    assert entry_data["total_mass_kg"] == pytest.approx(legacy_dp.total_mass_kg, rel=1e-9)
    assert entry_data["tps_mass_kg"] == pytest.approx(legacy_dp.tps_mass_kg, rel=1e-9)
    assert entry_data["peak_decel_g"] == pytest.approx(legacy_dp.peak_decel_g, rel=1e-9)
    assert entry_data["peak_heating_rate_W_m2"] == pytest.approx(
        legacy_dp.peak_heating_rate_W_m2, rel=1e-9
    )


def test_entry_evaluate_infeasible_fpa_returns_feasible_false() -> None:
    """Entry.evaluate with an impossibly steep FPA returns Data with feasible=False without raising."""
    from core.state import MissionState, OrbitalState
    from core.vehicle import Geometry, Payload, Vehicle
    from missions.segments.entry import Entry
    from analyses.base import AnalysisSet

    vehicle = Vehicle(
        tag="free_flyer_test",
        geometry=Geometry(diameter_m=0.75, length_m=0.95, Cd=1.05),
        payload=Payload(
            mass_kg=10.0,
            volume_m3=0.002,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )
    state = MissionState(
        mass_kg=100.0,
        orbit=OrbitalState(alt_km=400.0, inclination_deg=97.5),
        power=None,
        time_elapsed_days=0.0,
    )
    analyses = AnalysisSet(
        trajectory=None, thermal=None, mass=None, orbital=None,
        power=None, comms=None, deorbit=None, cost=None,
        regulatory=None, insurance=None, operations=None, launch_integration=None,
    )

    # Use default orbital_results for this infeasibility test
    orbital_results = {
        "subsystem_mass_kg": 5.0,
        "battery_mass_kg": 2.0,
        "solar_mass_kg": 1.0,
        "adcs_mass_kg": 0.5,
        "comms_mass_kg": 0.3,
        "thermal_ctrl_mass_kg": 0.2,
        "harness_mass_kg": 0.5,
        "power_margin_fraction": 0.1,
        "orbital_converged": 1.0,
    }

    seg = Entry(
        trajectory_class="LEO_Nominal",
        tps_material="PICA_family",
        target_fpa_deg=-30.0,  # impossibly steep
    )
    # Should not raise — return Data with feasible=False
    entry_data, _ = seg.evaluate(
        vehicle, state, analyses, None,
        orbital_results=orbital_results,
    )
    assert entry_data["feasible"] is False
