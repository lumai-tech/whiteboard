"""Safety board route: re-entry evidence."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query

from process.platform.api._run import (
    _selected_scenario_identity,
)
from process.platform.api._safety import (
    _build_legacy_safety_reentry_evidence,
    _build_native_safety_reentry_evidence,
)
from process.platform.api._support import (
    _load_store,
    _load_yaml,
    _selected_scenario_projection_definition,
)
from process.platform.api.models import (
    SafetyReentryEvidenceResponse,
    SafetyReentryEvidenceV2Response,
)
from process.platform.controlled_return import (
    ControlledReturnProjectionMode,
    build_controlled_return_decision_evidence,
    resolve_controlled_return_projection,
)


def register(app: FastAPI) -> None:
    """Register the safety routes on the application instance."""
    def _scenario_native_safety_reentry(
        payload: SafetyReentryEvidenceResponse,
        *,
        run_metadata: dict[str, Any],
        legacy_adapter_id: str,
    ) -> SafetyReentryEvidenceV2Response:
        """Project Safety re-entry evidence through the v2 scenario identity boundary."""
        data = payload.model_dump(mode="json")
        data.pop("schema_version", None)
        data.pop("selected_architecture", None)
        data.pop("legacy_adapter_id", None)
        return SafetyReentryEvidenceV2Response(
            **data,
            schema_version="2.0",
            legacy_adapter_id=legacy_adapter_id,
            selected_scenario=_selected_scenario_identity(run_metadata),
        )
    def safety_reentry_evidence(
        concept: str | None = Query(default=None),
    ) -> SafetyReentryEvidenceResponse:
        store = _load_store(app.state.result_store_path)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        return _build_legacy_safety_reentry_evidence(
            store=store,
            mission=mission,
            requested_concept=concept,
            mission_path=app.state.mission_path,
            legacy_adapter_id="unscoped_reentry_v1",
        )
    @app.get(
        "/api/v2/safety/reentry-evidence",
        response_model=SafetyReentryEvidenceV2Response,
    )
    def safety_reentry_evidence_v2(
        concept: str | None = Query(default=None),
    ) -> SafetyReentryEvidenceV2Response:
        store = _load_store(app.state.result_store_path)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        try:
            definition = _selected_scenario_projection_definition(
                mission_path=app.state.mission_path,
                run_metadata=dict(store.run_metadata or {}),
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        projection = None
        if definition is not None:
            try:
                projection = resolve_controlled_return_projection(definition)
            except ValueError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
        if (
            projection is not None
            and projection.mode is ControlledReturnProjectionMode.not_applicable
        ):
            raise HTTPException(
                status_code=404,
                detail="Re-entry Safety is not applicable to the selected scenario",
            )
        if (
            projection is not None
            and projection.mode is ControlledReturnProjectionMode.native
            and definition is not None
        ):
            try:
                controlled_return = build_controlled_return_decision_evidence(
                    definition,
                    store,
                )
                return _build_native_safety_reentry_evidence(
                    store=store,
                    controlled_return=controlled_return,
                    selected_concept=str(
                        store.run_metadata.get("selected_concept")
                        or definition.key.slug
                    ),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
        legacy_adapter_id = (
            projection.legacy_adapter_id
            if projection is not None
            and projection.mode is ControlledReturnProjectionMode.legacy_adapter
            else "unscoped_reentry_v1"
        )
        payload = _build_legacy_safety_reentry_evidence(
            store=store,
            mission=mission,
            requested_concept=concept,
            mission_path=app.state.mission_path,
            legacy_adapter_id=legacy_adapter_id,
        )
        return _scenario_native_safety_reentry(
            payload,
            run_metadata=dict(store.run_metadata or {}),
            legacy_adapter_id=legacy_adapter_id,
        )
