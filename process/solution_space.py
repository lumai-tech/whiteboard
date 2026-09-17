"""Parallel parametric sweep engine — outputs/solution_space.parquet (MDA-07, MDA-08, MDA-09, MDA-15).

Usage (called from process/run.py after multiprocessing start method is set to 'spawn'):
    from process.solution_space import run_sweep
    df = run_sweep(mission, data, methods, workers=4)

CRITICAL:
- The 'spawn' start method must be set in run.py main() BEFORE calling run_sweep().
  run_sweep() asserts it is already set via multiprocessing.get_start_method() == "spawn".
- Pool.map() is used (not imap_unordered) to preserve deterministic row order.
"""
from __future__ import annotations

import itertools
import multiprocessing
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from analyses.types import WBSItem
from process.runtime_mode import USE_SEGMENT_WALKER
from process.steps.hosted_tps import (
    HostedScenarioInputs,
    hosted_row_fields,
    is_hosted_cubelab_iod,
    non_hosted_row_fields,
)
from schema.solution_space_schema import SOLUTION_SPACE_SCHEMA

# ---------------------------------------------------------------------------
# Sweep grid helpers
# ---------------------------------------------------------------------------


def _clear_unsized_hosted_tps_fields(base: dict[str, Any]) -> None:
    """Remove inherited TPS values while a hosted row awaits the corridor.

    The segment-walker adapter uses zero as its legacy sentinel for an absent
    entry segment.  That is suitable for legacy consumers, but it is not valid
    evidence for a hosted sweep row: a zero TPS mass asserts that the row has
    been sized.  The post-corridor enrichment step is the sole producer of
    these fields for hosted rows.
    """
    base.pop("tps_mass_kg", None)
    base.pop("tps_thickness_m", None)

def _extract_sweep_values(param: Any) -> list[float]:
    """Extract list of sweep values from a SweepParam, dict, or scalar."""
    if isinstance(param, dict):
        if "sweep" in param and param["sweep"] is not None:
            return [float(v) for v in param["sweep"]]
        if "value" in param:
            return [float(param["value"])]
    if hasattr(param, "sweep") and param.sweep is not None:
        return [float(v) for v in param.sweep]
    if hasattr(param, "value"):
        return [float(param.value)]
    return [float(param)]


def _build_sweep_grid(mission: Any) -> list[dict[str, Any]]:
    """Build sorted full grid of design points across all concepts (Phase 19b dispatcher).

    Each concept is routed to:
      - _build_l2_grid    if concept.l2_trades is not None (optimisation full factorial)
      - _build_robustness_grid if concept.robustness_sweep is not None (single-axis sweep)
      - skipped         if neither block is present (concept produces nominal-only result
                        via run_arch_selection in process/arch_select.py)
    """
    grid: list[dict[str, Any]] = []
    for scenario in mission.missions:
        if getattr(scenario, "l2_trades", None) is not None:
            grid.extend(_build_l2_grid(scenario, mission.shared))
        elif getattr(scenario, "hosted_sweep", None) is not None:
            grid.extend(_build_hosted_sweep_grid(scenario))
        elif getattr(scenario, "robustness_sweep", None) is not None:
            grid.extend(_build_robustness_grid(scenario))
        # else: nominal-only; not part of the sweep grid.
    grid.sort(key=lambda g: (
        g["scenario_obj"].name,
        g.get("orbit_alt_km", 0),
        g.get("struct_mass_frac", 0),
        g.get("diameter_sweep_factor", 1.0),
        g.get("entry_vel_offset_kms", 0),
        g.get("axis_value", 0),
    ))
    return grid


def _build_l2_grid(scenario: Any, shared: Any) -> list[dict[str, Any]]:
    """L2 optimisation full factorial. Per-concept axes override mission.shared.

    Phase 19b D-2: when scenario.l2_trades defines an axis, use those values;
    otherwise fall back to mission.shared. `diameter_m` in l2_trades is an absolute
    value in metres and is converted to diameter_sweep_factor = d / scenario.diameter_m.
    entry_vel_offset_kms is FIXED at 0.0 for l2_optimization grid points (it is a
    robustness axis on Stage_Ride, not a design variable for the optimisation).
    """
    lt = scenario.l2_trades
    # orbit_alt_km — per-concept override or shared fallback
    orbit_alts: list[float] = (
        [float(v) for v in lt["orbit_alt_km"]]
        if "orbit_alt_km" in lt and lt["orbit_alt_km"] is not None
        else _extract_sweep_values(shared.orbit_alt_km)
    )
    # struct_mass_frac — per-concept override or shared fallback
    if "struct_mass_frac" in lt and lt["struct_mass_frac"] is not None:
        struct_fracs: list[float] = [float(v) for v in lt["struct_mass_frac"]]
    elif shared.struct_mass_frac is not None:
        struct_fracs = _extract_sweep_values(shared.struct_mass_frac)
    else:
        struct_fracs = [0.18]
    # diameter_m (absolute, metres) → diameter_sweep_factor (relative)
    if "diameter_m" in lt and lt["diameter_m"]:
        diam_factors: list[float] = [
            float(d) / float(scenario.diameter_m) for d in lt["diameter_m"]
        ]
    elif shared.diameter_sweep_factor is not None:
        diam_factors = _extract_sweep_values(shared.diameter_sweep_factor)
    else:
        diam_factors = [1.0]
    # entry_vel_offset_kms — PINNED to 0.0 for L2 optimisation (D-2)
    vel_offsets: list[float] = [0.0]

    grid: list[dict[str, Any]] = []
    for o, s, d, v in itertools.product(orbit_alts, struct_fracs, diam_factors, vel_offsets):
        grid.append({
            "scenario_obj": scenario,
            "sweep_type": "l2_optimization",
            "orbit_alt_km": o,
            "struct_mass_frac": s,
            "diameter_sweep_factor": d,
            "entry_vel_offset_kms": v,
        })
    return grid


def _build_robustness_grid(scenario: Any) -> list[dict[str, Any]]:
    """Robustness sweep grid — one design point per robustness_sweep value (D-3).

    The single sweep axis varies; the other four standard sweep axes
    (orbit_alt_km, struct_mass_frac, diameter_sweep_factor, entry_vel_offset_kms)
    take fixed defaults so the worker schema stays consistent. New per-axis values
    (mission_duration_days, bus_power_allocation_w) are placed on the grid point
    and consumed by _run_single_v4 → OnOrbit.evaluate.

    Note on orbit_alt_km nominal: scenario.diameter_m / struct_mass_frac come from
    the concept's vehicle sizing fields (not its design_point), so we read those
    directly. The orbit altitude nominal is 550 km (matches Phase 18 design point
    default and the rocketlab_electron catalogue).
    """
    rs = scenario.robustness_sweep
    axis_name: str = rs["axis"]
    values: list[float] = [float(v) for v in rs["values"]]
    # Defaults for the other 4 axes (kept consistent with worker schema)
    default_orbit_alt = 550.0
    default_struct = float(getattr(scenario, "struct_mass_frac", None) or 0.18)
    grid: list[dict[str, Any]] = []
    for v in values:
        grid.append({
            "scenario_obj": scenario,
            "sweep_type": "robustness",
            "axis_name": axis_name,
            "axis_value": v,
            # Standard sweep axes — vary only if this is the robustness axis, else hold default
            "orbit_alt_km": v if axis_name == "orbit_alt_km" else default_orbit_alt,
            "struct_mass_frac": default_struct,
            "diameter_sweep_factor": 1.0,
            "entry_vel_offset_kms": v if axis_name == "entry_vel_offset_kms" else 0.0,
            # New per-axis params (consumed by _run_single_v4 → OnOrbit)
            "mission_duration_days": v if axis_name == "mission_duration_days" else None,
            "bus_power_allocation_w": v if axis_name == "bus_power_allocation_w" else None,
        })
    return grid


def _build_hosted_sweep_grid(scenario: Any) -> list[dict[str, Any]]:
    """Hosted_IOD 2-axis full factorial: orbit_alt_km × mission_duration_days.

    All other standard sweep axes (struct_mass_frac, diameter_sweep_factor,
    entry_vel_offset_kms) are pinned at design-point defaults — Hosted_IOD has
    no TPS geometry trade and no re-entry velocity sweep.

    The 42-point grid (6 alts × 7 durations) replaces the old 6-point
    single-axis robustness_sweep and enables the science-window feasibility
    window to be visualised on a 2D scatter.
    """
    hs = scenario.hosted_sweep
    orbit_alts: list[float] = [float(v) for v in hs["orbit_alt_km"]]
    durations: list[float] = [float(v) for v in hs["mission_duration_days"]]
    default_struct = float(getattr(scenario, "struct_mass_frac", None) or 0.18)
    grid: list[dict[str, Any]] = []
    for alt, dur in itertools.product(orbit_alts, durations):
        grid.append({
            "scenario_obj": scenario,
            "sweep_type": "hosted_sweep",
            "axis_name": None,
            "orbit_alt_km": alt,
            "struct_mass_frac": default_struct,
            "diameter_sweep_factor": 1.0,
            "entry_vel_offset_kms": 0.0,
            "mission_duration_days": dur,
            "bus_power_allocation_w": None,
        })
    return grid


def _count_full_factorial(mission: Any) -> int:
    """Phase 19b: delegate to _build_sweep_grid for accurate count.

    The previous heuristic (n_orbit × n_struct × n_diam × n_vel × n_scenarios)
    overcounts when per-concept robustness sweeps replace l2_trades. Now we
    materialise the full grid and return its length. The cost is one extra
    O(N) pass which is negligible relative to the parallel MDA sweep.
    """
    return len(_build_sweep_grid(mission))


# ---------------------------------------------------------------------------
# WBS items loader — loads from data/wbs_template.yaml, filtered by scenario
# ---------------------------------------------------------------------------

def _load_wbs_items(scenario_name: str) -> list[WBSItem]:
    """Load WBS line items for a scenario from data/wbs_template.yaml.

    Items with no 'scenario' field apply to all scenarios.
    Items with 'scenario' field are included only when they match the scenario.
    """
    wbs_path = Path("data/wbs_template.yaml")
    if not wbs_path.exists():
        return []
    try:
        raw = yaml.safe_load(wbs_path.read_text())
        template = raw.get("wbs_template", [])
        is_orbital = "orbital" in scenario_name.lower()
        items: list[WBSItem] = []
        for entry in template:
            item_scenario = entry.get("scenario")
            if item_scenario is None:
                # Common to all scenarios
                items.append(WBSItem(
                    wbs_id=entry["wbs_id"],
                    description=entry["description"],
                    labour_hours=float(entry["labour_hours"]),
                    rate_GBP_per_hour=float(entry["rate_GBP_per_hour"]),
                    hardware_cost_GBP=float(entry["hardware_cost_GBP"]),
                ))
            elif item_scenario == "Scenario_A" and not is_orbital:
                items.append(WBSItem(
                    wbs_id=entry["wbs_id"],
                    description=entry["description"],
                    labour_hours=float(entry["labour_hours"]),
                    rate_GBP_per_hour=float(entry["rate_GBP_per_hour"]),
                    hardware_cost_GBP=float(entry["hardware_cost_GBP"]),
                ))
            elif item_scenario == "Scenario_B" and is_orbital:
                items.append(WBSItem(
                    wbs_id=entry["wbs_id"],
                    description=entry["description"],
                    labour_hours=float(entry["labour_hours"]),
                    rate_GBP_per_hour=float(entry["rate_GBP_per_hour"]),
                    hardware_cost_GBP=float(entry["hardware_cost_GBP"]),
                ))
        return items
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Phase 18 / ARCH-04 — Segment walker sweep worker
# ---------------------------------------------------------------------------

def _run_single_v4(args: tuple[dict[str, Any], dict[str, Any], dict[str, Any]]) -> dict[str, Any]:
    """Phase 18 / ARCH-04 — segment walker sweep worker.

    Constructs MDA/AnalysisSet/Vehicle/Mission INSIDE the worker to satisfy
    Pool.map pickle constraints (CONTEXT.md Decision 4 / RESEARCH.md Pitfall 1).
    All imports are local so the worker process imports them after spawn fork.

    Only reachable when _USE_SEGMENT_WALKER=True (flag gates the worker selection
    in run_sweep). For Task 2, this function exists but is never called (flag=False).

    ARCH-04 parity: builds params_override with sweep-modified trajectory and
    mass inputs, then passes it via MDA.run(params_override=...) so Entry and
    StageDisposalRide use consistent swept inputs.
    """
    grid_point, data, methods = args
    scenario_obj = grid_point["scenario_obj"]
    orbit_alt_km = float(grid_point["orbit_alt_km"])
    struct_frac = float(grid_point["struct_mass_frac"])
    diam_factor = float(grid_point["diameter_sweep_factor"])
    vel_offset = float(grid_point["entry_vel_offset_kms"])

    # Local imports — required so worker process re-imports them after spawn fork.
    import copy  # noqa: PLC0415
    from analyses.base import AnalysisSet  # noqa: PLC0415
    from analyses.stubs import (  # noqa: PLC0415
        InsuranceAnalysisStub,
        LaunchIntegrationAnalysisStub,
        OperationsAnalysisStub,
        RegulatoryAnalysisStub,
    )
    from process.mda import MDA  # noqa: PLC0415
    # NOTE: imports from process.run MUST be inside this function body only —
    # never at module level. solution_space.py is imported by run.py at module
    # load; a module-level `from process.run import ...` would create a circular
    # import (run -> solution_space -> run).
    from process.run import (  # noqa: PLC0415
        _build_mission_for_concept,
        _build_vehicle_from_concept,
        _mission_results_to_legacy_dict,
    )

    # --- Derive actual swept physical values ---
    actual_diameter_m = float(scenario_obj.diameter_m) * diam_factor
    actual_entry_mass_kg = float(scenario_obj.entry_mass_kg)

    # --- Apply velocity offset to trajectory_class dict ---
    traj_class_name = scenario_obj.trajectory_class
    traj_class_data = copy.deepcopy(data["trajectory_classes"][traj_class_name])
    base_entry_vel_kms = float(traj_class_data["entry_velocity_kms"])
    actual_entry_velocity_kms = base_entry_vel_kms + vel_offset
    traj_class_data["entry_velocity_kms"] = actual_entry_velocity_kms

    # --- Build scenario dict with swept values ---
    scenario_dict = scenario_obj.model_dump()
    scenario_dict["orbit_alt_km"] = orbit_alt_km
    scenario_dict["struct_mass_frac"] = struct_frac
    scenario_dict["diameter_m"] = actual_diameter_m
    scenario_dict["entry_mass_kg"] = actual_entry_mass_kg

    # --- Build constraints dict ---
    constraints_dict = data.get("constraints", {})
    constraints = {k: v for k, v in constraints_dict.items() if v is not None}

    # --- Build params_override ---
    # This is the key ARCH-04 parity fix: Entry/StageDisposalRide use params_override
    # when provided, reading diameter_m, struct_mass_frac, trajectory_class (with velocity
    # offset applied), entry_mass_kg, nose_radius_ratio, backshell_tps_frac, and cd
    # from it — exactly matching previous legacy scalar input semantics.
    #
    # CRITICAL: nose_radius_ratio and backshell_tps_frac MUST come from the MissionConcept
    # (MISSION.yaml), not from the v4 Geometry dataclass. Geometry does not carry these
    # fields (defaults to 0.16/0.08 via getattr), but MISSION.yaml specifies 0.5/0.08.
    # Without this, Sutton-Graves heating scales as 1/sqrt(0.12) vs 1/sqrt(0.375) —
    # a 1.77x factor — causing the TPS mass and total_mass divergence (ARCH-04 failure).
    params_override: dict[str, Any] = {
        "scenario_name": scenario_obj.name,
        "dry_mass_initial_kg": float(scenario_obj.dry_mass_initial_kg),
        "payload_mass_kg": float(scenario_obj.payload_mass_kg),
        "avionics_mass_kg": float(scenario_obj.avionics_mass_kg) if scenario_obj.avionics_mass_kg else 0.0,
        "struct_mass_frac": struct_frac,
        "mass_growth_frac": float(scenario_dict.get("mass_growth_frac") or 0.15),
        "trajectory_class": traj_class_data,   # pre-modified with velocity offset
        "material": data["tps_candidates"][scenario_obj.tps_material],
        "constraints": constraints,
        "atmosphere": {"rho0_kg_m3": 1.226, "hd_km": 7.256, "T_env_K": 300.0},
        # Scalar extensions for entry/orbit sweep overrides.
        "diameter_m": actual_diameter_m,
        "cd": float(scenario_obj.cd),
        "nose_radius_ratio": float(scenario_obj.nose_radius_ratio) if scenario_obj.nose_radius_ratio is not None else 0.16,
        "backshell_tps_frac": float(scenario_obj.backshell_tps_frac) if scenario_obj.backshell_tps_frac is not None else 0.08,
        "orbit_alt_km": orbit_alt_km,
        "entry_mass_kg": actual_entry_mass_kg,
        "payload_avg_power_W": float(data.get("payload_avg_power_W", 15.0)),
    }

    # Phase 19b — additional axes used by robustness sweeps (Hosted_IOD, FF_Bus).
    # Only inject when non-None so l2_optimization grid points (which set these to
    # None) leave OnOrbit's defaults untouched.
    if grid_point.get("mission_duration_days") is not None:
        params_override["mission_duration_days"] = grid_point["mission_duration_days"]
    if grid_point.get("bus_power_allocation_w") is not None:
        params_override["average_power_W"] = grid_point["bus_power_allocation_w"]

    # --- Build methods_override ---
    methods_override: dict[str, Any] = methods

    # --- Inject mission-level shared params (CO-03) so factories read the correct
    #     orbit_alt_km / inclination_deg. model_copy creates a shallow copy; we
    #     update only the shared field — other fields remain unchanged.
    mission_shared = data.get("mission_shared")
    if mission_shared is not None:
        scenario_with_shared = scenario_obj.model_copy(update={"shared": mission_shared})
    else:
        scenario_with_shared = scenario_obj

    # --- Build vehicle from the swept concept (diameter_m updated for physics) ---
    # Pydantic v2: model_copy is the immutable-update pattern.
    concept = scenario_with_shared.model_copy(update={"diameter_m": actual_diameter_m})
    vehicle = _build_vehicle_from_concept(concept)

    # --- Build architecture Mission (uses concept with shared injected so factories
    #     read orbit_alt_km / inclination_deg from concept.shared) ---
    mission_obj = _build_mission_for_concept(scenario_with_shared)

    # --- Inject swept orbit_alt_km into Mission.design_point ---
    # MissionState.initial() reads state.orbit.alt_km from design_point.orbit_alt_km,
    # which OnOrbit uses for orbital period / eclipse fraction / battery sizing.
    # Architecture factories hardcode orbit_alt_km=550.0; we must override it here so
    # the OnOrbit subsystem masses match the expected swept orbit_alt_km behavior.
    mission_obj.design_point.orbit_alt_km = orbit_alt_km

    analyses = AnalysisSet(
        trajectory=object(), thermal=object(), mass=object(), orbital=object(),
        power=object(), comms=object(), deorbit=object(), cost=object(),
        regulatory=RegulatoryAnalysisStub(),
        insurance=InsuranceAnalysisStub(),
        operations=OperationsAnalysisStub(),
        launch_integration=LaunchIntegrationAnalysisStub(),
    )

    # Phase 19 / CO-01: construct per-worker SupplyRegistry from the catalogue dir.
    # Path objects are picklable; registry is constructed inside the worker after fork.
    catalogue_dir = data.get("catalogue_dir")
    if catalogue_dir is not None and catalogue_dir.exists():
        from supply.registry import SupplyRegistry as _SR  # noqa: PLC0415
        worker_registry = _SR(catalogue_dir)
    else:
        worker_registry = None

    # Pass params_override and methods_override through MDA.run() so that
    # Entry/StageDisposalRide segments receive the sweep-modified values.
    mr = MDA(analyses).run(
        vehicle, mission_obj, registry=worker_registry,
        params_override=params_override,
        methods_override=methods_override,
    )

    # Convert MissionResults -> row dict matching the existing solution_space.parquet schema.
    base = _mission_results_to_legacy_dict(mr, elapsed_s=0.0)

    # Add sweep coordinate columns and schema columns not in the legacy adapter.
    base["scenario"] = scenario_obj.name
    base["schema_version"] = "2.0.0"
    base["orbit_alt_km"] = orbit_alt_km
    base["struct_mass_frac"] = struct_frac
    base["diameter_sweep_factor"] = diam_factor
    base["entry_vel_offset_kms"] = vel_offset
    base["entry_mass_kg"] = actual_entry_mass_kg
    base["diameter_m"] = actual_diameter_m
    # v5.2 — sweep metadata
    base["sweep_type"] = grid_point.get("sweep_type", "l2_optimization")
    base["axis_name"] = grid_point.get("axis_name")
    base["mission_duration_days"] = grid_point.get("mission_duration_days")

    # Fields not in _mission_results_to_legacy_dict —
    # populate with segment data or sentinel zeros.
    from core.data import Data  # noqa: PLC0415
    entry_seg: Data | None = (
        mr.segments.get("entry") or mr.segments.get("stage_disposal_ride")
    )
    base["heat_load_J"] = entry_seg.get("heat_load_J", 0.0) if entry_seg else 0.0
    base["shear_proxy_Pa"] = entry_seg.get("shear_proxy_Pa", 0.0) if entry_seg else 0.0
    base["tps_thickness_m"] = entry_seg.get("tps_thickness_m", 0.0) if entry_seg else 0.0
    base["recovery_mass_kg"] = entry_seg.get("recovery_mass_kg", 0.0) if entry_seg else 0.0

    on_orbit_seg: Data | None = mr.segments.get("on_orbit")
    base["adcs_mass_kg"] = on_orbit_seg.get("adcs_mass_kg", 0.0) if on_orbit_seg else 0.0
    base["comms_mass_kg"] = on_orbit_seg.get("comms_mass_kg", 0.0) if on_orbit_seg else 0.0
    base["battery_mass_kg"] = on_orbit_seg.get("battery_mass_kg", 0.0) if on_orbit_seg else 0.0
    base["solar_mass_kg"] = on_orbit_seg.get("solar_mass_kg", 0.0) if on_orbit_seg else 0.0
    base["thermal_ctrl_mass_kg"] = on_orbit_seg.get("thermal_ctrl_mass_kg", 0.0) if on_orbit_seg else 0.0
    base["harness_mass_kg"] = on_orbit_seg.get("harness_mass_kg", 0.0) if on_orbit_seg else 0.0

    # v5.1: HARLEM sweep fields — Hosted_IOD only (ANALYSIS-SPEC §3.3–3.6).
    #
    # The sizing itself lives in `process.steps.hosted_tps` and is called from
    # exactly two places: here with `corridor=None`, and from the post-corridor
    # enrichment step with the real heat load. It is not reimplemented there.
    #
    # `corridor=None` is not a limitation being papered over — it is the honest
    # state at Step 5. The corridor artefact is Step 7, so the only corridor this
    # sweep could read is a *previous* run's file. That is what TD-054 recorded:
    # measured, a warm run gave tps_mass_kg 0.0120-0.0153 and a cold run 0.0, a
    # divergence `make verify-cold-warm` now forbids. So the sweep declines to
    # size the TPS, and leaves the two sized fields absent rather than zero;
    # enrichment fills them once the corridor exists.
    #
    # Architecture-keyed rather than name-keyed. The previous
    # `scenario_obj.name == "Hosted_IOD"` did fire — this grid iterates
    # `mission.missions`, whose `.name` is the concept name — but it coupled the
    # dispatch to a renameable string. `architecture` is the stable internal key,
    # and the same declared-property dispatch already builds this grid at line 58.
    if is_hosted_cubelab_iod(scenario_obj):
        _clear_unsized_hosted_tps_fields(base)
        _host_dur = float(
            getattr(scenario_obj, "mission_duration_days", 90.0) or 90.0
        )
        if grid_point.get("mission_duration_days") is not None:
            _host_dur = float(grid_point["mission_duration_days"])
        base.update(
            hosted_row_fields(
                scenario=HostedScenarioInputs.from_scenario(scenario_obj),
                corridor=None,
                orbit_alt_km=orbit_alt_km,
                host_duration_days=_host_dur,
                row_subsystem_mass_kg=float(base.get("subsystem_mass_kg") or 0.0),
                row_entry_mass_kg=float(base.get("entry_mass_kg") or 0.0),
                row_tps_mass_kg=float(base.get("tps_mass_kg") or 0.0),
            )
        )
    else:
        base.update(
            non_hosted_row_fields(
                row_entry_mass_kg=float(base.get("entry_mass_kg") or 0.0),
                row_total_mass_kg=float(base.get("total_mass_kg") or 0.0),
            )
        )

    # Cost estimates for sweep row enrichment.
    # The same inputs (scenario_dict, subsystems.propulsion_type) produce the same costs.
    from analyses.cost.cost import parametric_cost, wbs_cost  # noqa: PLC0415
    try:
        _scenario_dict_cost = scenario_obj.model_dump()
        cost_inputs = _scenario_dict_cost.get("cost_inputs", {}) or {}
        team_size = int(cost_inputs.get("team_size", 5))
        schedule_months = int(cost_inputs.get("schedule_months", 24))
        blended_rate_GBP = float(cost_inputs.get("blended_rate_GBP", 800.0))  # noqa: N806
        _subs_cost = _scenario_dict_cost.get("subsystems", {}) or {}
        is_orbital = _subs_cost.get("propulsion_type", "none") not in ("none", "", None)
        launch_cost_GBP = float(  # noqa: N806
            cost_inputs.get("launch_cost_GBP", 2_000_000.0 if is_orbital else 500_000.0)
        )
        test_burden = float(cost_inputs.get("test_burden_fraction", 0.15))
        para_result = parametric_cost(team_size, schedule_months, blended_rate_GBP, launch_cost_GBP, test_burden)
        cost_parametric_GBP = float(para_result.total_GBP) if para_result is not None else None  # noqa: N806
        wbs_items = _load_wbs_items(_scenario_dict_cost.get("name", ""))
        if wbs_items:
            wbs_result = wbs_cost(wbs_items)
            cost_wbs_GBP = float(wbs_result.total_GBP) if wbs_result is not None else None  # noqa: N806
        else:
            cost_wbs_GBP = None  # noqa: N806
    except Exception:
        cost_parametric_GBP = None  # noqa: N806
        cost_wbs_GBP = None  # noqa: N806

    base["cost_parametric_GBP"] = cost_parametric_GBP
    base["cost_wbs_GBP"] = cost_wbs_GBP
    # is_nominal and maut_score are post-processing derived — set in run_sweep after pool.
    base["is_nominal"] = False
    base["maut_score"] = None

    return base


# ---------------------------------------------------------------------------
# Main sweep runner
# ---------------------------------------------------------------------------

def run_sweep(
    mission: Any,
    data: dict[str, Any],
    methods: dict[str, Any],
    workers: int,
) -> pd.DataFrame:
    """Run the full factorial parametric sweep and return the resulting frame.

    Does not write `outputs/solution_space.parquet`; see
    `process.steps.solution_space_publication` for the single writer (TD-055).

    Preconditions:
    - multiprocessing start method must already be set to 'spawn' in the
      calling process (set in run.py main()). This function asserts that.
    - data dict must contain 'trajectory_classes' and 'tps_candidates' keys.
    - methods dict must match the segment-walker analysis dispatch expectations.

    Parameters
    ----------
    mission:
        Parsed MissionModel from validate_mission().
    data:
        Loaded data dict from _load_data() in process/run.py.
    methods:
        Methods dispatch dict built from mission.methods in process/run.py.
    workers:
        Number of multiprocessing Pool workers.
    output_path:
        Path to write Parquet file (parent directory must exist or is created).

    Returns
    -------
    pd.DataFrame with all SOLUTION_SPACE_SCHEMA columns.

    Raises
    ------
    SystemExit:
        If full factorial count exceeds max_design_points in MISSION.yaml.
    AssertionError:
        If multiprocessing start method is not 'spawn', or if any
        SOLUTION_SPACE_SCHEMA column is missing from the output.
    """
    # Guard: spawn start method must already be set by caller (run.py main())
    assert multiprocessing.get_start_method() == "spawn", (
        "run_sweep requires multiprocessing start method 'spawn'. "
        "Set it in run.py main() before calling run_sweep()."
    )

    # Guard: full factorial count check BEFORE starting any workers
    n = _count_full_factorial(mission)
    max_dp = (
        mission.solution_space.max_design_points
        if mission.solution_space is not None and mission.solution_space.max_design_points is not None
        else 2000
    )
    if n > max_dp:
        raise SystemExit(
            f"Full factorial sweep would produce {n} design points, exceeding "
            f"max_design_points ({max_dp}). Reduce sweep granularity or increase "
            f"max_design_points in MISSION.yaml."
        )

    print(f"Starting full factorial sweep: {n} design points, {workers} workers")

    # Build sorted, deterministic grid
    grid = _build_sweep_grid(mission)

    # Inject mission constraints into data dict for worker access.
    constraints_dict = mission.constraints.model_dump() if mission.constraints else {}
    data_with_constraints = dict(data)
    data_with_constraints["constraints"] = constraints_dict

    # Phase 7 (MDA-03/04): load catalogues ONCE for the entire sweep and pass via the data dict.
    # Plain list[dict] payloads -> picklable for Pool workers (RESEARCH Pitfall 5).
    data_with_constraints["adcs_catalogue"] = yaml.safe_load(
        Path("data/adcs_components.yaml").read_text()
    )["adcs_components"]
    data_with_constraints["comms_catalogue"] = yaml.safe_load(
        Path("data/comms_components.yaml").read_text()
    )["comms_components"]
    data_with_constraints["power_modes"] = yaml.safe_load(
        Path("data/power_modes.yaml").read_text()
    )["power_modes"]

    # Average payload power — Phase 7 orbital loop input.
    # Falls back to 15.0 W if not declared in MISSION.yaml shared section.
    avg_power_W: float = 15.0  # noqa: N806  # W = Watts power unit
    if mission.shared is not None and getattr(mission.shared, "average_power_W", None) is not None:
        avg_power_W = float(mission.shared.average_power_W)  # noqa: N806
    data_with_constraints["payload_avg_power_W"] = avg_power_W

    # Phase 19 / CO-03 + CO-01: pass shared params and catalogue dir to workers.
    # Workers use these to inject concept.shared (orbit threading) and construct
    # a per-worker SupplyRegistry (catalogue lookup for StageDisposalRide).
    data_with_constraints["mission_shared"] = mission.shared
    data_with_constraints["catalogue_dir"] = Path("data/catalogue")

    # Removed: the pre-load of `outputs/entry_corridor.json` into
    # `data_with_constraints["entry_corridor"]`, plus the nominal altitude that
    # only the HARLEM scaling consumed.
    #
    # That read was a same-run consumption of an artefact a *later* step produces
    # (Step 5 reading Step 7's output), which ADR-0006 rule 3 forbids and which
    # `make verify-cold-warm` exists to catch. It resolved to a previous run's file
    # or to `{}`, so it could not have been correct either way. The HARLEM sizing
    # now runs in the post-corridor enrichment step, which receives the corridor
    # artefact as a value. Recorded as the second open residual in
    # ARC-C3-EXECUTION-LOG §6; closed here.

    # Prepare args list — Pool.map preserves order (deterministic rows)
    args_list = [(gp, data_with_constraints, methods) for gp in grid]

    # Run in parallel with Pool.map (NOT imap_unordered — must preserve order)
    # Legacy sweep worker fallback is retired; segment walker is the only path.
    if not USE_SEGMENT_WALKER:
        raise RuntimeError(
            "Legacy sweep worker path has been retired. "
            "Set process.runtime_mode.USE_SEGMENT_WALKER=True."
        )
    worker_fn = _run_single_v4
    with multiprocessing.Pool(workers) as pool:
        results = pool.map(worker_fn, args_list)

    # Build DataFrame — order matches sorted grid (deterministic)
    df = pd.DataFrame(results)

    # Mark nominal points — nearest sweep value to shared nominal
    # (exact match fails when nominal value is not in the sweep array)
    def _nearest_sweep_val(col: str, target: float) -> float:
        uniq = df[col].drop_duplicates()
        return float(uniq.iloc[(uniq - target).abs().argsort().iloc[0]])

    def _nom(param: Any) -> float:
        return float(param.value) if hasattr(param, "value") else float(param)

    _shared = mission.shared
    _shared_orbit_alt = _shared.orbit_alt_km if _shared is not None else 550.0
    _shared_struct = _shared.struct_mass_frac if _shared is not None else None
    _no = _nearest_sweep_val("orbit_alt_km", _nom(_shared_orbit_alt))
    _ns = _nearest_sweep_val(
        "struct_mass_frac",
        _nom(_shared_struct) if _shared_struct is not None else 0.18,
    )
    _nd = _nearest_sweep_val("diameter_sweep_factor", 1.0)
    _nv = _nearest_sweep_val("entry_vel_offset_kms", 0.0)
    # hosted_sweep nominal: orbit_alt_km=550, mission_duration_days=90 (nearest value).
    # Other sweep types use the standard 4-axis nominal.
    _hosted_mask = df["sweep_type"] == "hosted_sweep"
    _standard_mask = ~_hosted_mask
    _nom_dur_candidates = df.loc[_hosted_mask, "mission_duration_days"].dropna().unique() if _hosted_mask.any() else []
    if len(_nom_dur_candidates) > 0:
        import numpy as _np  # noqa: PLC0415
        _cands = _np.array(_nom_dur_candidates, dtype=float)
        _nom_dur = float(_cands[_np.abs(_cands - 90.0).argmin()])
    else:
        _nom_dur = 90.0
    df["is_nominal"] = (
        (_standard_mask & (df["orbit_alt_km"] == _no) & (df["struct_mass_frac"] == _ns)
         & (df["diameter_sweep_factor"] == _nd) & (df["entry_vel_offset_kms"] == _nv))
        | (_hosted_mask & (df["orbit_alt_km"] == _no) & (df["mission_duration_days"] == _nom_dur))
    )

    # Assert all schema columns are present
    missing_cols = [col for col in SOLUTION_SPACE_SCHEMA if col not in df.columns]
    if missing_cols:
        raise AssertionError(
            f"SOLUTION_SPACE_SCHEMA columns missing from sweep output: {missing_cols}"
        )

    # Enforce column order per schema
    df = df[SOLUTION_SPACE_SCHEMA]

    # The sweep no longer writes the parquet (TD-055). It is one producer in a
    # chain — enrichment, the trade engine and the Step 11 cost injection all
    # extend this frame — and `process.steps.solution_space_publication` performs
    # the single write once the chain completes. Returning the frame is what keeps
    # the file from being the medium of exchange between those steps.
    feasible_count = int(df["feasible"].sum())
    print(f"Solution space computed: {len(df)} rows, {feasible_count} feasible")

    return df
