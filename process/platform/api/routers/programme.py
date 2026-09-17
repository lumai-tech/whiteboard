"""Programme board route: cost, schedule and procurement evidence."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Query

from process.platform.api._constants import (
    _HOSTED_ALL_UP_ANCHOR_GBP,
    _HOSTED_ALL_UP_ANCHOR_HALF_RANGE_GBP,
    _LAUNCH_COST_PER_KG_HIGH_GBP,
    _LAUNCH_COST_PER_KG_LOW_GBP,
)
from process.platform.api._programme import (
    _apply_uq_cost_factor,
    _build_assumption_rows,
    _build_cost_driver_rows_from_cost_model,
    _build_cost_driver_rows_from_milestone_costs,
    _build_cost_driver_rows_from_programme,
    _build_cost_driver_rows_from_selected_platform,
    _build_method_exposure,
    _build_procurement_maturity,
    _build_programme_cost_reconciliation,
    _build_programme_schedule_tasks,
    _extract_best_trade_study_config_cost,
    _extract_trade_study_topdown,
    _integrated_reuse_screening_evidence,
    _uq_cost_factor,
    _uq_schedule_factor,
)
from process.platform.api._run import (
    _selected_scenario_identity,
)
from process.platform.api._selection import (
    _resolve_orbit_access_context,
)
from process.platform.api._support import (
    _find_mission_entry,
    _load_optional_json,
    _load_store,
    _load_yaml,
    _resolve_concept_from_mission,
    _resolve_uq_mode,
    _to_float,
)
from process.platform.api.models import (
    ProgrammeCostDriverRow,
    ProgrammeEvidenceResponse,
    ProgrammeEvidenceV2Response,
)


def register(app: FastAPI) -> None:
    """Register the programme routes on the application instance."""
    def _scenario_native_programme_evidence(
        payload: ProgrammeEvidenceResponse,
        *,
        run_metadata: dict[str, Any],
    ) -> ProgrammeEvidenceV2Response:
        """Project Programme evidence through the v2 scenario identity boundary."""
        data = payload.model_dump(mode="json")
        data.pop("schema_version", None)
        data.pop("selected_architecture", None)
        return ProgrammeEvidenceV2Response(
            **data,
            schema_version="2.0",
            selected_scenario=_selected_scenario_identity(run_metadata),
        )
    def programme_evidence(
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> ProgrammeEvidenceResponse:
        store = _load_store(app.state.result_store_path)
        uq_mode = _resolve_uq_mode(raw_uq_mode=uq_mode, stack_metadata=store.stack_metadata)
        record_by_id = {record.id: record for record in store.records}
        run_metadata = store.run_metadata or {}

        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        trade_study = _load_optional_json(app.state.trade_study_path) or {}
        if not isinstance(trade_study, dict):
            trade_study = {}

        programme = mission.get("programme")
        if not isinstance(programme, dict):
            programme = {}
        selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
        selected_concept = _resolve_concept_from_mission(
            mission=mission,
            selected_architecture=selected_architecture,
            selected_concept=str(run_metadata.get("selected_concept") or ""),
            requested_concept=None,
        )
        selected_mission_entry = _find_mission_entry(
            mission=mission,
            selected_architecture=selected_architecture,
            selected_concept=selected_concept,
        ) or {}
        orbit_context = _resolve_orbit_access_context(
            mission=mission,
            mission_entry=selected_mission_entry,
            run_metadata=run_metadata,
        )

        rows: list[ProgrammeCostDriverRow] = []
        rows.extend(_build_cost_driver_rows_from_programme(programme))
        rows.extend(_build_cost_driver_rows_from_cost_model(mission))
        rows.extend(_build_cost_driver_rows_from_milestone_costs(mission))
        rows.extend(
            _build_cost_driver_rows_from_selected_platform(
                orbit_context.get("selected_platform"),
                selected_platform_key=orbit_context.get("selected_host_platform_key"),
            )
        )
        rows.extend(_build_assumption_rows())
        rows = _apply_uq_cost_factor(rows, uq_mode)
        schedule_tasks = _build_programme_schedule_tasks(
            mission=mission,
            programme=programme,
            rows=rows,
            run_metadata=run_metadata,
            schedule_critical_path=record_by_id.get("programme.schedule_critical_path"),
            uq_mode=uq_mode,
        )

        topdown_block = _extract_trade_study_topdown(trade_study)
        best_config_cost = _extract_best_trade_study_config_cost(trade_study)
        topdown_p50 = _to_float(topdown_block.get("p50_GBP") or topdown_block.get("p50"))
        mission_launch_cost = _to_float(programme.get("launch_cost_GBP"))
        cost_reconciliation = _build_programme_cost_reconciliation(
            rows=rows,
            selected_concept=selected_concept,
            selected_mission_entry=selected_mission_entry,
            topdown_p50_gbp=topdown_p50,
            direct_config_cost_gbp=best_config_cost,
            mission_launch_cost_gbp=mission_launch_cost,
        )
        procurement_maturity = _build_procurement_maturity(rows)
        method_exposure = _build_method_exposure(rows)
        reuse_record = record_by_id.get("scenario.integrated_return_vehicle.reuse_screening")
        integrated_reuse_screening = _integrated_reuse_screening_evidence(reuse_record)

        return ProgrammeEvidenceResponse(
            uq_mode=uq_mode,
            uq_cost_factor=_uq_cost_factor(uq_mode),
            uq_schedule_factor=_uq_schedule_factor(uq_mode),
            selected_architecture=selected_architecture,
            cost_topdown=record_by_id.get("programme.cost_topdown"),
            schedule_critical_path=record_by_id.get("programme.schedule_critical_path"),
            risk_gate_readiness=record_by_id.get("programme.risk_gate_readiness"),
            cost_driver_rows=rows,
            schedule_tasks=schedule_tasks,
            launch_cost_per_kg_low_gbp=_LAUNCH_COST_PER_KG_LOW_GBP,
            launch_cost_per_kg_high_gbp=_LAUNCH_COST_PER_KG_HIGH_GBP,
            hosted_all_up_anchor_gbp=_HOSTED_ALL_UP_ANCHOR_GBP,
            hosted_all_up_anchor_half_range_gbp=_HOSTED_ALL_UP_ANCHOR_HALF_RANGE_GBP,
            trade_study_topdown_p50_gbp=topdown_p50,
            trade_study_best_config_cost_gbp=best_config_cost,
            integrated_reuse_screening=integrated_reuse_screening,
            mission_programme_inputs={
                key: value
                for key, value in {
                    "funding_envelope_GBP": _to_float(programme.get("funding_envelope_GBP")),
                    "team_size": _to_float(programme.get("team_size")),
                    "schedule_months": _to_float(programme.get("schedule_months")),
                    "blended_rate_GBP": _to_float(programme.get("blended_rate_GBP")),
                    "launch_cost_GBP": _to_float(programme.get("launch_cost_GBP")),
                }.items()
                if value is not None
            },
            cost_reconciliation=cost_reconciliation,
            procurement_maturity=procurement_maturity,
            method_exposure=method_exposure,
        )
    @app.get("/api/v2/programme/evidence", response_model=ProgrammeEvidenceV2Response)
    def programme_evidence_v2(
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> ProgrammeEvidenceV2Response:
        payload = programme_evidence(uq_mode=uq_mode)
        store = _load_store(app.state.result_store_path)
        return _scenario_native_programme_evidence(
            payload,
            run_metadata=dict(store.run_metadata or {}),
        )
