"""Phase 19b / Plan 06 — _build_sweep_grid dispatcher + _build_l2_grid + _build_robustness_grid + OnOrbit overrides (TRADES-01)."""
from __future__ import annotations

import math
import types
from pathlib import Path

import pytest


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _load_mission():
    from process.validate import validate_mission
    return validate_mission("MISSION.yaml")


def _scenario(name: str, mission):
    return next(s for s in mission.missions if s.name == name)


# ─────────────────────────────────────────────────────────────────────────────
# Tests 1, 2, 7 — top-level grid count from MISSION.yaml
# ─────────────────────────────────────────────────────────────────────────────

def test_build_sweep_grid_total_count_is_57() -> None:
    """Test 1: total grid size = 36 + 42 + 5 + 5 + 5 = 93 (Hosted_IOD uses hosted_sweep)."""
    from process.solution_space import _build_sweep_grid
    m = _load_mission()
    grid = _build_sweep_grid(m)
    assert len(grid) == 93, f"Expected 93 design points, got {len(grid)}"


def test_build_sweep_grid_per_concept_counts() -> None:
    """Test 2: per-scenario counts (36 / 42 / 5 / 5 / 5); Hosted_IOD uses hosted_sweep (42 pts)."""
    from process.solution_space import _build_sweep_grid
    m = _load_mission()
    grid = _build_sweep_grid(m)
    counts = {}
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


def test_count_full_factorial_matches_grid_length() -> None:
    """Test 7: _count_full_factorial returns len(_build_sweep_grid)."""
    from process.solution_space import _build_sweep_grid, _count_full_factorial
    m = _load_mission()
    assert _count_full_factorial(m) == len(_build_sweep_grid(m)) == 93


# ─────────────────────────────────────────────────────────────────────────────
# Tests 3, 4 — _build_l2_grid behaviour
# ─────────────────────────────────────────────────────────────────────────────

def test_build_l2_grid_inhouse_36_points_diameter_factor_conversion() -> None:
    """Test 3: Free_Flyer_Inhouse l2 grid is 36 points; diameter_m converts to factor; vel pinned to 0.0."""
    from process.solution_space import _build_l2_grid
    m = _load_mission()
    inhouse = _scenario("Free_Flyer_Inhouse", m)
    sub = _build_l2_grid(inhouse, m.shared)
    assert len(sub) == 36

    # All entry_vel_offset_kms are pinned to 0.0
    assert all(p["entry_vel_offset_kms"] == 0.0 for p in sub)

    # All sweep_type are "l2_optimization"
    assert all(p["sweep_type"] == "l2_optimization" for p in sub)

    # diameter_sweep_factor values = [0.65 / 0.75, 0.75 / 0.75, 0.85 / 0.75]
    diam_factors = sorted({round(p["diameter_sweep_factor"], 9) for p in sub})
    expected = sorted([round(0.65 / 0.75, 9), 1.0, round(0.85 / 0.75, 9)])
    assert diam_factors == expected, f"Got factors: {diam_factors}, expected {expected}"


def test_build_l2_grid_shared_fallback_when_concept_axis_missing() -> None:
    """Test 4: When concept.l2_trades omits an axis, shared.* is used (D-2)."""
    from process.solution_space import _build_l2_grid

    # Synthetic scenario: l2_trades defines only orbit_alt_km; struct/diameter come from shared
    class _Scenario:
        name = "Synthetic"
        diameter_m = 0.75  # used for diameter_m conversion if l2_trades had it
        l2_trades = {"orbit_alt_km": [100.0, 200.0]}  # only orbit; struct + diameter missing
        struct_mass_frac = 0.18

    class _Shared:
        # SweepParam-like shape: hasattr(.sweep)
        struct_mass_frac = types.SimpleNamespace(value=0.18, sweep=[0.15, 0.18])
        diameter_sweep_factor = None  # falls back to default [1.0]
        orbit_alt_km = None

    grid = _build_l2_grid(_Scenario(), _Shared())
    # 2 orbits × 2 struct (from shared) × 1 diameter (default 1.0) × 1 vel (pinned 0.0) = 4
    assert len(grid) == 4, f"Got {len(grid)} points"
    struct_vals = sorted({p["struct_mass_frac"] for p in grid})
    assert struct_vals == [0.15, 0.18], f"shared.struct_mass_frac fallback failed: {struct_vals}"
    assert all(p["diameter_sweep_factor"] == 1.0 for p in grid)


# ─────────────────────────────────────────────────────────────────────────────
# Tests 5, 6 — _build_robustness_grid behaviour
# ─────────────────────────────────────────────────────────────────────────────

def test_build_robustness_grid_stage_ride() -> None:
    """Test 5: Stage_Ride robustness sweep produces 5 points with entry_vel_offset_kms axis."""
    from process.solution_space import _build_robustness_grid
    m = _load_mission()
    sr = _scenario("Stage_Ride", m)
    grid = _build_robustness_grid(sr)
    assert len(grid) == 5
    vels = sorted(p["entry_vel_offset_kms"] for p in grid)
    assert vels == [-0.5, 0.0, 0.5, 1.0, 1.5]
    assert all(p["axis_name"] == "entry_vel_offset_kms" for p in grid)
    assert all(p["sweep_type"] == "robustness" for p in grid)
    assert all(p["orbit_alt_km"] == 550.0 for p in grid)
    assert all(p["mission_duration_days"] is None for p in grid)
    assert all(p["bus_power_allocation_w"] is None for p in grid)


def test_build_robustness_grid_hosted_iod() -> None:
    """Test 6: Hosted_IOD uses hosted_sweep (42 pts, sweep_type='hosted_sweep'); not robustness."""
    from process.solution_space import _build_sweep_grid
    m = _load_mission()
    grid = _build_sweep_grid(m)
    hosted_pts = [g for g in grid if g["scenario_obj"].name == "Hosted_IOD"]
    assert len(hosted_pts) == 42
    assert all(p["sweep_type"] == "hosted_sweep" for p in hosted_pts)
    assert all(p["axis_name"] is None for p in hosted_pts)


# ─────────────────────────────────────────────────────────────────────────────
# Test 8 — OnOrbit.evaluate honours params_override
# ─────────────────────────────────────────────────────────────────────────────

def test_on_orbit_evaluate_honours_mission_duration_override() -> None:
    """Test 8: OnOrbit reads mission_duration_days from params_override when present.

    Primary-battery sizing is linear in mission duration, so reducing duration
    must reduce battery_mass_kg (a falsifiable physical assertion).
    """
    from missions.segments.on_orbit import OnOrbit
    from core.data import Data
    from core.state import MissionState
    from core.vehicle import Vehicle, Geometry, Payload
    from analyses.base import AnalysisSet

    # primary-battery + UHF + spin to match Stage_Ride/Hosted_IOD characteristic
    seg = OnOrbit(
        duration_days=30.0,
        adcs_type="spin",
        comms_link_type="uhf",
        power_architecture="primary_battery",
        payload_avg_power_W=15.0,
    )

    # Minimal vehicle + state — only what OnOrbit reads (geometry.diameter_m, mass_kg)
    geometry = Geometry(diameter_m=0.5, length_m=0.65, Cd=1.05)
    payload = Payload(
        mass_kg=10.0,
        volume_m3=0.001,
        biology_min_duration_days=7.0,
        temperature_limits_K=(274.0, 310.0),
    )
    vehicle = Vehicle(tag="t", geometry=geometry, payload=payload)

    def _state() -> MissionState:
        dp = types.SimpleNamespace(
            orbit_alt_km=550.0, inclination_deg=97.5,
            launch_vehicle="rocketlab_electron",
        )
        return MissionState.initial(vehicle, dp)

    analyses = AnalysisSet(
        trajectory=object(), thermal=object(), mass=object(), orbital=object(),
        power=object(), comms=object(), deorbit=object(), cost=object(),
        regulatory=object(), insurance=object(), operations=object(), launch_integration=object(),
    )

    # Baseline: 30 days (constructor default)
    res_30, _ = seg.evaluate(vehicle, _state(), analyses, registry=None)
    bat_30 = res_30["battery_mass_kg"]

    # Override to 14 days
    res_14, _ = seg.evaluate(vehicle, _state(), analyses, registry=None,
                             params_override={"mission_duration_days": 14.0})
    bat_14 = res_14["battery_mass_kg"]

    assert bat_14 < bat_30, (
        f"Expected battery mass to shrink when duration drops 30→14 days; "
        f"got bat_30={bat_30}, bat_14={bat_14}"
    )
    # And bat_14 / bat_30 should be ~14/30 = 0.467 (primary_battery is linear in days)
    ratio = bat_14 / bat_30
    assert 0.40 < ratio < 0.55, f"Linear-in-duration assertion violated: ratio={ratio}"
