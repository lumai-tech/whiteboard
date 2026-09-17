"""Architecture selection analysis — Driver Closure Table builder (Phase 19b / TRADES-01).

Runs per-architecture nominal physics checks and aggregates computed + asserted
evidence into a DriverClosureTable ready for Phase 21 rendering. This module
does NOT replace the MDA or solution-space sweep — it sits above them.

Public API:
  - run_nominal_physics_check
  - run_robustness_sweep
  - build_driver_closure_table
  - build_engagement_checklist

Phase 19b CONTEXT.md decisions enforced:
  D-2: per-concept l2_trades override shared (delegated to _build_l2_grid)
  D-3: robustness sweeps for 4 non-optimisation architectures
  D-4: arch_evidence is the authoritative source for non-physics driver cells
  D-5: structural infeasibilities (Stage_Ride biology, sample_return) take the
       ASSERTED/INFEASIBLE path via _NA_RULES — NOT the COMPUTED path.
"""
from __future__ import annotations

import datetime as _dt
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    from analyses.arch_evidence import ArchitectureEvidenceSet
    from analyses.base import (
        DriverClosureCell, DriverClosureRow, DriverClosureTable,
        RobustnessResult,
    )
    from core.mission import Mission
    from core.vehicle import Vehicle
    from process.mda import MDA, MissionResults


# ─── Module constants — verbatim from PRD §Part 4 Step 9 ──────────────────

# P35.Bundle-B — Driver list + group structure migrated to
# `data/regulatory/checklist.yaml` (loaded via
# `analyses.regulatory.driver_list.load_driver_list`). DRIVER_GROUPS
# preserved here as a derived constant for backward compat with any
# external readers, computed once at import time from the catalogue.

from analyses.regulatory.driver_list import (  # noqa: E402, PLC0415
    load_driver_list,
)

# Canonical group iteration order — preserves the pre-P35 DRIVER_GROUPS
# dict-insertion order so build_driver_closure_table produces rows in
# the identical sequence (MISSION → ENTRY_TPS → REGULATORY → INSURANCE
# → PROGRAMMATIC → COMMS). Drivers within each group keep their YAML
# order. COMMS appended at P48 closer for daily_downlink_sufficiency.
_GROUP_ORDER: tuple[str, ...] = (
    "MISSION", "ENTRY_TPS", "REGULATORY", "INSURANCE", "PROGRAMMATIC", "COMMS",
)


def _drivers_by_group_ordered() -> dict[str, list[str]]:
    """Group driver IDs by their group field, preserving:
      - the canonical 5-group iteration order (_GROUP_ORDER), AND
      - the YAML order of drivers within each group.

    Returns a dict[group_name, list[driver_id]] equivalent to the
    pre-P35 DRIVER_GROUPS constant — derived at call time from the
    catalogue so a new driver added to checklist.yaml surfaces here
    without any code change.
    """
    result: dict[str, list[str]] = {g: [] for g in _GROUP_ORDER}
    for d in load_driver_list():
        result[d.group].append(d.id)
    return result


# Backward-compat alias for external readers (treat as read-only).
# Computed once at import time. To get a fresh view after a catalogue
# edit, call _drivers_by_group_ordered() directly.
DRIVER_GROUPS: dict[str, list[str]] = _drivers_by_group_ordered()

PHYSICS_DRIVERS: set[str] = {
    "biology_minimum",
    "peak_decel",
    "tps_mass_fraction",
    "entry_corridor_width",
    "expected_casualties",     # Ec — computed in recovery segment
    "mission_orbit_alt",
    "eip_constrained_by_stage",
}

# Architecture-driver pairs where a cell is structurally infeasible or N/A —
# overrides PHYSICS_DRIVERS / arch_evidence lookup. Architecture tags are
# Declared architecture-key strings.
#
# Two semantic categories share this table:
#   - "N/A" outcomes (no recovery segment → no Ec; no entry → no corridor)
#   - "INFEASIBLE" structural outcomes per PRD §Part 5 (Stage_Ride biology + sample_return)
#
# _build_cell() applies _NA_RULES BEFORE the PHYSICS_DRIVERS check so that
# biology_minimum on Stage_Ride does not route through the COMPUTED path.
# The status is encoded in the rule value's second tuple element; the reason
# string lands in DriverClosureCell.value.
_CellStatus = Literal["CLOSED", "OPEN", "INFEASIBLE", "N/A"]

# P35.Bundle-B — Threshold strings migrated to `Driver.gate_text` field
# in `data/regulatory/checklist.yaml`. Computed once at import time
# from the catalogue. Note: pre-P35 _DRIVER_THRESHOLDS had 13 entries
# (missing third_party_liability + eip_constrained_by_stage); the
# catalogue provides all 15. The 2 added entries are the documented
# Bundle B delta — pre-existing coverage gap closure, not a regression.
_DRIVER_THRESHOLDS: dict[str, str] = {
    d.id: d.gate_text for d in load_driver_list()
}

# _NA_RULES — canonicalized to neutral owner core.closure_rules so both
# process and app consume one shared contract without process->app imports.
# Re-exported here for backward compatibility with tests importing this symbol
# from process.arch_select.
#
# Re-export will retire when build_driver_closure_table + _build_cell
# retire in P41.Bundle-B (their only remaining consumers); the test
# files will migrate to the canonical import in the same bundle.
from core.closure_rules import _NA_RULES  # noqa: E402 — re-export pattern


# ─── Public API ───────────────────────────────────────────────────────────

def run_nominal_physics_check(
    architecture_tag: str,
    mda_engine: "MDA",
    vehicle: "Vehicle",
    mission: "Mission",
    analyses: Any,
) -> "MissionResults":
    """Run a single MDA pass at the concept's nominal design point.

    Returns the MissionResults whose .segments output populates physics driver
    cells in the final Driver Closure Table. arch_evidence is also attached by
    MDA.run() when ``analyses.arch_evidence[architecture_tag]`` is loaded.
    """
    # Local import to avoid circular imports at module load
    from supply.registry import SupplyRegistry  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415
    catalogue_dir = Path("data/catalogue")
    registry = SupplyRegistry(catalogue_dir) if catalogue_dir.exists() else None
    return mda_engine.run(vehicle, mission, registry=registry)


def run_robustness_sweep(
    scenario: Any,
    vehicle_factory: Any,    # callable: (scenario) -> Vehicle  (RESERVED — present for API symmetry; _run_single_v4 builds its own vehicle from data_with_constraints)
    data_with_constraints: Any,
) -> "RobustnessResult":
    """Build robustness grid + run _run_single_v4 at each grid point + evaluate threshold.

    Returns RobustnessResult with len(points) == len(scenario.robustness_sweep.values).

    Reuses ``process.solution_space._build_robustness_grid`` for grid construction
    and ``process.solution_space._run_single_v4`` for per-point evaluation. The
    worker is the canonical entry point: it already reads ``mission_duration_days``
    and ``bus_power_allocation_w`` from the grid-point dict and threads them into
    its internal ``params_override`` build (see Plan 06 Step 7). This function
    MUST NOT call ``mda_engine.run(..., params_override=...)`` directly because
    that is the worker's responsibility.

    Parameters
    ----------
    scenario : mission concept object
        Has ``robustness_sweep`` (dict with axis, values, threshold) and
        ``architecture`` declared key.
    vehicle_factory : callable, reserved
        Present for API symmetry with future extensions; ``_run_single_v4``
        builds the vehicle internally from ``data_with_constraints``.
    data_with_constraints : MissionData + constraints object
        Same shape as the data argument that ``_run_single_v4`` accepts when
        called by ``run_sweep`` (process/solution_space.py top-level). Must
        carry the parsed mission + shared blocks for the worker.
    """
    # Local imports — avoid circular import at module level
    from analyses.base import RobustnessPoint, RobustnessResult  # noqa: PLC0415
    from process.solution_space import (  # noqa: PLC0415
        _build_robustness_grid, _run_single_v4,
    )

    rs = scenario.robustness_sweep
    threshold_metric: str = rs["threshold"]["metric"]
    threshold_op: str = rs["threshold"]["operator"]
    threshold_value: float = float(rs["threshold"]["value"])

    grid = _build_robustness_grid(scenario)
    points: list[RobustnessPoint] = []
    # _run_single_v4 takes a single args tuple: (grid_point, data, methods)
    methods: dict[str, Any] = {}
    for gp in grid:
        try:
            row = _run_single_v4((gp, data_with_constraints, methods))
            converged = bool(row.get("converged", True))
            physics_feasible = bool(row.get("physics_feasible", False))
        except Exception:
            row = None
            converged = False
            physics_feasible = False

        # Extract metric value from the returned solution-space row dict.
        # _run_single_v4 returns a flat dict with all SOLUTION_SPACE_SCHEMA columns
        # populated, including peak_decel_g, biology_duration_days_achieved,
        # on_orbit_power_margin_fraction, peak_heating_rate_W_m2.
        if row is not None and threshold_metric in row:
            metric_value = float(row[threshold_metric])
        elif threshold_metric == "biology_duration_days_achieved" and row is not None:
            # Fallback: biology_duration_days_achieved may not always be present;
            # use mission_duration_days from the grid point itself.
            metric_value = float(gp.get("mission_duration_days",
                                         getattr(scenario, "mission_duration_days", float("nan"))))
        else:
            metric_value = float("nan")

        # Apply operator
        if threshold_op == "gte":
            met = metric_value >= threshold_value if metric_value == metric_value else False
            margin = metric_value - threshold_value if metric_value == metric_value else float("nan")
        elif threshold_op == "lte":
            met = metric_value <= threshold_value if metric_value == metric_value else False
            margin = threshold_value - metric_value if metric_value == metric_value else float("nan")
        else:
            raise ValueError(f"Unknown threshold operator '{threshold_op}'")

        points.append(RobustnessPoint(
            axis_value=float(gp["axis_value"]),
            threshold_met=bool(met),
            margin=float(margin) if margin == margin else float("nan"),
            metric_value=metric_value,
            threshold_value=threshold_value,
            feasible=physics_feasible,
            converged=converged,
        ))

    return RobustnessResult(
        architecture_tag=str(scenario.architecture),
        axis_name=rs["axis"],
        threshold_metric=threshold_metric,
        threshold_op=threshold_op,
        threshold_value=threshold_value,
        points=points,
    )


def build_driver_closure_table(
    nominal_results: dict[str, "MissionResults"],   # keyed by architecture tag
    robustness_results: dict[str, "RobustnessResult"],
) -> "DriverClosureTable":
    """Compose the 13-row × 5-column Driver Closure Table.

    Routing precedence per cell (driver, architecture):
      1. ``_NA_RULES``: status from rule (INFEASIBLE or N/A), evidence_type="ASSERTED",
         value = reason string. Runs BEFORE the PHYSICS_DRIVERS check so structural
         impossibilities (Stage_Ride biology_minimum, sample_return) do not route
         through COMPUTED.
      2. ``PHYSICS_DRIVERS``: read value from mr.segments or
         RobustnessResult.closure_status; evidence_type="COMPUTED".
      3. arch_evidence (non-physics drivers): read from mr.arch_evidence.get(driver).
         status from ArchitectureEvidenceSet.closure_status; evidence_type="ASSERTED";
         evidence_source and evidence_quality populated from the EvidenceRecord.

    Returns DriverClosureTable with rows in DRIVER_GROUPS order (13 rows total) and
    architectures = sorted list of keys in nominal_results.
    """
    from analyses.base import DriverClosureCell, DriverClosureRow, DriverClosureTable  # noqa: PLC0415

    architectures = sorted(nominal_results.keys())
    rows: list[DriverClosureRow] = []

    for group, drivers in DRIVER_GROUPS.items():
        for driver in drivers:
            cells: dict[str, DriverClosureCell] = {}
            for arch in architectures:
                cells[arch] = _build_cell(driver, arch, nominal_results.get(arch),
                                          robustness_results.get(arch))
            rows.append(DriverClosureRow(driver=driver, group=group, cells=cells))

    return DriverClosureTable(
        rows=rows,
        architectures=architectures,
        generated_at=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    )


def _build_cell(
    driver: str,
    arch: str,
    mr: "MissionResults | None",
    rr: "RobustnessResult | None",
) -> "DriverClosureCell":
    """Compose a single Driver Closure Table cell.

    Step 1: _NA_RULES override (INFEASIBLE or N/A). This MUST run before the
    PHYSICS_DRIVERS check so that Stage_Ride biology_minimum (which IS in
    PHYSICS_DRIVERS) takes the ASSERTED/INFEASIBLE path per PRD §Part 5.

    Step 2: PHYSICS_DRIVERS → COMPUTED.

    Step 3: arch_evidence → ASSERTED.
    """
    from analyses.base import DriverClosureCell  # noqa: PLC0415

    # 1) _NA_RULES override — handles both INFEASIBLE (Stage_Ride biology) and N/A (no recovery)
    if (arch, driver) in _NA_RULES:
        reason, status = _NA_RULES[(arch, driver)]
        return DriverClosureCell(
            value=reason, status=status, evidence_type="ASSERTED",
        )

    # 2) Physics driver
    if driver in PHYSICS_DRIVERS:
        # Robustness-driven status if this architecture has a RobustnessResult
        # whose threshold corresponds to this driver
        if rr is not None and rr.threshold_metric and _driver_matches_metric(driver, rr.threshold_metric):
            return DriverClosureCell(
                value=rr.min_margin if rr.points else None,
                status=cast(_CellStatus, rr.closure_status), evidence_type="COMPUTED",
            )
        # Otherwise read from mr.segments
        value = _read_physics_value(driver, mr)
        status = cast(_CellStatus, _physics_status(driver, value, mr))
        return DriverClosureCell(value=value, status=status, evidence_type="COMPUTED")

    # 3) Non-physics driver — read from arch_evidence
    if mr is not None and mr.arch_evidence is not None:
        rec = mr.arch_evidence.get(driver)
        if rec is not None:
            return DriverClosureCell(
                value=rec.claim,
                status=cast(_CellStatus, mr.arch_evidence.closure_status(driver)),
                evidence_type="ASSERTED",
                evidence_source=rec.evidence_source,
                evidence_quality=rec.evidence_quality.value,
            )

    # 4) No evidence found
    return DriverClosureCell(value=None, status="INFEASIBLE", evidence_type="ASSERTED")


def _driver_matches_metric(driver: str, metric: str) -> bool:
    """Map driver name → robustness metric used to score it."""
    mapping = {
        "biology_minimum": "biology_duration_days_achieved",
        "peak_decel": "peak_decel_g",
        "mission_orbit_alt": "on_orbit_power_margin_fraction",
    }
    return mapping.get(driver) == metric


def _read_physics_value(driver: str, mr: "MissionResults | None") -> Any:
    """Extract a single physics driver value from MissionResults.segments."""
    if mr is None:
        return None
    entry_seg = mr.segments.get("entry") or mr.segments.get("stage_disposal_ride")
    on_orbit = mr.segments.get("on_orbit")
    lookup = {
        "peak_decel": (entry_seg, "peak_decel_g"),
        "tps_mass_fraction": (entry_seg, "tps_mass_fraction"),
        "entry_corridor_width": (entry_seg, "entry_corridor_width_deg"),
        "expected_casualties": (mr.segments.get("recovery"), "Ec"),
        "biology_minimum": (on_orbit, "mission_duration_days_achieved"),
    }
    seg, key = lookup.get(driver, (None, None))
    if seg is None or key is None:
        return None
    return seg.get(key)


def _physics_status(driver: str, value: Any, mr: "MissionResults | None") -> str:
    """Heuristic status for non-robustness-driven physics cells."""
    if value is None or (isinstance(value, float) and value != value):  # None or NaN
        return "INFEASIBLE"
    if mr is not None and not mr.physics_feasible:
        return "INFEASIBLE"
    return "CLOSED"


def build_engagement_checklist(
    nominal_results: dict[str, "MissionResults"],
) -> list[dict[str, Any]]:
    """Aggregate all arch_evidence engagement records across architectures.

    Returns a flat list of dicts (one per record requiring engagement) sorted
    by owner so external parties group together. Suitable for direct rendering
    as a programme action table.
    """
    items: list[dict[str, Any]] = []
    for arch, mr in nominal_results.items():
        if mr is None or mr.arch_evidence is None:
            continue
        for rec in mr.arch_evidence.engagement_checklist():
            items.append({
                "architecture": arch,
                "driver": rec.driver,
                "owner": rec.owner,
                "claim": rec.claim,
                "evidence_quality": rec.evidence_quality.value,
                "engagement_status": rec.engagement_status.value,
            })
    items.sort(key=lambda d: (d["owner"], d["architecture"], d["driver"]))
    return items



# P41.Bundle-B — retired:
#   - write_driver_closure_table (JSON serialiser)
#   - _cell_to_dict (10-field cell enrichment helper)
#   - _computed_claim (auto-derived claim text for COMPUTED cells)
#   - _retirement_path (retirement-path hint for the Source Detail Panel)
#
# The JSON pipeline pattern (build → write JSON → load → render) was
# replaced atomically in P41.Bundle-B with the typed
# `app.domain.closure.compute_closure_table()` API. The view layer
# (app/views/driver_closure_table.py + app/callbacks/step1_dct.py +
# app/callbacks/step0_overview.py) now consumes the ClosureTable
# directly; the arch_evidence read-through happens at view-layer time
# via `app.domain.closure.load_arch_evidence_by_architecture()`. The
# `_retirement_path` semantics are ported verbatim into
# step1_dct.py::_derive_retirement_path (same logic; new caller).
#
# `_cell_to_dict` and `_computed_claim` have no successor — their
# 10-field enrichment role is replaced by the SourceLink dataclass +
# arch_evidence read-through pattern (the §14.9.6 Q1 ClosureCell
# 6-field contract).


def select_architecture(table: "DriverClosureTable") -> str:
    """Select the best architecture from a DriverClosureTable.

    Ranks by most CLOSED cells (primary), then fewest unsatisfied-but-may-
    close cells (tie-break — counts OPEN + SENTINEL together).

    P41 Bundle A: SENTINEL is treated as OPEN-equivalent for ranking. A
    SENTINEL cell is "value computation pending P47 system_design
    promotion" — an unsatisfied driver that MAY close once the system_
    design domain layer lands. Semantically distinct from INFEASIBLE
    ("structurally impossible") which the ranker correctly ignores.
    """
    counts: dict[str, tuple[int, int]] = {}
    for arch in table.architectures:
        closed = sum(
            1 for row in table.rows
            if row.cells.get(arch) and row.cells[arch].status == "CLOSED"
        )
        # OPEN + SENTINEL are both "may-close" states; count together
        # for the tie-break dimension.
        open_or_sentinel = sum(
            1 for row in table.rows
            if row.cells.get(arch)
            and row.cells[arch].status in ("OPEN", "SENTINEL")
        )
        counts[arch] = (closed, open_or_sentinel)
    return max(counts, key=lambda a: (counts[a][0], -counts[a][1]))
