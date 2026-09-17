"""Mission board routes: terminal dispositions, closure, closure evidence."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import FastAPI, HTTPException, Query

from process.platform.api._closure import (
    _build_architecture_closure_summaries,
    _build_closure_blocker_details,
    _build_closure_driver_details,
    _build_domain_closure_insights,
    _build_gate_conclusion,
    _empty_status_counts,
    _gate_scoped_records,
    _status_counts,
)
from process.platform.api._mission import (
    _build_burn_execution_evidence,
    _build_control_allocation_evidence,
    _build_coupled_dispersion_evidence,
    _build_geographic_descent_evidence,
    _build_geographic_entry_evidence,
    _build_insertion_acceptance_evidence,
    _build_legacy_mission_closure_evidence,
    _build_native_mission_closure_evidence,
    _build_orbit_access_evidence,
    _build_state_vector_targeting_evidence,
    _terminal_disposition_bodies,
    build_synthetic_targeting_campaign_evidence,
    build_synthetic_targeting_campaign_raw_evidence,
)
from process.platform.api._payload import (
    _build_payload_survival_evidence,
)
from process.platform.api._run import (
    _active_workspace_run_context,
    _selected_scenario_identity,
)
from process.platform.api._support import (
    _as_nonempty_str,
    _load_store,
    _load_yaml,
    _resolve_uq_mode,
    _selected_scenario_projection_definition,
)
from process.platform.api.models import (
    ClosureBlockerDetail,
    ClosureResponse,
    DomainClosureSummary,
    MissionBurnExecutionEvidenceResponse,
    MissionClosureEvidenceResponse,
    MissionClosureEvidenceV2Response,
    MissionControlAllocationEvidenceResponse,
    MissionCoupledDispersionEvidenceResponse,
    MissionGeographicDescentEvidenceResponse,
    MissionGeographicEntryEvidenceResponse,
    MissionInsertionAcceptanceEvidenceResponse,
    MissionOrbitAccessEvidenceResponse,
    MissionStateVectorTargetingEvidenceResponse,
    MissionSyntheticTargetingCampaignRawResponse,
    MissionSyntheticTargetingCampaignResponse,
    TerminalDispositionSummaryResponse,
)
from process.platform.controlled_return import (
    ControlledReturnProjectionMode,
    build_controlled_return_decision_evidence,
    resolve_controlled_return_projection,
)
from schema.analysis_contracts import AnalysisStatus


def register(app: FastAPI) -> None:
    """Register the mission routes on the application instance."""

    def _scenario_native_mission_closure(
        payload: MissionClosureEvidenceResponse,
        *,
        run_metadata: dict[str, Any],
        legacy_adapter_id: str,
    ) -> MissionClosureEvidenceV2Response:
        """Project Mission Closure evidence through the v2 scenario identity boundary."""
        data = payload.model_dump(mode="json")
        data.pop("schema_version", None)
        data.pop("selected_architecture", None)
        return MissionClosureEvidenceV2Response(
            **data,
            schema_version="2.0",
            evidence_authority="legacy_adapter",
            legacy_adapter_id=legacy_adapter_id,
            selected_scenario=_selected_scenario_identity(run_metadata),
            controlled_return=None,
        )

    @app.get(
        "/api/v2/mission/synthetic-targeting-campaign",
        response_model=MissionSyntheticTargetingCampaignResponse,
    )
    def mission_synthetic_targeting_campaign(
        raan_deg: float = Query(default=0.0),
        recovery_site_id: str | None = Query(default=None),
    ) -> MissionSyntheticTargetingCampaignResponse:
        """Return the bundled recovery-targeting campaign evidence."""
        artifact_path = app.state.recovery_targeting_evidence_path
        if not artifact_path.is_file():
            raise HTTPException(status_code=404, detail="Recovery-targeting campaign evidence is unavailable")
        try:
            return build_synthetic_targeting_campaign_evidence(
                artifact_path,
                selected_raan_deg=raan_deg,
                recovery_site_id=recovery_site_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/synthetic-targeting-campaign/raw",
        response_model=MissionSyntheticTargetingCampaignRawResponse,
    )
    def mission_synthetic_targeting_campaign_raw(
        recovery_site_id: str | None = Query(default=None),
    ) -> MissionSyntheticTargetingCampaignRawResponse:
        """Serve full raw campaign evidence only on an explicit client inspection action."""
        artifact_path = app.state.recovery_targeting_evidence_path
        if not artifact_path.is_file():
            raise HTTPException(status_code=404, detail="Recovery-targeting campaign evidence is unavailable")
        try:
            return build_synthetic_targeting_campaign_raw_evidence(
                artifact_path,
                recovery_site_id=recovery_site_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/orbit-access",
        response_model=MissionOrbitAccessEvidenceResponse,
    )
    def mission_orbit_access(
        body_id: str | None = Query(default=None, min_length=1),
    ) -> MissionOrbitAccessEvidenceResponse:
        """Return one body-scoped P2 orbital-access evidence record."""
        store = _load_store(app.state.result_store_path)
        candidates = [
            record
            for record in store.records
            if record.id.startswith("mission.orbit_access.")
            and (body_id is None or record.id == f"mission.orbit_access.{body_id}")
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="P2 orbit-access evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="body_id is required for multiple orbit-access records")
        try:
            return _build_orbit_access_evidence(candidates[0])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/burn-execution",
        response_model=MissionBurnExecutionEvidenceResponse,
    )
    def mission_burn_execution(
        body_id: str | None = Query(default=None, min_length=1),
    ) -> MissionBurnExecutionEvidenceResponse:
        """Return one body-scoped P3 finite-burn allocation record."""
        store = _load_store(app.state.result_store_path)
        candidates = [
            record
            for record in store.records
            if record.id.startswith("mission.burn_execution.")
            and (body_id is None or record.id == f"mission.burn_execution.{body_id}")
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="P3 burn-execution evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="body_id is required for multiple burn-execution records")
        try:
            return _build_burn_execution_evidence(candidates[0])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/state-vector-targeting",
        response_model=MissionStateVectorTargetingEvidenceResponse,
    )
    def mission_state_vector_targeting(
        body_id: str | None = Query(default=None, min_length=1),
    ) -> MissionStateVectorTargetingEvidenceResponse:
        """Return one body-scoped F1 open-loop state-vector-targeting record."""
        store = _load_store(app.state.result_store_path)
        candidates = [
            record
            for record in store.records
            if record.id.startswith("mission.state_vector_targeting.")
            and (body_id is None or record.id == f"mission.state_vector_targeting.{body_id}")
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="F1 state-vector-targeting evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="body_id is required for multiple F1 targeting records")
        try:
            return _build_state_vector_targeting_evidence(candidates[0])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/control-allocation",
        response_model=MissionControlAllocationEvidenceResponse,
    )
    def mission_control_allocation(
        body_id: str | None = Query(default=None, min_length=1),
    ) -> MissionControlAllocationEvidenceResponse:
        """Return one stored F1-R deterministic control-allocation record."""
        store = _load_store(app.state.result_store_path)
        candidates = [
            record
            for record in store.records
            if record.id.startswith("mission.control_allocation.")
            and (body_id is None or record.id == f"mission.control_allocation.{body_id}")
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="F1-R control-allocation evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="body_id is required for multiple F1-R allocation records")
        try:
            return _build_control_allocation_evidence(candidates[0])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/insertion-acceptance",
        response_model=MissionInsertionAcceptanceEvidenceResponse,
    )
    def mission_insertion_acceptance(
        body_id: str | None = Query(default=None, min_length=1),
    ) -> MissionInsertionAcceptanceEvidenceResponse:
        """Return the selected launch product's native P2/P3 acceptance grid."""
        store = _load_store(app.state.result_store_path)
        candidates = [
            record
            for record in store.records
            if record.id.startswith("mission.insertion_acceptance.")
            and (body_id is None or record.id == f"mission.insertion_acceptance.{body_id}")
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="Q1 insertion-acceptance evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="body_id is required for multiple insertion-acceptance records")
        try:
            return _build_insertion_acceptance_evidence(candidates[0])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/geographic-entry",
        response_model=MissionGeographicEntryEvidenceResponse,
    )
    def mission_geographic_entry(
        body_id: str | None = Query(default=None, min_length=1),
    ) -> MissionGeographicEntryEvidenceResponse:
        """Return one body-scoped P4 geographic-entry population."""
        store = _load_store(app.state.result_store_path)
        candidates = [
            record
            for record in store.records
            if record.id.startswith("mission.entry_descent.")
            and (body_id is None or record.id == f"mission.entry_descent.{body_id}")
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="P4 geographic-entry evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="body_id is required for multiple entry records")
        candidate = candidates[0]
        candidate_body_id = candidate.id.removeprefix("mission.entry_descent.")
        interface_id = f"mission.entry_interface.{candidate_body_id}"
        interface_candidates = [record for record in store.records if record.id == interface_id]
        if len(interface_candidates) != 1:
            raise HTTPException(status_code=500, detail=f"{interface_id} is missing or ambiguous")
        try:
            return _build_geographic_entry_evidence(candidate, interface_candidates[0])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/geographic-descent",
        response_model=MissionGeographicDescentEvidenceResponse,
    )
    def mission_geographic_descent(
        body_id: str | None = Query(default=None, min_length=1),
    ) -> MissionGeographicDescentEvidenceResponse:
        """Return one body-scoped P5 parachute-descent population."""
        store = _load_store(app.state.result_store_path)
        candidates = [
            record
            for record in store.records
            if record.id.startswith("safety.landing_containment.")
            and (body_id is None or record.id == f"safety.landing_containment.{body_id}")
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="P5 geographic-descent evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="body_id is required for multiple descent records")
        candidate = candidates[0]
        candidate_body_id = candidate.id.removeprefix("safety.landing_containment.")
        entry_id = f"mission.entry_descent.{candidate_body_id}"
        entries = [record for record in store.records if record.id == entry_id]
        if len(entries) != 1:
            raise HTTPException(status_code=500, detail=f"{entry_id} is missing or ambiguous")
        burn_id = f"mission.burn_execution.{candidate_body_id}"
        burns = [record for record in store.records if record.id == burn_id]
        if len(burns) != 1:
            raise HTTPException(status_code=500, detail=f"{burn_id} is missing or ambiguous")
        try:
            return _build_geographic_descent_evidence(candidate, entries[0], burns[0])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/coupled-dispersion",
        response_model=MissionCoupledDispersionEvidenceResponse,
    )
    def mission_coupled_dispersion(
        body_id: str | None = Query(default=None, min_length=1),
    ) -> MissionCoupledDispersionEvidenceResponse:
        """Return one body-scoped P6 correlated full-chain screening population."""
        store = _load_store(app.state.result_store_path)
        candidates = [
            record
            for record in store.records
            if record.id.startswith("mission.coupled_dispersion.")
            and (body_id is None or record.id == f"mission.coupled_dispersion.{body_id}")
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="P6 coupled-dispersion evidence is not available")
        if len(candidates) > 1:
            raise HTTPException(status_code=409, detail="body_id is required for multiple P6 records")
        candidate = candidates[0]
        candidate_body_id = candidate.id.removeprefix("mission.coupled_dispersion.")
        required_ids = (
            f"mission.burn_execution.{candidate_body_id}",
            f"mission.entry_descent.{candidate_body_id}",
            f"safety.landing_containment.{candidate_body_id}",
        )
        required = [record for record in store.records if record.id in required_ids]
        if {record.id for record in required} != set(required_ids):
            raise HTTPException(status_code=500, detail="P6 upstream full-chain evidence is missing or ambiguous")
        by_id = {record.id: record for record in required}
        try:
            return _build_coupled_dispersion_evidence(
                candidate,
                by_id[required_ids[0]],
                by_id[required_ids[1]],
                by_id[required_ids[2]],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get(
        "/api/v2/mission/terminal-dispositions",
        response_model=TerminalDispositionSummaryResponse,
    )
    def terminal_dispositions() -> TerminalDispositionSummaryResponse:
        """Return one declared terminal disposition record per scenario body."""
        store = _load_store(app.state.result_store_path)
        return TerminalDispositionSummaryResponse(
            selected_scenario=_selected_scenario_identity(store.run_metadata),
            bodies=_terminal_disposition_bodies(store),
        )

    @app.get("/api/v2/closure", response_model=ClosureResponse)
    def closure() -> ClosureResponse:
        store = _load_store(app.state.result_store_path)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        run_context = _active_workspace_run_context(
            run_metadata=dict(store.run_metadata or {}),
            stack_metadata=dict(store.stack_metadata or {}),
        )
        try:
            definition = _selected_scenario_projection_definition(
                mission_path=app.state.mission_path,
                run_metadata=dict(store.run_metadata or {}),
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        controlled_return = None
        if definition is not None:
            try:
                projection = resolve_controlled_return_projection(definition)
            except ValueError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            if projection.mode is ControlledReturnProjectionMode.native:
                try:
                    controlled_return = build_controlled_return_decision_evidence(
                        store=store,
                        definition=definition,
                    )
                except ValueError as exc:
                    raise HTTPException(status_code=500, detail=str(exc)) from exc
        gate_records = _gate_scoped_records(
            store.records,
            active_run_id=run_context.run_id if run_context is not None else None,
        )
        status_counts = _status_counts(gate_records)
        domain_counts: dict[str, dict[str, int]] = defaultdict(_empty_status_counts)
        totals: dict[str, int] = defaultdict(int)
        blockers: list[str] = []

        for record in sorted(gate_records, key=lambda r: r.id):
            domain = record.id.split(".", 1)[0]
            totals[domain] += 1
            domain_counts[domain][record.status.value] += 1
        blockers.extend(
            record.id
            for record in sorted(gate_records, key=lambda item: item.id)
            if record.status in {AnalysisStatus.blocked, AnalysisStatus.failed}
        )

        domains = [
            DomainClosureSummary(
                domain=domain,
                total=totals[domain],
                valid=domain_counts[domain][AnalysisStatus.valid.value],
                warning=domain_counts[domain][AnalysisStatus.warning.value],
                failed=domain_counts[domain][AnalysisStatus.failed.value],
                blocked=domain_counts[domain][AnalysisStatus.blocked.value],
                not_applicable=domain_counts[domain][AnalysisStatus.not_applicable.value],
                not_run=domain_counts[domain][AnalysisStatus.not_run.value],
                unsupported=domain_counts[domain][AnalysisStatus.unsupported.value],
            )
            for domain in sorted(totals.keys())
        ]
        driver_details = _build_closure_driver_details(gate_records)
        blocker_details = _build_closure_blocker_details(gate_records)
        domain_insights = _build_domain_closure_insights(
            domain_names=sorted(
                {record.id.split(".", 1)[0] for record in gate_records}
            ),
            driver_details=driver_details,
            blocker_details=blocker_details,
        )
        effective_uq_mode = _resolve_uq_mode(
            raw_uq_mode=None,
            stack_metadata=store.stack_metadata,
        )
        selected_payload_triad = _build_payload_survival_evidence(
            store=store,
            mission=mission,
            requested_concept=None,
            uq_mode=effective_uq_mode,
        ).verdict
        architecture_summaries = _build_architecture_closure_summaries(
            mission=mission,
            run_metadata=(store.run_metadata or {}),
            outputs_dir=app.state.result_store_path.parent,
            selected_payload_triad=selected_payload_triad,
            selected_requirement_envelope=_as_nonempty_str(
                (store.run_metadata or {}).get("selected_requirement_envelope")
            ),
        )
        gate_conclusion = _build_gate_conclusion(gate_records, controlled_return)
        if (
            gate_conclusion.controlled_return_status
            in {AnalysisStatus.blocked, AnalysisStatus.failed}
            and gate_conclusion.controlled_return_result_id is not None
            and gate_conclusion.controlled_return_result_id not in blockers
        ):
            controlled_result = store.require(
                gate_conclusion.controlled_return_result_id
            )
            blockers.append(gate_conclusion.controlled_return_result_id)
            blocker_details.append(
                ClosureBlockerDetail(
                    domain="safety",
                    result_id=controlled_result.id,
                    module_id=controlled_result.module_id,
                    status=gate_conclusion.controlled_return_status,
                    blocker=(
                        gate_conclusion.controlled_return_driver
                        or "Controlled-return gate evidence is blocked."
                    ),
                    action_hint=(
                        "Supply approved recovery geometry and rerun the bound "
                        "containment evidence group."
                    ),
                    evidence_path=f"{controlled_result.id}.values",
                )
            )
        return ClosureResponse(
            gate_conclusion=gate_conclusion,
            run_context=run_context,
            controlled_return=controlled_return,
            result_count=len(gate_records),
            status_counts=status_counts,
            domains=domains,
            blockers=blockers,
            blocker_details=blocker_details,
            domain_insights=domain_insights,
            driver_details=driver_details,
            architecture_summaries=architecture_summaries,
        )

    def mission_closure_evidence(
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> MissionClosureEvidenceResponse:
        store = _load_store(app.state.result_store_path)
        uq_mode = _resolve_uq_mode(raw_uq_mode=uq_mode, stack_metadata=store.stack_metadata)
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        return _build_legacy_mission_closure_evidence(
            store=store,
            mission=mission,
            requested_concept=concept,
            uq_mode=uq_mode,
            legacy_adapter_id="mission_closure_v1",
        )

    @app.get(
        "/api/v2/mission/closure-evidence",
        response_model=MissionClosureEvidenceV2Response,
    )
    def mission_closure_evidence_v2(
        concept: str | None = Query(default=None),
        uq_mode: str | None = Query(
            default=None,
            pattern="^(nominal|range|distribution|sensitivity)$",
        ),
    ) -> MissionClosureEvidenceV2Response:
        store = _load_store(app.state.result_store_path)
        resolved_uq_mode = _resolve_uq_mode(
            raw_uq_mode=uq_mode,
            stack_metadata=store.stack_metadata,
        )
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
            and projection.mode is ControlledReturnProjectionMode.native
            and definition is not None
        ):
            try:
                controlled_return = build_controlled_return_decision_evidence(
                    definition,
                    store,
                )
                return _build_native_mission_closure_evidence(
                    store=store,
                    controlled_return=controlled_return,
                    selected_concept=str(
                        store.run_metadata.get("selected_concept")
                        or definition.key.slug
                    ),
                    uq_mode=resolved_uq_mode,
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
        legacy_adapter_id = (
            projection.legacy_adapter_id
            if projection is not None
            and projection.mode is ControlledReturnProjectionMode.legacy_adapter
            else "mission_closure_v1"
        )
        payload = _build_legacy_mission_closure_evidence(
            store=store,
            mission=mission,
            requested_concept=concept,
            uq_mode=resolved_uq_mode,
            legacy_adapter_id=legacy_adapter_id,
        )
        return _scenario_native_mission_closure(
            payload,
            run_metadata=dict(store.run_metadata or {}),
            legacy_adapter_id=legacy_adapter_id,
        )
