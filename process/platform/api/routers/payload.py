"""Payload board routes: survival envelope, science return, thermal case."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request

from process.platform.api._payload import (
    _build_payload_case_transient,
    _build_payload_survival_evidence,
)
from process.platform.api._payload_science import _build_payload_science_return_evidence
from process.platform.api._run import (
    _selected_scenario_identity,
)
from process.platform.api._support import (
    _as_nonempty_str,
    _load_store,
    _load_yaml,
    _resolve_uq_mode,
)
from process.platform.api._thermal_interface import (
    _build_free_surface_flux_sensitivity,
)
from process.platform.api.models import (
    PayloadSurvivalEvidenceResponse,
    PayloadSurvivalEvidenceV2Response,
    ScienceReturnEvidenceResponse,
    ScienceReturnEvidenceV2Response,
    ThermalCaseTransientResponse,
)


def register(app: FastAPI) -> None:
    """Register the payload routes on the application instance."""
    def _scenario_native_payload_survival(
        payload: PayloadSurvivalEvidenceResponse,
        *,
        run_metadata: dict[str, Any],
    ) -> PayloadSurvivalEvidenceV2Response:
        """Project Payload Survival evidence through the v2 scenario identity boundary."""
        data = payload.model_dump(mode="json")
        data.pop("schema_version", None)
        data.pop("selected_architecture", None)
        return PayloadSurvivalEvidenceV2Response(
            **data,
            schema_version="2.0",
            selected_scenario=_selected_scenario_identity(run_metadata),
        )
    def _scenario_native_science_return(
        payload: ScienceReturnEvidenceResponse,
        *,
        run_metadata: dict[str, Any],
    ) -> ScienceReturnEvidenceV2Response:
        """Project Payload Science Return evidence through the v2 scenario identity boundary."""
        data = payload.model_dump(mode="json")
        data.pop("schema_version", None)
        data.pop("selected_architecture", None)
        return ScienceReturnEvidenceV2Response(
            **data,
            schema_version="2.0",
            selected_scenario=_selected_scenario_identity(run_metadata),
        )
    def payload_survival_evidence(
        request: Request,
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> PayloadSurvivalEvidenceResponse:
        if "requirement_envelope" in request.query_params:
            raise HTTPException(
                status_code=400,
                detail=(
                    "read-time requirement_envelope override is not supported on this endpoint; "
                    "use POST /api/v2/scenario/select to recompute with a selected envelope."
                ),
            )
        if "thermal_fidelity" in request.query_params:
            raise HTTPException(
                status_code=400,
                detail=(
                    "read-time thermal_fidelity override is not supported on this endpoint; "
                    "use POST /api/v2/scenario/select to recompute with a selected thermal fidelity."
                ),
            )
        store = _load_store(app.state.result_store_path)
        uq_mode = _resolve_uq_mode(raw_uq_mode=uq_mode, stack_metadata=store.stack_metadata)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        return _build_payload_survival_evidence(
            store=store,
            mission=mission,
            requested_concept=concept,
            uq_mode=uq_mode,
        )
    @app.get(
        "/api/v2/payload/survival-evidence",
        response_model=PayloadSurvivalEvidenceV2Response,
    )
    def payload_survival_evidence_v2(
        request: Request,
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> PayloadSurvivalEvidenceV2Response:
        payload = payload_survival_evidence(
            request=request,
            concept=concept,
            uq_mode=uq_mode,
        )
        store = _load_store(app.state.result_store_path)
        return _scenario_native_payload_survival(
            payload,
            run_metadata=dict(store.run_metadata or {}),
        )
    def payload_science_return(
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> ScienceReturnEvidenceResponse:
        store = _load_store(app.state.result_store_path)
        uq_mode = _resolve_uq_mode(raw_uq_mode=uq_mode, stack_metadata=store.stack_metadata)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        return _build_payload_science_return_evidence(
            store=store,
            mission=mission,
            requested_concept=concept,
            uq_mode=uq_mode,
        )
    @app.get(
        "/api/v2/payload/science-return",
        response_model=ScienceReturnEvidenceV2Response,
    )
    def payload_science_return_v2(
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> ScienceReturnEvidenceV2Response:
        store = _load_store(app.state.result_store_path)
        resolved_uq_mode = _resolve_uq_mode(
            raw_uq_mode=uq_mode,
            stack_metadata=store.stack_metadata,
        )
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        payload = _build_payload_science_return_evidence(
            store=store,
            mission=mission,
            requested_concept=concept,
            uq_mode=resolved_uq_mode,
        )
        return _scenario_native_science_return(
            payload,
            run_metadata=dict(store.run_metadata or {}),
        )
    @app.get(
        "/api/v2/payload/thermal-case/{case_id}",
        response_model=ThermalCaseTransientResponse,
    )
    def payload_thermal_case(
        case_id: str,
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> ThermalCaseTransientResponse:
        store = _load_store(app.state.result_store_path)
        uq_mode = _resolve_uq_mode(raw_uq_mode=uq_mode, stack_metadata=store.stack_metadata)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        payload = _build_payload_survival_evidence(
            store=store,
            mission=mission,
            requested_concept=concept,
            uq_mode=uq_mode,
        )
        case_key = case_id.strip().upper()
        for case in payload.cases:
            if case.case_id.strip().upper() == case_key:
                thermal_record = next(
                    (record for record in store.records if record.id == "system.payload_thermal_control"),
                    None,
                )
                if (
                    thermal_record is not None
                    and case.provider_kind == "free_surface_flux"
                ):
                    _build_free_surface_flux_sensitivity(
                        values=thermal_record.values,
                        selected_architecture=payload.selected_architecture,
                        selected_concept=payload.selected_concept,
                        selected_requirement_envelope=_as_nonempty_str(
                            store.run_metadata.get("selected_requirement_envelope")
                        )
                        if isinstance(store.run_metadata, dict)
                        else None,
                        thermal_fidelity_method=payload.thermal_fidelity_method,
                    )
                return _build_payload_case_transient(case_id=case.case_id, case_row=case, thermal_record=thermal_record)
        raise HTTPException(status_code=404, detail=f"payload thermal case not found: {case_id}")
