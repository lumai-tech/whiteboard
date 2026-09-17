"""Mission-board projections: closure evidence, orbit access, terminal decay."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from process.platform.api._safety import (
    _build_recovery_targeting_evidence,
)
from process.platform.api._selection import (
    _has_external_platform_control,
    _resolve_orbit_access_context,
)
from process.platform.api._support import (
    _as_nonempty_str,
    _find_mission_entry,
    _resolve_concept_from_mission,
    _selected_scenario_projection_definition,
    _to_float,
)
from process.platform.api.models import (
    BurnExecutionCaseResponse,
    BurnOpportunityOutcomeSummaryRow,
    ControlAllocationTermResponse,
    ControlAllocationVerifierCaseResponse,
    CoupledDispersionErrorBudgetResponse,
    CoupledDispersionIntervalResponse,
    CoupledDispersionSampleResponse,
    EvidenceCaveatResponse,
    FiniteBurnOpportunityResponse,
    GeographicDescentSampleResponse,
    GeographicEntryCorridorComparisonResponse,
    GeographicEntrySampleResponse,
    GeographicVertexResponse,
    IntegratedReuseScreeningEvidence,
    MissionBurnExecutionEvidenceResponse,
    MissionClosureAssumptionRow,
    MissionClosureDriverRow,
    MissionClosureEvidenceResponse,
    MissionClosureEvidenceV2Response,
    MissionControlAllocationEvidenceResponse,
    MissionCoupledDispersionEvidenceResponse,
    MissionGeographicDescentEvidenceResponse,
    MissionGeographicEntryEvidenceResponse,
    MissionInsertionAcceptanceEvidenceResponse,
    MissionOrbitAccessEvidenceResponse,
    MissionOrbitAccessSummary,
    MissionStateVectorTargetingEvidenceResponse,
    MissionSyntheticTargetingCampaignRawResponse,
    MissionSyntheticTargetingCampaignResponse,
    OrbitalAccessOpportunityResponse,
    RecoveryAreaResponse,
    RecoveryFunnelResponse,
    RecoveryLinkedEipEnvelopeResponse,
    ScenarioIdentityResponse,
    SeparationHandoverEvidence,
    StateVectorTargetingCandidateResponse,
    StateVectorTargetingSensitivityResponse,
    SyntheticTargetingCampaignCellResponse,
    SyntheticTargetingCampaignSiteSummaryResponse,
    TerminalDecayEnvelopeResponse,
    TerminalDispositionBodyResponse,
)
from process.platform.result_store import ResultStore
from process.platform.scenario_conops import compile_scenario_conops
from schema.analysis_contracts import AnalysisResultRecord
from schema.controlled_return import ControlledReturnDecisionEvidence
from schema.oed import (
    ControlAllocationResult,
    CoupledDispersionPopulation,
    EvidenceCaveat,
    FiniteBurnAccessMap,
    GeographicDescentPopulation,
    GeographicEntryPopulation,
    InsertionAcceptanceGrid,
    StateVectorTargetingResult,
    SyntheticTargetingCampaignResult,
)


def build_synthetic_targeting_campaign_evidence(
    artifact_path: Path, *, selected_raan_deg: float, recovery_site_id: str | None = None
) -> MissionSyntheticTargetingCampaignResponse:
    """Project a completed standalone campaign without re-ranking any cells."""
    raw_bytes = artifact_path.read_bytes()
    try:
        campaign = SyntheticTargetingCampaignResult.model_validate(json.loads(raw_bytes))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("synthetic targeting campaign artifact is invalid") from exc
    cells = [cell for cell in campaign.cells if recovery_site_id is None or cell.recovery_site_id == recovery_site_id]
    if not cells:
        raise ValueError("requested recovery site is absent from the campaign artifact")
    raans = sorted({cell.synthetic_raan_deg for cell in cells})
    if selected_raan_deg not in raans:
        raise ValueError("requested synthetic RAAN is absent from the campaign artifact")

    def project(cell: Any) -> SyntheticTargetingCampaignCellResponse:
        candidate = cell.selected_candidate
        return SyntheticTargetingCampaignCellResponse(
            recovery_site_id=cell.recovery_site_id,
            vehicle_tag=cell.launch_envelope.vehicle_tag,
            vehicle_name=cell.launch_envelope.vehicle_name,
            altitude_axis=cell.altitude_axis,
            inclination_axis=cell.inclination_axis,
            altitude_km=cell.altitude_km,
            inclination_deg=cell.inclination_deg,
            synthetic_raan_deg=cell.synthetic_raan_deg,
            outcome=cell.outcome,
            touchdown_target_miss_m=candidate.touchdown_target_miss_m if candidate else None,
            commanded_delta_v_m_s=candidate.commanded_delta_v_m_s if candidate else None,
            in_plane_pointing_offset_deg=candidate.in_plane_pointing_offset_deg if candidate else None,
        )

    summaries = []
    for site_id in sorted({cell.recovery_site_id for cell in cells}):
        outcomes = Counter(cell.outcome for cell in cells if cell.recovery_site_id == site_id)
        summaries.append(SyntheticTargetingCampaignSiteSummaryResponse(
            recovery_site_id=site_id,
            inside_preliminary_polygon_count=outcomes["inside_preliminary_polygon"],
            within_200_km_screening_gate_count=outcomes["within_200_km_screening_gate"],
            target_miss_count=outcomes["target_miss"],
            no_p3_opportunity_count=outcomes["no_p3_opportunity"],
        ))
    return MissionSyntheticTargetingCampaignResponse(
        campaign_version=campaign.campaign_version,
        artifact_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        total_cell_count=len(cells),
        elapsed_ms=campaign.elapsed_ms,
        selected_raan_deg=selected_raan_deg,
        available_raan_deg=raans,
        site_summaries=summaries,
        grid_cells=[project(cell) for cell in cells if cell.synthetic_raan_deg == selected_raan_deg],
        nominal_hits=[project(cell) for cell in cells if cell.outcome == "inside_preliminary_polygon"],
        limitations=list(campaign.limitations) + [
            "Nominal hits have no dispersion model and are not a containment rate.",
            "Synthetic phasing is not a provider launch opportunity.",
        ],
    )


def build_synthetic_targeting_campaign_raw_evidence(
    artifact_path: Path,
    *,
    recovery_site_id: str | None = None,
) -> MissionSyntheticTargetingCampaignRawResponse:
    """Serve the immutable campaign only after an explicit inspection request."""
    raw_bytes = artifact_path.read_bytes()
    try:
        campaign = SyntheticTargetingCampaignResult.model_validate(json.loads(raw_bytes))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("synthetic targeting campaign artifact is invalid") from exc
    if recovery_site_id is not None:
        cells = tuple(cell for cell in campaign.cells if cell.recovery_site_id == recovery_site_id)
        if not cells:
            raise ValueError("requested recovery site is absent from the campaign artifact")
        campaign = campaign.model_copy(update={"cells": cells})
    return MissionSyntheticTargetingCampaignRawResponse(
        artifact_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        campaign=campaign,
    )


def _build_orbit_access_evidence(
    record: AnalysisResultRecord,
) -> MissionOrbitAccessEvidenceResponse:
    """Project one native P2 record without recomputing any orbital value."""
    values = record.values
    raw_opportunities = values.get("opportunities")
    if not isinstance(raw_opportunities, list):
        raise ValueError(f"{record.id} lacks an opportunity population")
    try:
        reachable_opportunity_count = int(values["reachable_opportunity_count"])
        geometrically_reachable_opportunity_count = int(
            values["geometrically_reachable_opportunity_count"]
        )
        rejected_opportunity_count = int(values["rejected_opportunity_count"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{record.id} lacks authoritative opportunity counts") from exc
    attempted_candidate_count = reachable_opportunity_count + rejected_opportunity_count
    if len(raw_opportunities) != attempted_candidate_count:
        raise ValueError(f"{record.id} opportunity population does not match authoritative counts")
    opportunities: list[OrbitalAccessOpportunityResponse] = []
    for raw in raw_opportunities:
        if not isinstance(raw, dict):
            raise ValueError(f"{record.id} contains a malformed opportunity")
        eip_state = raw.get("eip_state")
        eip_state_data = eip_state if isinstance(eip_state, dict) else {}
        try:
            opportunities.append(
                OrbitalAccessOpportunityResponse(
                    candidate_index=int(raw["candidate_index"]),
                    burn_epoch_utc=str(raw["burn_epoch_utc"]),
                    status=str(raw["status"]),
                    rejection_reason=_as_nonempty_str(raw.get("rejection_reason")),
                    eip_epoch_utc=_as_nonempty_str(eip_state_data.get("epoch_utc")),
                    eip_reference_frame=_as_nonempty_str(eip_state_data.get("reference_frame")),
                    eip_latitude_deg=_to_float(raw.get("eip_latitude_deg")),
                    eip_longitude_deg=_to_float(raw.get("eip_longitude_deg")),
                    applied_retrograde_delta_v_m_s=_to_float(
                        raw.get("applied_retrograde_delta_v_m_s")
                    ),
                    osculating_perigee_altitude_m=_to_float(
                        raw.get("osculating_perigee_altitude_m")
                    ),
                    geometrically_reachable=bool(raw.get("geometrically_reachable")),
                    entry_committed=bool(raw.get("entry_committed")),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{record.id} contains an invalid opportunity") from exc
    body_id = _as_nonempty_str(values.get("body_id"))
    mode = _as_nonempty_str(values.get("mode"))
    model_version = _as_nonempty_str(values.get("model_version"))
    if body_id is None or mode is None or model_version is None:
        raise ValueError(f"{record.id} lacks required P2 orbit-access fields")
    return MissionOrbitAccessEvidenceResponse(
        result_id=record.id,
        status=record.status,
        body_id=body_id,
        mode=mode,
        model_version=model_version,
        attempted_candidate_count=attempted_candidate_count,
        reachable_opportunity_count=reachable_opportunity_count,
        geometrically_reachable_opportunity_count=geometrically_reachable_opportunity_count,
        rejected_opportunity_count=rejected_opportunity_count,
        opportunities=opportunities,
        limitations=[str(item) for item in values.get("limitations") or []],
        warnings=list(record.warnings),
        input_sha256=_as_nonempty_str(record.provenance.get("input_sha256")),
    )


def _build_burn_execution_evidence(
    record: AnalysisResultRecord,
) -> MissionBurnExecutionEvidenceResponse:
    """Project one native P3 record without recomputing its burn dynamics."""
    values = record.values
    raw_opportunities = values.get("opportunities")
    physical = values.get("physical_allocation")
    contingency = values.get("programme_contingency")
    raw_execution_cases = values.get("execution_cases")
    if not isinstance(raw_opportunities, list):
        raise ValueError(f"{record.id} lacks a finite-burn opportunity population")
    if not isinstance(physical, dict) or not isinstance(contingency, dict) or not isinstance(raw_execution_cases, list):
        raise ValueError(f"{record.id} lacks physical/programme allocation evidence")
    try:
        reachable_count = int(values["reachable_opportunity_count"])
        rejected_count = int(values["rejected_opportunity_count"])
        eligible_count = int(values["eligible_opportunity_count"])
        corridor_eligible_count = int(values["corridor_eligible_opportunity_count"])
        physical_terminal_count = int(values["physical_terminal_opportunity_count"])
        numerical_failure_count = int(values["numerical_failure_opportunity_count"])
        commanded_delta_v_m_s = float(physical["commanded_delta_v_m_s"])
        error_cases = [float(item) for item in physical["delta_v_error_cases_m_s"]]
        duration_fraction_cases = [float(item) for item in physical["burn_duration_fraction_cases"]]
        programme_contingency_delta_v_m_s = float(contingency["delta_v_m_s"])
        programme_contingency_rationale = str(contingency["rationale"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{record.id} lacks valid P3 allocation fields") from exc
    attempted_count = reachable_count + rejected_count
    if len(raw_opportunities) != attempted_count:
        raise ValueError(f"{record.id} finite-burn population does not match authoritative counts")
    if eligible_count + physical_terminal_count + numerical_failure_count != attempted_count:
        raise ValueError(f"{record.id} finite-burn terminal counts do not account for the population")
    if not 0 <= corridor_eligible_count <= eligible_count:
        raise ValueError(f"{record.id} finite-burn corridor-eligible count is invalid")
    execution_cases: list[BurnExecutionCaseResponse] = []
    for raw in raw_execution_cases:
        if not isinstance(raw, dict):
            raise ValueError(f"{record.id} contains a malformed execution case")
        try:
            execution_cases.append(
                BurnExecutionCaseResponse(
                    case_id=str(raw["case_id"]),
                    maturity=str(raw["maturity"]),
                    source=str(raw["source"]),
                    thrust_scale=float(raw["thrust_scale"]),
                    specific_impulse_scale=float(raw["specific_impulse_scale"]),
                    pointing_offset_deg=float(raw["pointing_offset_deg"]),
                    ignition_delay_s=float(raw["ignition_delay_s"]),
                    minimum_burn_duration_s=float(raw["minimum_burn_duration_s"]),
                    pre_burn_position_offset_rtn_m=[float(item) for item in raw["pre_burn_position_offset_rtn_m"]],
                    pre_burn_velocity_offset_rtn_m_s=[float(item) for item in raw["pre_burn_velocity_offset_rtn_m_s"]],
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{record.id} contains an invalid execution case") from exc
    execution_case_ids = {case.case_id for case in execution_cases}
    if not execution_case_ids:
        raise ValueError(f"{record.id} lacks declared execution cases")
    opportunities: list[FiniteBurnOpportunityResponse] = []
    for raw in raw_opportunities:
        if not isinstance(raw, dict):
            raise ValueError(f"{record.id} contains a malformed finite-burn opportunity")
        try:
            opportunities.append(
                FiniteBurnOpportunityResponse(
                    lineage_id=str(raw["lineage_id"]),
                    injection_case_id=str(raw["injection_case_id"]),
                    execution_case_id=str(raw["execution_case_id"]),
                    delta_v_error_m_s=float(raw["delta_v_error_m_s"]),
                    burn_duration_fraction=float(raw["burn_duration_fraction"]),
                    candidate_index=int(raw["candidate_index"]),
                    burn_epoch_utc=str(raw["burn_epoch_utc"]),
                    ignition_epoch_utc=_as_nonempty_str(raw.get("ignition_epoch_utc")),
                    status=str(raw["status"]),
                    rejection_reason=_as_nonempty_str(raw.get("rejection_reason")),
                    burn_duration_s=_to_float(raw.get("burn_duration_s")),
                    propellant_consumed_kg=_to_float(raw.get("propellant_consumed_kg")),
                    delivered_delta_v_m_s=_to_float(raw.get("delivered_delta_v_m_s")),
                    ideal_delta_v_m_s=_to_float(raw.get("ideal_delta_v_m_s")),
                    integrated_delta_v_m_s=_to_float(raw.get("integrated_delta_v_m_s")),
                    gravity_steering_loss_m_s=_to_float(raw.get("gravity_steering_loss_m_s")),
                    eip_latitude_deg=_to_float(raw.get("eip_latitude_deg")),
                    eip_longitude_deg=_to_float(raw.get("eip_longitude_deg")),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{record.id} contains an invalid finite-burn opportunity") from exc
    if any(item.execution_case_id not in execution_case_ids for item in opportunities):
        raise ValueError(f"{record.id} opportunity references an undeclared execution case")
    body_id = _as_nonempty_str(values.get("body_id"))
    mode = _as_nonempty_str(values.get("mode"))
    model_version = _as_nonempty_str(values.get("model_version"))
    if body_id is None or mode is None or model_version is None:
        raise ValueError(f"{record.id} lacks required P3 finite-burn fields")
    return MissionBurnExecutionEvidenceResponse(
        result_id=record.id,
        status=record.status,
        body_id=body_id,
        mode=mode,
        model_version=model_version,
        attempted_candidate_count=attempted_count,
        reachable_opportunity_count=reachable_count,
        rejected_opportunity_count=rejected_count,
        eligible_opportunity_count=eligible_count,
        corridor_eligible_opportunity_count=corridor_eligible_count,
        physical_terminal_opportunity_count=physical_terminal_count,
        numerical_failure_opportunity_count=numerical_failure_count,
        commanded_delta_v_m_s=commanded_delta_v_m_s,
        delta_v_error_cases_m_s=error_cases,
        burn_duration_fraction_cases=duration_fraction_cases,
        programme_contingency_delta_v_m_s=programme_contingency_delta_v_m_s,
        programme_contingency_rationale=programme_contingency_rationale,
        execution_cases=execution_cases,
        opportunity_summary=_burn_opportunity_summary(opportunities, attempted_count),
        reachable_opportunities=[item for item in opportunities if item.status == "reachable"],
        limitations=[str(item) for item in values.get("limitations") or []],
        warnings=list(record.warnings),
        input_sha256=_as_nonempty_str(record.provenance.get("input_sha256")),
    )


def _build_state_vector_targeting_evidence(
    record: AnalysisResultRecord,
) -> MissionStateVectorTargetingEvidenceResponse:
    """Project native F1 evidence without re-running or re-ranking the targeter."""
    try:
        targeting = StateVectorTargetingResult.model_validate(record.values)
    except ValueError as exc:
        raise ValueError(f"{record.id} contains invalid F1 state-vector-targeting evidence") from exc
    selected = targeting.selected_candidate
    return MissionStateVectorTargetingEvidenceResponse(
        result_id=record.id,
        status=record.status,
        body_id=targeting.body_id,
        recovery_site_id=targeting.recovery_site_id,
        mode=targeting.mode,
        model_version=targeting.model_version,
        fidelity_rung=targeting.fidelity_rung,
        state_source_kind=targeting.state_source.kind,
        state_source=targeting.state_source.source,
        target_eip_latitude_deg=targeting.target_eip.latitude_deg,
        target_eip_longitude_deg=targeting.target_eip.longitude_deg,
        attempted_candidate_count=targeting.attempted_candidate_count,
        feasible_candidate_count=targeting.feasible_candidate_count,
        selected_candidate=(
            StateVectorTargetingCandidateResponse(
                burn_epoch_utc=selected.burn_epoch_utc.isoformat(),
                commanded_delta_v_m_s=selected.commanded_delta_v_m_s,
                in_plane_pointing_offset_deg=selected.in_plane_pointing_offset_deg,
                burn_duration_s=selected.burn_duration_s,
                delivered_delta_v_m_s=selected.delivered_delta_v_m_s,
                eip_latitude_deg=selected.eip_latitude_deg,
                eip_longitude_deg=selected.eip_longitude_deg,
                target_miss_m=selected.target_miss_m,
                search_stage=selected.search_stage,
                touchdown_latitude_deg=selected.touchdown_latitude_deg,
                touchdown_longitude_deg=selected.touchdown_longitude_deg,
                touchdown_target_miss_m=selected.touchdown_target_miss_m,
                touchdown_inside_permitted_area=selected.touchdown_inside_permitted_area,
                touchdown_exclusion_violated=selected.touchdown_exclusion_violated,
            )
            if selected is not None
            else None
        ),
        sensitivities=[
            StateVectorTargetingSensitivityResponse(
                component=sensitivity.component,
                standard_deviation=sensitivity.standard_deviation,
                unit=sensitivity.unit,
                negative_one_sigma_target_miss_m=sensitivity.negative_one_sigma_target_miss_m,
                positive_one_sigma_target_miss_m=sensitivity.positive_one_sigma_target_miss_m,
            )
            for sensitivity in targeting.sensitivities
        ],
        limitations=list(targeting.limitations),
        warnings=list(record.warnings),
        input_sha256=_as_nonempty_str(record.provenance.get("input_sha256")),
    )


def _build_control_allocation_evidence(
    record: AnalysisResultRecord,
) -> MissionControlAllocationEvidenceResponse:
    """Project stored F1-R allocation evidence without any client-side physics."""
    try:
        allocation = ControlAllocationResult.model_validate(record.values)
    except ValueError as exc:
        raise ValueError(f"{record.id} contains invalid F1-R control-allocation evidence") from exc
    verifier = allocation.verifier
    selected = allocation.selected_candidate
    return MissionControlAllocationEvidenceResponse(
        result_id=record.id,
        status=record.status,
        body_id=allocation.body_id,
        recovery_site_id=allocation.recovery_site_id,
        mode=allocation.mode,
        model_version=allocation.model_version,
        fidelity_rung=allocation.fidelity_rung,
        allocation_status=allocation.status,
        state_source_kind=allocation.state_source.kind,
        covariance_partition_mode=allocation.covariance_partition.mode,
        covariance_partition_source=allocation.covariance_partition.source,
        confidence_sigma=allocation.confidence_sigma,
        selected_burn_epoch_utc=selected.burn_epoch_utc.isoformat() if selected is not None else None,
        selected_touchdown_target_miss_m=(
            verifier.cases[0].touchdown_target_miss_m
            if verifier is not None and verifier.cases
            else None
        ),
        terms=[ControlAllocationTermResponse(**term.model_dump()) for term in allocation.terms],
        required_capability_delta_v_m_s=allocation.required_capability_delta_v_m_s,
        usable_capability_delta_v_m_s=allocation.usable_capability_delta_v_m_s,
        capability_margin_delta_v_m_s=allocation.capability_margin_delta_v_m_s,
        capability_status=allocation.capability_status,
        verifier_status=verifier.status if verifier is not None else None,
        verifier_cases=[ControlAllocationVerifierCaseResponse(**case.model_dump()) for case in verifier.cases]
        if verifier is not None
        else [],
        verifier_attempted_case_count=verifier.attempted_case_count if verifier is not None else None,
        verifier_inside_permitted_area_count=verifier.inside_permitted_area_count if verifier is not None else None,
        verifier_outside_permitted_area_count=verifier.outside_permitted_area_count if verifier is not None else None,
        verifier_touchdown_target_miss_min_m=verifier.touchdown_target_miss_min_m if verifier is not None else None,
        verifier_touchdown_boundary_margin_min_m=(
            verifier.touchdown_boundary_margin_min_m if verifier is not None else None
        ),
        verifier_governing_case_id=verifier.governing_case_id if verifier is not None else None,
        limitations=list(allocation.limitations),
        warnings=list(record.warnings),
        input_sha256=_as_nonempty_str(record.provenance.get("input_sha256")),
    )


def _build_insertion_acceptance_evidence(
    record: AnalysisResultRecord,
) -> MissionInsertionAcceptanceEvidenceResponse:
    """Project a native Q1 grid without re-running the P3 screen in the API."""
    try:
        grid = InsertionAcceptanceGrid.model_validate(record.values)
    except ValueError as exc:
        raise ValueError(f"{record.id} contains invalid insertion-acceptance evidence") from exc
    return MissionInsertionAcceptanceEvidenceResponse(
        result_id=record.id,
        status=record.status,
        body_id=grid.body_id,
        recovery_site_id=grid.recovery_site_id,
        model_version=grid.model_version,
        launch_envelope=grid.launch_envelope.model_dump(mode="json"),
        cells=[cell.model_dump(mode="json") for cell in grid.cells],
        reachable_cell_count=grid.reachable_cell_count,
        whole_envelope_disqualified=grid.whole_envelope_disqualified,
        limitations=list(grid.limitations),
        warnings=list(record.warnings),
        input_sha256=_as_nonempty_str(record.provenance.get("input_sha256")),
    )


def _build_geographic_entry_evidence(
    record: AnalysisResultRecord,
    interface_record: AnalysisResultRecord,
) -> MissionGeographicEntryEvidenceResponse:
    """Project P4 records after validating body, lineage and exhaustive accounting."""
    try:
        population = GeographicEntryPopulation.model_validate(record.values)
    except ValueError as exc:
        raise ValueError(f"{record.id} contains invalid geographic-entry evidence") from exc
    interface_body_id = _as_nonempty_str(interface_record.values.get("body_id"))
    accepted_eip_count = interface_record.values.get("accepted_eip_count")
    raw_eip_states = interface_record.values.get("eip_states")
    if interface_body_id != population.body_id:
        raise ValueError(f"{record.id} does not match its entry-interface body")
    if not isinstance(raw_eip_states, list):
        raise ValueError(f"{interface_record.id} lacks its EIP lineage population")
    if not isinstance(accepted_eip_count, int) or isinstance(accepted_eip_count, bool):
        raise ValueError(f"{interface_record.id} lacks a valid accepted EIP count")
    if accepted_eip_count != population.attempted_sample_count:
        raise ValueError(f"{record.id} population does not match its entry-interface count")
    interface_lineage = {
        str(item.get("lineage_id"))
        for item in raw_eip_states
        if isinstance(item, dict) and item.get("lineage_id") is not None
    }
    sample_lineage = {sample.lineage_id for sample in population.samples}
    if interface_lineage != sample_lineage:
        raise ValueError(f"{record.id} lineage does not match its entry-interface record")
    return MissionGeographicEntryEvidenceResponse(
        result_id=record.id,
        entry_interface_result_id=interface_record.id,
        status=record.status,
        body_id=population.body_id,
        mode=population.mode,
        model_version=population.model_version,
        reference_frame=population.reference_frame,
        attempted_sample_count=population.attempted_sample_count,
        surface_intercept_count=population.surface_intercept_count,
        skip_out_count=population.skip_out_count,
        duration_limit_exceeded_count=population.duration_limit_exceeded_count,
        stability_rejection_count=population.stability_rejection_count,
        solver_failure_count=population.solver_failure_count,
        representative_lineage_id=population.representative_lineage_id,
        vehicle_maturity=population.vehicle.maturity,
        vehicle_source=population.vehicle.source,
        atmosphere_model=population.environment.atmosphere_model,
        environment_maturity=population.environment.maturity,
        environment_source=population.environment.source,
        eip_corridor_intercept_comparison=(
            GeographicEntryCorridorComparisonResponse(
                eip_corridor_minimum_latitude_deg=(
                    population.eip_corridor_intercept_comparison.eip_corridor.minimum_latitude_deg
                ),
                eip_corridor_maximum_latitude_deg=(
                    population.eip_corridor_intercept_comparison.eip_corridor.maximum_latitude_deg
                ),
                eip_corridor_central_longitude_deg=(
                    population.eip_corridor_intercept_comparison.eip_corridor.central_longitude_deg
                ),
                eip_corridor_longitude_half_width_deg=(
                    population.eip_corridor_intercept_comparison.eip_corridor.longitude_half_width_deg
                ),
                surface_intercept_count=(population.eip_corridor_intercept_comparison.surface_intercept_count),
                surface_intercept_inside_eip_corridor_count=(
                    population.eip_corridor_intercept_comparison.surface_intercept_inside_eip_corridor_count
                ),
                surface_intercept_downrange_min_m=(
                    population.eip_corridor_intercept_comparison.surface_intercept_downrange_min_m
                ),
                surface_intercept_downrange_max_m=(
                    population.eip_corridor_intercept_comparison.surface_intercept_downrange_max_m
                ),
                surface_intercept_latitude_min_deg=(
                    population.eip_corridor_intercept_comparison.surface_intercept_latitude_min_deg
                ),
                surface_intercept_latitude_max_deg=(
                    population.eip_corridor_intercept_comparison.surface_intercept_latitude_max_deg
                ),
                surface_intercept_longitude_min_deg=(
                    population.eip_corridor_intercept_comparison.surface_intercept_longitude_min_deg
                ),
                surface_intercept_longitude_max_deg=(
                    population.eip_corridor_intercept_comparison.surface_intercept_longitude_max_deg
                ),
            )
            if population.eip_corridor_intercept_comparison is not None
            else None
        ),
        samples=[
            GeographicEntrySampleResponse.model_validate(sample.model_dump(mode="json", exclude={"trace"}))
            for sample in population.samples
        ],
        limitations=list(population.limitations),
        warnings=list(record.warnings),
        input_sha256=_as_nonempty_str(record.provenance.get("input_sha256")),
        frame_transform=_as_nonempty_str(interface_record.provenance.get("frame_transform")),
        longitudinal_comparison=_as_nonempty_str(record.provenance.get("longitudinal_comparison")),
    )


def _build_geographic_descent_evidence(
    record: AnalysisResultRecord,
    entry_record: AnalysisResultRecord,
    burn_record: AnalysisResultRecord,
) -> MissionGeographicDescentEvidenceResponse:
    """Project P5 records after validating their upstream entry population lineage."""
    try:
        population = GeographicDescentPopulation.model_validate(record.values)
        entry_population = GeographicEntryPopulation.model_validate(entry_record.values)
        burn_values = dict(burn_record.values)
        burn_values.pop("screening_input", None)
        burn_population = FiniteBurnAccessMap.model_validate(burn_values)
    except ValueError as exc:
        raise ValueError(f"{record.id} contains invalid geographic-descent evidence") from exc
    if population.body_id != entry_population.body_id:
        raise ValueError(f"{record.id} does not match its geographic-entry body")
    if population.body_id != burn_population.body_id:
        raise ValueError(f"{record.id} does not match its finite-burn body")
    if {sample.lineage_id for sample in population.samples} != {
        sample.lineage_id for sample in entry_population.samples
    }:
        raise ValueError(f"{record.id} lineage does not match its geographic-entry record")
    bearing_median_deg, downrange_min_m, downrange_max_m = _descent_track_characterisation(
        population,
        entry_population,
    )
    corridor_overlaps_declared = _recovery_corridor_overlaps_declared(
        population,
        entry_population,
    )
    touchdown_count = (
        population.touchdown_inside_permitted_area_count
        + population.touchdown_outside_permitted_area_count
        + population.recovery_geometry_open_count
    )
    contained_count = (
        None
        if population.recovery_area.status == "open"
        else population.touchdown_inside_permitted_area_count
    )
    return MissionGeographicDescentEvidenceResponse(
        result_id=record.id,
        entry_descent_result_id=entry_record.id,
        status=record.status,
        body_id=population.body_id,
        mode=population.mode,
        model_version=population.model_version,
        attempted_sample_count=population.attempted_sample_count,
        touchdown_inside_permitted_area_count=population.touchdown_inside_permitted_area_count,
        touchdown_outside_permitted_area_count=population.touchdown_outside_permitted_area_count,
        recovery_geometry_open_count=population.recovery_geometry_open_count,
        deployment_envelope_missed_count=population.deployment_envelope_missed_count,
        entry_terminal_non_surface_count=population.entry_terminal_non_surface_count,
        solver_failure_count=population.solver_failure_count,
        recovery_area_id=population.recovery_area.area_id,
        recovery_area_status=population.recovery_area.status,
        recovery_linked_eip_envelope_status=population.recovery_linked_eip_envelope.status,
        recovery_area=RecoveryAreaResponse(
            area_id=population.recovery_area.area_id,
            status=population.recovery_area.status,
            permitted_polygon=[
                GeographicVertexResponse.model_validate(vertex.model_dump())
                for vertex in population.recovery_area.permitted_polygon
            ],
            exclusion_polygons=[
                [GeographicVertexResponse.model_validate(vertex.model_dump()) for vertex in polygon]
                for polygon in population.recovery_area.exclusion_polygons
            ],
            target=(
                GeographicVertexResponse.model_validate(population.recovery_area.target.model_dump())
                if population.recovery_area.target is not None
                else None
            ),
            authority=population.recovery_area.authority,
            source=population.recovery_area.source,
            limitations=list(population.recovery_area.limitations),
        ),
        recovery_linked_eip_envelope=RecoveryLinkedEipEnvelopeResponse(
            status=population.recovery_linked_eip_envelope.status,
            vertices=[
                GeographicVertexResponse.model_validate(vertex.model_dump())
                for vertex in population.recovery_linked_eip_envelope.vertices
            ],
            source_recovery_area_id=population.recovery_linked_eip_envelope.source_recovery_area_id,
            limitations=list(population.recovery_linked_eip_envelope.limitations),
        ),
        recovery_corridor_overlaps_declared=corridor_overlaps_declared,
        funnel=RecoveryFunnelResponse(
            attempted_candidate_count=len(burn_population.opportunities),
            reachable_opportunity_count=burn_population.reachable_opportunity_count,
            corridor_attrition_count=(
                len(burn_population.opportunities)
                - burn_population.reachable_opportunity_count
            ),
            surface_intercept_count=entry_population.surface_intercept_count,
            surface_attrition_count=(
                burn_population.reachable_opportunity_count
                - entry_population.surface_intercept_count
            ),
            touchdown_count=touchdown_count,
            touchdown_attrition_count=entry_population.surface_intercept_count - touchdown_count,
            touchdown_inside_permitted_area_count=contained_count,
            containment_attrition_count=(
                touchdown_count - contained_count if contained_count is not None else None
            ),
        ),
        representative_lineage_id=population.representative_lineage_id,
        track_bearing_median_deg=bearing_median_deg,
        downrange_min_m=downrange_min_m,
        downrange_max_m=downrange_max_m,
        samples=[
            GeographicDescentSampleResponse.model_validate(sample.model_dump(mode="json"))
            for sample in population.samples
        ],
        caveats=_geographic_descent_caveats(population, corridor_overlaps_declared),
        limitations=list(population.limitations),
        warnings=list(record.warnings),
        input_sha256=_as_nonempty_str(record.provenance.get("input_sha256")),
    )


def _build_coupled_dispersion_evidence(
    record: AnalysisResultRecord,
    burn_record: AnalysisResultRecord,
    entry_record: AnalysisResultRecord,
    descent_record: AnalysisResultRecord,
) -> MissionCoupledDispersionEvidenceResponse:
    """Project P6 evidence after proving its retained lineage against all legs."""
    try:
        population = CoupledDispersionPopulation.model_validate(record.values)
        burn_values = dict(burn_record.values)
        burn_values.pop("screening_input", None)
        burn_population = FiniteBurnAccessMap.model_validate(burn_values)
        entry_population = GeographicEntryPopulation.model_validate(entry_record.values)
        descent_population = GeographicDescentPopulation.model_validate(descent_record.values)
    except ValueError as exc:
        raise ValueError(f"{record.id} contains invalid coupled-dispersion evidence") from exc
    if len({population.body_id, burn_population.body_id, entry_population.body_id, descent_population.body_id}) != 1:
        raise ValueError(f"{record.id} does not retain a single body lineage")
    burn_lineage = {sample.lineage_id for sample in burn_population.opportunities}
    if any(sample.parent_lineage_id not in burn_lineage for sample in population.samples):
        raise ValueError(f"{record.id} contains a P6 parent lineage absent from the burn record")
    return MissionCoupledDispersionEvidenceResponse(
        result_id=record.id,
        status=record.status,
        body_id=population.body_id,
        mode=population.mode,
        model_version=population.model_version,
        attempted_sample_count=population.attempted_sample_count,
        parent_population_count=population.parent_population_count,
        opportunity_count=population.opportunity_count,
        terminal_outcome_counts=population.terminal_outcome_counts,
        opportunity_estimator_basis=population.opportunity_estimator_basis,
        opportunity_interval=CoupledDispersionIntervalResponse.model_validate(
            population.opportunity_interval.model_dump(mode="json")
        ),
        containment_interval=(
            CoupledDispersionIntervalResponse.model_validate(population.containment_interval.model_dump(mode="json"))
            if population.containment_interval is not None
            else None
        ),
        containment_status=population.containment_status,
        convergence_met=population.convergence_met,
        convergence_batches=list(population.convergence_batches),
        sample_seed=population.sampling_plan.seed,
        correlation_variable_order=list(population.sampling_plan.variable_order),
        error_budget=[
            CoupledDispersionErrorBudgetResponse.model_validate(item.model_dump(mode="json"))
            for item in population.error_budget
        ],
        detailed_sample_sha256=population.detailed_sample_sha256,
        samples=[
            CoupledDispersionSampleResponse(
                sample_id=sample.sample_id,
                parent_lineage_id=sample.parent_lineage_id,
                terminal_outcome=sample.terminal_outcome,
                eip_latitude_deg=sample.eip_latitude_deg,
                eip_longitude_deg=sample.eip_longitude_deg,
                touchdown_latitude_deg=sample.touchdown_latitude_deg,
                touchdown_longitude_deg=sample.touchdown_longitude_deg,
                touchdown_speed_m_s=sample.touchdown_speed_m_s,
                footprint_offset_north_m=sample.footprint_offset_north_m,
                footprint_offset_east_m=sample.footprint_offset_east_m,
            )
            for sample in population.samples
        ],
        caveats=_coupled_dispersion_caveats(population),
        limitations=list(population.limitations),
        warnings=list(record.warnings),
        input_sha256=_as_nonempty_str(record.provenance.get("input_sha256")),
    )


def _burn_opportunity_summary(
    opportunities: list[FiniteBurnOpportunityResponse],
    attempted_count: int,
) -> list[BurnOpportunityOutcomeSummaryRow]:
    """Aggregate the attempted P3 population by declared case and terminal outcome.

    Every attempted candidate is counted exactly once, so the rows still reconcile
    against `attempted_candidate_count`. This is the projection that replaced
    forwarding all 10,440 opportunities to the browser.
    """
    grouped: Counter[tuple[str, str, str, str | None]] = Counter(
        (item.injection_case_id, item.execution_case_id, item.status, item.rejection_reason)
        for item in opportunities
    )
    denominator = attempted_count or 1
    return [
        BurnOpportunityOutcomeSummaryRow(
            injection_case_id=injection_case_id,
            execution_case_id=execution_case_id,
            status=status,
            rejection_reason=rejection_reason,
            count=count,
            share_of_attempted=count / denominator,
        )
        for (injection_case_id, execution_case_id, status, rejection_reason), count in sorted(
            grouped.items(), key=lambda entry: (-entry[1], entry[0])
        )
    ]


def _format_percent(fraction: float) -> str:
    """Render a fraction as a percentage, dropping a trailing `.0`.

    Caveat statements quote percentages that are computed from the record, never
    written into the text, so the formatting lives here rather than in a client.
    """
    percent = fraction * 100.0
    return f"{percent:.0f}%" if math.isclose(percent, round(percent), abs_tol=0.05) else f"{percent:.1f}%"


def _caveat(
    severity: Literal["info", "caution"],
    statement: str,
    basis_fields: tuple[str, ...],
) -> EvidenceCaveatResponse:
    """Validate one caveat against the schema contract before projecting it."""
    return EvidenceCaveatResponse.model_validate(
        EvidenceCaveat(severity=severity, statement=statement, basis_fields=basis_fields).model_dump(mode="json")
    )


_DEPLOYMENT_GATES: tuple[tuple[str, str, str, str, str], ...] = (
    ("altitude", "deployment_altitude_m", "minimum_altitude_m", "maximum_altitude_m", "m"),
    ("Mach", "deployment_mach", "minimum_mach", "maximum_mach", ""),
    (
        "dynamic pressure",
        "deployment_dynamic_pressure_pa",
        "minimum_dynamic_pressure_pa",
        "maximum_dynamic_pressure_pa",
        "Pa",
    ),
)
_DEPLOYMENT_SLACK_THRESHOLD = 0.5


def _deployment_gate_reach(
    population: GeographicDescentPopulation,
) -> list[tuple[str, float]]:
    """Measure how far into each declared deployment window the population reaches.

    Reach is `(observed max - declared min) / declared span`: how far into each
    declared window the accepted deployment points actually fell.

    This is an observation about the *accepted* points only. It cannot identify
    the binding gate: deployment fires on the first trace point satisfying all
    three conditions, the lower bounds are not tested here, and the P5 record
    retains no rejected preceding point that would show which condition held
    deployment off. Callers must not infer causation from it.
    """
    envelope = population.descent_system.deployment_envelope
    reach: list[tuple[str, float]] = []
    for label, sample_field, minimum_field, maximum_field, _unit in _DEPLOYMENT_GATES:
        observed = [
            value
            for value in (getattr(sample, sample_field) for sample in population.samples)
            if value is not None
        ]
        minimum = float(getattr(envelope, minimum_field))
        maximum = float(getattr(envelope, maximum_field))
        span = maximum - minimum
        if not observed or span <= 0.0:
            continue
        reach.append((label, min(max((max(observed) - minimum) / span, 0.0), 1.0)))
    return reach


def _normalise_bearing_deg(value: float) -> float:
    """Fold a bearing into [0, 360).

    `%` alone is not enough: a value infinitesimally below zero rounds to exactly
    360.0 in floating point, which would report due north as 360°.
    """
    folded = value % 360.0
    return 0.0 if folded >= 360.0 else folded


def _initial_bearing_deg(
    *,
    from_latitude_deg: float,
    from_longitude_deg: float,
    to_latitude_deg: float,
    to_longitude_deg: float,
) -> float:
    """Spherical great-circle initial bearing, degrees clockwise from north.

    This is radius-independent but *not* figure-independent, and an earlier
    version of this docstring conflated the two. A geodesic azimuth on the
    WGS-84 ellipsoid between the same two geodetic coordinates differs from a
    spherical great-circle azimuth, so choosing the sphere is a convention.

    The convention is chosen to match the kernel, which derives the paired
    downrange as a central angle on a sphere of radius
    `environment.earth_semi_major_axis_m` (6,378,137 m). Both track quantities on
    the P5 response therefore share one stated convention rather than mixing a
    spherical distance with an implicitly ellipsoidal bearing.
    """
    lat_from = math.radians(from_latitude_deg)
    lat_to = math.radians(to_latitude_deg)
    delta_lon = math.radians(to_longitude_deg - from_longitude_deg)
    bearing = math.atan2(
        math.sin(delta_lon) * math.cos(lat_to),
        math.cos(lat_from) * math.sin(lat_to) - math.sin(lat_from) * math.cos(lat_to) * math.cos(delta_lon),
    )
    return _normalise_bearing_deg(math.degrees(bearing))


def _circular_median_deg(bearings_deg: list[float]) -> float:
    """Median bearing, taken about the mean direction so it survives the wrap.

    A plain median over degrees is wrong for any track straddling north: 359° and
    1° average to 180°, the reciprocal of the truth. Offsets are measured from the
    circular mean and folded into (-180, 180] before the median is taken.
    """
    mean_direction = math.atan2(
        sum(math.sin(math.radians(value)) for value in bearings_deg) / len(bearings_deg),
        sum(math.cos(math.radians(value)) for value in bearings_deg) / len(bearings_deg),
    )
    mean_deg = math.degrees(mean_direction)
    offsets = sorted((value - mean_deg + 180.0) % 360.0 - 180.0 for value in bearings_deg)
    middle = len(offsets) // 2
    median_offset = (
        offsets[middle] if len(offsets) % 2 == 1 else (offsets[middle - 1] + offsets[middle]) / 2.0
    )
    return _normalise_bearing_deg(mean_deg + median_offset)


def _descent_track_characterisation(
    population: GeographicDescentPopulation,
    entry_population: GeographicEntryPopulation,
) -> tuple[float | None, float | None, float | None]:
    """Characterise the entry track that produced this touchdown population.

    Returns `(bearing_median_deg, downrange_min_m, downrange_max_m)`, each `None`
    when the upstream record does not carry the geometry to support it. This is a
    projection: downrange is the kernel's own per-sample value, never recomputed,
    so the figure on the page is the figure in the evidence.

    Both quantities are on one explicit convention -- a sphere of radius equal to
    the WGS-84 semi-major axis, as the kernel's entry integration uses. Neither is
    an ellipsoidal geodesic, and they must not be described as figure-independent.

    Restricted to lineages that actually reached the surface in P5, so a P5 field
    describes the P5 population rather than silently reporting the wider P4 one.
    """
    touchdowns = {
        sample.lineage_id: sample
        for sample in population.samples
        if sample.touchdown_latitude_deg is not None and sample.touchdown_longitude_deg is not None
    }
    if not touchdowns:
        return None, None, None

    downranges: list[float] = []
    bearings: list[float] = []
    for entry_sample in entry_population.samples:
        touchdown = touchdowns.get(entry_sample.lineage_id)
        if touchdown is None:
            continue
        if entry_sample.downrange_m is not None:
            downranges.append(entry_sample.downrange_m)
        eip = entry_sample.trace[0] if entry_sample.trace else None
        if eip is not None:
            bearings.append(
                _initial_bearing_deg(
                    from_latitude_deg=eip.latitude_deg,
                    from_longitude_deg=eip.longitude_deg,
                    to_latitude_deg=touchdown.touchdown_latitude_deg,  # type: ignore[arg-type]
                    to_longitude_deg=touchdown.touchdown_longitude_deg,  # type: ignore[arg-type]
                )
            )

    return (
        _circular_median_deg(bearings) if bearings else None,
        min(downranges) if downranges else None,
        max(downranges) if downranges else None,
    )


def _recovery_corridor_overlaps_declared(
    population: GeographicDescentPopulation,
    entry_population: GeographicEntryPopulation,
) -> bool | None:
    """Compare the derived recovery EIP envelope with the declared P3 corridor.

    This is a server projection of two stored record products, not a UI-side
    geographical conclusion. The present recovery packages and P3 corridor use
    ordinary non-dateline rectangles; return ``None`` whenever either product
    is absent instead of inventing a verdict.
    """
    envelope = population.recovery_linked_eip_envelope
    comparison = entry_population.eip_corridor_intercept_comparison
    if envelope.status != "derived" or len(envelope.vertices) < 3 or comparison is None:
        return None
    vertices = envelope.vertices
    required_min_latitude = min(vertex.latitude_deg for vertex in vertices)
    required_max_latitude = max(vertex.latitude_deg for vertex in vertices)
    required_min_longitude = min(vertex.longitude_deg for vertex in vertices)
    required_max_longitude = max(vertex.longitude_deg for vertex in vertices)
    declared = comparison.eip_corridor
    declared_min_longitude = declared.central_longitude_deg - declared.longitude_half_width_deg
    declared_max_longitude = declared.central_longitude_deg + declared.longitude_half_width_deg
    return not (
        required_max_latitude < declared.minimum_latitude_deg
        or required_min_latitude > declared.maximum_latitude_deg
        or required_max_longitude < declared_min_longitude
        or required_min_longitude > declared_max_longitude
    )


def _geographic_descent_caveats(
    population: GeographicDescentPopulation,
    corridor_overlaps_declared: bool | None = None,
) -> list[EvidenceCaveatResponse]:
    """Derive the P5 reading caveats from the descent record.

    Every rule is conditional on a measured value and silent when that condition
    clears; see `tests/platform/test_oed_evidence_caveats.py`, which pairs a
    firing case with a silence case for each.
    """
    caveats: list[EvidenceCaveatResponse] = []

    if population.recovery_area.status == "synthetic_test":
        caveats.append(
            _caveat(
                "caution",
                (
                    f"Recovery geometry {population.recovery_area.area_id} is synthetic test data: it is not "
                    "surveyed or authority-reviewed and cannot be treated as a recovery-range approval."
                ),
                ("recovery_area.area_id", "recovery_area.status", "recovery_area.source"),
            )
        )

    if corridor_overlaps_declared is False:
        caveats.append(
            _caveat(
                "caution",
                (
                    "The recovery-linked required EIP envelope does not overlap the declared P3 entry corridor; "
                    "the contradiction is retained rather than reconciled."
                ),
                (
                    "recovery_linked_eip_envelope.vertices",
                    "eip_corridor_intercept_comparison.eip_corridor",
                ),
            )
        )

    if (
        population.recovery_area.status != "open"
        and population.touchdown_inside_permitted_area_count == 0
    ):
        caveats.append(
            _caveat(
                "caution",
                (
                    "No propagated P5 lineage landed inside the declared permitted recovery area."
                ),
                (
                    "recovery_area.permitted_polygon",
                    "touchdown_inside_permitted_area_count",
                ),
            )
        )

    if population.recovery_linked_eip_envelope.status.startswith("blocked_"):
        caveats.append(
            _caveat(
                "caution",
                (
                    f"Containment is blocked: recovery geometry {population.recovery_area.area_id} is declared "
                    f"{population.recovery_area.status.upper()}, so it carries no permitted polygon, exclusion "
                    "zone, target or authority. Touchdown locations are propagated, but neither containment nor "
                    "a recovery-linked EIP envelope can be derived from geometry that does not exist. To close "
                    "this, supply a source-controlled recovery package."
                ),
                ("recovery_area.area_id", "recovery_area.status", "recovery_linked_eip_envelope.status"),
            )
        )

    reach = _deployment_gate_reach(population)
    slack = [entry for entry in reach if entry[1] < _DEPLOYMENT_SLACK_THRESHOLD]
    if len(reach) >= 2 and len(slack) >= 2:
        highest_label, highest_reach = max(reach, key=lambda entry: entry[1])
        unused = ", ".join(
            f"{label} reaches {_format_percent(value)}" for label, value in reach if label != highest_label
        )
        caveats.append(
            _caveat(
                "info",
                (
                    f"The declared deployment windows are unevenly exercised: at deployment the "
                    f"{highest_label} gate sits at {_format_percent(highest_reach)} of its window, while "
                    f"{unused}. This measures where the accepted deployment points fell, and does not "
                    "establish which gate bound deployment: the lower bounds are not tested here, and the "
                    "record retains no rejected preceding trace point that would show what held deployment off."
                ),
                (
                    "descent_system.deployment_envelope",
                    "samples[].deployment_altitude_m",
                    "samples[].deployment_mach",
                    "samples[].deployment_dynamic_pressure_pa",
                ),
            )
        )

    drifts = [
        (sample.wind_drift_north_m, sample.wind_drift_east_m)
        for sample in population.samples
        if sample.wind_drift_north_m is not None and sample.wind_drift_east_m is not None
    ]
    # The P5 record carries `wind_mode` only as request prose, so the calm-wind
    # condition is read from the drift the descent actually recorded. That is the
    # claim the statement makes, and `GeographicDescentRequest` guarantees the two
    # agree: calm mode requires zero-valued wind layers.
    if drifts and all(north == 0.0 and east == 0.0 for north, east in drifts):
        caveats.append(
            _caveat(
                "info",
                (
                    f"Wind is calm: all {len(drifts)} lineages that reached the surface recorded exactly zero "
                    "north and east drift, so touchdown equals deployment position and the footprint carries "
                    "no descent dispersion."
                ),
                ("samples[].wind_drift_north_m", "samples[].wind_drift_east_m"),
            )
        )

    return caveats


def _coupled_dispersion_caveats(
    population: CoupledDispersionPopulation,
) -> list[EvidenceCaveatResponse]:
    """Derive the P6 reading caveats from the coupled-dispersion record."""
    caveats: list[EvidenceCaveatResponse] = []

    # Two separate facts, deliberately not one rule. The conditional denominator is
    # material at *any* rate: P6 re-propagates every draw, so a value below the
    # ceiling is a real completion rate that is still conditional on a reachable
    # parent. An earlier version gated this on the ceiling to manufacture a silence
    # condition, which dropped the warning exactly where it was least obvious.
    if population.opportunity_estimator_basis == "conditional_on_reachable_parent":
        caveats.append(
            _caveat(
                "caution",
                (
                    f"The opportunity rate of {population.opportunity_count}/"
                    f"{population.attempted_sample_count} is conditional: parents are drawn only from the "
                    "declared reachable P3 population, so this estimator cannot measure reachability. Read "
                    "it as a completion rate for draws that already had a reachable parent, not a mission "
                    "opportunity rate."
                ),
                ("opportunity_estimator_basis", "opportunity_count", "attempted_sample_count"),
            )
        )

    # Saturation is a separate, genuinely conditional observation, and it is *not*
    # automatic: every draw is re-propagated, so reaching the ceiling is a result.
    if population.opportunity_count == population.attempted_sample_count:
        caveats.append(
            _caveat(
                "caution",
                (
                    f"All {population.attempted_sample_count} draws completed the chain, so this estimator "
                    "sits at its ceiling with no remaining headroom. At this value it cannot discriminate "
                    "degrees of robustness, and the interval is bounded above by the denominator."
                ),
                ("opportunity_count", "attempted_sample_count"),
            )
        )

    # The declared physical inputs are exactly the budget rows carrying a declared
    # standard deviation; the parent-selection and residual terms carry none.
    declared_share = sum(
        item.variance_fraction for item in population.error_budget if item.standard_deviation is not None
    )
    if population.error_budget and declared_share < 0.5:
        caveats.append(
            _caveat(
                "caution",
                (
                    f"The declared physical inputs explain {_format_percent(declared_share)} of footprint "
                    f"variance; the remaining {_format_percent(1.0 - declared_share)} is parent/opportunity "
                    "selection and unexplained residual. Read the ranking as indicative, not as an apportioned "
                    "error budget."
                ),
                ("error_budget[].standard_deviation", "error_budget[].variance_fraction"),
            )
        )

    batches = population.convergence_batches
    if population.convergence_met and len(batches) >= 2 and len(set(batches)) == 1:
        caveats.append(
            _caveat(
                "caution",
                (
                    f"Convergence is reported met, but all {len(batches)} batch estimates are identical at "
                    f"{_format_percent(batches[0])}. The half-width is flat because the estimator returned the "
                    "same value in every batch, so the convergence metric is uninformative here rather than "
                    "evidence that sampling converged."
                ),
                ("convergence_met", "convergence_batches"),
            )
        )

    if population.containment_status.startswith("blocked_"):
        caveats.append(
            _caveat(
                "caution",
                (
                    f"Containment is blocked ({population.containment_status}), so no containment interval is "
                    f"published. All {population.attempted_sample_count} draws are accounted for by terminal "
                    "outcome, but none is classified against a permitted landing area."
                ),
                ("containment_status", "containment_interval"),
            )
        )

    return caveats


def _build_legacy_mission_closure_evidence(
    *,
    store: ResultStore,
    mission: dict[str, Any],
    requested_concept: str | None,
    uq_mode: str,
    legacy_adapter_id: str,
) -> MissionClosureEvidenceResponse:
    if legacy_adapter_id not in {"mission_closure_v1", "controlled_return_v1"}:
        raise ValueError(
            f"unsupported Mission Closure legacy adapter: {legacy_adapter_id}"
        )
    run_metadata = store.run_metadata or {}
    has_external_platform = _has_external_platform_control(run_metadata)
    selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
    selected_concept = _resolve_concept_from_mission(
        mission=mission,
        selected_architecture=selected_architecture,
        selected_concept=str(run_metadata.get("selected_concept") or ""),
        requested_concept=requested_concept,
    )
    mission_entry = _find_mission_entry(mission, selected_architecture, selected_concept) or {}
    records = {record.id: record for record in store.records}
    deorbit = records.get("mission.deorbit_disposal")
    lifetime = records.get("mission.orbital_lifetime")
    debris = records.get("regulatory.debris_lifetime")
    visibility = records.get("mission.visibility_contact_windows")
    dispersion = records.get("safety.reentry_dispersion")
    recovery_targeting_record = records.get("mission.recovery_targeting")
    guidance_targeting_record = records.get("safety.return_vehicle_guidance_targeting")
    recovery_targeting = _build_recovery_targeting_evidence(recovery_targeting_record)
    separation = records.get("scenario.bus_capsule_return.dimensioned_separation")
    reuse_screening = records.get("scenario.integrated_return_vehicle.reuse_screening")

    deorbit_values = deorbit.values if deorbit is not None else {}
    lifetime_values = lifetime.values if lifetime is not None else {}
    debris_values = debris.values if debris is not None else {}
    answer_strip = mission_entry.get("answer_strip")
    answer_strip = answer_strip if isinstance(answer_strip, dict) else {}

    delta_v_ms = (
        _to_float(deorbit_values.get("delta_v_total_ms"))
        or _to_float(deorbit_values.get("dv_total_ms"))
        or _to_float(deorbit_values.get("dv_total"))
    )
    delta_v_per_maneuver_ms = _to_float(deorbit_values.get("delta_v_per_maneuver_ms"))
    propellant_mass_kg = _to_float(deorbit_values.get("propellant_mass_kg"))
    thrust_per_maneuver_mn = _to_float(deorbit_values.get("thrust_per_maneuver_mN"))
    total_impulse_ns = _to_float(deorbit_values.get("total_impulse_Ns"))
    lifetime_min = _to_float(lifetime_values.get("lifetime_solar_min_yr") or lifetime_values.get("lifetime_min_yr"))
    lifetime_max = _to_float(lifetime_values.get("lifetime_solar_max_yr") or lifetime_values.get("lifetime_max_yr"))
    debris_margin = _to_float(debris_values.get("margin_yr"))
    debris_threshold = _to_float(debris_values.get("threshold_yr"))
    trajectory_mode = _trajectory_evidence_mode(records)
    disposal_owner = str(
        answer_strip.get("deorbit_authority")
        or (((mission_entry.get("arch_evidence") or {}).get("deorbit_executor") or {}).get("owner"))
        or "Owner not stated"
    )
    handoff_ready = visibility is not None and debris is not None and dispersion is not None
    orbit_context = _resolve_orbit_access_context(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=run_metadata,
    )

    driver_rows = [
        MissionClosureDriverRow(
            key="deorbit_authority",
            label="De-orbit authority",
            status=(deorbit.status.value if deorbit else "not_run"),
            value=(
                f"DV={delta_v_ms:.1f} m/s | DV/man={delta_v_per_maneuver_ms:.2f} m/s | "
                f"Thrust={thrust_per_maneuver_mn:.1f} mN | Impulse={total_impulse_ns:.1f} Ns"
                if (
                    delta_v_ms is not None
                    and delta_v_per_maneuver_ms is not None
                    and thrust_per_maneuver_mn is not None
                    and total_impulse_ns is not None
                )
                else (
                    f"{delta_v_ms:.1f} m/s, {propellant_mass_kg:.3f} kg"
                    if delta_v_ms is not None and propellant_mass_kg is not None
                    else "De-orbit authority not fully quantified"
                )
            ),
            detail=(
                "Execution authority and manoeuvre capability basis (thrust, per-manoeuvre delta-v, and impulse)."
                if (
                    thrust_per_maneuver_mn is not None
                    or delta_v_per_maneuver_ms is not None
                    or total_impulse_ns is not None
                )
                else "Execution authority and burn budget for disposal trajectory."
            ),
            evidence="mission.deorbit_disposal",
            owner="Mission analysis lead",
            due_date="Before mission closure review",
            action_to_close=(
                "Close burn authority, execution owner, and maneuver-level propulsion capability basis in the closure pack."
            ),
        ),
        MissionClosureDriverRow(
            key="natural_decay_uncertainty",
            label="Natural decay uncertainty",
            status=(lifetime.status.value if lifetime else "not_run"),
            value=(
                f"{lifetime_max:.1f}–{lifetime_min:.1f} yr"
                if lifetime_min is not None and lifetime_max is not None
                else "Decay bracket unavailable"
            ),
            detail=(
                "Solar/drag uncertainty on a capability-derived post-burn "
                "decay-to-entry estimate; executed perigee remains pending."
            ),
            evidence="mission.orbital_lifetime",
            owner="Mission analysis lead",
            due_date="Before mission closure review",
            action_to_close=("Publish decay uncertainty assumptions (solar, drag, BC) and confidence class."),
        ),
        MissionClosureDriverRow(
            key="eip_confidence",
            label="EIP confidence",
            status=(
                "valid"
                if trajectory_mode == "distribution-backed"
                else "warning"
                if trajectory_mode in {"range-backed", "nominal-backed"}
                else "blocked"
            ),
            value=trajectory_mode,
            detail="Trajectory artifact readiness for EIP confidence statement.",
            evidence="mission.entry_corridor + safety.reentry_dispersion + mission.deorbit_disposal",
            owner="Mission analysis lead",
            due_date="Before safety handoff",
            action_to_close=(
                "Promote to distribution-backed evidence or explicitly state nominal/range-only confidence bounds."
            ),
        ),
        MissionClosureDriverRow(
            key="disposal_ownership",
            label="Disposal ownership",
            status=("warning" if "not" in disposal_owner.lower() or "tbd" in disposal_owner.lower() else "valid"),
            value=disposal_owner,
            detail="Named execution ownership for de-orbit/disposal responsibility.",
            evidence="mission.answer_strip.deorbit_authority / mission.arch_evidence",
            owner="Programme manager",
            due_date="Before contract freeze",
            action_to_close=("Bind disposal authority to named contractual owner with execution criteria."),
        ),
        MissionClosureDriverRow(
            key="handoff_readiness",
            label="Visibility/Safety handoff",
            status="valid" if handoff_ready else "warning",
            value=("Visibility + safety references linked" if handoff_ready else "Downstream evidence link incomplete"),
            detail="Mission closure handoff integrity to Visibility and Re-entry Safety pages.",
            evidence="mission.visibility_contact_windows + regulatory.debris_lifetime",
            owner="Chief engineer",
            due_date="Before closure package issue",
            action_to_close=("Ensure handoff references are traceable and closure-ready for downstream pages."),
        ),
    ]
    if recovery_targeting is not None:
        containment_value = (
            f"{100.0 * recovery_targeting.containment_probability:.1f}%"
            if recovery_targeting.containment_probability is not None
            else "Not quantified"
        )
    if guidance_targeting_record is not None:
        guidance_values = guidance_targeting_record.values
        driver_rows.insert(
            2,
            MissionClosureDriverRow(
                key="return_vehicle_guidance_targeting",
                label="GNC / cross-range targeting",
                status=guidance_targeting_record.status.value,
                value=(
                    "Guidance authority open"
                    if guidance_values.get("guidance_authority_open") is not False
                    else "Guidance-qualified"
                ),
                detail=str(guidance_values.get("boundary") or "Guidance-targeting screening evidence is unavailable."),
                evidence=guidance_targeting_record.id,
                owner="Mission analysis lead",
                due_date="Before controlled-recovery closure",
                action_to_close=(
                    guidance_targeting_record.warnings[0]
                    if guidance_targeting_record.warnings
                    else "Maintain the declared guidance-targeting evidence."
                ),
            ),
        )
    if recovery_targeting is not None:
        driver_rows.insert(
            1,
            MissionClosureDriverRow(
                key="azores_recovery_targeting",
                label="Azores recovery targeting",
                status=recovery_targeting.status,
                value=(
                    f"{containment_value} in zone | "
                    f"{recovery_targeting.nominal_opportunities_per_day} geometric opportunities/day"
                ),
                detail=(
                    "Selected launch orbit -> de-orbit opportunity -> EIP -> landing containment. "
                    f"Zone maturity: {recovery_targeting.zone_maturity}."
                ),
                evidence=recovery_targeting.result_id,
                owner="Mission analysis lead",
                due_date="Before controlled-recovery closure",
                action_to_close=(
                    recovery_targeting.warnings[0]
                    if recovery_targeting.warnings
                    else "Maintain the targeted recovery solution through launch-window freeze."
                ),
            ),
        )

    unresolved_statuses = {"warning", "failed", "blocked", "not_run", "unsupported"}
    open_items = [row for row in driver_rows if row.status in unresolved_statuses]
    for record in [deorbit, lifetime, debris, visibility]:
        if record is None:
            continue
        for idx, warning in enumerate(record.warnings or []):
            open_items.append(
                MissionClosureDriverRow(
                    key=f"warn-{record.id}-{idx}",
                    label=f"{record.id} warning",
                    status=record.status.value,
                    value=warning,
                    detail="Result warning requiring closure action.",
                    evidence=record.id,
                    owner="Mission analysis lead",
                    due_date="Before mission closure review",
                    action_to_close=warning,
                )
            )

    assumptions = [
        MissionClosureAssumptionRow(
            key="solar_decay_bracket",
            assumption="Solar/atmospheric conditions bound natural-decay timeline.",
            value=(
                f"{lifetime_max:.1f}–{lifetime_min:.1f} yr"
                if lifetime_min is not None and lifetime_max is not None
                else "Not stated"
            ),
            source="mission.orbital_lifetime",
        ),
        MissionClosureAssumptionRow(
            key="debris_threshold",
            assumption="Debris closure compared against regulator threshold.",
            value=(
                f"margin {debris_margin:+.1f} yr vs {debris_threshold:.0f} yr"
                if debris_margin is not None and debris_threshold is not None
                else "Not stated"
            ),
            source="regulatory.debris_lifetime",
        ),
        MissionClosureAssumptionRow(
            key="ballistic_coeff",
            assumption="Ballistic coefficient drives drag and decay confidence.",
            value=_stringify_first_present(
                lifetime_values,
                ["ballistic_coefficient_kg_m2", "ballistic_coefficient"],
            ),
            source="mission.orbital_lifetime",
        ),
        MissionClosureAssumptionRow(
            key="burn_execution",
            assumption="De-orbit manoeuvre execution quality influences EIP confidence.",
            value=_stringify_first_present(
                deorbit_values,
                ["burn_execution_sigma_pct", "coast_duration_min", "delta_v_total_ms", "dv_total_ms"],
            ),
            source="mission.deorbit_disposal",
        ),
    ]

    selected_scenario_assumptions = [
        MissionClosureAssumptionRow(
            key="selected_launch_vehicle",
            assumption="Launch vehicle selection used for mission geometry assumptions.",
            value=str(orbit_context.get("selected_launch_vehicle") or "Not selected"),
            source="run_metadata.selected_launch_vehicle",
        ),
        MissionClosureAssumptionRow(
            key="selected_launch_inclination",
            assumption="Launch inclination assumption for EIP/groundtrack projection.",
            value=(
                f"{_to_float(orbit_context.get('selected_launch_nominal_inclination_deg')):.1f} deg"
                if _to_float(orbit_context.get("selected_launch_nominal_inclination_deg")) is not None
                else "Mission default inclination"
            ),
            source="launch vehicle catalogue + mission shared.inclination_deg",
        ),
        MissionClosureAssumptionRow(
            key="selected_orbit_altitude",
            assumption="Orbit altitude assumption propagated into de-orbit authority and trajectory story.",
            value=(
                f"{(_to_float((orbit_context.get('selected_platform') or {}).get('orbit_alt_km')) or _to_float(orbit_context.get('selected_launch_nominal_altitude_km')) or _to_float(orbit_context.get('orbit_target_km'))):.1f} km"
                if (
                    _to_float((orbit_context.get("selected_platform") or {}).get("orbit_alt_km")) is not None
                    or _to_float(orbit_context.get("selected_launch_nominal_altitude_km")) is not None
                    or _to_float(orbit_context.get("orbit_target_km")) is not None
                )
                else "Not stated"
            ),
            source=(
                "selected host platform / selected launch vehicle / mission shared orbit"
                if has_external_platform
                else "selected launch vehicle / mission shared orbit"
            ),
        ),
        *(
            [
                MissionClosureAssumptionRow(
                    key="selected_host_platform",
                    assumption="Host platform propulsion basis used in de-orbit authority model.",
                    value=(
                        str(deorbit_values.get("selected_host_platform_key"))
                        if deorbit_values.get("selected_host_platform_key")
                        else str(orbit_context.get("selected_host_platform_key") or "Not selected")
                    ),
                    source="run_metadata.selected_host_platform_key + mission.deorbit_disposal",
                )
            ]
            if has_external_platform
            else [
                MissionClosureAssumptionRow(
                    key="primary_external_interface",
                    assumption="The launch vehicle is the primary external controlled interface; payload-to-platform services are internal to the integrated vehicle.",
                    value=str(orbit_context.get("selected_launch_vehicle") or "Not selected"),
                    source="run_metadata.selected_launch_vehicle + scenario parameter controls",
                )
            ]
        ),
        MissionClosureAssumptionRow(
            key="deorbit_model_basis",
            assumption=(
                "Disposal model follows selected host propulsion physics (impulsive vs continuous spiral)."
                if has_external_platform
                else "Disposal model follows integrated onboard propulsion physics (impulsive vs continuous spiral)."
            ),
            value=(
                (
                    f"continuous_low_thrust_spiral | propulsion={deorbit_values.get('propulsion_type') or 'unknown'} | "
                    f"duration={_to_float(deorbit_values.get('spiral_duration_days')):.1f} d"
                )
                if str(deorbit_values.get("deorbit_execution_model") or "") == "continuous_low_thrust_spiral"
                and _to_float(deorbit_values.get("spiral_duration_days")) is not None
                else (
                    f"impulsive_burn | propulsion={deorbit_values.get('propulsion_type') or 'unknown'} | "
                    f"maneuvers={int(_to_float(deorbit_values.get('maneuver_count')) or 0)} | "
                    f"dv_per_maneuver={_to_float(deorbit_values.get('delta_v_per_maneuver_ms')):.2f} m/s"
                    if str(deorbit_values.get("deorbit_execution_model") or "") == "impulsive_burn"
                    and _to_float(deorbit_values.get("delta_v_per_maneuver_ms")) is not None
                    else str(deorbit_values.get("deorbit_execution_model") or "Not stated")
                )
            ),
            source="mission.deorbit_disposal.deorbit_execution_model + propulsion_type",
        ),
    ]

    hard_blockers = [row for row in open_items if row.status in {"blocked", "failed"}]
    if hard_blockers:
        verdict = "HOLD"
    elif open_items:
        verdict = "OPEN"
    else:
        verdict = "CLOSED"
    confidence = "high" if len(open_items) == 0 else "medium" if len(open_items) <= 2 else "low"
    critical_blocker = (
        hard_blockers[0].label if hard_blockers else open_items[0].label if open_items else "No critical blocker."
    )

    separation_handover = None
    if separation is not None:
        values = separation.values
        required = (
            "bus_mass_kg",
            "capsule_mass_kg",
            "pre_separation_mass_kg",
            "post_separation_mass_kg",
        )
        if all(_to_float(values.get(key)) is not None for key in required):
            separation_handover = SeparationHandoverEvidence(
                status=separation.status.value,
                carrier_mass_kg=float(_to_float(values["bus_mass_kg"]) or 0.0),
                capsule_mass_kg=float(_to_float(values["capsule_mass_kg"]) or 0.0),
                pre_separation_mass_kg=float(_to_float(values["pre_separation_mass_kg"]) or 0.0),
                post_separation_mass_kg=float(_to_float(values["post_separation_mass_kg"]) or 0.0),
                conserved_quantities=[str(value) for value in values.get("conserved_quantities", [])],
                continuity_quantities=[str(value) for value in values.get("continuity_quantities", [])],
                warnings=list(separation.warnings or []),
                evidence_id=separation.id,
            )

    integrated_reuse_screening = None
    if reuse_screening is not None:
        values = reuse_screening.values
        required = (
            "qualified_reflight_cycles",
            "refurbishment_calendar_days",
            "amortized_tps_cost_per_flight_gbp",
            "replaceable_tps_cost_per_flight_gbp",
        )
        if isinstance(values.get("tps_strategy"), str) and all(
            _to_float(values.get(key)) is not None for key in required
        ):
            integrated_reuse_screening = IntegratedReuseScreeningEvidence(
                status=reuse_screening.status.value,
                tps_strategy=str(values["tps_strategy"]),
                qualified_reflight_cycles=float(_to_float(values["qualified_reflight_cycles"]) or 0.0),
                refurbishment_calendar_days=float(_to_float(values["refurbishment_calendar_days"]) or 0.0),
                amortized_tps_cost_per_flight_gbp=float(_to_float(values["amortized_tps_cost_per_flight_gbp"]) or 0.0),
                replaceable_tps_cost_per_flight_gbp=float(
                    _to_float(values["replaceable_tps_cost_per_flight_gbp"]) or 0.0
                ),
                cost_break_even=bool(values.get("cost_break_even")),
                warnings=list(reuse_screening.warnings or []),
                evidence_id=reuse_screening.id,
            )

    return MissionClosureEvidenceResponse(
        uq_mode=uq_mode,
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        principal_question="Can the mission trajectory close credibly from de-orbit authority to EIP confidence?",
        verdict=verdict,
        confidence=confidence,
        critical_blocker=critical_blocker,
        driver_rows=driver_rows,
        open_items=open_items,
        assumptions=assumptions,
        selected_scenario_assumptions=selected_scenario_assumptions,
        orbit_access=_build_orbit_access_summary(
            mission=mission,
            mission_entry=mission_entry,
            run_metadata=run_metadata,
        ),
        separation_handover=separation_handover,
        integrated_reuse_screening=integrated_reuse_screening,
        recovery_targeting=recovery_targeting,
        visibility_handoff_result_id=(visibility.id if visibility else None),
        safety_handoff_result_id=(debris.id if debris else None),
    )


def _build_native_mission_closure_evidence(
    *,
    store: ResultStore,
    controlled_return: ControlledReturnDecisionEvidence,
    selected_concept: str,
    uq_mode: str,
) -> MissionClosureEvidenceV2Response:
    """Project Mission Closure solely from one descriptor-bound P2–P6 group."""

    references = {
        reference.logical_output_id: reference.record_ids[0]
        for reference in controlled_return.evidence
    }
    burn = store.require(references["mission.burn_execution"])
    entry_interface = store.require(references["mission.entry_interface"])
    entry = store.require(references["mission.entry_descent"])
    descent = store.require(references["safety.landing_containment"])
    dispersion = store.require(references["mission.coupled_dispersion"])
    burn_values = burn.values
    entry_interface_values = entry_interface.values
    recovery = controlled_return.recovery
    populations = controlled_return.populations

    geometry_blocked = recovery.geometry_status == "open"
    containment_blocked = recovery.containment_status.startswith("blocked_")
    driver_rows = [
        MissionClosureDriverRow(
            key="deorbit_execution",
            label="De-orbit execution",
            status=burn.status.value,
            value=(
                f"{int(burn_values.get('reachable_opportunity_count') or 0)} reachable / "
                f"{len(burn_values.get('opportunities') or [])} attempted opportunities"
            ),
            detail="Body-scoped finite-burn execution and entry-interface opportunity handoff.",
            evidence=burn.id,
            owner="Mission analysis lead",
            due_date="Before mission closure review",
            action_to_close="Replace screening burn inputs with provider-owned execution evidence.",
        ),
        MissionClosureDriverRow(
            key="entry_interface_handoff",
            label="Entry-interface handoff",
            status=entry_interface.status.value,
            value=(
                f"{int(entry_interface_values.get('accepted_eip_count') or 0)} EIP states | "
                f"{entry_interface_values.get('reference_frame') or 'frame unavailable'}"
            ),
            detail="The accepted burn population handed to geographic atmospheric entry.",
            evidence=entry_interface.id,
            owner="Mission analysis lead",
            due_date="Before mission closure review",
            action_to_close="Replace screening EIP states with provider state and covariance evidence.",
        ),
        MissionClosureDriverRow(
            key="entry_descent_continuity",
            label="Entry/descent continuity",
            status=entry.status.value,
            value=f"{populations.entry_descent_lineage_count} retained parent lineages",
            detail=(
                "One body-owned population is retained through entry and descent; "
                "the P6 correlated sample count is reported separately."
            ),
            evidence=f"{entry.id} + {descent.id}",
            owner="Mission analysis lead",
            due_date="Before mission closure review",
            action_to_close="Maintain complete parent-lineage accounting through touchdown.",
        ),
        MissionClosureDriverRow(
            key="recovery_geometry",
            label="Recovery geometry",
            status="blocked" if geometry_blocked else descent.status.value,
            value=f"{recovery.area_id} | {recovery.geometry_status}",
            detail="Recovery-package identity and geometry authority used by descent classification.",
            evidence=descent.id,
            owner="Mission analysis lead",
            due_date="Before controlled-recovery closure",
            action_to_close=(
                "Supply an approved, source-controlled recovery polygon and target."
                if geometry_blocked
                else "Maintain recovery-package identity through the closure review."
            ),
        ),
        MissionClosureDriverRow(
            key="coupled_dispersion",
            label="Coupled dispersion and containment",
            status="blocked" if containment_blocked else dispersion.status.value,
            value=(
                f"{populations.coupled_sample_count} correlated samples | "
                f"containment {recovery.containment_status}"
            ),
            detail=(
                f"P6 uses {populations.coupled_parent_lineage_count} parent lineages at "
                f"{100.0 * recovery.confidence_level:.0f}% confidence."
            ),
            evidence=dispersion.id,
            owner="Mission analysis lead",
            due_date="Before safety handoff",
            action_to_close=(
                "Close authorised geometry before publishing containment."
                if containment_blocked
                else "Replace screening distributions with calibrated covariance evidence."
            ),
        ),
        MissionClosureDriverRow(
            key="evidence_group_identity",
            label="Evidence-group identity",
            status="valid",
            value=controlled_return.group_digest[:16],
            detail=f"Active workspace run {controlled_return.run_context.run_id}.",
            evidence="descriptor.native_output_contract",
            owner="Platform engineering",
            due_date="Maintain through each gate",
            action_to_close="Maintain exact scenario, run, body and dependency identity.",
        ),
    ]
    unresolved = {"warning", "failed", "blocked", "not_run", "unsupported"}
    open_items = [row for row in driver_rows if row.status in unresolved]
    hard_blockers = [row for row in open_items if row.status in {"failed", "blocked"}]
    verdict = "HOLD" if hard_blockers else "OPEN" if open_items else "CLOSED"
    critical_blocker = (
        hard_blockers[0].label
        if hard_blockers
        else open_items[0].label
        if open_items
        else "No critical blocker."
    )
    selected_scenario_assumptions = [
        MissionClosureAssumptionRow(
            key="native_evidence_authority",
            assumption="Mission Closure resolves controlled-return values only through the active descriptor.",
            value="native P2–P6 body-scoped chain",
            source="scenario.native_output_contract",
        ),
        MissionClosureAssumptionRow(
            key="population_denominators",
            assumption="Parent lineages and correlated dispersion samples are distinct denominators.",
            value=(
                f"{populations.entry_descent_lineage_count} parent lineages; "
                f"{populations.coupled_sample_count} correlated samples"
            ),
            source=dispersion.id,
        ),
        MissionClosureAssumptionRow(
            key="recovery_package",
            assumption="Descent classification and containment share one recovery package.",
            value=f"{recovery.area_id} ({recovery.geometry_status})",
            source=descent.id,
        ),
        MissionClosureAssumptionRow(
            key="active_workspace_run",
            assumption="Exploratory child runs are excluded from this closure projection.",
            value=controlled_return.run_context.run_id,
            source="run_metadata.run_context",
        ),
    ]
    visibility = store.get("mission.visibility_contact_windows")
    return MissionClosureEvidenceV2Response(
        evidence_authority="native",
        uq_mode=uq_mode,
        selected_scenario=ScenarioIdentityResponse(
            slug=controlled_return.run_context.scenario_key,
            configuration=str(controlled_return.run_context.scenario_configuration),
        ),
        selected_concept=selected_concept,
        principal_question=(
            "Does the body-scoped controlled-return chain close from burn execution "
            "through entry, descent and recovery handoff?"
        ),
        verdict=verdict,
        confidence="low" if open_items else "high",
        critical_blocker=critical_blocker,
        driver_rows=driver_rows,
        open_items=open_items,
        assumptions=[],
        selected_scenario_assumptions=selected_scenario_assumptions,
        orbit_access=MissionOrbitAccessSummary(
            launch_vehicle=_as_optional_str(store.run_metadata.get("selected_launch_vehicle")),
            launch_provider=_as_optional_str(store.run_metadata.get("selected_launch_provider")),
            notes=["Native controlled-return closure uses descriptor-bound P2–P6 evidence."],
        ),
        recovery_targeting=None,
        visibility_handoff_result_id=visibility.id if visibility is not None else None,
        safety_handoff_result_id=descent.id,
        controlled_return=controlled_return,
    )


def _as_optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _trajectory_evidence_mode(records: dict[str, AnalysisResultRecord]) -> str:
    dispersion = records.get("safety.reentry_dispersion")
    dispersion_values = dispersion.values if dispersion is not None else {}
    north_offsets = dispersion_values.get("north_offsets_m")
    east_offsets = dispersion_values.get("east_offsets_m")
    if not isinstance(north_offsets, list):
        north_offsets = dispersion_values.get("lat_offsets_m")
    if not isinstance(east_offsets, list):
        east_offsets = dispersion_values.get("lon_offsets_m")
    if (
        dispersion is not None
        and isinstance(north_offsets, list)
        and isinstance(east_offsets, list)
        and len(north_offsets or []) >= 20
        and len(east_offsets or []) >= 20
    ):
        return "distribution-backed"
    if records.get("mission.entry_corridor") is not None:
        return "range-backed"
    if records.get("mission.entry_trajectory") is not None:
        return "nominal-backed"
    return "missing"


def _build_orbit_access_summary(
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
    run_metadata: dict[str, Any],
) -> MissionOrbitAccessSummary:
    orbit_context = _resolve_orbit_access_context(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=run_metadata,
    )
    selected = orbit_context["selected_platform"] or {}
    return MissionOrbitAccessSummary(
        launch_vehicle=orbit_context["selected_launch_vehicle"],
        launch_provider=orbit_context["selected_launch_provider"],
        launch_schedule=orbit_context["launch_schedule"],
        launch_rideshare=orbit_context["launch_rideshare"],
        selected_launch_nominal_inclination_deg=orbit_context["selected_launch_nominal_inclination_deg"],
        selected_launch_nominal_altitude_km=orbit_context["selected_launch_nominal_altitude_km"],
        selected_platform_vendor=(str(selected.get("vendor")) if isinstance(selected.get("vendor"), str) else None),
        selected_platform_model=(str(selected.get("model")) if isinstance(selected.get("model"), str) else None),
        selected_platform_form_factor=(
            str(selected.get("form_factor")) if isinstance(selected.get("form_factor"), str) else None
        ),
        selected_platform_orbit_alt_km=_to_float(selected.get("orbit_alt_km")),
        selected_platform_available_payload_volume_u=_to_float(selected.get("available_payload_volume_U")),
        selected_platform_max_payload_mass_kg=_to_float(selected.get("max_payload_mass_kg")),
        selected_platform_max_prop_kg=_to_float(selected.get("max_prop_kg")),
        selected_platform_isp_s=_to_float(selected.get("isp_s")),
        selected_platform_thrust_n=_to_float(selected.get("thrust_N")),
        selected_platform_burn_power_w=_to_float(selected.get("burn_power_W")),
        selected_platform_avg_power_w=_to_float(selected.get("avg_power_W")),
        payload_volume_required_u=orbit_context["required_volume_u"],
        payload_mass_required_kg=orbit_context["required_mass_kg"],
        notes=orbit_context["notes"],
    )


def _terminal_disposition_bodies(store: ResultStore) -> list[TerminalDispositionBodyResponse]:
    """Build the reusable per-body terminal projection from a result store."""
    bodies: list[TerminalDispositionBodyResponse] = []
    terminal_records = [
        record
        for record in sorted(store.records, key=lambda item: item.id)
        if record.module_id == "scenario.terminal_disposition.execution"
    ]
    records = {record.id: record for record in store.records}
    lifetime = records.get("mission.orbital_lifetime")
    deorbit = records.get("mission.deorbit_disposal")
    for record in terminal_records:
        values = record.values
        body_id = values.get("body_id")
        terminal_node_id = values.get("terminal_node_id")
        disposition_kind = values.get("disposition_kind")
        evidence_version = values.get("evidence_version")
        if not isinstance(body_id, str) or not body_id:
            continue
        if not isinstance(terminal_node_id, str) or not terminal_node_id:
            continue
        if not isinstance(disposition_kind, str) or not disposition_kind:
            continue
        if not isinstance(evidence_version, str) or not evidence_version:
            continue
        recovery_zone_ref = values.get("recovery_zone_ref")
        bodies.append(
            TerminalDispositionBodyResponse(
                body_id=body_id,
                terminal_node_id=terminal_node_id,
                disposition_kind=disposition_kind,
                evidence_version=evidence_version,
                status=record.status.value,
                recovery_zone_ref=(recovery_zone_ref if isinstance(recovery_zone_ref, str) else None),
                warnings=list(record.warnings),
                decay_envelope=_build_terminal_decay_envelope(
                    disposition_kind=disposition_kind,
                    terminal_body_count=len(terminal_records),
                    lifetime=lifetime,
                    deorbit=deorbit,
                ),
            )
        )
    return bodies


def _selected_scenario_phase_definitions(
    *,
    mission_path: Path,
    run_metadata: dict[str, Any],
) -> list[dict[str, Any]] | None:
    """Load the selected scenario graph for the scenario-native ConOps resolver."""
    definition = _selected_scenario_projection_definition(
        mission_path=mission_path,
        run_metadata=run_metadata,
    )
    if definition is None:
        return None
    return [
        {
            "id": phase.phase_id,
            "label": phase.label,
            "phase_type": phase.phase_type,
            "body_id": phase.body_id,
            "phase_kind": phase.phase_kind,
            "predecessor_ids": list(phase.predecessor_ids),
            "services": {
                name: {
                    "kind": binding.kind,
                    "provider": binding.provider,
                }
                for name, binding in (
                    ("environment", phase.services.environment),
                    ("thermal_boundary", phase.services.thermal_boundary),
                    ("power", phase.services.power),
                    ("data", phase.services.data),
                )
            },
            "roles": phase.roles.model_dump(mode="json"),
            "owner": phase.roles.owner,
            "interface_focus": list(phase.interface_focus),
            "duration_days": phase.duration_days,
            "timing_basis": phase.timing_basis,
            "duration_basis": "ScenarioDefinition phase state",
            "source": "scenario.definition.phases",
        }
        for phase in compile_scenario_conops(definition).phases
    ]


def _selected_scenario_trace_bindings(
    *,
    mission_path: Path,
    run_metadata: dict[str, Any],
) -> dict[str, list[str]] | None:
    definition = _selected_scenario_projection_definition(
        mission_path=mission_path,
        run_metadata=run_metadata,
    )
    if definition is None or not definition.conops_trace_bindings:
        return None
    return {binding.trace_key: list(binding.phase_ids) for binding in definition.conops_trace_bindings}


def _build_terminal_decay_envelope(
    *,
    disposition_kind: str,
    terminal_body_count: int,
    lifetime: AnalysisResultRecord | None,
    deorbit: AnalysisResultRecord | None,
) -> TerminalDecayEnvelopeResponse | None:
    """Project decay evidence without attributing a scenario singleton to a body.

    ``mission.orbital_lifetime`` is currently scenario-scoped.  It is valid
    evidence for a one-body passive-decay scenario, but cannot be silently
    relabelled as the bus result in a mixed bus/capsule scenario.  The explicit
    warning is the WS4 boundary until per-body decay inputs are declared.
    """
    if disposition_kind == "controlled_recovery":
        return None

    deorbit_values = deorbit.values if deorbit is not None else {}
    inclination_deg = _to_float(deorbit_values.get("selected_launch_nominal_inclination_deg"))
    altitude_profile_km: dict[str, float] = {}
    source_result_ids = [result.id for result in (lifetime, deorbit) if result is not None]
    common = {
        "latitude_band_limit_deg": abs(inclination_deg) if inclination_deg is not None else None,
        "longitude_unconstrained": True,
        "crosses_land_and_ocean": True,
        "casualty_localised": False,
        "source_result_ids": source_result_ids,
    }
    if disposition_kind == "burn_dictated_reentry":
        return TerminalDecayEnvelopeResponse(
            evidence_status="warning",
            model_scope="burn_geometry_pending",
            warnings=[
                "Burn-dictated re-entry has a non-localised inclination-bounded envelope; "
                "typed burn/EIP geometry is still open.",
                "Expected casualty remains non-localised screening evidence until WS-S; "
                "this envelope is not a location-weighted casualty result.",
            ],
            **common,
        )

    if disposition_kind != "passive_decay":
        return None
    if terminal_body_count != 1:
        return TerminalDecayEnvelopeResponse(
            evidence_status="warning",
            model_scope="per_body_decay_inputs_pending",
            warnings=[
                "Scenario-scoped orbital-lifetime evidence is not attributed to this terminal body; "
                "declare body-specific mass, drag area, and post-burn perigee before publishing a duration.",
                "Expected casualty remains non-localised screening evidence until WS-S; "
                "this envelope is not a location-weighted casualty result.",
            ],
            **common,
        )

    lifetime_values = lifetime.values if lifetime is not None else {}
    lower = _to_float(lifetime_values.get("lifetime_solar_max_yr"))
    upper = _to_float(lifetime_values.get("lifetime_solar_min_yr"))
    if lower is not None and upper is not None:
        lower, upper = sorted((lower, upper))
    for key, output_key in (
        ("h_p_km", "post_burn_perigee_km"),
        ("h_a_km", "initial_apogee_km"),
    ):
        value = _to_float(lifetime_values.get(key))
        if value is not None:
            altitude_profile_km[output_key] = value
    if altitude_profile_km:
        altitude_profile_km["entry_interface_km"] = 120.0
    available = lower is not None and upper is not None and bool(altitude_profile_km)
    return TerminalDecayEnvelopeResponse(
        evidence_status="warning" if available else "blocked",
        duration_lower_yr=lower,
        duration_upper_yr=upper,
        altitude_profile_km=altitude_profile_km,
        model_scope="single_body_passive_decay_screening",
        warnings=[
            "Solar activity and drag sensitivity bound the passive-decay duration; "
            "they are not a probabilistic confidence interval.",
            "Post-burn perigee is model-derived from available disposal capability; "
            "the programme must confirm the executed burn magnitude before accepting lifetime or 25-year compliance.",
            "Expected casualty remains non-localised screening evidence until WS-S; "
            "this envelope is not a location-weighted casualty result.",
        ],
        **common,
    )


def _stringify_first_present(values: dict[str, Any], keys: list[str]) -> str:
    for key in keys:
        if key in values and values.get(key) is not None:
            value = values.get(key)
            if isinstance(value, float):
                return f"{value:.3f}"
            return str(value)
    return "Not stated"
