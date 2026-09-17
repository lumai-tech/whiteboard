"""Payload science-return projection.

Split out of _payload.py so both stay inside the Arc B1 size budget; the
science-return budget is a distinct question from the survival envelope.
"""

from __future__ import annotations

from typing import Any, Literal

from process.platform.api._support import (
    _as_nonempty_str,
    _resolve_concept_from_mission,
    _to_bool,
    _to_float,
)
from process.platform.api.models import (
    ScienceReturnEvidenceResponse,
    ScienceReturnGenerationSourceRow,
    ScienceReturnStoragePoint,
    ScienceReturnTierBreakdownRow,
    ScienceReturnTierReturn,
)
from process.platform.api.operational_contact import project_operational_contact_basis
from process.platform.result_store import ResultStore


def _build_payload_science_return_evidence(
    *,
    store: ResultStore,
    mission: dict[str, Any],
    requested_concept: str | None,
    uq_mode: str,
) -> ScienceReturnEvidenceResponse:
    run_metadata = store.run_metadata or {}
    selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
    selected_concept = _resolve_concept_from_mission(
        mission=mission,
        selected_architecture=selected_architecture,
        selected_concept=str(run_metadata.get("selected_concept") or ""),
        requested_concept=requested_concept,
    )
    records = {record.id: record for record in store.records}
    science_return = records.get("system.science_return")
    if science_return is None:
        return ScienceReturnEvidenceResponse(
            uq_mode=uq_mode,
            selected_architecture=selected_architecture,
            selected_concept=selected_concept,
            verdict="NA",
            confidence="medium",
            critical_blocker="Science-return evidence is not available in the active result-store.",
            open_actions=["Run stack with system.science_return.low to evaluate science-return closure."],
        )

    values = science_return.values
    contact_basis = project_operational_contact_basis(science_return)
    verdict_candidate = str(values.get("science_verdict") or "").strip().upper()
    verdict = verdict_candidate if verdict_candidate in {"CLOSED", "OPEN", "INFEASIBLE", "NA"} else "NA"
    raw_series = values.get("storage_series")
    storage_series: list[ScienceReturnStoragePoint] = []
    if isinstance(raw_series, list):
        for row in raw_series:
            if not isinstance(row, dict):
                continue
            day = _to_float(row.get("day"))
            if day is None:
                continue
            storage_series.append(
                ScienceReturnStoragePoint(
                    day=float(day),
                    fill_mb=_to_float(row.get("fill_mb")),
                    fill_pct=_to_float(row.get("fill_pct")),
                )
            )

    tier_values = values.get("tiers")
    tier_state_values = values.get("tier_return_state")

    def _tier_state(
        tier_key: str,
        fraction_pct: float | None,
    ) -> Literal["returns", "partial", "best_effort", "na"]:
        if isinstance(tier_state_values, dict):
            raw_state = _as_nonempty_str(tier_state_values.get(tier_key))
            if raw_state in {"returns", "partial", "best_effort", "na"}:
                return raw_state
        if fraction_pct is None:
            return "na"
        if fraction_pct >= 99.9:
            return "returns"
        if tier_key == "l3":
            return "best_effort"
        return "partial"

    tiers = ScienceReturnTierReturn()
    if isinstance(tier_values, dict):
        l0 = _to_float(tier_values.get("l0"))
        l1 = _to_float(tier_values.get("l1"))
        l2 = _to_float(tier_values.get("l2"))
        l3 = _to_float(tier_values.get("l3"))
        tiers = ScienceReturnTierReturn(
            l0=l0,
            l1=l1,
            l2=l2,
            l3=l3,
            l0_state=_tier_state("l0", l0),
            l1_state=_tier_state("l1", l1),
            l2_state=_tier_state("l2", l2),
            l3_state=_tier_state("l3", l3),
        )

    generated_mb_by_tier = values.get("generated_mb_by_tier")
    returned_mb_by_tier = values.get("returned_mb_by_tier")
    dropped_mb_by_tier = values.get("dropped_mb_by_tier")
    tier_content = {
        "l0": "Health telemetry",
        "l1": "Experiment telemetry",
        "l2": "Sample imaging",
        "l3": "Raw archive",
    }
    tier_breakdown: list[ScienceReturnTierBreakdownRow] = []
    for tier_key in ("l0", "l1", "l2", "l3"):
        generated_mb = (
            _to_float(generated_mb_by_tier.get(tier_key))
            if isinstance(generated_mb_by_tier, dict)
            else None
        )
        returned_mb = (
            _to_float(returned_mb_by_tier.get(tier_key))
            if isinstance(returned_mb_by_tier, dict)
            else None
        )
        dropped_mb = (
            _to_float(dropped_mb_by_tier.get(tier_key))
            if isinstance(dropped_mb_by_tier, dict)
            else None
        )
        return_pct = getattr(tiers, tier_key)
        tier_breakdown.append(
            ScienceReturnTierBreakdownRow(
                tier=tier_key.upper(),
                content=tier_content[tier_key],
                generated_mb=generated_mb,
                returned_mb=returned_mb,
                dropped_mb=dropped_mb,
                return_pct=return_pct,
                state=_tier_state(tier_key, return_pct),
            )
        )

    generation_sources: list[ScienceReturnGenerationSourceRow] = []
    raw_generation_sources = values.get("generation_sources")
    if isinstance(raw_generation_sources, list):
        for raw in raw_generation_sources:
            if not isinstance(raw, dict):
                continue
            name = _as_nonempty_str(raw.get("name"))
            if name is None:
                continue
            generation_sources.append(
                ScienceReturnGenerationSourceRow(
                    name=name,
                    rate_mb=_to_float(raw.get("rate_mb")),
                    tier=_as_nonempty_str(raw.get("tier")),
                    source=_as_nonempty_str(raw.get("source")),
                )
            )
    if len(generation_sources) == 0:
        generation_by_tier_kbps = values.get("generation_by_tier_kbps")
        orbits_per_day = _to_float(values.get("orbits_per_day"))
        if isinstance(generation_by_tier_kbps, dict) and orbits_per_day is not None and orbits_per_day > 0.0:
            source_map = {
                "l0": _as_nonempty_str(values.get("tier_split_source")),
                "l1": _as_nonempty_str(values.get("tier_split_source")),
                "l2": _as_nonempty_str(values.get("tier_split_source")),
                "l3": _as_nonempty_str(values.get("tier_split_source")),
            }
            name_map = {
                "l0": "Health telemetry",
                "l1": "Experiment telemetry",
                "l2": "Sample imaging",
                "l3": "Raw archive",
            }
            for tier_key in ("l0", "l1", "l2", "l3"):
                rate_kbps = _to_float(generation_by_tier_kbps.get(tier_key))
                if rate_kbps is None:
                    continue
                rate_mb = ((max(0.0, rate_kbps) * 86_400.0) / 8_000.0) / orbits_per_day
                generation_sources.append(
                    ScienceReturnGenerationSourceRow(
                        name=name_map[tier_key],
                        rate_mb=float(rate_mb),
                        tier=tier_key.upper(),
                        source=source_map[tier_key],
                    )
                )

    sources: list[str] = []
    for raw in values.get("sources", []):
        if isinstance(raw, str) and raw.strip():
            sources.append(raw.strip())

    open_actions: list[str] = []
    for raw in values.get("open_actions", []):
        if isinstance(raw, str) and raw.strip():
            open_actions.append(raw.strip())
    for warning in science_return.warnings:
        if warning and warning not in open_actions:
            open_actions.append(warning)

    critical_blocker = _as_nonempty_str(values.get("critical_blocker"))
    if critical_blocker is None:
        critical_blocker = (
            open_actions[0]
            if open_actions
            else "No active science-return blocker in current evidence."
        )

    return ScienceReturnEvidenceResponse(
        uq_mode=uq_mode,
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        verdict=verdict,
        confidence="medium",
        critical_blocker=critical_blocker,
        storage_peak_pct=_to_float(values.get("storage_peak_pct")),
        storage_series=storage_series,
        generation_sources=generation_sources,
        gen_per_orbit_mb=_to_float(values.get("gen_per_orbit_mb")),
        downlink_per_orbit_mb=_to_float(values.get("downlink_per_orbit_mb")),
        net_per_orbit_mb=_to_float(values.get("net_per_orbit_mb")),
        tiers=tiers,
        tier_breakdown=tier_breakdown,
        mvp_returns=_to_bool(values.get("mvp_returns")),
        link_margin_db=_to_float(values.get("link_margin_dB")),
        downlink_rate_kbps=_to_float(values.get("downlink_rate_kbps")),
        operational_period_days=contact_basis.operational_period_days,
        contact_windows_per_day=contact_basis.contact_windows_per_day,
        contact_duration_min=contact_basis.contact_minutes_per_window,
        contact_minutes_per_day=contact_basis.contact_minutes_per_day,
        contact_time_basis=contact_basis.time_basis,
        storage_capacity_gb=_to_float(values.get("storage_capacity_gb")),
        total_generation_kbps=_to_float(values.get("total_generation_kbps")),
        tier_split_source=_as_nonempty_str(values.get("tier_split_source")),
        sources=sources,
        open_actions=open_actions,
    )
