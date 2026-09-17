"""Programme-board projections: cost drivers, schedule, procurement maturity.

Note for Arc B2: the uncited launch-cost and hosted-anchor constants, and the UQ
cost/schedule/margin factors, are consumed here. They still live in app.py and are
inventoried by tests/platform/test_api_layer_boundaries.py until B2 relocates them
to the catalogue."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from process.platform.api._constants import (
    _HOSTED_ALL_UP_ANCHOR_GBP,
    _LAUNCH_COST_PER_KG_HIGH_GBP,
    _LAUNCH_COST_PER_KG_LOW_GBP,
    _UQ_MODE_COST_DISPLAY_SCALARS,
    _UQ_MODE_SCHEDULE_DISPLAY_SCALARS,
)
from process.platform.api._support import (
    _normalize_uq_mode,
    _status_rank,
    _to_float,
)
from process.platform.api.models import (
    IntegratedReuseScreeningEvidence,
    ProgrammeCostDriverRow,
    ProgrammeCostReconciliation,
    ProgrammeMaturityExposureRow,
    ProgrammeMethodExposureRow,
    ProgrammeScheduleTaskRow,
)
from schema.analysis_contracts import AnalysisResultRecord


def _uq_cost_factor(uq_mode: str) -> float:
    return _UQ_MODE_COST_DISPLAY_SCALARS.get(_normalize_uq_mode(uq_mode), 1.0)


def _uq_schedule_factor(uq_mode: str) -> float:
    return _UQ_MODE_SCHEDULE_DISPLAY_SCALARS.get(_normalize_uq_mode(uq_mode), 1.0)


def _apply_uq_cost_factor(
    rows: list[ProgrammeCostDriverRow],
    uq_mode: str,
) -> list[ProgrammeCostDriverRow]:
    factor = _uq_cost_factor(uq_mode)
    adjusted: list[ProgrammeCostDriverRow] = []
    for row in rows:
        amount = row.amount_gbp
        updated_amount = (amount * factor) if amount is not None else None
        confidence = row.confidence
        if confidence:
            confidence = f"{confidence} (UQ={uq_mode})"
        adjusted.append(
            row.model_copy(
                update={
                    "amount_gbp": updated_amount,
                    "confidence": confidence,
                }
            )
        )
    return adjusted


def _extract_trade_study_topdown(trade_study: dict[str, Any]) -> dict[str, Any]:
    cost_block = trade_study.get("cost")
    if not isinstance(cost_block, dict):
        return {}
    topdown = cost_block.get("topdown")
    return topdown if isinstance(topdown, dict) else {}


def _extract_best_trade_study_config_cost(trade_study: dict[str, Any]) -> float | None:
    cost_block = trade_study.get("cost")
    if not isinstance(cost_block, dict):
        return None
    configs = cost_block.get("programme_configs")
    if not isinstance(configs, list):
        return None
    valid_configs: list[dict[str, Any]] = []
    for item in configs:
        if not isinstance(item, dict):
            continue
        maut = _to_float(item.get("maut_score")) or 0.0
        total = _to_float(item.get("total_config_cost_GBP"))
        if maut > 0 and total is not None:
            valid_configs.append(item)
    if not valid_configs:
        return None
    best = min(valid_configs, key=lambda entry: _to_float(entry.get("total_config_cost_GBP")) or float("inf"))
    return _to_float(best.get("total_config_cost_GBP"))


def _build_programme_cost_reconciliation(
    *,
    rows: list[ProgrammeCostDriverRow],
    selected_concept: str,
    selected_mission_entry: dict[str, Any],
    topdown_p50_gbp: float | None,
    direct_config_cost_gbp: float | None,
    mission_launch_cost_gbp: float | None,
) -> ProgrammeCostReconciliation:
    launch_mass_basis_kg = (
        _to_float(selected_mission_entry.get("wet_mass_kg"))
        or _to_float(selected_mission_entry.get("entry_mass_kg"))
        or _to_float(selected_mission_entry.get("payload_mass_kg"))
    )
    launch_low = (
        launch_mass_basis_kg * _LAUNCH_COST_PER_KG_LOW_GBP
        if launch_mass_basis_kg is not None
        else None
    )
    launch_high = (
        launch_mass_basis_kg * _LAUNCH_COST_PER_KG_HIGH_GBP
        if launch_mass_basis_kg is not None
        else None
    )
    evidence_rows = [row for row in rows if row.source != "programme.actions.assumption"]
    bottom_up_evidence_total = sum(
        row.amount_gbp for row in evidence_rows if row.amount_gbp is not None
    )

    mait_row = next((row for row in rows if row.row_id == "direct-mait-total"), None)
    mait_exposure = (
        mait_row.amount_gbp
        if mait_row is not None and mait_row.amount_gbp is not None
        else sum(
            row.amount_gbp
            for row in evidence_rows
            if row.amount_gbp is not None
            and (
                "manufacture" in row.schedule_package.lower()
                or "assembly" in row.schedule_package.lower()
                or "integration" in row.schedule_package.lower()
                or "test" in row.schedule_package.lower()
            )
        )
    )

    has_host_anchor = any(row.row_id == "assumption-host-anchor" for row in rows)
    has_launch_line_items = any(
        "launch" in row.pbs_item.lower() or "launch" in row.schedule_package.lower()
        for row in evidence_rows
    )
    launch_double_count_risk = has_host_anchor and has_launch_line_items

    launch_double_count_note: str | None
    if launch_double_count_risk:
        launch_double_count_note = (
            "Hosted all-up anchor includes launch scope; reconcile standalone launch line items "
            "before gate pack closure."
        )
    elif (
        mission_launch_cost_gbp is not None
        and launch_low is not None
        and launch_high is not None
    ):
        if mission_launch_cost_gbp < launch_low or mission_launch_cost_gbp > launch_high:
            launch_double_count_note = (
                "Mission launch line item sits outside the £/kg parametric range for selected mass basis."
            )
        else:
            launch_double_count_note = (
                "Mission launch line item is consistent with the selected £/kg parametric range."
            )
    else:
        launch_double_count_note = None

    hosted_anchor_delta = (
        topdown_p50_gbp - _HOSTED_ALL_UP_ANCHOR_GBP
        if topdown_p50_gbp is not None
        else None
    )
    direct_vs_topdown_delta = (
        topdown_p50_gbp - direct_config_cost_gbp
        if topdown_p50_gbp is not None and direct_config_cost_gbp is not None
        else None
    )

    return ProgrammeCostReconciliation(
        selected_concept=selected_concept,
        launch_mass_basis_kg=launch_mass_basis_kg,
        bottom_up_evidence_total_gbp=bottom_up_evidence_total,
        topdown_p50_gbp=topdown_p50_gbp,
        direct_config_cost_gbp=direct_config_cost_gbp,
        hosted_anchor_gbp=_HOSTED_ALL_UP_ANCHOR_GBP,
        hosted_anchor_delta_gbp=hosted_anchor_delta,
        direct_vs_topdown_delta_gbp=direct_vs_topdown_delta,
        launch_parametric_low_gbp=launch_low,
        launch_parametric_high_gbp=launch_high,
        mission_launch_cost_gbp=mission_launch_cost_gbp,
        mait_exposure_gbp=mait_exposure if mait_exposure > 0 else None,
        launch_double_count_risk=launch_double_count_risk,
        launch_double_count_note=launch_double_count_note,
    )


def _build_procurement_maturity(
    rows: list[ProgrammeCostDriverRow],
) -> list[ProgrammeMaturityExposureRow]:
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        stage, status, note = _procurement_stage_for_row(row)
        bucket = grouped.setdefault(
            stage,
            {
                "status": status,
                "row_count": 0,
                "exposure_gbp": 0.0,
                "note": note,
            },
        )
        bucket["row_count"] += 1
        if row.amount_gbp is not None:
            bucket["exposure_gbp"] += row.amount_gbp
        # keep the most severe status if mixed rows collapse into one stage bucket
        if _status_rank(str(status)) < _status_rank(str(bucket["status"])):
            bucket["status"] = status

    rows_out = [
        ProgrammeMaturityExposureRow(
            stage=stage,
            status=str(values["status"]),
            row_count=int(values["row_count"]),
            exposure_gbp=(
                float(values["exposure_gbp"])
                if float(values["exposure_gbp"]) > 0
                else None
            ),
            note=str(values["note"]) if values.get("note") else None,
        )
        for stage, values in grouped.items()
    ]
    rows_out.sort(
        key=lambda item: (_status_rank(item.status), -(item.exposure_gbp or 0.0), item.stage)
    )
    return rows_out


def _build_method_exposure(
    rows: list[ProgrammeCostDriverRow],
) -> list[ProgrammeMethodExposureRow]:
    grouped: dict[str, dict[str, Any]] = {}
    total_exposure = 0.0
    for row in rows:
        method, status, note = _method_for_row(row)
        bucket = grouped.setdefault(
            method,
            {
                "status": status,
                "row_count": 0,
                "exposure_gbp": 0.0,
                "note": note,
            },
        )
        bucket["row_count"] += 1
        if row.amount_gbp is not None:
            bucket["exposure_gbp"] += row.amount_gbp
            total_exposure += row.amount_gbp
        if _status_rank(str(status)) < _status_rank(str(bucket["status"])):
            bucket["status"] = status

    rows_out: list[ProgrammeMethodExposureRow] = []
    for method, values in grouped.items():
        exposure = float(values["exposure_gbp"])
        share = (100.0 * exposure / total_exposure) if total_exposure > 0 else None
        rows_out.append(
            ProgrammeMethodExposureRow(
                method=method,
                status=str(values["status"]),
                row_count=int(values["row_count"]),
                exposure_gbp=exposure if exposure > 0 else None,
                share_pct=round(share, 1) if share is not None else None,
                note=str(values["note"]) if values.get("note") else None,
            )
        )
    rows_out.sort(
        key=lambda item: (_status_rank(item.status), -(item.exposure_gbp or 0.0), item.method)
    )
    return rows_out


def _procurement_stage_for_row(row: ProgrammeCostDriverRow) -> tuple[str, str, str | None]:
    pbs = row.pbs_item.lower()
    source = row.source.lower()
    if row.state == "open":
        return ("RFQ Needed", "blocked", "No supplier-backed evidence in current record.")
    if row.state == "assumption":
        return (
            "Budgetary Estimate",
            "warning",
            "Anchor/assumption line; requires quote or contracted basis.",
        )
    if "host" in pbs:
        return (
            "Host-Provided Scope",
            "warning",
            "Host service scope should be reconciled against standalone procurement lines.",
        )
    if "launch" in pbs:
        return (
            "Launch Service Quote",
            "warning",
            "Check launch line against hosted all-up scope to avoid double counting.",
        )
    if "mission.cost_model.milestone_costs" in source:
        return (
            "Milestone-Linked Evidence",
            "valid",
            "Mapped to mission milestone packages and gate sequencing.",
        )
    if "mission.cost_model.programme_direct_costs" in source:
        return (
            "Direct Cost Evidence",
            "valid",
            "Derived from mission cost model direct-cost entries.",
        )
    if "cubesat_platforms" in source:
        return (
            "Integration Estimate",
            "warning",
            "Platform integration estimate is preliminary until supplier confirmation.",
        )
    return ("Evidence Captured", "valid", None)


def _method_for_row(row: ProgrammeCostDriverRow) -> tuple[str, str, str | None]:
    source = row.source.lower()
    confidence = (row.confidence or "").lower()
    if row.state == "assumption" or "programme.actions.assumption" in source:
        return (
            "Context / Anchor Assumption",
            "warning",
            "Context anchors support decision framing but are not closeout evidence.",
        )
    if "mission.cost_model.milestone_costs" in source:
        return (
            "Milestone Bottom-Up",
            "valid",
            "Work-package grounded rows linked to milestone schedule evidence.",
        )
    if "mission.cost_model.programme_direct_costs" in source:
        status = "warning" if confidence in {"assumed", "preliminary", "mixed"} else "valid"
        return (
            "Direct Cost Model",
            status,
            "Mission direct-cost model formulation; confidence varies by line item.",
        )
    if "mission.programme" in source:
        return (
            "Programme Input Line",
            "warning",
            "Single-line programme input should be reconciled with detailed cost rows.",
        )
    if "cubesat_platforms" in source:
        return (
            "Platform Integration Estimate",
            "warning",
            "Platform integration estimate requires supplier validation for closeout.",
        )
    return ("Other Evidence", "valid", None)


def _build_cost_driver_rows_from_programme(programme: dict[str, Any]) -> list[ProgrammeCostDriverRow]:
    rows: list[ProgrammeCostDriverRow] = []
    launch_cost = _to_float(programme.get("launch_cost_GBP"))
    if launch_cost is not None:
        rows.append(
            ProgrammeCostDriverRow(
                row_id="programme-launch",
                pbs_item="Launch Service",
                cost_driver="Launch mass and service selection",
                basis="mission.programme.launch_cost_GBP",
                amount_gbp=launch_cost,
                schedule_package="LV integration",
                closure_driver="launch",
                source="mission.programme",
                confidence="preliminary",
                state="evidence",
            )
        )
    return rows


def _build_cost_driver_rows_from_cost_model(mission: dict[str, Any]) -> list[ProgrammeCostDriverRow]:
    rows: list[ProgrammeCostDriverRow] = []
    cost_model = mission.get("cost_model")
    if not isinstance(cost_model, dict):
        return rows
    direct_costs = cost_model.get("programme_direct_costs")
    if not isinstance(direct_costs, list):
        return rows

    mait_sum = 0.0
    mait_seen = False
    for idx, item in enumerate(direct_costs):
        if not isinstance(item, dict):
            continue
        amount = _to_float(item.get("amount_GBP"))
        if amount is None:
            continue
        cost_type = str(item.get("type") or "other")
        description = str(item.get("description") or cost_type.replace("_", " "))
        confidence = str(item.get("confidence") or "ASSUMED")
        state = "warning" if confidence.upper() == "ASSUMED" else "evidence"

        schedule_package = "manufacture/assembly/integration/test"
        if cost_type == "regulatory":
            schedule_package = "regulatory package"
        elif cost_type in {"subcontract", "procurement"}:
            schedule_package = "supplier downselect + integration"

        rows.append(
            ProgrammeCostDriverRow(
                row_id=f"direct-{idx}",
                pbs_item=_pbs_item_from_cost_type(cost_type, description),
                cost_driver=_cost_driver_from_type(cost_type),
                basis=description,
                amount_gbp=amount,
                schedule_package=schedule_package,
                closure_driver=_closure_driver_from_type(cost_type),
                source="mission.cost_model.programme_direct_costs",
                confidence=confidence,
                state=state,
            )
        )

        if cost_type in {"procurement", "subcontract", "test_facility", "manufacturing", "assembly", "integration", "ait"}:
            mait_sum += amount
            mait_seen = True

    if mait_seen:
        rows.append(
            ProgrammeCostDriverRow(
                row_id="direct-mait-total",
                pbs_item="MAIT Aggregate",
                cost_driver="Manufacture, assembly, integration, and test exposure",
                basis="Aggregated from programme_direct_costs",
                amount_gbp=mait_sum,
                schedule_package="manufacture -> assembly -> integration -> test",
                closure_driver="programme",
                source="mission.cost_model.programme_direct_costs",
                confidence="mixed",
                state="evidence",
            )
        )
    return rows


def _build_cost_driver_rows_from_milestone_costs(
    mission: dict[str, Any],
) -> list[ProgrammeCostDriverRow]:
    rows: list[ProgrammeCostDriverRow] = []
    cost_model = mission.get("cost_model")
    if not isinstance(cost_model, dict):
        return rows
    milestone_costs = cost_model.get("milestone_costs")
    if not isinstance(milestone_costs, dict):
        return rows
    wbs_tracks = mission.get("wbs_tracks")
    track_map = wbs_tracks if isinstance(wbs_tracks, dict) else {}

    for milestone_key, milestone in milestone_costs.items():
        if not isinstance(milestone_key, str) or not isinstance(milestone, dict):
            continue
        parsed = _parse_milestone_key(milestone_key)
        if parsed is None:
            continue
        track_prefix, _milestone_index = parsed
        track_code = track_prefix[:1].upper()
        track_entry = track_map.get(track_code)
        track_label = (
            str(track_entry.get("label"))
            if isinstance(track_entry, dict) and track_entry.get("label")
            else f"Track {track_code}"
        )

        direct_costs = milestone.get("direct_costs")
        if not isinstance(direct_costs, list):
            continue
        for idx, item in enumerate(direct_costs):
            if not isinstance(item, dict):
                continue
            amount = _to_float(item.get("amount_GBP"))
            if amount is None:
                continue
            cost_type = str(item.get("type") or "other")
            description = str(item.get("description") or cost_type.replace("_", " "))
            confidence = str(item.get("confidence") or "ASSUMED")
            state = "warning" if confidence.upper() == "ASSUMED" else "evidence"
            milestone_slug = _slugify(milestone_key)
            row_id = f"milestone-{milestone_slug}-{idx}"
            rows.append(
                ProgrammeCostDriverRow(
                    row_id=row_id,
                    pbs_item=_pbs_item_from_cost_type(cost_type, description),
                    cost_driver=_cost_driver_from_type(cost_type),
                    basis=f"{description} ({milestone_key})",
                    amount_gbp=amount,
                    schedule_package=f"{milestone_key} {track_label}",
                    closure_driver=_closure_driver_from_type(cost_type),
                    source="mission.cost_model.milestone_costs",
                    confidence=confidence,
                    state=state,
                )
            )
    return rows


def _build_cost_driver_rows_from_selected_platform(
    platform: object,
    *,
    selected_platform_key: object,
) -> list[ProgrammeCostDriverRow]:
    """Return the one mutually-exclusive integration cost chosen for this run."""
    if not isinstance(platform, dict):
        return []
    vendor = str(platform.get("vendor") or "unknown")
    model = str(platform.get("model") or "").strip()
    label = f"{vendor} {model}".strip()
    integration = platform.get("integration_cost_gbp")
    if not isinstance(integration, dict):
        return [
            ProgrammeCostDriverRow(
                row_id="platform-integration-unsourced",
                pbs_item=f"Host Integration ({label})",
                cost_driver="Host interface engineering and acceptance",
                basis="Selected platform has no integration-cost estimate.",
                amount_gbp=None,
                schedule_package="host contract + integration readiness",
                closure_driver="mission",
                source="selected_platform.integration_cost_gbp",
                confidence="unknown",
                state="open",
            )
        ]
    total = _to_float(integration.get("total_est"))
    if total is None:
        components = [
            _to_float(integration.get("icd_engineering")),
            _to_float(integration.get("acceptance_testing")),
            _to_float(integration.get("integration_management")),
        ]
        total = sum(value for value in components if value is not None) or None
    return [
        ProgrammeCostDriverRow(
            row_id=f"platform-{str(selected_platform_key or label).replace(' ', '-').lower()}",
            pbs_item=f"Host Integration ({label})",
            cost_driver="Host interface engineering and acceptance",
            basis=str(integration.get("note") or "platform integration estimate"),
            amount_gbp=total,
            schedule_package="host contract + integration readiness",
            closure_driver="mission",
            source="selected_platform.integration_cost_gbp",
            confidence="preliminary",
            state="evidence" if total is not None else "open",
        )
    ]


def _integrated_reuse_screening_evidence(
    record: AnalysisResultRecord | None,
) -> IntegratedReuseScreeningEvidence | None:
    if record is None:
        return None
    values = record.values
    required = (
        "qualified_reflight_cycles",
        "refurbishment_calendar_days",
        "amortized_tps_cost_per_flight_gbp",
        "replaceable_tps_cost_per_flight_gbp",
    )
    if not isinstance(values.get("tps_strategy"), str) or not all(
        _to_float(values.get(key)) is not None for key in required
    ):
        return None
    return IntegratedReuseScreeningEvidence(
        status=record.status.value,
        tps_strategy=str(values["tps_strategy"]),
        qualified_reflight_cycles=float(_to_float(values["qualified_reflight_cycles"]) or 0.0),
        refurbishment_calendar_days=float(_to_float(values["refurbishment_calendar_days"]) or 0.0),
        amortized_tps_cost_per_flight_gbp=float(
            _to_float(values["amortized_tps_cost_per_flight_gbp"]) or 0.0
        ),
        replaceable_tps_cost_per_flight_gbp=float(
            _to_float(values["replaceable_tps_cost_per_flight_gbp"]) or 0.0
        ),
        cost_break_even=bool(values.get("cost_break_even")),
        warnings=list(record.warnings or []),
        evidence_id=record.id,
    )


def _build_assumption_rows() -> list[ProgrammeCostDriverRow]:
    return [
        ProgrammeCostDriverRow(
            row_id="assumption-host-anchor",
            pbs_item="Host Mission Service",
            cost_driver="All-up hosted payload mission benchmark",
            basis="Current provider engagement context",
            amount_gbp=_HOSTED_ALL_UP_ANCHOR_GBP,
            schedule_package="host contract package",
            closure_driver="mission",
            source="programme.actions.assumption",
            confidence="context",
            state="assumption",
        ),
        ProgrammeCostDriverRow(
            row_id="assumption-launch-range-low",
            pbs_item="Launch Cost Range (low)",
            cost_driver="Mass-dependent launch assumption",
            basis=f"£{int(_LAUNCH_COST_PER_KG_LOW_GBP):,}/kg",
            amount_gbp=_LAUNCH_COST_PER_KG_LOW_GBP,
            schedule_package="LV integration",
            closure_driver="launch",
            source="programme.actions.assumption",
            confidence="context",
            state="assumption",
        ),
        ProgrammeCostDriverRow(
            row_id="assumption-launch-range-high",
            pbs_item="Launch Cost Range (high)",
            cost_driver="Mass-dependent launch assumption",
            basis=f"£{int(_LAUNCH_COST_PER_KG_HIGH_GBP):,}/kg",
            amount_gbp=_LAUNCH_COST_PER_KG_HIGH_GBP,
            schedule_package="LV integration",
            closure_driver="launch",
            source="programme.actions.assumption",
            confidence="context",
            state="assumption",
        ),
    ]


def _build_programme_schedule_tasks(
    *,
    mission: dict[str, Any],
    programme: dict[str, Any],
    rows: list[ProgrammeCostDriverRow],
    run_metadata: dict[str, Any],
    schedule_critical_path: AnalysisResultRecord | None,
    uq_mode: str,
) -> list[ProgrammeScheduleTaskRow]:
    source_native = _build_programme_schedule_tasks_from_milestones(
        mission=mission,
        programme=programme,
        rows=rows,
        run_metadata=run_metadata,
        schedule_critical_path=schedule_critical_path,
        uq_mode=uq_mode,
    )
    if source_native:
        return source_native
    return _build_programme_schedule_tasks_from_templates(
        rows=rows,
        run_metadata=run_metadata,
        schedule_critical_path=schedule_critical_path,
        uq_mode=uq_mode,
    )


def _build_programme_schedule_tasks_from_milestones(
    *,
    mission: dict[str, Any],
    programme: dict[str, Any],
    rows: list[ProgrammeCostDriverRow],
    run_metadata: dict[str, Any],
    schedule_critical_path: AnalysisResultRecord | None,
    uq_mode: str,
) -> list[ProgrammeScheduleTaskRow]:
    cost_model = mission.get("cost_model")
    if not isinstance(cost_model, dict):
        return []
    milestone_costs = cost_model.get("milestone_costs")
    if not isinstance(milestone_costs, dict):
        return []
    if len(milestone_costs) == 0:
        return []

    track_labels = _track_labels(mission)
    parsed_rows: list[dict[str, Any]] = []
    for milestone_key, payload in milestone_costs.items():
        if not isinstance(milestone_key, str) or not isinstance(payload, dict):
            continue
        parsed = _parse_milestone_key(milestone_key)
        if parsed is None:
            continue
        track_prefix, milestone_index = parsed
        track_code = track_prefix[:1].upper()
        direct_costs = payload.get("direct_costs")
        direct_cost_rows = direct_costs if isinstance(direct_costs, list) else []
        confidence_values = [
            str(item.get("confidence") or "")
            for item in direct_cost_rows
            if isinstance(item, dict)
        ]
        if any(value.upper() == "ASSUMED" for value in confidence_values):
            status = "warning"
        elif len(direct_cost_rows) == 0 and payload.get("nre") is True:
            status = "warning"
        else:
            status = "valid"

        milestone_slug = _slugify(milestone_key)
        linked_cost_rows = sorted(
            row.row_id
            for row in rows
            if row.row_id.startswith(f"milestone-{milestone_slug}-")
        )
        linked_items = sorted(
            {
                _pbs_item_from_cost_type(
                    str(item.get("type") or "other"),
                    str(item.get("description") or "Programme package"),
                )
                for item in direct_cost_rows
                if isinstance(item, dict)
            }
        )
        if len(linked_items) == 0:
            linked_items = [track_labels.get(track_code, f"Track {track_code} package")]

        parsed_rows.append(
            {
                "milestone_key": milestone_key,
                "milestone_index": milestone_index,
                "track_code": track_code,
                "task_id": f"ms-{_slugify(milestone_key)}",
                "task_name": f"{milestone_key} — {track_labels.get(track_code, f'Track {track_code}')}",
                "owner": _milestone_owner(track_code),
                "status": status,
                "critical": payload.get("nre") is True,
                "linked_cost_rows": linked_cost_rows,
                "linked_pbs_items": linked_items,
            }
        )

    if len(parsed_rows) == 0:
        return []

    parsed_rows.sort(
        key=lambda item: (
            item["milestone_index"],
            item["track_code"],
            item["milestone_key"],
        )
    )
    milestone_indices = sorted(
        {int(item["milestone_index"]) for item in parsed_rows}
    )
    index_rank = {value: idx + 1 for idx, value in enumerate(milestone_indices)}
    segment_count = max(1, len(milestone_indices))
    total_weeks = _programme_total_weeks(
        programme=programme,
        schedule_critical_path=schedule_critical_path,
        uq_mode=uq_mode,
    )
    boundaries: dict[int, tuple[int, int]] = {}
    for index in milestone_indices:
        rank = index_rank[index]
        start_week = int(round(total_weeks * ((rank - 1) / segment_count)))
        end_week = int(round(total_weeks * (rank / segment_count)))
        if end_week <= start_week:
            end_week = start_week + 1
        boundaries[index] = (start_week, end_week)

    start_ref = _run_start_datetime(run_metadata)
    tasks: list[ProgrammeScheduleTaskRow] = []
    for idx, row in enumerate(parsed_rows):
        milestone_index = int(row["milestone_index"])
        start_week, end_week = boundaries[milestone_index]
        start_dt = start_ref + timedelta(weeks=start_week)
        end_dt = start_ref + timedelta(weeks=end_week)
        duration_weeks = max(1, end_week - start_week)
        predecessor = parsed_rows[idx - 1]["task_id"] if idx > 0 else None
        successor = parsed_rows[idx + 1]["task_id"] if idx + 1 < len(parsed_rows) else None
        is_critical = bool(row["critical"]) or milestone_index == milestone_indices[-1]
        float_weeks = 0 if is_critical else (0 if row["status"] == "blocked" else 1)

        tasks.append(
            ProgrammeScheduleTaskRow(
                task_id=str(row["task_id"]),
                task_name=str(row["task_name"]),
                start_date=start_dt.date().isoformat(),
                end_date=end_dt.date().isoformat(),
                duration_weeks=duration_weeks,
                owner=str(row["owner"]),
                predecessor_task_id=predecessor,
                successor_task_id=successor,
                float_weeks=float_weeks,
                critical=is_critical,
                status=str(row["status"]),
                linked_cost_rows=list(row["linked_cost_rows"]),
                linked_pbs_items=list(row["linked_pbs_items"]),
                source="mission.cost_model.milestone_costs",
                milestone_key=str(row["milestone_key"]),
            )
        )
    return tasks


def _build_programme_schedule_tasks_from_templates(
    *,
    rows: list[ProgrammeCostDriverRow],
    run_metadata: dict[str, Any],
    schedule_critical_path: AnalysisResultRecord | None,
    uq_mode: str,
) -> list[ProgrammeScheduleTaskRow]:
    templates: list[tuple[str, str, tuple[str, ...], str, bool]] = [
        (
            "srr_package",
            "SRR Package",
            ("srr", "gate", "readiness"),
            "Chief Engineer",
            False,
        ),
        (
            "supplier_downselect",
            "Supplier Downselect",
            ("supplier", "rfq", "downselect", "procurement"),
            "Supply Chain Lead",
            True,
        ),
        (
            "manufacture",
            "Manufacture",
            ("manufacture", "fabrication", "hardware"),
            "Manufacturing Lead",
            True,
        ),
        (
            "assembly",
            "Assembly",
            ("assembly", "build", "harness"),
            "AIV Lead",
            False,
        ),
        (
            "integration",
            "Integration",
            ("integration", "host contract", "host"),
            "Integration Lead",
            True,
        ),
        (
            "verification_test",
            "Verification & Qualification",
            ("test", "tvac", "qualification", "regulatory"),
            "Test Lead",
            True,
        ),
        (
            "launch_readiness",
            "Launch Readiness",
            ("launch", "lv", "campaign"),
            "Mission Manager",
            True,
        ),
    ]

    row_buckets: dict[str, list[ProgrammeCostDriverRow]] = {
        template[0]: [] for template in templates
    }
    for row in rows:
        task_id = _schedule_task_for_row(row, templates)
        row_buckets[task_id].append(row)

    cp_weeks = _to_float((schedule_critical_path.values if schedule_critical_path else {}).get("critical_path_weeks"))
    base_weeks = max(12, int(round(cp_weeks))) if cp_weeks is not None else 52
    total_weeks = max(12, int(round(base_weeks * _uq_schedule_factor(uq_mode))))
    weights = [0.08, 0.14, 0.2, 0.12, 0.18, 0.18, 0.1]
    durations = [max(1, int(round(total_weeks * weight))) for weight in weights]
    delta = total_weeks - sum(durations)
    durations[-1] = max(1, durations[-1] + delta)

    start = _run_start_datetime(run_metadata)
    tasks: list[ProgrammeScheduleTaskRow] = []
    for idx, template in enumerate(templates):
        task_id, task_name, _keywords, owner, is_critical = template
        task_rows = row_buckets[task_id]
        status = _schedule_status(task_rows)
        duration_weeks = durations[idx]
        end = start + timedelta(weeks=duration_weeks)
        predecessor = templates[idx - 1][0] if idx > 0 else None
        successor = templates[idx + 1][0] if idx + 1 < len(templates) else None
        float_weeks = 0 if is_critical else (0 if status == "blocked" else 1)

        tasks.append(
            ProgrammeScheduleTaskRow(
                task_id=task_id,
                task_name=task_name,
                start_date=start.date().isoformat(),
                end_date=end.date().isoformat(),
                duration_weeks=duration_weeks,
                owner=owner,
                predecessor_task_id=predecessor,
                successor_task_id=successor,
                float_weeks=float_weeks,
                critical=is_critical,
                status=status,
                linked_cost_rows=[row.row_id for row in task_rows],
                linked_pbs_items=sorted({row.pbs_item for row in task_rows}),
                source="derived.programme_template",
                milestone_key=None,
            )
        )
        start = end

    return tasks


def _programme_total_weeks(
    *,
    programme: dict[str, Any],
    schedule_critical_path: AnalysisResultRecord | None,
    uq_mode: str,
) -> int:
    schedule_months = _to_float(programme.get("schedule_months"))
    if schedule_months is not None and schedule_months > 0:
        base_weeks = int(round(schedule_months * 4.345))
    else:
        cp_weeks = _to_float(
            (schedule_critical_path.values if schedule_critical_path else {}).get(
                "critical_path_weeks"
            )
        )
        base_weeks = max(12, int(round(cp_weeks))) if cp_weeks is not None else 52
    return max(12, int(round(base_weeks * _uq_schedule_factor(uq_mode))))


def _track_labels(mission: dict[str, Any]) -> dict[str, str]:
    labels: dict[str, str] = {}
    wbs_tracks = mission.get("wbs_tracks")
    if not isinstance(wbs_tracks, dict):
        return labels
    for key, value in wbs_tracks.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        label = value.get("label")
        if isinstance(label, str) and label.strip():
            labels[key[:1].upper()] = label.strip()
    return labels


def _milestone_owner(track_code: str) -> str:
    mapping = {
        "A": "Systems Lead",
        "B": "Structures/TPS Lead",
        "C": "Avionics Lead",
        "D": "Mission Analysis Lead",
        "E": "Recovery/Ops Lead",
        "F": "Programme Manager",
    }
    return mapping.get(track_code.upper(), "Work-package owner")


def _parse_milestone_key(value: str) -> tuple[str, int] | None:
    match = re.match(r"^([A-Za-z0-9_]+)-M(\d+)$", value.strip())
    if not match:
        return None
    track_prefix = match.group(1)
    milestone_index = int(match.group(2))
    return track_prefix, milestone_index


def _slugify(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", value.strip()).strip("-").lower()
    return slug or "x"


def _schedule_task_for_row(
    row: ProgrammeCostDriverRow,
    templates: list[tuple[str, str, tuple[str, ...], str, bool]],
) -> str:
    package = row.schedule_package.lower()
    closure_driver = row.closure_driver.lower()
    if closure_driver == "launch":
        return "launch_readiness"
    if closure_driver == "regulatory":
        return "verification_test"
    for task_id, _task_name, keywords, _owner, _critical in templates:
        if any(keyword in package for keyword in keywords):
            return task_id
    return "integration"


def _schedule_status(rows: list[ProgrammeCostDriverRow]) -> str:
    if not rows:
        return "warning"
    if any(row.state == "open" for row in rows):
        return "blocked"
    if any(row.state == "assumption" for row in rows):
        return "warning"
    return "valid"


def _run_start_datetime(run_metadata: dict[str, Any]) -> datetime:
    created_at = run_metadata.get("created_at")
    if isinstance(created_at, str) and created_at.strip():
        candidate = created_at.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(candidate)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=UTC)
            return dt
        except ValueError:
            pass
    return datetime.now(UTC)


def _pbs_item_from_cost_type(cost_type: str, description: str) -> str:
    mapping = {
        "procurement": "Manufacture / hardware package",
        "test_facility": "AIT and test campaign",
        "subcontract": "Integration and partner services",
        "regulatory": "Regulatory and licensing",
    }
    return mapping.get(cost_type, description)


def _cost_driver_from_type(cost_type: str) -> str:
    mapping = {
        "procurement": "Manufacture and hardware acquisition",
        "test_facility": "Assembly, integration, and test burden",
        "subcontract": "Integration support and provider fees",
        "regulatory": "Licensing, filings, and compliance",
    }
    return mapping.get(cost_type, "Programme direct cost")


def _closure_driver_from_type(cost_type: str) -> str:
    mapping = {
        "procurement": "system",
        "test_facility": "programme",
        "subcontract": "mission",
        "regulatory": "regulatory",
    }
    return mapping.get(cost_type, "programme")
