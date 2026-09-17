"""Step 4 schedule-driven cost functions (Phase 27 / STEP4-01).

Pure functions — no YAML I/O outside load_lumai_os_schedule, no pipeline state, no Dash.

Public API:
  load_lumai_os_schedule(lumai_os_path) -> ProgrammeScheduleBlock
  rm_to_date(programme_start, rm) -> date
  compute_schedule_costs(cost_model) -> ScheduleCostResult
  gate_commit_profile(schedule, per_track_cost) -> list[GateCommit]
  confidence_bounds(schedule, p50_cost) -> tuple[float, float]
  compute_programme_configs(...) -> list[ProgrammeConfigResult]
  compute_cost_floor(configs) -> dict
"""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml
from dateutil.relativedelta import relativedelta

from analyses.types import (
    GateCommit,
    ProgrammeConfigResult,
    ScheduleCostResult,
    SubsystemCERResult,
)

# ────────────────────────────────────────────────────────────────────
# Internal schedule dataclasses — assembled from lumai-os files at runtime
# ────────────────────────────────────────────────────────────────────


@dataclass
class ScheduleMilestone:
    id: str
    code: str
    label: str
    relative_month: float
    schedule_confidence: str  # "H" | "M" | "L"
    critical_path: bool
    owner: str
    lead_time_weeks: float | None = None


@dataclass
class TrackRow:
    id: str
    label: str
    milestones: list[ScheduleMilestone] = field(default_factory=list)


@dataclass
class ScheduleTrack:
    id: str
    label: str
    color: str
    rows: list[TrackRow] = field(default_factory=list)


@dataclass
class EpochConfig:
    programme_start: date
    total_months: int


@dataclass
class ProgrammeGate:
    id: str
    code: str
    label: str
    relative_month: float
    one_way_door: bool
    commit_tranche_GBP: float = 0.0  # noqa: N815


@dataclass
class ProgrammeScheduleBlock:
    epoch: EpochConfig
    tracks: list[ScheduleTrack]
    gates: list[ProgrammeGate]


# ────────────────────────────────────────────────────────────────────
# Confidence factor mapping (spec §3)
# ────────────────────────────────────────────────────────────────────

_CONF_FACTOR: dict[str, float] = {"H": 0.10, "M": 0.30, "L": 0.60}

_TEST_COST_SCALES: dict[str, float] = {
    "analysis": 0.35,
    "proto_flight": 1.00,
    "full_qual": 1.80,
}
_REGULATORY_SCALES: dict[str, float] = {
    "self_managed": 1.00,
    "consultant": 2.50,
}
_TEST_PHILOSOPHY_CONF_MODIFIER: dict[str, float] = {
    "full_qual": +0.15,
    "analysis": -0.10,
    "proto_flight": 0.0,
}

_WORKING_DAYS_PER_YEAR: int = 220


# ────────────────────────────────────────────────────────────────────
# I/O helpers
# ────────────────────────────────────────────────────────────────────


def rm_to_date(programme_start: date, rm: float) -> date:
    """Convert a relative_month float to a calendar date."""
    full_months = int(rm)
    partial_days = int((rm - full_months) * 30)
    return programme_start + relativedelta(months=full_months) + timedelta(days=partial_days)


def load_lumai_os_schedule(lumai_os_path: str) -> ProgrammeScheduleBlock:
    """Read epoch.yaml, gates.yaml, and milestones/track-*.yaml from lumai-os."""
    base = Path(lumai_os_path)

    # Epoch
    epoch_raw = yaml.safe_load((base / "epoch.yaml").read_text())
    start_str = epoch_raw.get("programme_start", "2026-05-01")
    programme_start = date.fromisoformat(str(start_str))
    total_months = int(epoch_raw.get("display", {}).get("total_months", 36))
    epoch = EpochConfig(programme_start=programme_start, total_months=total_months)

    # Gates
    gates_raw = yaml.safe_load((base / "gates.yaml").read_text()).get("gates", [])
    gates: list[ProgrammeGate] = []
    for g in gates_raw:
        gates.append(ProgrammeGate(
            id=str(g.get("id", "")),
            code=str(g.get("code", "")),
            label=str(g.get("label", "")),
            relative_month=float(g.get("relative_month", 0.0)),
            one_way_door=bool(g.get("one_way_door", False)),
        ))
    gates.sort(key=lambda g: g.relative_month)

    # Tracks
    tracks: list[ScheduleTrack] = []
    milestones_dir = base / "milestones"
    for track_file in sorted(milestones_dir.glob("track-*.yaml")):
        raw = yaml.safe_load(track_file.read_text())
        track_id = str(raw.get("track", track_file.stem))
        track_label = str(raw.get("label", track_id))
        track_color = str(raw.get("color", "#6B7280"))
        rows: list[TrackRow] = []
        for row_raw in raw.get("rows", []):
            row_milestones: list[ScheduleMilestone] = []
            for m in row_raw.get("milestones", []):
                row_milestones.append(ScheduleMilestone(
                    id=str(m.get("id", "")),
                    code=str(m.get("code", "")),
                    label=str(m.get("label", "")),
                    relative_month=float(m.get("relative_month", 0.0)),
                    schedule_confidence=str(m.get("schedule_confidence", "M")),
                    critical_path=bool(m.get("critical_path", False)),
                    owner=str(m.get("owner", "default")),
                    lead_time_weeks=m.get("lead_time_weeks"),
                ))
            rows.append(TrackRow(
                id=str(row_raw.get("id", "")),
                label=str(row_raw.get("label", "")),
                milestones=row_milestones,
            ))
        tracks.append(ScheduleTrack(id=track_id, label=track_label, color=track_color, rows=rows))

    return ProgrammeScheduleBlock(epoch=epoch, tracks=tracks, gates=gates)


# ────────────────────────────────────────────────────────────────────
# Core cost functions
# ────────────────────────────────────────────────────────────────────


def compute_schedule_costs(cost_model: Any) -> ScheduleCostResult:
    """Derive per-milestone labour + direct costs from lumai-os schedule overlay.

    Loads the lumai-os schedule from cost_model.lumai_os_path, then for each
    milestone code in cost_model.milestone_costs derives:
      - duration from span to next milestone in the same row (default 0.5 months)
      - per-role monthly rate from cost_model.cost_rates_GBP["roles"]
      - labour = headcount × duration × role_month_rate × (1 + overhead/100)
      - direct_GBP = sum of all DirectCostItem.amount_GBP
    Returns ScheduleCostResult with loaded_schedule for downstream consumers.
    """
    schedule = load_lumai_os_schedule(cost_model.lumai_os_path)
    rates_block = cost_model.cost_rates_GBP  # dict
    roles: dict[str, float] = rates_block.get("roles", {})
    default_rate: float = float(roles.get("default", 70000.0))
    overhead_pct: float = float(rates_block.get("overhead_rate_pct", 25.0))
    overhead_factor = 1.0 + overhead_pct / 100.0

    milestone_costs_overlay: dict[str, Any] = cost_model.milestone_costs  # dict[code, MilestoneCost]

    # Build a flat lookup: code → ScheduleMilestone and next-in-row rm
    _code_to_ms: dict[str, ScheduleMilestone] = {}
    _code_to_duration: dict[str, float] = {}
    _code_to_track: dict[str, str] = {}

    for track in schedule.tracks:
        for row in track.rows:
            ms_list = sorted(row.milestones, key=lambda m: m.relative_month)
            for i, ms in enumerate(ms_list):
                _code_to_ms[ms.code] = ms
                _code_to_track[ms.code] = track.id
                # Duration = span to next milestone in same row; 0.5 months for terminal
                if i < len(ms_list) - 1:
                    _code_to_duration[ms.code] = ms_list[i + 1].relative_month - ms.relative_month
                else:
                    _code_to_duration[ms.code] = 0.5

    per_track_cost: dict[str, float] = {}
    per_track_breakdown: dict[str, dict[str, float]] = {}
    direct_cost_breakdown: dict[str, float] = {}
    per_milestone: list[dict] = []
    total_labour = 0.0
    nre_total = 0.0
    recurring_total = 0.0

    for code, mc in milestone_costs_overlay.items():
        ms = _code_to_ms.get(code)
        track_id = _code_to_track.get(code, "unknown")
        duration_months = _code_to_duration.get(code, 0.5)

        # Labour
        owner = ms.owner if ms is not None else "default"
        annual_rate = float(roles.get(owner, default_rate))
        month_rate = annual_rate / 12.0
        headcount = int(mc.headcount) if hasattr(mc, "headcount") else int(mc.get("headcount", 0))
        nre_flag = mc.nre if hasattr(mc, "nre") else bool(mc.get("nre", True))
        labour = headcount * duration_months * month_rate * overhead_factor

        # Direct costs
        direct_items = mc.direct_costs if hasattr(mc, "direct_costs") else mc.get("direct_costs", [])
        direct_total = 0.0
        direct_rows: list[dict] = []
        for item in direct_items:
            item_type = item.type if hasattr(item, "type") else item.get("type", "procurement")
            amount = float(item.amount_GBP) if hasattr(item, "amount_GBP") else float(item.get("amount_GBP", 0.0))
            confidence = item.confidence if hasattr(item, "confidence") else item.get("confidence", "ASSUMED")
            description = item.description if hasattr(item, "description") else item.get("description", item_type)
            direct_total += amount
            direct_cost_breakdown[item_type] = direct_cost_breakdown.get(item_type, 0.0) + amount
            direct_rows.append({
                "type": item_type,
                "amount_GBP": amount,
                "description": description,
                "confidence": confidence,
            })

        milestone_total = labour + direct_total
        total_labour += labour

        per_milestone.append({
            "code": code,
            "track": track_id,
            "relative_month": ms.relative_month if ms is not None else None,
            "headcount": headcount,
            "duration_months": round(duration_months, 2),
            "rate_GBP_yr": annual_rate,
            "labour_GBP": round(labour, 2),
            "nre": nre_flag,
            "direct_costs": direct_rows,
            "direct_total_GBP": round(direct_total, 2),
            "milestone_total_GBP": round(milestone_total, 2),
        })

        if nre_flag:
            nre_total += milestone_total
        else:
            recurring_total += milestone_total

        per_track_cost[track_id] = per_track_cost.get(track_id, 0.0) + milestone_total
        if track_id not in per_track_breakdown:
            per_track_breakdown[track_id] = {}
        per_track_breakdown[track_id]["labour"] = (
            per_track_breakdown[track_id].get("labour", 0.0) + labour
        )
        for item in direct_items:
            item_type = item.type if hasattr(item, "type") else item.get("type", "procurement")
            amount = float(item.amount_GBP) if hasattr(item, "amount_GBP") else float(item.get("amount_GBP", 0.0))
            per_track_breakdown[track_id][item_type] = (
                per_track_breakdown[track_id].get(item_type, 0.0) + amount
            )

    # Programme direct costs (not milestone-linked)
    programme_direct_total = 0.0
    for pdc in cost_model.programme_direct_costs:
        pdc_amount = float(pdc.amount_GBP) if hasattr(pdc, "amount_GBP") else float(pdc.get("amount_GBP", 0.0))
        pdc_type = pdc.type if hasattr(pdc, "type") else pdc.get("type", "infrastructure")
        programme_direct_total += pdc_amount
        direct_cost_breakdown[pdc_type] = direct_cost_breakdown.get(pdc_type, 0.0) + pdc_amount

    total_cost = nre_total + recurring_total + programme_direct_total

    return ScheduleCostResult(
        loaded_schedule=schedule,
        per_track_cost=per_track_cost,
        per_track_breakdown=per_track_breakdown,
        direct_cost_breakdown=direct_cost_breakdown,
        total_labour_GBP=total_labour,
        nre_total_GBP=nre_total,
        recurring_total_GBP=recurring_total,
        programme_direct_total_GBP=programme_direct_total,
        total_schedule_cost_GBP=total_cost,
        per_milestone_costs=tuple(per_milestone),
    )


def gate_commit_profile(
    schedule: ProgrammeScheduleBlock,
    per_track_cost: dict[str, float],
) -> list[GateCommit]:
    """Cumulative cost committed at each gate.

    committed_GBP(G) = Σ over tracks of (fraction of track cost with
    milestone.relative_month ≤ gate.relative_month).
    """
    # Build per-track milestone rm lists (sorted)
    track_ms_rms: dict[str, list[float]] = {}
    for track in schedule.tracks:
        rms = sorted(
            m.relative_month
            for row in track.rows
            for m in row.milestones
        )
        if rms:
            track_ms_rms[track.id] = rms

    result: list[GateCommit] = []
    running = 0.0
    for gate in sorted(schedule.gates, key=lambda g: g.relative_month):
        committed = 0.0
        for track_id, rms in track_ms_rms.items():
            total = per_track_cost.get(track_id, 0.0)
            if not rms or total == 0.0:
                continue
            n_before = sum(1 for rm in rms if rm <= gate.relative_month)
            committed += total * (n_before / len(rms))
        running += committed
        result.append(GateCommit(
            code=gate.code,
            relative_month=gate.relative_month,
            committed_GBP=committed,
            cumulative_GBP=running,
        ))
    return result


def confidence_bounds(
    schedule: ProgrammeScheduleBlock,
    p50_cost: float,
) -> tuple[float, float]:
    """P10/P90 from milestone schedule_confidence weights on critical-path milestones.

    Falls back to P50 × 0.75 / P50 × 1.50 when no critical-path milestones exist.
    """
    cp_milestones = [
        m
        for track in schedule.tracks
        for row in track.rows
        for m in row.milestones
        if m.critical_path
    ]
    if not cp_milestones:
        return p50_cost * 0.75, p50_cost * 1.50
    avg_factor = sum(_CONF_FACTOR.get(m.schedule_confidence, 0.30) for m in cp_milestones) / len(cp_milestones)
    return p50_cost * (1.0 - avg_factor), p50_cost * (1.0 + avg_factor * 1.5)


# ────────────────────────────────────────────────────────────────────
# MAUT helpers
# ────────────────────────────────────────────────────────────────────


def _compute_schedule_conf_score(
    schedule: ProgrammeScheduleBlock,
    test_philosophy: str,
) -> float:
    """Compute normalised [0,1] schedule confidence score.

    Base = fraction of Track F + critical-path milestones with H/M confidence.
    test_philosophy modifiers: full_qual +0.15, analysis −0.10.
    """
    all_ms = [
        m
        for track in schedule.tracks
        for row in track.rows
        for m in row.milestones
    ]
    if not all_ms:
        return 0.5

    # Include Track F milestones and critical-path milestones
    scored = [
        m for m in all_ms
        if (any(track.id == "F" for track in schedule.tracks
                if any(any(m2.id == m.id for m2 in row.milestones) for row in track.rows))
            or m.critical_path)
    ]
    if not scored:
        scored = all_ms

    high_medium = sum(1 for m in scored if m.schedule_confidence in ("H", "M"))
    base = high_medium / len(scored) if scored else 0.5
    modifier = _TEST_PHILOSOPHY_CONF_MODIFIER.get(test_philosophy, 0.0)
    return max(0.0, min(1.0, base + modifier))


def _compute_maut_score(
    row: dict[str, Any],
    config: Any,
    dimensions: list[Any],
    schedule_conf_score: float,
) -> float:
    """Generic MAUT computation from dimension specs. No mission-specific column names."""
    total = 0.0
    for dim in dimensions:
        source = dim.source if hasattr(dim, "source") else dim.get("source")
        weight = float(dim.weight if hasattr(dim, "weight") else dim.get("weight", 0.0))

        if source == "computed_schedule_confidence":
            norm = schedule_conf_score
        elif source == "column":
            col = dim.column if hasattr(dim, "column") else dim.get("column", "")
            min_v = float((dim.min_val if hasattr(dim, "min_val") else dim.get("min_val")) or 0.0)
            max_v = float((dim.max_val if hasattr(dim, "max_val") else dim.get("max_val")) or 1.0)
            direction = dim.direction if hasattr(dim, "direction") else dim.get("direction", "higher_better")
            # For programme_sweep rows, override the column value with config.mission_duration_days
            # when the column is mission_duration_days (primary CPP axis for Hosted_IOD)
            if col == "mission_duration_days":
                val = float(config.mission_duration_days if hasattr(config, "mission_duration_days")
                            else config.get("mission_duration_days", 0.0))
            else:
                val = float(row.get(col, 0.0))
            span = max_v - min_v
            norm = (val - min_v) / span if span != 0 else 0.0
            if direction == "lower_better":
                norm = 1.0 - norm
        elif source == "composite":
            components = dim.components if hasattr(dim, "components") else dim.get("components", [])
            component_norms: list[float] = []
            for comp in components:
                c_col = comp.column if hasattr(comp, "column") else comp.get("column", "")
                c_min = float(comp.min_val if hasattr(comp, "min_val") else comp.get("min_val", 0.0))
                c_max = float(comp.max_val if hasattr(comp, "max_val") else comp.get("max_val", 1.0))
                c_dir = comp.direction if hasattr(comp, "direction") else comp.get("direction", "higher_better")
                c_val = float(row.get(c_col, 0.0))
                c_span = c_max - c_min
                cn = (c_val - c_min) / c_span if c_span != 0 else 0.0
                if c_dir == "lower_better":
                    cn = 1.0 - cn
                component_norms.append(max(0.0, min(1.0, cn)))
            norm = sum(component_norms) / len(component_norms) if component_norms else 0.0
        else:
            norm = 0.0

        total += weight * max(0.0, min(1.0, norm))
    return total


# ────────────────────────────────────────────────────────────────────
# Programme configurations sweep
# ────────────────────────────────────────────────────────────────────


def compute_programme_configs(
    cost_model: Any,
    programme_configurations: list[Any],
    baseline_sscm_results: list[SubsystemCERResult],
    baseline_physics: dict[str, Any],
    maut_weights: Any,
) -> list[ProgrammeConfigResult]:
    """Compute cost + MAUT score for each named programme configuration."""
    results: list[ProgrammeConfigResult] = []
    dimensions = maut_weights.dimensions if hasattr(maut_weights, "dimensions") else []

    for config in programme_configurations:
        # Build a modified cost_model for this config
        import copy  # noqa: PLC0415
        modified_cm = copy.deepcopy(cost_model)

        headcount_scale = float(
            config.headcount_scale if hasattr(config, "headcount_scale")
            else config.get("headcount_scale", 1.0)
        )
        heritage_scenario = (
            config.heritage_scenario if hasattr(config, "heritage_scenario")
            else config.get("heritage_scenario", "mixed")
        )
        test_philosophy = (
            config.test_philosophy if hasattr(config, "test_philosophy")
            else config.get("test_philosophy", "proto_flight")
        )
        regulatory_strategy = (
            config.regulatory_strategy if hasattr(config, "regulatory_strategy")
            else config.get("regulatory_strategy", "self_managed")
        )

        test_scale = _TEST_COST_SCALES.get(test_philosophy, 1.0)
        regulatory_scale = _REGULATORY_SCALES.get(regulatory_strategy, 1.0)

        # Scale milestone headcounts and direct cost types
        for code, mc in modified_cm.milestone_costs.items():
            if hasattr(mc, "headcount"):
                mc.headcount = max(0, round(mc.headcount * headcount_scale))
            else:
                mc["headcount"] = max(0, round(mc.get("headcount", 0) * headcount_scale))
            direct = mc.direct_costs if hasattr(mc, "direct_costs") else mc.get("direct_costs", [])
            for item in direct:
                item_type = item.type if hasattr(item, "type") else item.get("type", "")
                if item_type == "test_facility":
                    if hasattr(item, "amount_GBP"):
                        item.amount_GBP *= test_scale
                    else:
                        item["amount_GBP"] = item.get("amount_GBP", 0.0) * test_scale
                elif item_type in ("regulatory", "subcontract"):
                    if hasattr(item, "amount_GBP"):
                        item.amount_GBP *= regulatory_scale
                    else:
                        item["amount_GBP"] = item.get("amount_GBP", 0.0) * regulatory_scale

        schedule_result = compute_schedule_costs(modified_cm)

        # Programme direct costs (not scaled per-config currently)
        prog_direct = schedule_result.programme_direct_total_GBP
        total_config_cost = schedule_result.total_schedule_cost_GBP

        # MAUT score
        sched_conf = _compute_schedule_conf_score(
            schedule_result.loaded_schedule, test_philosophy
        )
        maut_score = _compute_maut_score(
            row=baseline_physics,
            config=config,
            dimensions=dimensions,
            schedule_conf_score=sched_conf,
        )

        config_name = config.name if hasattr(config, "name") else config.get("name", "")
        config_label = config.label if hasattr(config, "label") else config.get("label", config_name)
        mission_dur = int(
            config.mission_duration_days if hasattr(config, "mission_duration_days")
            else config.get("mission_duration_days", 30)
        )

        results.append(ProgrammeConfigResult(
            name=config_name,
            label=config_label,
            total_config_cost_GBP=total_config_cost,
            maut_score=maut_score,
            per_track_cost=dict(schedule_result.per_track_cost),
            nre_total_GBP=schedule_result.nre_total_GBP,
            recurring_total_GBP=schedule_result.recurring_total_GBP,
            cost_breakdown=dict(schedule_result.direct_cost_breakdown),
            heritage_scenario=heritage_scenario,
            test_philosophy=test_philosophy,
            mission_duration_days=mission_dur,
            total_labour_GBP=schedule_result.total_labour_GBP,
            per_milestone_costs=schedule_result.per_milestone_costs,
        ))

    return results


def compute_cost_floor(configs: list[ProgrammeConfigResult]) -> dict[str, Any]:
    """Derive fixed floor and variable band across all configurations.

    Fixed floor = minimum total_config_cost_GBP across all configurations.
    Variable band = [min_cost, max_cost] range.
    """
    if not configs:
        return {"floor_GBP": 0.0, "min_GBP": 0.0, "max_GBP": 0.0, "variable_band_GBP": 0.0}
    costs = [c.total_config_cost_GBP for c in configs]
    return {
        "floor_GBP": min(costs),
        "min_GBP": min(costs),
        "max_GBP": max(costs),
        "variable_band_GBP": max(costs) - min(costs),
    }
