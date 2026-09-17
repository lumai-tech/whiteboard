"""Phase 16 cost v2 — pure cost functions for the acquisition strategy view.

Four pure, side-effect-free functions plus a CostInputMissing exception.

- compute_topdown(mission)       → TopDownResult
- compute_bottomup(wbs_tracks, concept, pbs_template) → BottomUpResult
- compute_reconciliation(td, bu, funding_envelope_GBP) → ReconciliationV2Result
- verification_burden(acquisition_type, trl_gap, coupling_index) → float

This module is a NEW companion to knowledge/cost.py (v1 functions retained).
Constants and formulas are locked by .planning/phases/16-.../16-CONTEXT.md
(decisions D-01 through D-04) and REQUIREMENTS.md COST-01 / COST-02.

CRITICAL — blended_rate_GBP units in MISSION.yaml:
    `programme.blended_rate_GBP: 75000` is £/YEAR per person (CONTEXT.md D-03).
    cost_v2 divides by _WORKING_DAYS_PER_YEAR (220) to derive a day rate.
    This differs from cost.py v1, which treats it as £/person/MONTH and
    multiplies by 160 hrs/month. The v2 reimplementation does NOT follow
    the v1 convention (D-03).
"""
from __future__ import annotations

from typing import Any

from analyses.types import (
    BottomUpResult,
    ReconciliationV2Result,
    TopDownResult,
    TrackCostResult,
)

# ---------------------------------------------------------------------------
# Module constants — all values locked by CONTEXT.md / REQUIREMENTS.md.
# ---------------------------------------------------------------------------

# Top-down formula constants (CONTEXT.md D-03; planner-confirmed)
_WORKING_DAYS_PER_YEAR: int = 220       # standard UK engineering working-year
_MCR_CONTINGENCY: float = 0.15          # 15% contingency added to subtotal for P50
_HARDWARE_FRACTION: float = 0.40        # hardware cost ≈ 40% of labour spend
_P10_FACTOR: float = 0.75               # P10 = P50 × 0.75
_P90_FACTOR: float = 1.50               # P90 = P50 × 1.50 (matches gate_readiness proxy)

# Verification burden constants (REQUIREMENTS.md COST-02 — locked values)
_ACQUISITION_MULTIPLIERS: dict[str, float] = {
    "cots": 1.3,
    "heritage": 1.8,
    "adapted": 2.5,
    "custom": 3.5,
    "novel_critical": 4.5,
}
_TRL_PENALTY_PER_LEVEL: float = 0.10    # COST-02: 10% per TRL level of gap (capped at 5.0)
_COUPLING_PENALTY: dict[int, float] = {
    1: 1.00,
    2: 1.08,
    3: 1.15,
}
_BURDEN_CAP: float = 5.0                # COST-02: max burden score is 5.0

# Implied verification campaign per acquisition_type (CONTEXT.md D-02 / UX spec §8.4)
_IMPLIED_CAMPAIGN: dict[str, str] = {
    "cots": "Buy and fly",
    "heritage": "Qualification review",
    "adapted": "Delta qualification",
    "custom": "Full qualification campaign",
    "novel_critical": "Full qualification + extended test campaign",
}

# Hours per working day used to convert labour_hours → labour days for cost rollup.
_HOURS_PER_DAY: float = 8.0


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class CostInputMissing(Exception):
    """Raised when a required MISSION.yaml block or field is absent (D-03).

    Carries a `block_name` attribute so the view layer can render a precise
    placeholder card (e.g. "Add wbs_tracks to MISSION.yaml to compute...").
    Pattern follows ConvergenceError in knowledge/types.py.
    """

    def __init__(self, block_name: str) -> None:
        super().__init__(f"Required block '{block_name}' absent from MISSION.yaml")
        self.block_name = block_name


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _trl_penalty(trl_gap: int) -> float:
    """Multiplicative TRL penalty: 1.0 + 0.10 × max(0, trl_gap)."""
    return 1.0 + _TRL_PENALTY_PER_LEVEL * max(0, trl_gap)


def _coupling_penalty(coupling_index: int) -> float:
    """Multiplicative coupling penalty: lookup table; unknown index → 1.0."""
    return _COUPLING_PENALTY.get(coupling_index, 1.0)


def _resolve_pbs_row(row: dict[str, Any], concept: str) -> dict[str, Any]:
    """Apply concept_overrides to a PBS row, return resolved row.

    concept_overrides[<concept>] is a dict whose keys override the base row.
    If no override applies, the row is returned unchanged (no copy needed).
    """
    overrides = row.get("concept_overrides") or {}
    if concept in overrides:
        merged: dict[str, Any] = {**row, **overrides[concept]}
        return merged
    return row


def _wp_day_rate_GBP(  # noqa: N802  # GBP = British Pounds currency unit
    work_package: dict[str, Any],
    pbs_lookup: dict[str, dict[str, Any]],
    cost_rates: dict[str, Any],
) -> float:
    """Resolve the day rate (£/day) for a work package.

    Order of preference:
        1. work_package.rate_GBP_day (per-WP override)
        2. pbs_lookup[subsystem_ref].rate_GBP_day (per-PBS override)
        3. cost_rates_GBP.blended_GBP_hr × 8 (programme blended day rate)
        4. 0.0 (hardware-only WP — labour_hours should be 0 too)
    """
    rate = work_package.get("rate_GBP_day")
    if rate is not None:
        return float(rate)
    sub_ref = work_package.get("subsystem_ref")
    if sub_ref is not None and sub_ref in pbs_lookup:
        pbs_rate = pbs_lookup[sub_ref].get("rate_GBP_day")
        if pbs_rate is not None:
            return float(pbs_rate)
    blended_hr = cost_rates.get("blended_GBP_hr")
    if blended_hr is not None:
        return float(blended_hr) * _HOURS_PER_DAY
    return 0.0


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compute_topdown(mission: dict[str, Any]) -> TopDownResult:
    """Top-down P10/P50/P90 cost estimate from MISSION.yaml programme scalars.

    Formula (CONTEXT.md D-03, locked):
        day_rate       = blended_rate_GBP / 220
        working_days   = schedule_months × (220 / 12)
        labour         = team_size × working_days × day_rate
        hardware       = labour × 0.40
        subtotal       = labour + hardware + launch_cost
        p50            = subtotal × 1.15
        p10            = p50 × 0.75
        p90            = p50 × 1.50
        test_overhead  = subtotal × 0.15
        margin         = p50 − subtotal

    Raises CostInputMissing if `programme` block or required scalars absent.

    Optional staffing_profile block populates the staffing_detail accordion;
    missing rate_GBP_day for a role falls back to blended_rate_GBP / 220
    (the one permitted fallback per D-03).
    """
    prog = mission.get("programme")
    if not prog:
        raise CostInputMissing("programme")

    if "team_size" not in prog:
        raise CostInputMissing("programme.team_size")
    if "schedule_months" not in prog:
        raise CostInputMissing("programme.schedule_months")
    if "blended_rate_GBP" not in prog:
        raise CostInputMissing("programme.blended_rate_GBP")

    team_size = float(prog["team_size"])
    schedule_months = float(prog["schedule_months"])
    blended_rate_GBP = float(prog["blended_rate_GBP"])  # noqa: N806  # GBP currency unit
    launch_cost_GBP = float(prog.get("launch_cost_GBP", 0.0))  # noqa: N806

    day_rate = blended_rate_GBP / _WORKING_DAYS_PER_YEAR
    working_days = schedule_months * (_WORKING_DAYS_PER_YEAR / 12.0)
    labour = team_size * working_days * day_rate
    hardware = labour * _HARDWARE_FRACTION
    subtotal = labour + hardware + launch_cost_GBP
    p50 = subtotal * (1.0 + _MCR_CONTINGENCY)
    p10 = p50 * _P10_FACTOR
    p90 = p50 * _P90_FACTOR
    test_overhead = subtotal * _MCR_CONTINGENCY
    programme_margin = p50 - subtotal

    # Optional staffing detail — only populated when staffing_profile present.
    staffing_profile = mission.get("staffing_profile")
    staffing_detail: tuple[dict[str, float | str], ...] | None = None
    if staffing_profile:
        rows: list[dict[str, float | str]] = []
        fallback_day_rate = blended_rate_GBP / _WORKING_DAYS_PER_YEAR
        for entry in staffing_profile:
            if "fte" not in entry or "role" not in entry:
                # Skip malformed rows rather than fabricate values.
                continue
            role_rate_raw = entry.get("rate_GBP_day")
            role_rate = float(role_rate_raw) if role_rate_raw is not None else fallback_day_rate
            role_burn = float(entry["fte"]) * working_days * role_rate
            rows.append({
                "role": str(entry["role"]),
                "fte": float(entry["fte"]),
                "rate_GBP_day": role_rate,
                "total_GBP": role_burn,
            })
        staffing_detail = tuple(rows) if rows else None

    return TopDownResult(
        team_burn_GBP=labour,
        hardware_GBP=hardware,
        launch_cost_GBP=launch_cost_GBP,
        test_overhead_GBP=test_overhead,
        programme_margin_GBP=programme_margin,
        p50_GBP=p50,
        p10_GBP=p10,
        p90_GBP=p90,
        staffing_detail=staffing_detail,
    )


def compute_bottomup(
    wbs_tracks: dict[str, Any] | None,
    concept: str,
    pbs_template: list[dict[str, Any]] | None,
    cost_rates: dict[str, Any] | None = None,
) -> BottomUpResult:
    """Bottom-up rollup over 6 WBS tracks (A–F) for the given concept.

    Each track contains a list of work_packages, each with:
        - subsystem_ref: PBS row id (resolves acquisition_type via concept_overrides)
        - priority: "floor" | "deferred" | "full"
        - labour_hours: float
        - hardware_cost_GBP: float
        - rate_GBP_day: float (optional override)

    Per-track segments:
        labour_GBP        = Σ labour_hours × day_rate / 8
        procurement_GBP   = Σ hardware_cost_GBP
        test_campaigns_GBP, process_overhead_GBP — currently from cost_rates_GBP.

    Per-tier cumulative sums (per track and aggregate):
        floor_GBP    = sum(WPs with priority == "floor")
        deferred_GBP = floor_GBP + sum(priority == "deferred")
        full_GBP     = deferred_GBP + sum(priority == "full")

    Raises:
        CostInputMissing("wbs_tracks") if wbs_tracks is None or empty.
        CostInputMissing("pbs_template") if pbs_template is None or empty.
    """
    if not wbs_tracks:
        raise CostInputMissing("wbs_tracks")
    if not pbs_template:
        raise CostInputMissing("pbs_template")

    rates = cost_rates if cost_rates is not None else {}
    overhead_pct = float(rates.get("overhead_rate_pct", 0.0)) / 100.0
    test_day_rate_GBP = float(rates.get("test_campaign_day_rate_GBP", 0.0))  # noqa: N806

    pbs_lookup: dict[str, dict[str, Any]] = {
        row["id"]: _resolve_pbs_row(row, concept)
        for row in pbs_template
        if "id" in row
    }

    track_results: list[TrackCostResult] = []
    aggregate_floor = 0.0
    aggregate_deferred = 0.0
    aggregate_full = 0.0
    aggregate_total = 0.0

    # Stable iteration order — sort by track key (A, B, C, ...) for byte-identical output.
    for track_id in sorted(wbs_tracks.keys()):
        track = wbs_tracks[track_id] or {}
        label = str(track.get("label", track_id))
        work_packages = track.get("work_packages") or []

        labour_GBP = 0.0      # noqa: N806  # GBP currency unit
        procurement_GBP = 0.0  # noqa: N806
        test_campaigns_GBP = 0.0  # noqa: N806
        floor_track = 0.0
        deferred_track_only = 0.0
        full_track_only = 0.0

        for wp in work_packages:
            day_rate = _wp_day_rate_GBP(wp, pbs_lookup, rates)
            labour_hours = float(wp.get("labour_hours", 0.0))
            wp_labour = labour_hours * day_rate / _HOURS_PER_DAY
            wp_hardware = float(wp.get("hardware_cost_GBP", 0.0))
            # Test campaign cost: explicit field if present, else 0.0.
            wp_test_days = float(wp.get("test_campaign_days", 0.0))
            wp_test = wp_test_days * test_day_rate_GBP

            wp_total = wp_labour + wp_hardware + wp_test

            labour_GBP += wp_labour
            procurement_GBP += wp_hardware
            test_campaigns_GBP += wp_test

            priority = str(wp.get("priority", "full"))
            if priority == "floor":
                floor_track += wp_total
            elif priority == "deferred":
                deferred_track_only += wp_total
            else:
                full_track_only += wp_total

        # Process overhead applied to (labour + procurement + test) — track level.
        process_overhead_GBP = (  # noqa: N806
            (labour_GBP + procurement_GBP + test_campaigns_GBP) * overhead_pct
        )
        track_total_GBP = (  # noqa: N806
            labour_GBP + procurement_GBP + test_campaigns_GBP + process_overhead_GBP
        )

        # Cumulative tiers per track:
        track_floor = floor_track
        track_deferred = floor_track + deferred_track_only
        track_full = floor_track + deferred_track_only + full_track_only

        track_results.append(
            TrackCostResult(
                track_id=track_id,
                label=label,
                labour_GBP=labour_GBP,
                procurement_GBP=procurement_GBP,
                test_campaigns_GBP=test_campaigns_GBP,
                process_overhead_GBP=process_overhead_GBP,
                total_GBP=track_total_GBP,
                floor_GBP=track_floor,
                deferred_GBP=track_deferred,
                full_GBP=track_full,
            )
        )

        aggregate_total += track_total_GBP
        aggregate_floor += track_floor
        aggregate_deferred += track_deferred
        aggregate_full += track_full

    return BottomUpResult(
        tracks=tuple(track_results),
        total_GBP=aggregate_total,
        floor_total_GBP=aggregate_floor,
        deferred_total_GBP=aggregate_deferred,
        full_total_GBP=aggregate_full,
    )


def compute_reconciliation(
    topdown: TopDownResult,
    bottomup: BottomUpResult,
    funding_envelope_GBP: float,  # noqa: N803  # GBP = British Pounds currency unit
) -> ReconciliationV2Result:
    """Reconcile top-down P50 against bottom-up total and funding envelope.

    Formulas:
        divergence_fraction  = (topdown.p50 − bottomup.total) / max(bottomup.total, 1.0)
        divergence_pct       = abs(divergence_fraction) × 100
        programme_margin_pct = (funding − topdown.p50) / funding × 100   (0.0 if funding ≤ 0)

    Pure arithmetic — no exceptions.
    """
    divergence_fraction = (
        (topdown.p50_GBP - bottomup.total_GBP) / max(bottomup.total_GBP, 1.0)
    )
    divergence_pct = abs(divergence_fraction) * 100.0
    programme_margin_pct = 0.0
    if funding_envelope_GBP > 0.0:
        programme_margin_pct = (
            (funding_envelope_GBP - topdown.p50_GBP) / funding_envelope_GBP * 100.0
        )
    return ReconciliationV2Result(
        topdown_p50_GBP=topdown.p50_GBP,
        bottomup_total_GBP=bottomup.total_GBP,
        divergence_fraction=divergence_fraction,
        divergence_pct=divergence_pct,
        programme_margin_pct=programme_margin_pct,
    )


def verification_burden(
    acquisition_type: str,
    trl_gap: int,
    coupling_index: int,
) -> float:
    """Verification burden score for one PBS row (COST-02).

    Formula (locked):
        burden = min(base × trl_penalty × coupling_penalty, 5.0)

    where:
        base          = _ACQUISITION_MULTIPLIERS[acquisition_type]
                        cots=1.3, heritage=1.8, adapted=2.5,
                        custom=3.5, novel_critical=4.5
        trl_penalty   = 1.0 + 0.10 × max(0, trl_gap)
        coupling_penalty = {1: 1.00, 2: 1.08, 3: 1.15}.get(coupling_index, 1.0)

    Raises ValueError for unknown acquisition_type.
    Returns float capped at _BURDEN_CAP (5.0).
    """
    if acquisition_type not in _ACQUISITION_MULTIPLIERS:
        raise ValueError(f"Unknown acquisition_type: {acquisition_type!r}")
    base = _ACQUISITION_MULTIPLIERS[acquisition_type]
    raw = base * _trl_penalty(trl_gap) * _coupling_penalty(coupling_index)
    return min(raw, _BURDEN_CAP)


def implied_campaign(acquisition_type: str) -> str:
    """Look up the implied verification campaign label for an acquisition_type.

    Raises ValueError for unknown acquisition_type.
    """
    if acquisition_type not in _IMPLIED_CAMPAIGN:
        raise ValueError(f"Unknown acquisition_type: {acquisition_type!r}")
    return _IMPLIED_CAMPAIGN[acquisition_type]
