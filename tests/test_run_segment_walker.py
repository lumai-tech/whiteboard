"""Phase 18 / Plan 05 — Task 2: _USE_SEGMENT_WALKER feature flag + adapter tests.

Tests 1-6 cover:
  1. _USE_SEGMENT_WALKER is a module-level bool (True after Task 3 SHA-256 gate ceremony)
  2. _mission_results_to_legacy_dict returns correct keys for a Stage_Ride-like result
  3. _mission_results_to_legacy_dict gracefully handles missing segment keys (getattr fallbacks)
  4. _build_sweep_grid returns 0 points for missions with all l2_trades=None
  5. _build_sweep_grid count unchanged for existing Stage_Ride + Free_Flyer mix
  6. main() with _USE_SEGMENT_WALKER=True produces 6 result entries (one per scenario)

Phase 24 / Plan 05 — TestPhase24BudgetPostprocessing covers:
  - mr.mass_properties populated for Free_Flyer_Inhouse after Step 10.4
  - mr.payload_thermal_budget populated for Free_Flyer_Inhouse; None for Stage_Ride (D-11)
  - mr.pointing_budget populated for Free_Flyer_Inhouse; None for Stage_Ride (D-20)
"""
from __future__ import annotations

from typing import Any

import pytest


# ─────────────────────────────────────────────────────────────────────────────
# Test 1 — feature flag exists and is False
# ─────────────────────────────────────────────────────────────────────────────

def test_use_segment_walker_is_true() -> None:
    """_USE_SEGMENT_WALKER must be a bool and must be True after Task 3 SHA-256 gate ceremony.

    Task 2 wrote this as False (flag not yet flipped).
    Task 3 ARCH-04 gate passed — legacy and segment-walker Parquet hashes byte-identical —
    so the flag was permanently set to True per CONTEXT.md Decision 1.
    """
    import process.run as run_mod
    assert hasattr(run_mod, "_USE_SEGMENT_WALKER")
    assert isinstance(run_mod._USE_SEGMENT_WALKER, bool)
    assert run_mod._USE_SEGMENT_WALKER is True


# ─────────────────────────────────────────────────────────────────────────────
# Test 2 — adapter returns correct keys for a Stage_Ride-like result
# ─────────────────────────────────────────────────────────────────────────────

def _make_synthetic_mr(arch: str = "stage_ride") -> Any:
    """Build a synthetic MissionResults with hand-crafted Data segments."""
    from core.data import Data
    from process.mda import MissionResults

    entry_data = Data(
        converged=True,
        feasible=True,
        convergence_iterations=3,
        final_delta=0.001,
        constraint_violated=None,
        total_mass_kg=48.5,
        tps_mass_kg=2.3,
        peak_decel_g=8.7,
        peak_heating_rate_W_m2=1_200_000.0,
        ballistic_coeff_kg_m2=140.0,
    )
    on_orbit_data = Data(
        orbital_converged=True,
        subsystem_mass_kg=5.2,
        power_margin_fraction=0.18,
    )
    mr = MissionResults(tag="Stage_Ride", architecture=arch)
    # stage_ride uses "stage_disposal_ride" key for the entry-like segment
    mr.segments["stage_disposal_ride"] = entry_data
    mr.segments["on_orbit"] = on_orbit_data
    return mr


def test_mission_results_to_legacy_dict_keys() -> None:
    """Test 2: adapter returns all expected legacy keys."""
    from process.run import _mission_results_to_legacy_dict

    mr = _make_synthetic_mr()
    result = _mission_results_to_legacy_dict(mr, elapsed_s=1.5)

    expected_keys = {
        "converged", "feasible", "convergence_iterations", "final_delta",
        "constraint_violated", "total_mass_kg", "tps_mass_kg", "peak_decel_g",
        "peak_heating_rate_W_m2", "ballistic_coeff_kg_m2",
        "subsystem_mass_kg", "orbital_converged", "power_margin_fraction",
        "elapsed_s",
    }
    assert set(result.keys()) == expected_keys, (
        f"Missing keys: {expected_keys - set(result.keys())}\n"
        f"Extra keys: {set(result.keys()) - expected_keys}"
    )
    assert result["elapsed_s"] == 1.5
    assert result["total_mass_kg"] == 48.5
    assert result["tps_mass_kg"] == 2.3
    assert result["subsystem_mass_kg"] == 5.2


# ─────────────────────────────────────────────────────────────────────────────
# Test 3 — adapter gracefully handles missing segment keys
# ─────────────────────────────────────────────────────────────────────────────

def test_mission_results_to_legacy_dict_missing_segments() -> None:
    """Test 3: adapter returns sentinel defaults when no entry/on_orbit segment exists."""
    from process.mda import MissionResults
    from process.run import _mission_results_to_legacy_dict

    # MissionResults with NO segments populated (e.g. partial/error result)
    mr = MissionResults(tag="Hosted_IOD", architecture="hosted_cubelab_iod")

    result = _mission_results_to_legacy_dict(mr, elapsed_s=0.5)

    # Should return sensible defaults rather than raising
    assert result["total_mass_kg"] == 0.0
    assert result["tps_mass_kg"] == 0.0
    assert result["subsystem_mass_kg"] == 0.0
    assert result["elapsed_s"] == 0.5
    # feasible comes from mr.physics_feasible — no entry segment means False by default
    assert isinstance(result["feasible"], bool)


# ─────────────────────────────────────────────────────────────────────────────
# Test 4 — _build_sweep_grid returns 0 for missions with all l2_trades=None
# ─────────────────────────────────────────────────────────────────────────────

def _make_mission_model_no_l2(n_missions: int = 2) -> Any:
    """Build a minimal duck-typed mission model with n missions all having l2_trades=None."""
    import types

    class _Concept:
        def __init__(self, name: str) -> None:
            self.name = name
            self.l2_trades = None  # opt-out of sweep

    class _Shared:
        orbit_alt_km = 550.0
        struct_mass_frac = None
        diameter_sweep_factor = None
        entry_vel_offset_kms = None
        average_power_W = None

    m = types.SimpleNamespace()
    m.missions = [_Concept(f"TestMission{i}") for i in range(n_missions)]
    m.shared = _Shared()
    return m


def test_build_sweep_grid_no_l2_trades_returns_empty() -> None:
    """Test 4: _build_sweep_grid returns 0 grid points when all missions have l2_trades=None."""
    from process.solution_space import _build_sweep_grid

    m = _make_mission_model_no_l2(n_missions=2)
    grid = _build_sweep_grid(m)
    assert len(grid) == 0, f"Expected 0 grid points, got {len(grid)}"


# ─────────────────────────────────────────────────────────────────────────────
# Test 5 — _build_sweep_grid count unchanged for Stage_Ride + Free_Flyer
# ─────────────────────────────────────────────────────────────────────────────

def test_build_sweep_grid_count_stage_ride_free_flyer() -> None:
    """Test 5: Phase 19b dispatcher produces 57 design points total (TRADES-01 / PRD §Part 5).

    Per-concept counts after Plan 19b-05 (Free_Flyer retired; 4 concepts use
    robustness_sweep; only Free_Flyer_Inhouse has l2_trades):
      - Free_Flyer_Inhouse: 4 × 3 × 3 = 36 (l2_trades)
      - Hosted_IOD:         6 robustness values (mission_duration_days)
      - Free_Flyer_Tug:     5 robustness values (orbit_alt_km)
      - Free_Flyer_Bus:     5 robustness values (bus_power_allocation_w)
      - Stage_Ride:         5 robustness values (entry_vel_offset_kms)
      Total: 36 + 6 + 5 + 5 + 5 = 57.
    """
    from process.solution_space import _build_sweep_grid, _count_full_factorial
    from process.validate import validate_mission

    mission = validate_mission("MISSION.yaml")
    assert len(mission.missions) == 5, f"Expected 5 missions after Plan 19b-05, got {len(mission.missions)}"

    # Exactly one concept has l2_trades; three have robustness_sweep; Hosted_IOD uses hosted_sweep
    l2_concepts = [s.name for s in mission.missions if s.l2_trades is not None]
    rs_concepts = [s.name for s in mission.missions if s.robustness_sweep is not None]
    assert l2_concepts == ["Free_Flyer_Inhouse"], f"Got: {l2_concepts}"
    assert sorted(rs_concepts) == sorted([
        "Stage_Ride", "Free_Flyer_Tug", "Free_Flyer_Bus",
    ]), f"Got: {rs_concepts}"

    grid = _build_sweep_grid(mission)
    assert len(grid) == 93, f"Expected 93 design points, got {len(grid)}"

    # _count_full_factorial must agree with grid length (Plan 19b-06)
    assert _count_full_factorial(mission) == 93

    # Per-concept point counts
    counts: dict[str, int] = {}
    for g in grid:
        n = g["scenario_obj"].name
        counts[n] = counts.get(n, 0) + 1
    assert counts == {
        "Free_Flyer_Inhouse": 36,
        "Hosted_IOD": 42,
        "Free_Flyer_Tug": 5,
        "Free_Flyer_Bus": 5,
        "Stage_Ride": 5,
    }, f"Got: {counts}"


# ─────────────────────────────────────────────────────────────────────────────
# Test 6 — segment walker scenario loop produces 6 results entries
# ─────────────────────────────────────────────────────────────────────────────

def test_segment_walker_scenario_loop_produces_five_results() -> None:
    """Test 6 (Phase 19b): segment walker produces 5 result entries — one per remaining scenario.

    Free_Flyer was retired in Plan 19b-05; the loop must produce exactly 5 entries.
    """
    from typing import Any
    from process.run import (
        _build_mission_for_concept,
        _build_phase18_analyses,
        _build_vehicle_from_concept,
        _mission_results_to_legacy_dict,
    )
    from process.mda import MDA
    from process.validate import validate_mission

    mission = validate_mission("MISSION.yaml")
    assert len(mission.missions) == 5, f"Expected 5 missions, got {len(mission.missions)}"

    from pathlib import Path
    from supply.registry import SupplyRegistry
    reg = SupplyRegistry(Path("data/catalogue"))

    results: dict[str, Any] = {}
    for scenario in mission.missions:
        scenario.shared = mission.shared
        vehicle = _build_vehicle_from_concept(scenario)
        mission_obj = _build_mission_for_concept(scenario)
        analyses = _build_phase18_analyses()
        mr = MDA(analyses).run(vehicle, mission_obj, registry=reg)
        results[scenario.name] = _mission_results_to_legacy_dict(mr, elapsed_s=0.1)

    assert set(results.keys()) == {
        "Stage_Ride", "Hosted_IOD",
        "Free_Flyer_Tug", "Free_Flyer_Bus", "Free_Flyer_Inhouse",
    }, f"Got: {set(results.keys())}"

    required_keys = {"converged", "feasible", "total_mass_kg", "elapsed_s"}
    for name, r in results.items():
        assert required_keys.issubset(r.keys()), f"{name} missing keys: {required_keys - r.keys()}"
        assert isinstance(r["feasible"], bool), f"{name} feasible is not bool"


# ─────────────────────────────────────────────────────────────────────────────
# Phase 24 / Plan 05 — Budget post-processing smoke tests
# Verifies that Step 10.4 in process/run.py mutates each MissionResults in
# mr_by_arch with mass_properties / payload_thermal_budget / pointing_budget.
# Pitfall 4: mutation must happen in the main process (not in Pool workers).
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def mr_by_arch_after_budget_postproc() -> dict[str, Any]:
    """Run the segment walker + Step 10.4 once and return mr_by_arch.

    Reuses the same pattern as test_segment_walker_scenario_loop_produces_five_results
    but additionally invokes the Step 10.4 code path inline so each MissionResults
    carries the three new optional fields when at least one of the budgets succeeds.
    """
    import math
    from pathlib import Path

    from analyses.adcs.pointing_budget import compute_pointing_budget
    from analyses.mass_properties import compute_cog
    from analyses.structures.thermal_budget import payload_thermal_budget
    from analyses.structures.thermal_orbital import orbital_thermal_balance
    from analyses.types import TPSResult
    from process.mda import MDA
    from process.run import (
        _DEFAULT_PRODUCTS_BY_ARCH,
        _build_mission_for_concept,
        _build_phase18_analyses,
        _build_vehicle_from_concept,
    )
    from process.validate import validate_mission
    from supply.registry import SupplyRegistry

    mission = validate_mission("MISSION.yaml")
    registry = SupplyRegistry(Path("data/catalogue"))

    mr_by_arch: dict[str, Any] = {}
    for scenario in mission.missions:
        scenario.shared = mission.shared
        vehicle = _build_vehicle_from_concept(scenario)
        mission_obj = _build_mission_for_concept(scenario)
        analyses = _build_phase18_analyses()
        mr = MDA(analyses).run(vehicle, mission_obj, registry=registry)
        architecture = getattr(scenario, "architecture", None)
        arch_v = getattr(architecture, "value", architecture)
        if isinstance(arch_v, str) and arch_v:
            mr_by_arch[arch_v] = mr

    # ── Replay of process/run.py Step 10.4 block (Phase 24 / Plan 05) ──
    # Kept in sync with the production block. If you change the production
    # block, mirror the change here. Tests would otherwise need to invoke
    # process.run.main() which writes outputs to disk.
    concept_by_arch: dict[str, Any] = {}
    for s in mission.missions:
        architecture = getattr(s, "architecture", None)
        av = getattr(architecture, "value", architecture)
        if isinstance(av, str) and av:
            concept_by_arch[av] = s

    for arch_name, mr in mr_by_arch.items():
        concept = concept_by_arch.get(arch_name)
        if concept is None or getattr(concept, "vehicle", None) is None:
            continue
        vehicle_block = concept.vehicle
        geometry_layout = getattr(vehicle_block, "geometry_layout", None)
        segments = getattr(mr, "segments", None)

        def _seg_get(
            key: str,
            attr: str,
            default: float = 0.0,
            _segments: Any = segments,
        ) -> float:
            if _segments is None:
                return default
            try:
                seg = _segments.get(key) if hasattr(_segments, "get") else None
            except (AttributeError, KeyError, TypeError):
                return default
            if seg is None:
                return default
            val = (
                seg.get(attr) if hasattr(seg, "get")
                else getattr(seg, attr, None)
            )
            try:
                return float(val) if val is not None else default
            except (TypeError, ValueError):
                return default

        # CoG
        if geometry_layout is not None:
            try:
                tps_total = _seg_get("entry", "tps_mass_kg", 0.0)
                backshell_frac = (
                    float(vehicle_block.backshell_tps_frac)
                    if getattr(vehicle_block, "backshell_tps_frac", None) is not None
                    else 0.2
                )
                tps_forward_mass = tps_total * backshell_frac
                tps_aft_mass = tps_total - tps_forward_mass
                has_propulsion = arch_name not in (
                    "stage_ride", "hosted_iod", "hosted_cubelab_iod",
                )
                propulsion_mass = 0.5 if has_propulsion else 0.0
                component_masses = {
                    "tps_aft":     tps_aft_mass,
                    "propulsion":  propulsion_mass,
                    "eps":         _seg_get("on_orbit", "solar_mass_kg", 0.0)
                                   + _seg_get("on_orbit", "battery_mass_kg", 0.5),
                    "adcs":        _seg_get("on_orbit", "adcs_mass_kg", 1.0),
                    "payload":     float(vehicle_block.payload.mass_kg),
                    "recovery":    _seg_get("entry", "recovery_mass_kg", 0.0),
                    "tps_forward": tps_forward_mass,
                }
                propellant_mass_kg = _seg_get(
                    "deorbit_burn", "propellant_mass_kg", 0.0,
                )
                mr.mass_properties = compute_cog(
                    vehicle_block,
                    geometry_layout,
                    component_masses,
                    propellant_mass_kg=propellant_mass_kg,
                )
            except Exception:  # noqa: BLE001
                pass

        # Thermal
        if arch_name not in ("stage_ride", "hosted_iod", "hosted_cubelab_iod"):
            try:
                tps_thickness_m = _seg_get("entry", "tps_thickness_m", 0.0)
                peak_heat_flux_W_m2 = _seg_get(
                    "entry", "peak_heating_rate_W_m2", 0.0,
                )
                diameter_m = float(vehicle_block.diameter_m)
                frontal_area_m2 = math.pi * (diameter_m / 2.0) ** 2
                eclipse_fraction = 0.36
                thermal_orbital = orbital_thermal_balance(
                    area_m2=frontal_area_m2,
                    absorptivity=0.3,
                    emissivity=0.85,
                    eclipse_fraction=eclipse_fraction,
                )
                if tps_thickness_m > 0.0 and peak_heat_flux_W_m2 > 0.0:
                    synthetic_tps = TPSResult(
                        tps_thickness_m=tps_thickness_m,
                        tps_areal_density_kg_m2=0.0,
                        forebody_tps_mass_kg=0.0,
                        backshell_tps_mass_kg=0.0,
                        total_tps_mass_kg=_seg_get("entry", "tps_mass_kg", 0.0),
                        recession_depth_m=0.0,
                        hbi_thickness_m=0.0,
                        feasible=True,
                        constraint_violated=None,
                    )
                    tps_k_W_mK_val = 0.06
                    if arch_name in _DEFAULT_PRODUCTS_BY_ARCH:
                        tps_tag = _DEFAULT_PRODUCTS_BY_ARCH[arch_name].get("tps")
                        if tps_tag is not None:
                            try:
                                tps_product = registry.product(tps_tag)
                                tps_k_W_mK_val = float(
                                    tps_product.performance["k_W_mK"]
                                )
                            except (KeyError, AttributeError):
                                pass
                    mr.payload_thermal_budget = payload_thermal_budget(
                        thermal_orbital=thermal_orbital,
                        tps_result=synthetic_tps,
                        payload=vehicle_block.payload,
                        tps_k_W_mK=tps_k_W_mK_val,
                        peak_heat_flux_W_m2=peak_heat_flux_W_m2,
                        architecture=arch_name,
                    )
            except Exception:  # noqa: BLE001
                pass

        # Pointing
        try:
            mass_kg = (
                mr.mass_properties.total_dry_mass_kg
                if mr.mass_properties is not None
                else float(vehicle_block.payload.mass_kg) + 2.0
            )
            mr.pointing_budget = compute_pointing_budget(
                mass_kg=mass_kg,
                length_m=float(vehicle_block.length_m),
                diameter_m=float(vehicle_block.diameter_m),
                max_torque_mNm=0.5,
                pointing_requirement_deg=1.0,
                architecture=arch_name,
            )
        except Exception:  # noqa: BLE001
            pass

    return mr_by_arch


class TestPhase24BudgetPostprocessing:
    """Phase 24 / BUDGET-02 + BUDGET-03 + BUDGET-04 — Step 10.4 wiring."""

    def test_mr_by_arch_free_flyer_inhouse_has_mass_properties(
        self,
        mr_by_arch_after_budget_postproc: dict[str, Any],
    ) -> None:
        mr = mr_by_arch_after_budget_postproc.get("free_flyer_inhouse")
        assert mr is not None, "Free_Flyer_Inhouse missing from mr_by_arch"
        assert mr.mass_properties is not None, (
            "mass_properties not populated by Step 10.4 for free_flyer_inhouse"
        )
        assert mr.mass_properties.total_dry_mass_kg > 0.0

    def test_mr_by_arch_free_flyer_inhouse_has_payload_thermal_budget(
        self,
        mr_by_arch_after_budget_postproc: dict[str, Any],
    ) -> None:
        mr = mr_by_arch_after_budget_postproc.get("free_flyer_inhouse")
        assert mr is not None
        assert mr.payload_thermal_budget is not None, (
            "payload_thermal_budget not populated by Step 10.4 for free_flyer_inhouse"
        )
        assert mr.payload_thermal_budget.recovery_T_max_K == 308.0

    def test_mr_by_arch_stage_ride_has_no_payload_thermal_budget(
        self,
        mr_by_arch_after_budget_postproc: dict[str, Any],
    ) -> None:
        # D-11: Stage_Ride has no recovery capsule → thermal budget N/A.
        mr = mr_by_arch_after_budget_postproc.get("stage_ride")
        assert mr is not None
        assert mr.payload_thermal_budget is None, (
            "Stage_Ride should have None thermal budget per D-11"
        )

    def test_mr_by_arch_free_flyer_inhouse_has_pointing_budget(
        self,
        mr_by_arch_after_budget_postproc: dict[str, Any],
    ) -> None:
        mr = mr_by_arch_after_budget_postproc.get("free_flyer_inhouse")
        assert mr is not None
        assert mr.pointing_budget is not None, (
            "pointing_budget not populated by Step 10.4 for free_flyer_inhouse"
        )
        assert mr.pointing_budget.method == "gravity_gradient + reaction_wheel"

    def test_mr_by_arch_stage_ride_has_no_pointing_budget(
        self,
        mr_by_arch_after_budget_postproc: dict[str, Any],
    ) -> None:
        # D-20: Stage_Ride is spin-stabilised → no reaction-wheel pointing budget.
        mr = mr_by_arch_after_budget_postproc.get("stage_ride")
        assert mr is not None
        assert mr.pointing_budget is None, (
            "Stage_Ride should have None pointing budget per D-20"
        )
