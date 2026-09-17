"""Meta routes: liveness, run summary, module and result inventory."""

from __future__ import annotations

from collections import defaultdict

from fastapi import FastAPI, HTTPException, Query

from process.platform.api._closure import (
    _empty_status_counts,
)
from process.platform.api._run import (
    _run_summary_response,
    _scenario_native_summary,
)
from process.platform.api._support import (
    _load_store,
    _load_yaml,
)
from process.platform.api.models import (
    ModulesResponse,
    ModuleSummary,
    ResultsResponse,
    RunSummaryResponse,
    RunSummaryV2Response,
)
from schema.analysis_contracts import AnalysisStatus


def register(app: FastAPI) -> None:
    """Register the meta routes on the application instance."""
    @app.get("/")
    def root() -> dict[str, str]:
        return {
            "service": "Lumai Platform API",
            "status": "ok",
            "summary_endpoint": "/api/v2/run/summary",
        }
    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}
    def run_summary() -> RunSummaryResponse:
        store = _load_store(app.state.result_store_path)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        return _run_summary_response(store, mission=mission)
    @app.get("/api/v2/run/summary", response_model=RunSummaryV2Response)
    def run_summary_v2() -> RunSummaryV2Response:
        store = _load_store(app.state.result_store_path)
        mission = _load_yaml(app.state.mission_path) or {}
        summary = _run_summary_response(store, mission=mission if isinstance(mission, dict) else None)
        return _scenario_native_summary(summary)
    @app.get("/api/v2/modules", response_model=ModulesResponse)
    def modules() -> ModulesResponse:
        store = _load_store(app.state.result_store_path)
        grouped: dict[str, list[str]] = defaultdict(list)
        status_counts_by_module: dict[str, dict[str, int]] = defaultdict(
            _empty_status_counts
        )
        for record in store.records:
            grouped[record.module_id].append(record.id)
            status_counts_by_module[record.module_id][record.status.value] += 1

        summaries = [
            ModuleSummary(
                module_id=module_id,
                result_ids=sorted(result_ids),
                status_counts=status_counts_by_module[module_id],
            )
            for module_id, result_ids in sorted(grouped.items())
        ]
        return ModulesResponse(count=len(summaries), modules=summaries)
    @app.get("/api/v2/results", response_model=ResultsResponse)
    def results(
        module_id: str | None = None,
        status: AnalysisStatus | None = Query(default=None),
    ) -> ResultsResponse:
        store = _load_store(app.state.result_store_path)
        filtered = sorted(store.records, key=lambda r: r.id)
        if module_id:
            filtered = [record for record in filtered if record.module_id == module_id]
        if status:
            filtered = [record for record in filtered if record.status == status]
        return ResultsResponse(count=len(filtered), results=filtered)
    @app.get("/api/v2/results/{result_id}")
    def result_by_id(result_id: str) -> dict:
        store = _load_store(app.state.result_store_path)
        record = store.get(result_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"result not found: {result_id}")
        return record.model_dump(mode="json")
