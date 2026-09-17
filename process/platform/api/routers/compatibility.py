"""Architecture-compatibility route."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query

from process.platform.api._mission import (
    _build_legacy_mission_closure_evidence,
    _build_orbit_access_summary,
    _selected_scenario_phase_definitions,
    _selected_scenario_trace_bindings,
    _terminal_disposition_bodies,
)
from process.platform.api._run import (
    _selected_scenario_identity,
)
from process.platform.api._support import (
    _find_mission_entry,
    _load_optional_json,
    _load_store,
    _load_yaml,
    _resolve_concept_from_mission,
    _resolve_uq_mode,
)
from process.platform.api._system import (
    _build_system_physical_evidence,
)
from process.platform.api.compatibility import (
    build_architecture_compatibility_response,
)
from process.platform.api.conops import build_conops_response
from process.platform.api.models import (
    ArchitectureCompatibilityResponse,
    ArchitectureCompatibilityV2Response,
)


def register(app: FastAPI) -> None:
    """Register the compatibility routes on the application instance."""
    def _scenario_native_architecture_compatibility(
        payload: ArchitectureCompatibilityResponse,
        *,
        run_metadata: dict[str, Any],
    ) -> ArchitectureCompatibilityV2Response:
        """Project compatibility evidence through the v2 scenario identity boundary."""
        data = payload.model_dump(mode="json")
        data.pop("schema_version", None)
        data.pop("selected_architecture", None)
        return ArchitectureCompatibilityV2Response(
            **data,
            schema_version="2.0",
            selected_scenario=_selected_scenario_identity(run_metadata),
        )
    def architecture_compatibility(
        concept: str | None = Query(default=None),
        launch_vehicle: str | None = Query(default=None),
        host_platform_key: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> ArchitectureCompatibilityResponse:
        store = _load_store(app.state.result_store_path)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        trade_study = _load_optional_json(app.state.trade_study_path) or {}
        if not isinstance(trade_study, dict):
            trade_study = {}

        run_metadata = dict(store.run_metadata or {})
        if isinstance(launch_vehicle, str) and launch_vehicle.strip():
            run_metadata["selected_launch_vehicle"] = launch_vehicle.strip()
        if isinstance(host_platform_key, str) and host_platform_key.strip():
            run_metadata["selected_host_platform_key"] = host_platform_key.strip()
        selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
        selected_concept = _resolve_concept_from_mission(
            mission=mission,
            selected_architecture=selected_architecture,
            selected_concept=str(run_metadata.get("selected_concept") or ""),
            requested_concept=concept,
        )
        mission_entry = _find_mission_entry(
            mission=mission,
            selected_architecture=selected_architecture,
            selected_concept=selected_concept,
        ) or {}
        effective_uq_mode = _resolve_uq_mode(
            raw_uq_mode=uq_mode,
            stack_metadata=store.stack_metadata,
        )
        orbit_access = _build_orbit_access_summary(
            mission=mission,
            mission_entry=mission_entry,
            run_metadata=run_metadata,
        )
        system_evidence = _build_system_physical_evidence(
            store=store,
            mission=mission,
            trade_study=trade_study,
            requested_concept=selected_concept,
            uq_mode=effective_uq_mode,
            outputs_dir=app.state.result_store_path.parent,
        )
        mission_evidence = _build_legacy_mission_closure_evidence(
            store=store,
            mission=mission,
            requested_concept=selected_concept,
            uq_mode=effective_uq_mode,
            legacy_adapter_id="mission_closure_v1",
        )
        compatibility = build_architecture_compatibility_response(
            uq_mode=effective_uq_mode,
            run_metadata=run_metadata,
            stack_metadata=store.stack_metadata,
            mission_entry=mission_entry,
            orbit_access=orbit_access,
            mission_evidence=mission_evidence,
            system_evidence=system_evidence,
        )
        try:
            scenario_phases = _selected_scenario_phase_definitions(
                mission_path=app.state.mission_path,
                run_metadata=run_metadata,
            )
            evidence_authority: Literal["scenario_definition", "legacy_adapter"] = (
                "scenario_definition" if scenario_phases is not None else "legacy_adapter"
            )
            build_conops_response(
                evidence_authority=evidence_authority,
                uq_mode=effective_uq_mode,
                run_metadata=run_metadata,
                stack_metadata=store.stack_metadata,
                mission=mission,
                mission_entry=mission_entry,
                system_evidence=system_evidence,
                compatibility_rows=compatibility.compatibility_rows,
                scenario_phases=scenario_phases,
                legacy_adapter_id=(
                    "mission_phases_v1"
                    if evidence_authority == "legacy_adapter"
                    else None
                ),
                terminal_dispositions=[
                    body.model_dump(mode="json")
                    for body in _terminal_disposition_bodies(store)
                ],
                declared_trace_phase_ids=_selected_scenario_trace_bindings(
                    mission_path=app.state.mission_path,
                    run_metadata=run_metadata,
                ),
                visibility_record=store.get("mission.visibility_contact_windows"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return compatibility
    @app.get(
        "/api/v2/architecture/compatibility",
        response_model=ArchitectureCompatibilityV2Response,
    )
    def architecture_compatibility_v2(
        concept: str | None = Query(default=None),
        launch_vehicle: str | None = Query(default=None),
        host_platform_key: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> ArchitectureCompatibilityV2Response:
        payload = architecture_compatibility(
            concept=concept,
            launch_vehicle=launch_vehicle,
            host_platform_key=host_platform_key,
            uq_mode=uq_mode,
        )
        store = _load_store(app.state.result_store_path)
        return _scenario_native_architecture_compatibility(
            payload,
            run_metadata=dict(store.run_metadata or {}),
        )
