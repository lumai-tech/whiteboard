"""Entry board route: TPS evidence."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Query

from process.platform.api._entry import (
    _build_entry_tps_evidence,
)
from process.platform.api._run import (
    _selected_scenario_identity,
)
from process.platform.api._support import (
    _load_store,
    _load_yaml,
    _resolve_uq_mode,
)
from process.platform.api.models import (
    EntryTPSEvidenceResponse,
    EntryTPSEvidenceV2Response,
)


def register(app: FastAPI) -> None:
    """Register the entry routes on the application instance."""
    def _scenario_native_entry_tps(
        payload: EntryTPSEvidenceResponse,
        *,
        run_metadata: dict[str, Any],
    ) -> EntryTPSEvidenceV2Response:
        """Project Entry TPS evidence through the v2 scenario identity boundary."""
        data = payload.model_dump(mode="json")
        data.pop("schema_version", None)
        data.pop("selected_architecture", None)
        return EntryTPSEvidenceV2Response(
            **data,
            schema_version="2.0",
            selected_scenario=_selected_scenario_identity(run_metadata),
        )
    def entry_tps_evidence(
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> EntryTPSEvidenceResponse:
        store = _load_store(app.state.result_store_path)
        uq_mode = _resolve_uq_mode(raw_uq_mode=uq_mode, stack_metadata=store.stack_metadata)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        outputs_dir = app.state.result_store_path.parent
        return _build_entry_tps_evidence(
            store=store,
            mission=mission,
            outputs_dir=outputs_dir,
            requested_concept=concept,
            uq_mode=uq_mode,
        )
    @app.get("/api/v2/entry/tps-evidence", response_model=EntryTPSEvidenceV2Response)
    def entry_tps_evidence_v2(
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> EntryTPSEvidenceV2Response:
        payload = entry_tps_evidence(concept=concept, uq_mode=uq_mode)
        store = _load_store(app.state.result_store_path)
        return _scenario_native_entry_tps(
            payload,
            run_metadata=dict(store.run_metadata or {}),
        )
