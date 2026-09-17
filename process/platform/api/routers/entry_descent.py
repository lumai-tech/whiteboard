"""T8 coherent Entry & Descent end-state routes."""

from __future__ import annotations

from time import perf_counter
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Response

from process.platform.api._entry_descent import (
    EntryDescentProjectionNotFoundError,
    EntryDescentRunConflictError,
    StoredEntryDescentProjection,
    build_entry_descent_figure,
    load_entry_descent_projection,
)
from process.platform.api.models import (
    EntryDescentCaseListResponse,
    EntryDescentCaseResponse,
    EntryDescentDefaultSelectionResponse,
    EntryDescentFigureReferenceResponse,
    EntryDescentFigureResponse,
    EntryDescentLaunchOptionResponse,
    EntryDescentMissingEvidenceResponse,
    EntryDescentPageResponse,
    EntryDescentRecoveryOptionResponse,
    EntryDescentScenarioOptionResponse,
    EntryDescentSelectionOptionsResponse,
    EntryDescentSelectionResponse,
    EntryDescentTPSCaseResponse,
)
from process.platform.entry_descent.materialization import (
    materialize_entry_descent_run,
    summary_record_id,
)
from process.platform.entry_descent_context import (
    entry_descent_selection_options,
    resolve_entry_descent_context,
)
from process.platform.result_store import ResultStore
from schema.entry_descent import EntryDescentRunSelection
from schema.scenario_context import ScenarioRunContext

_FigureKind = Literal[
    "orbit_envelope",
    "recovery_map",
    "entry_angle_sensitivity",
    "propulsion_requirement",
]


def register(app: FastAPI) -> None:
    """Register all read-only and selection routes for the staged end-state run."""

    @app.get("/api/v2/mission/entry-descent/options", response_model=EntryDescentSelectionOptionsResponse)
    def entry_descent_selection_options_projection() -> EntryDescentSelectionOptionsResponse:
        """Project reviewed stable-ID choices without resolving or materialising a run."""

        options = entry_descent_selection_options(app.state.project_root)
        scenarios = sorted(
            {
                (scenario_key, body_id)
                for recovery in options.recovery_packages
                for scenario_key in recovery.scenario_keys
                for body_id in recovery.body_ids
            }
        )
        return EntryDescentSelectionOptionsResponse(
            scenarios=[
                EntryDescentScenarioOptionResponse(scenario_key=scenario_key, body_id=body_id)
                for scenario_key, body_id in scenarios
            ],
            launch_products=[
                EntryDescentLaunchOptionResponse(
                    product_id=item.product_id,
                    display_name=item.display_name,
                    source_digest=item.source_digest,
                    nominal_altitude_km=item.nominal_altitude_km,
                    nominal_inclination_deg=item.nominal_inclination_deg,
                    minimum_altitude_km=item.minimum_altitude_km,
                    maximum_altitude_km=item.maximum_altitude_km,
                    minimum_inclination_deg=item.minimum_inclination_deg,
                    maximum_inclination_deg=item.maximum_inclination_deg,
                    bound_basis=item.bound_basis,
                )
                for item in options.launch_products
            ],
            recovery_packages=[
                EntryDescentRecoveryOptionResponse(
                    package_id=item.package_id,
                    display_name=item.display_name,
                    maturity=item.maturity,
                    source_digest=item.source_digest,
                    scenario_keys=list(item.scenario_keys),
                    body_ids=list(item.body_ids),
                )
                for item in options.recovery_packages
            ],
            default_selection=EntryDescentDefaultSelectionResponse(
                scenario_key=options.default_selection.scenario_key,
                body_id=options.default_selection.body_id,
                launch_product_id=options.default_selection.launch_product_id,
                recovery_package_id=options.default_selection.recovery_package_id,
            ),
        )

    @app.post("/api/v2/mission/entry-descent/select", response_model=EntryDescentSelectionResponse)
    def select_entry_descent_run(
        scenario_key: str = Query(..., min_length=1),
        body_id: str = Query(..., min_length=1),
        launch_product_id: str = Query(..., min_length=1),
        recovery_package_id: str = Query(..., min_length=1),
    ) -> EntryDescentSelectionResponse:
        """Restore a matching complete run, or atomically materialise a new one.

        A response is emitted only after the complete same-run evidence group
        validates.  The UI can therefore retain prior evidence during a cold
        request without ever displaying a partial run.
        """

        try:
            selection = EntryDescentRunSelection(
                scenario_key=scenario_key,
                body_id=body_id,
                launch_product_id=launch_product_id,
                recovery_package_id=recovery_package_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        started = perf_counter()
        try:
            resolved = resolve_entry_descent_context(selection, root=app.state.project_root)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        with app.state.scenario_switch_lock:
            store = (
                ResultStore.load_json(app.state.result_store_path)
                if app.state.result_store_path.is_file()
                else ResultStore()
            )
            try:
                cached = load_entry_descent_projection(
                    store,
                    body_id=resolved.context.identity.body_id,
                    expected_run_id=resolved.context.identity.run_id,
                )
            except (EntryDescentProjectionNotFoundError, EntryDescentRunConflictError):
                try:
                    materialized = materialize_entry_descent_run(
                        store,
                        selection,
                        root=app.state.project_root,
                    )
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                store.write_json(app.state.result_store_path)
                identity = materialized.identity
                summary_digest = materialized.summary_digest
                materialization: Literal["restored_cached_run", "materialized_run"] = "materialized_run"
            except ValueError as exc:
                raise HTTPException(
                    status_code=500,
                    detail=f"invalid Entry & Descent stored evidence: {exc}",
                ) from exc
            else:
                identity = cached.identity
                summary_digest = cached.dependency_digest
                materialization = "restored_cached_run"
        return EntryDescentSelectionResponse(
            context=identity,
            run_context=ScenarioRunContext.model_validate(
                next(
                    record.provenance["run_context"]
                    for record in store.records
                    if record.id == summary_record_id(identity)
                )
            ),
            summary_record_id=summary_record_id(identity),
            summary_digest=summary_digest,
            state="complete",
            materialization=materialization,
            elapsed_ms=(perf_counter() - started) * 1000.0,
        )

    @app.get("/api/v2/mission/entry-descent", response_model=EntryDescentPageResponse)
    def entry_descent_page(
        response: Response,
        body_id: str | None = Query(default=None, min_length=1),
        expected_run_id: str | None = Query(default=None, min_length=1),
    ) -> EntryDescentPageResponse:
        """Project one complete stored run and reject stale/mixed identity requests."""

        projection = _load_projection(app, body_id=body_id, expected_run_id=expected_run_id)
        response.headers["ETag"] = projection.dependency_digest
        return _page_response(projection)

    @app.get(
        "/api/v2/plots/mission/entry-descent/{figure_id}",
        response_model=EntryDescentFigureResponse,
    )
    def entry_descent_figure(
        figure_id: str,
        response: Response,
        body_id: str | None = Query(default=None, min_length=1),
        expected_run_id: str | None = Query(default=None, min_length=1),
    ) -> EntryDescentFigureResponse:
        """Render a run-bound figure from stored records only."""

        allowed: dict[str, _FigureKind] = {
            "orbit-envelope": "orbit_envelope",
            "recovery-map": "recovery_map",
            "entry-angle-sensitivity": "entry_angle_sensitivity",
            "propulsion-requirement": "propulsion_requirement",
        }
        kind = allowed.get(figure_id)
        if kind is None:
            raise HTTPException(status_code=404, detail="unknown Entry & Descent figure")
        projection = _load_projection(app, body_id=body_id, expected_run_id=expected_run_id)
        figure, notes = build_entry_descent_figure(projection, kind)
        response.headers["ETag"] = projection.dependency_digest
        return EntryDescentFigureResponse(
            figure_id=kind,
            context=projection.identity,
            run_context=projection.run_context,
            dependency_digest=projection.dependency_digest,
            figure=figure,
            notes=notes,
        )

    @app.get("/api/v2/mission/entry-descent/cases", response_model=EntryDescentCaseListResponse)
    def entry_descent_cases(
        body_id: str | None = Query(default=None, min_length=1),
        expected_run_id: str | None = Query(default=None, min_length=1),
        cursor: int = Query(default=0, ge=0),
        limit: int = Query(default=32, ge=1, le=128),
    ) -> EntryDescentCaseListResponse:
        """Return a bounded page of the complete stored dispersed population."""

        projection = _load_projection(app, body_id=body_id, expected_run_id=expected_run_id)
        population = projection.entry_landing_response
        if population.cases is None or population.cases.storage != "inline":
            raise HTTPException(status_code=404, detail="stored dispersed case evidence is unavailable")
        cases = population.cases.cases
        page = list(cases[cursor : cursor + limit])
        next_cursor = cursor + len(page)
        terminal_outcome_counts: dict[str, int] = {
            str(key): value for key, value in population.terminal_outcome_counts.items()
        }
        return EntryDescentCaseListResponse(
            context=projection.identity,
            run_context=projection.run_context,
            population_record_id=_record_id(projection, "entry_descent"),
            dependency_digest=projection.dependency_digest,
            total_count=len(cases),
            terminal_outcome_counts=terminal_outcome_counts,
            cursor=cursor,
            next_cursor=next_cursor if next_cursor < len(cases) else None,
            cases=page,
        )

    @app.get("/api/v2/mission/entry-descent/cases/{case_id}", response_model=EntryDescentCaseResponse)
    def entry_descent_case(
        case_id: str,
        body_id: str | None = Query(default=None, min_length=1),
        expected_run_id: str | None = Query(default=None, min_length=1),
    ) -> EntryDescentCaseResponse:
        """Return one fully retained dispersed-case record, never a regenerated case."""

        projection = _load_projection(app, body_id=body_id, expected_run_id=expected_run_id)
        cases = projection.entry_landing_response.cases
        if cases is None or cases.storage != "inline":
            raise HTTPException(status_code=404, detail="stored dispersed case evidence is unavailable")
        case = next((item for item in cases.cases if item.case_id == case_id), None)
        if case is None:
            raise HTTPException(status_code=404, detail="dispersed case is not present in the selected run")
        return EntryDescentCaseResponse(
            context=projection.identity,
            run_context=projection.run_context,
            population_record_id=_record_id(projection, "entry_descent"),
            dependency_digest=projection.dependency_digest,
            case=case,
        )

    @app.get("/api/v2/mission/entry-descent/tps", response_model=EntryDescentTPSCaseResponse)
    def entry_descent_tps(
        body_id: str | None = Query(default=None, min_length=1),
        expected_run_id: str | None = Query(default=None, min_length=1),
        lineage_id: str | None = Query(default=None, min_length=1),
    ) -> EntryDescentTPSCaseResponse:
        """Return the stored TPS population or one stored TPS lineage result."""

        projection = _load_projection(app, body_id=body_id, expected_run_id=expected_run_id)
        case = None
        if lineage_id is not None:
            case = next((item for item in projection.entry_tps.per_case if item.lineage_id == lineage_id), None)
            if case is None:
                raise HTTPException(status_code=404, detail="TPS lineage is not present in the selected run")
        return EntryDescentTPSCaseResponse(
            context=projection.identity,
            run_context=projection.run_context,
            tps_record_id=_record_id(projection, "entry_tps"),
            dependency_digest=projection.dependency_digest,
            tps=projection.entry_tps,
            case=case,
        )


def _load_projection(
    app: FastAPI,
    *,
    body_id: str | None,
    expected_run_id: str | None,
) -> StoredEntryDescentProjection:
    try:
        store = ResultStore.load_json(app.state.result_store_path)
        return load_entry_descent_projection(store, body_id=body_id, expected_run_id=expected_run_id)
    except EntryDescentProjectionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except EntryDescentRunConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=f"invalid Entry & Descent stored evidence: {exc}") from exc


def _page_response(projection: StoredEntryDescentProjection) -> EntryDescentPageResponse:
    identity = projection.identity
    base = "/api/v2/plots/mission/entry-descent"
    body_query = f"?body_id={identity.body_id}&expected_run_id={identity.run_id}"
    figure_routes: list[
        tuple[
            Literal[
                "orbit_envelope",
                "recovery_map",
                "entry_angle_sensitivity",
                "propulsion_requirement",
            ],
            str,
        ]
    ] = [
        ("orbit_envelope", "orbit-envelope"),
        ("recovery_map", "recovery-map"),
        ("entry_angle_sensitivity", "entry-angle-sensitivity"),
        ("propulsion_requirement", "propulsion-requirement"),
    ]
    figures = [
        EntryDescentFigureReferenceResponse(
            figure_id=figure_id,
            href=f"{base}/{route}{body_query}",
            run_id=identity.run_id,
            dependency_digest=projection.dependency_digest,
        )
        for figure_id, route in figure_routes
    ]
    return EntryDescentPageResponse(
        context=identity,
        run_context=projection.run_context,
        purpose=projection.summary.purpose_statement,
        recovery_requirements=projection.recovery_requirements,
        insertion_orbit_envelope=projection.insertion_orbit_envelope,
        entry_landing_response=projection.entry_landing_response,
        entry_tps=projection.entry_tps,
        propulsion_requirement=projection.propulsion_requirement,
        summary=projection.summary,
        missing_evidence=[
            EntryDescentMissingEvidenceResponse.model_validate(item)
            for item in projection.missing_evidence
        ],
        figures=figures,
    )


def _record_id(projection: StoredEntryDescentProjection, role: str) -> str:
    return next(reference.record_id for reference in projection.summary.dependencies if reference.role == role)
