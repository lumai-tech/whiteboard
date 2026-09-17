"""Plot routes: mission ground track, entry profile, trajectory story, safety dispersion."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Query

from process.platform.api._mission import (
    build_synthetic_targeting_campaign_evidence,
)
from process.platform.api._run import (
    _resolve_plot_concept,
)
from process.platform.api._safety import (
    _build_decay_plot_context,
    _build_selected_groundtrack,
    _scenario_terminal_disposition_kind,
)
from process.platform.api._support import (
    _find_mission_entry,
    _load_store,
    _load_yaml,
    _selected_scenario_projection_definition,
)
from process.platform.api.models import (
    PlotFigureResponse,
)
from process.platform.api.plots import (
    build_corridor_overlap_plot,
    build_coupled_dispersion_plot,
    build_entry_profile_plot,
    build_finite_burn_access_plot,
    build_geographic_descent_plot,
    build_geographic_entry_plot,
    build_groundtrack_plot,
    build_insertion_acceptance_plot,
    build_mission_trajectory_story_plot,
    build_orbit_access_plot,
    build_reentry_dispersion_plot,
    build_synthetic_targeting_campaign_plot,
)
from process.platform.controlled_return import (
    ControlledReturnProjectionMode,
    build_controlled_return_decision_evidence,
    resolve_controlled_return_projection,
)
from process.platform.result_store import ResultStore


def register(app: FastAPI) -> None:
    """Register the plots routes on the application instance."""

    def reject_native_legacy_trajectory_plot(store: ResultStore) -> None:
        try:
            definition = _selected_scenario_projection_definition(
                mission_path=app.state.mission_path,
                run_metadata=dict(store.run_metadata or {}),
            )
            projection = (
                resolve_controlled_return_projection(definition)
                if definition is not None
                else None
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        if (
            projection is not None
            and projection.mode is ControlledReturnProjectionMode.native
        ):
            raise HTTPException(
                status_code=404,
                detail=(
                    "legacy mission trajectory plot is not applicable to the native "
                    "controlled-return projection"
                ),
            )

    @app.get("/api/v2/plots/mission/orbit-access", response_model=PlotFigureResponse)
    def mission_orbit_access_plot() -> PlotFigureResponse:
        """Render the native P2 opportunity map from the result store."""
        store = _load_store(app.state.result_store_path)
        candidates = [record for record in store.records if record.id.startswith("mission.orbit_access.")]
        if not candidates:
            raise HTTPException(status_code=404, detail="P2 orbit-access evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="multiple P2 orbit-access records are not supported")
        payload = build_orbit_access_plot(
            access_values=candidates[0].values,
            concept=str((store.run_metadata or {}).get("selected_concept") or "unknown"),
        )
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/finite-burn-access", response_model=PlotFigureResponse)
    def mission_finite_burn_access_plot() -> PlotFigureResponse:
        store = _load_store(app.state.result_store_path)
        records = [record for record in store.records if record.id.startswith("mission.burn_execution.")]
        if len(records) != 1:
            raise HTTPException(status_code=404, detail="P3 finite-burn evidence is not available")
        payload = build_finite_burn_access_plot(
            access_values=records[0].values,
            concept=str((store.run_metadata or {}).get("selected_concept") or "unknown"),
        )
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/insertion-acceptance", response_model=PlotFigureResponse)
    def mission_insertion_acceptance_plot() -> PlotFigureResponse:
        """Render the selected launch product's Q1 P3 acceptance grid."""
        store = _load_store(app.state.result_store_path)
        records = [record for record in store.records if record.id.startswith("mission.insertion_acceptance.")]
        if len(records) != 1:
            raise HTTPException(status_code=404, detail="Q1 insertion-acceptance evidence is not available")
        try:
            payload = build_insertion_acceptance_plot(
                acceptance_values=records[0].values,
                concept=str((store.run_metadata or {}).get("selected_concept") or "unknown"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/synthetic-targeting-campaign", response_model=PlotFigureResponse)
    def mission_synthetic_targeting_campaign_plot(
        raan_deg: float = Query(default=0.0),
        recovery_site_id: str | None = Query(default=None),
    ) -> PlotFigureResponse:
        """Render one server-selected synthetic campaign phasing slice."""
        artifact_path = app.state.recovery_targeting_evidence_path
        if not artifact_path.is_file():
            raise HTTPException(status_code=404, detail="Recovery-targeting campaign evidence is unavailable")
        try:
            campaign = build_synthetic_targeting_campaign_evidence(
                artifact_path,
                selected_raan_deg=raan_deg,
                recovery_site_id=recovery_site_id,
            )
            payload = build_synthetic_targeting_campaign_plot(
                campaign_values=[cell.model_dump() for cell in campaign.grid_cells],
                selected_raan_deg=campaign.selected_raan_deg,
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/geographic-entry", response_model=PlotFigureResponse)
    def mission_geographic_entry_plot() -> PlotFigureResponse:
        store = _load_store(app.state.result_store_path)
        records = [record for record in store.records if record.id.startswith("mission.entry_descent.")]
        if len(records) != 1:
            raise HTTPException(status_code=404, detail="P4 geographic-entry evidence is not available")
        try:
            payload = build_geographic_entry_plot(
                entry_values=records[0].values,
                concept=str((store.run_metadata or {}).get("selected_concept") or "unknown"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/geographic-descent", response_model=PlotFigureResponse)
    def mission_geographic_descent_plot() -> PlotFigureResponse:
        store = _load_store(app.state.result_store_path)
        records = [record for record in store.records if record.id.startswith("safety.landing_containment.")]
        if len(records) != 1:
            raise HTTPException(status_code=404, detail="P5 geographic-descent evidence is not available")
        try:
            payload = build_geographic_descent_plot(
                descent_values=records[0].values,
                concept=str((store.run_metadata or {}).get("selected_concept") or "unknown"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/corridor-overlap", response_model=PlotFigureResponse)
    def mission_corridor_overlap_plot() -> PlotFigureResponse:
        """Render the P5 recovery-derived and P3 declared corridors together."""
        store = _load_store(app.state.result_store_path)
        descent_records = [record for record in store.records if record.id.startswith("safety.landing_containment.")]
        entry_records = [record for record in store.records if record.id.startswith("mission.entry_descent.")]
        if len(descent_records) != 1 or len(entry_records) != 1:
            raise HTTPException(status_code=404, detail="P4/P5 corridor evidence is not available")
        try:
            payload = build_corridor_overlap_plot(
                descent_values=descent_records[0].values,
                entry_values=entry_records[0].values,
                concept=str((store.run_metadata or {}).get("selected_concept") or "unknown"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/coupled-dispersion", response_model=PlotFigureResponse)
    def mission_coupled_dispersion_plot() -> PlotFigureResponse:
        store = _load_store(app.state.result_store_path)
        records = [record for record in store.records if record.id.startswith("mission.coupled_dispersion.")]
        if len(records) != 1:
            raise HTTPException(status_code=404, detail="P6 coupled-dispersion evidence is not available")
        try:
            payload = build_coupled_dispersion_plot(
                dispersion_values=records[0].values,
                concept=str((store.run_metadata or {}).get("selected_concept") or "unknown"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/groundtrack", response_model=PlotFigureResponse)
    def mission_groundtrack_plot(concept: str | None = Query(default=None)) -> PlotFigureResponse:
        store = _load_store(app.state.result_store_path)
        reject_native_legacy_trajectory_plot(store)
        outputs_dir = app.state.result_store_path.parent
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        run_metadata = store.run_metadata or {}
        selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
        records = {record.id: record for record in store.records}
        resolved_concept = _resolve_plot_concept(
            store=store,
            requested=concept,
            mission=mission,
        )
        mission_entry = (
            _find_mission_entry(
                mission=mission,
                selected_architecture=selected_architecture,
                selected_concept=resolved_concept,
            )
            or {}
        )
        deorbit_values = (
            records.get("mission.deorbit_disposal").values if records.get("mission.deorbit_disposal") else {}
        )
        entry_corridor_values = (
            records.get("mission.entry_corridor").values if records.get("mission.entry_corridor") else {}
        )
        dynamic_groundtrack = _build_selected_groundtrack(
            mission=mission,
            mission_entry=mission_entry,
            run_metadata=run_metadata,
            deorbit_values=deorbit_values,
            entry_corridor_values=entry_corridor_values,
            targeting_values=(
                records.get("mission.recovery_targeting").values if records.get("mission.recovery_targeting") else None
            ),
            terminal_disposition_kind=_scenario_terminal_disposition_kind(
                records,
                mission_path=app.state.mission_path,
                run_metadata=run_metadata,
            ),
        )
        try:
            payload = build_groundtrack_plot(
                outputs_dir=outputs_dir,
                concept=resolved_concept,
                groundtrack_override=dynamic_groundtrack,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"plot source missing: {exc}") from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/entry-profile", response_model=PlotFigureResponse)
    def mission_entry_profile_plot(
        concept: str | None = Query(default=None),
        mode: str = Query(default="range", pattern="^(nom|range|distribution)$"),
    ) -> PlotFigureResponse:
        store = _load_store(app.state.result_store_path)
        reject_native_legacy_trajectory_plot(store)
        outputs_dir = app.state.result_store_path.parent
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        records = {record.id: record for record in store.records}
        resolved_concept = _resolve_plot_concept(
            store=store,
            requested=concept,
            mission=mission,
        )
        try:
            payload = build_entry_profile_plot(
                outputs_dir=outputs_dir,
                concept=resolved_concept,
                mode=mode,
                entry_corridor_values=(
                    records.get("mission.entry_corridor").values if records.get("mission.entry_corridor") else None
                ),
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"plot source missing: {exc}") from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/mission/trajectory-story", response_model=PlotFigureResponse)
    def mission_trajectory_story_plot(
        concept: str | None = Query(default=None),
        mode: str = Query(
            default="distribution",
            pattern="^(nom|range|distribution|sensitivity)$",
        ),
    ) -> PlotFigureResponse:
        store = _load_store(app.state.result_store_path)
        reject_native_legacy_trajectory_plot(store)
        outputs_dir = app.state.result_store_path.parent
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        records = {record.id: record for record in store.records}
        resolved_concept = _resolve_plot_concept(
            store=store,
            requested=concept,
            mission=mission,
        )
        run_metadata = store.run_metadata or {}
        selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
        mission_entry = (
            _find_mission_entry(
                mission=mission,
                selected_architecture=selected_architecture,
                selected_concept=resolved_concept,
            )
            or {}
        )
        deorbit_values = (
            records.get("mission.deorbit_disposal").values if records.get("mission.deorbit_disposal") else {}
        )
        entry_corridor_values = (
            records.get("mission.entry_corridor").values if records.get("mission.entry_corridor") else {}
        )
        dynamic_groundtrack = _build_selected_groundtrack(
            mission=mission,
            mission_entry=mission_entry,
            run_metadata=run_metadata,
            deorbit_values=deorbit_values,
            entry_corridor_values=entry_corridor_values,
            targeting_values=(
                records.get("mission.recovery_targeting").values if records.get("mission.recovery_targeting") else None
            ),
            terminal_disposition_kind=_scenario_terminal_disposition_kind(
                records,
                mission_path=app.state.mission_path,
                run_metadata=run_metadata,
            ),
        )
        try:
            payload = build_mission_trajectory_story_plot(
                outputs_dir=outputs_dir,
                concept=resolved_concept,
                mode=mode,
                deorbit_values=deorbit_values,
                entry_corridor_values=entry_corridor_values,
                lifetime_values=(
                    records.get("mission.orbital_lifetime").values if records.get("mission.orbital_lifetime") else {}
                ),
                debris_values=(
                    records.get("regulatory.debris_lifetime").values
                    if records.get("regulatory.debris_lifetime")
                    else {}
                ),
                visibility_values=(
                    records.get("mission.visibility_contact_windows").values
                    if records.get("mission.visibility_contact_windows")
                    else {}
                ),
                dispersion_values=(
                    records.get("safety.reentry_dispersion").values if records.get("safety.reentry_dispersion") else {}
                ),
                decay_context=_build_decay_plot_context(
                    mission=mission,
                    mission_entry=mission_entry,
                    run_metadata=run_metadata,
                ),
                groundtrack_override=dynamic_groundtrack,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"plot source missing: {exc}") from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=payload.notes,
        )

    @app.get("/api/v2/plots/safety/reentry-dispersion", response_model=PlotFigureResponse)
    def safety_reentry_dispersion_plot(
        concept: str | None = Query(default=None),
        mode: str = Query(
            default="distribution",
            pattern="^(nom|range|distribution|sensitivity)$",
        ),
    ) -> PlotFigureResponse:
        store = _load_store(app.state.result_store_path)
        projection = None
        try:
            definition = _selected_scenario_projection_definition(
                mission_path=app.state.mission_path,
                run_metadata=dict(store.run_metadata or {}),
            )
            if definition is not None:
                projection = resolve_controlled_return_projection(definition)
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
                controlled_return = build_controlled_return_decision_evidence(
                    definition,
                    store,
                )
                dispersion_id = next(
                    reference.record_ids[0]
                    for reference in controlled_return.evidence
                    if reference.logical_output_id == "mission.coupled_dispersion"
                )
                native_payload = build_coupled_dispersion_plot(
                    dispersion_values=store.require(dispersion_id).values,
                    concept=str(
                        store.run_metadata.get("selected_concept")
                        or definition.key.slug
                    ),
                )
                return PlotFigureResponse(
                    plot_id=native_payload.plot_id,
                    concept=native_payload.concept,
                    mode=native_payload.mode,
                    figure=native_payload.figure,
                    notes=[
                        *native_payload.notes,
                        f"Evidence group: {controlled_return.group_digest}.",
                        (
                            "Recovery geometry is OPEN; this covariance contour is not an "
                            "authorised landing ellipse or containment result."
                            if controlled_return.recovery.geometry_status == "open"
                            else "Recovery geometry identity matches the shared controlled-return group."
                        ),
                    ],
                )
        except (KeyError, StopIteration, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        outputs_dir = app.state.result_store_path.parent
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        run_metadata = store.run_metadata or {}
        selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
        records = {record.id: record for record in store.records}
        dispersion_record = records.get("safety.reentry_dispersion")
        if dispersion_record is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    "no applicable safety.reentry_dispersion result for the active scenario"
                ),
            )
        resolved_concept = _resolve_plot_concept(
            store=store,
            requested=concept,
            mission=mission,
        )
        mission_entry = (
            _find_mission_entry(
                mission=mission,
                selected_architecture=selected_architecture,
                selected_concept=resolved_concept,
            )
            or {}
        )
        deorbit_values = (
            records.get("mission.deorbit_disposal").values if records.get("mission.deorbit_disposal") else {}
        )
        entry_corridor_values = (
            records.get("mission.entry_corridor").values if records.get("mission.entry_corridor") else {}
        )
        dynamic_groundtrack = _build_selected_groundtrack(
            mission=mission,
            mission_entry=mission_entry,
            run_metadata=run_metadata,
            deorbit_values=deorbit_values,
            entry_corridor_values=entry_corridor_values,
            targeting_values=(
                records.get("mission.recovery_targeting").values if records.get("mission.recovery_targeting") else None
            ),
            terminal_disposition_kind=_scenario_terminal_disposition_kind(
                records,
                mission_path=app.state.mission_path,
                run_metadata=run_metadata,
            ),
        )
        try:
            payload = build_reentry_dispersion_plot(
                outputs_dir=outputs_dir,
                concept=resolved_concept,
                mode=mode,
                groundtrack_override=dynamic_groundtrack,
                dispersion_values=dispersion_record.values,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"plot source missing: {exc}") from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return PlotFigureResponse(
            plot_id=payload.plot_id,
            concept=payload.concept,
            mode=payload.mode,
            figure=payload.figure,
            notes=[
                *payload.notes,
                (
                    f"Legacy adapter: {projection.legacy_adapter_id}."
                    if projection is not None
                    and projection.mode is ControlledReturnProjectionMode.legacy_adapter
                    else "Legacy adapter: unscoped_reentry_v1."
                ),
            ],
        )
