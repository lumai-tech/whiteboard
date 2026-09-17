"""System board route: physical evidence."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Query

from process.platform.api._run import (
    _selected_scenario_identity,
)
from process.platform.api._support import (
    _load_optional_json,
    _load_store,
    _load_yaml,
    _resolve_uq_mode,
)
from process.platform.api._system import (
    _build_system_physical_evidence,
)
from process.platform.api.models import (
    SystemPhysicalEvidenceResponse,
    SystemPhysicalEvidenceV2Response,
)


def register(app: FastAPI) -> None:
    """Register the system routes on the application instance."""
    def _scenario_native_system_physical(
        payload: SystemPhysicalEvidenceResponse,
        *,
        run_metadata: dict[str, Any],
    ) -> SystemPhysicalEvidenceV2Response:
        """Project System Physical evidence through the v2 scenario identity boundary."""
        data = payload.model_dump(mode="json")
        data.pop("schema_version", None)
        data.pop("selected_architecture", None)
        return SystemPhysicalEvidenceV2Response(
            **data,
            schema_version="2.0",
            selected_scenario=_selected_scenario_identity(run_metadata),
        )
    def system_physical_evidence(
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> SystemPhysicalEvidenceResponse:
        store = _load_store(app.state.result_store_path)
        uq_mode = _resolve_uq_mode(raw_uq_mode=uq_mode, stack_metadata=store.stack_metadata)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        trade_study = _load_optional_json(app.state.trade_study_path) or {}
        if not isinstance(trade_study, dict):
            trade_study = {}
        return _build_system_physical_evidence(
            store=store,
            mission=mission,
            trade_study=trade_study,
            requested_concept=concept,
            uq_mode=uq_mode,
            outputs_dir=app.state.result_store_path.parent,
        )
    @app.get(
        "/api/v2/system/physical-evidence",
        response_model=SystemPhysicalEvidenceV2Response,
    )
    def system_physical_evidence_v2(
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> SystemPhysicalEvidenceV2Response:
        store = _load_store(app.state.result_store_path)
        resolved_uq_mode = _resolve_uq_mode(raw_uq_mode=uq_mode, stack_metadata=store.stack_metadata)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        trade_study = _load_optional_json(app.state.trade_study_path) or {}
        if not isinstance(trade_study, dict):
            trade_study = {}
        payload = _build_system_physical_evidence(
            store=store,
            mission=mission,
            trade_study=trade_study,
            requested_concept=concept,
            uq_mode=resolved_uq_mode,
            outputs_dir=app.state.result_store_path.parent,
        )
        return _scenario_native_system_physical(
            payload,
            run_metadata=dict(store.run_metadata or {}),
        )
