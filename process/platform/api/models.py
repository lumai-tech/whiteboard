from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.controlled_return import ControlledReturnDecisionEvidence
from schema.entry_descent import (
    EntryDescentAnalysisSummary,
    EntryDescentDispersedCase,
    EntryDescentIdentity,
    EntryDescentPopulationResult,
    EntryTPSCaseResult,
    EntryTPSResult,
    InsertionOrbitEnvelopeResult,
    PropulsionRequirementResult,
    RecoveryRequirementResult,
)
from schema.oed import SyntheticTargetingCampaignResult
from schema.scenario_context import ScenarioRunContext


class ScenarioIdentityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    configuration: str


class ScenarioTerminalPathCapabilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body_id: str
    terminal_node_id: str
    disposition_kind: Literal[
        "controlled_recovery",
        "passive_decay",
        "burn_dictated_reentry",
    ]
    recovery_intent: Literal["none", "targeted_recovery"]
    recoverable: bool
    recovery_zone_ref: str | None = None


class ScenarioAnalysisCapabilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module_id: str
    domain: Literal["mission", "system", "regulatory", "safety", "programme", "shared"]
    discipline: str
    fidelity: Literal["screening", "low", "medium", "high", "external"]
    required_input_refs: list[str] = Field(default_factory=list)
    output_ids: list[str] = Field(default_factory=list)
    required_features: list[str] = Field(default_factory=list)


class ScenarioNativeOutputCapabilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_id: str
    evidence_ids: list[str] = Field(default_factory=list)
    fidelity_basis: Literal["result_provenance"] = "result_provenance"


class ScenarioDeclaredInputSetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body_id: str
    phase_id: str
    input_set_id: str
    parameter_paths: list[str] = Field(default_factory=list)


class ScenarioParameterControlCapabilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    control_id: str
    label: str
    surface: Literal["workspace", "programme"]
    selection_field: str
    option_source: str
    required: bool
    default_value: str | None = None


class ScenarioCapabilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: ScenarioIdentityResponse
    family: Literal[
        "Hosted Demonstrator",
        "Hosted Demonstrator Return",
        "Upper-stage Demonstrator",
        "Bus + Capsule Return",
        "Integrated Return Vehicle",
    ]
    family_default: bool
    architecture_pattern: Literal[
        "passive_decay_mission",
        "burn_dictated_entry",
        "integrated_controlled_recovery",
        "separated_controlled_recovery",
        "mixed_terminal_paths",
    ]
    return_objective: Literal["none", "data", "object"]
    reuse: bool
    body_roles: dict[str, str] = Field(default_factory=dict)
    terminal_paths: list[ScenarioTerminalPathCapabilityResponse] = Field(default_factory=list)
    active_analyses: list[ScenarioAnalysisCapabilityResponse] = Field(default_factory=list)
    inactive_analyses: list[ScenarioAnalysisCapabilityResponse] = Field(default_factory=list)
    native_outputs: list[ScenarioNativeOutputCapabilityResponse] = Field(default_factory=list)
    declared_input_sets: list[ScenarioDeclaredInputSetResponse] = Field(default_factory=list)
    parameter_controls: list[ScenarioParameterControlCapabilityResponse] = Field(default_factory=list)


class ScenarioCapabilitiesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0"] = "2.0"
    selected_scenario: ScenarioIdentityResponse | None = None
    scenarios: list[ScenarioCapabilityResponse] = Field(default_factory=list)


class WorkspaceScenarioConfigurationResponse(BaseModel):
    """One stable-ID configuration beneath a reviewed workspace family."""

    model_config = ConfigDict(extra="forbid")

    scenario: ScenarioIdentityResponse
    display_name: str = Field(min_length=1)


class WorkspaceScenarioFamilyResponse(BaseModel):
    """A reviewed scenario family and its explicit configuration choices."""

    model_config = ConfigDict(extra="forbid")

    family: str = Field(min_length=1)
    default_scenario: ScenarioIdentityResponse
    configurations: list[WorkspaceScenarioConfigurationResponse] = Field(min_length=1)


class WorkspaceSelectionOptionsResponse(BaseModel):
    """Server-owned selector catalogue for generic workspace controls."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0"] = "2.0"
    families: list[WorkspaceScenarioFamilyResponse] = Field(min_length=1)


class RunSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    run_metadata: dict[str, Any] = Field(default_factory=dict)
    stack_metadata: dict[str, Any] = Field(default_factory=dict)
    result_count: int
    status_counts: dict[str, int] = Field(default_factory=dict)
    warning_count: int
    error_count: int
    selected_scenario: ScenarioIdentityResponse | None = None
    available_scenarios: list[ScenarioIdentityResponse] = Field(default_factory=list)


class RunSummaryV2Response(RunSummaryResponse):
    """Scenario-native summary contract; excludes retired architecture identity."""

    schema_version: str = "2.0"
    selected_concept: str
    run_context: ScenarioRunContext | None = None


class TerminalDispositionBodyResponse(BaseModel):
    """Scenario-native terminal disposition for one propagated body."""

    body_id: str
    terminal_node_id: str
    disposition_kind: str
    evidence_version: str
    status: str
    recovery_zone_ref: str | None = None
    warnings: list[str] = Field(default_factory=list)
    decay_envelope: TerminalDecayEnvelopeResponse | None = None


class TerminalDecayEnvelopeResponse(BaseModel):
    """Non-localised decay evidence for one non-recovery terminal path."""

    evidence_status: str
    duration_lower_yr: float | None = None
    duration_upper_yr: float | None = None
    altitude_profile_km: dict[str, float] = Field(default_factory=dict)
    latitude_band_limit_deg: float | None = None
    longitude_unconstrained: bool = True
    crosses_land_and_ocean: bool = True
    casualty_localised: bool = False
    model_scope: str
    source_result_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TerminalDispositionSummaryResponse(BaseModel):
    """Typed scenario summary for per-body terminal disposition evidence."""

    schema_version: str = "1.0"
    selected_scenario: ScenarioIdentityResponse | None = None
    bodies: list[TerminalDispositionBodyResponse] = Field(default_factory=list)


class ModuleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module_id: str
    result_ids: list[str] = Field(default_factory=list)
    status_counts: dict[str, int] = Field(default_factory=dict)


class ModulesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    modules: list[ModuleSummary] = Field(default_factory=list)


class ResultsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    results: list[AnalysisResultRecord] = Field(default_factory=list)


class DomainClosureSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str
    total: int
    valid: int
    warning: int
    failed: int
    blocked: int
    not_applicable: int
    not_run: int
    unsupported: int


class ArchitecturePayloadTriad(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bus: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    payload: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    science: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    evidence_level: Literal["full", "screening"] = "screening"
    payload_deferred: bool = False
    science_deferred: bool = False
    note: str = ""


class ArchitectureClosureSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    architecture: str
    selected: bool = False
    mission_status: str = "not_run"
    mission_warning_count: int = 0
    mission_total_count: int = 0
    system_status: str = "not_run"
    system_warning_count: int = 0
    system_total_count: int = 0
    safety_reg_status: str = "not_run"
    safety_reg_warning_count: int = 0
    safety_reg_total_count: int = 0
    programme_status: str = "not_run"
    programme_warning_count: int = 0
    programme_total_count: int = 0
    payload_triad: ArchitecturePayloadTriad = Field(default_factory=ArchitecturePayloadTriad)
    source: str = "derived.comparative_screening"
    note: str = ""


class ClosureDriverDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str
    result_id: str
    module_id: str
    status: str
    driver: str
    action_hint: str
    evidence_path: str


class ClosureBlockerDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str
    result_id: str
    module_id: str
    status: str
    blocker: str
    action_hint: str
    evidence_path: str


class DomainClosureInsight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str
    top_status: str = "valid"
    top_result_id: str | None = None
    top_driver: str = "No open drivers."
    warning_count: int = 0
    blocker_count: int = 0


class GateConclusion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AnalysisStatus
    verdict: Literal["CARRY-FORWARD", "CONDITIONAL", "HOLD"]
    confidence: Literal["high", "medium", "low"]
    open_domain_count: int
    blocker_count: int
    controlling_domain: Literal["mission", "system", "safety_reg", "programme"] | None = None
    controlling_result_id: str | None = None
    controlling_driver: str
    controlled_return_status: AnalysisStatus | None = None
    controlled_return_result_id: str | None = None
    controlled_return_driver: str | None = None
    domain_statuses: dict[str, AnalysisStatus] = Field(default_factory=dict)


class ClosureResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    gate_name: str = "SRR Concept Carry-Forward"
    gate_definition: str = (
        "System Requirements Review (SRR) carry-forward gate: mission, system, "
        "safety/regulatory, and programme evidence must be credible and "
        "closure actions assigned."
    )
    gate_conclusion: GateConclusion
    run_context: ScenarioRunContext | None = None
    controlled_return: ControlledReturnDecisionEvidence | None = None
    result_count: int
    status_counts: dict[str, int] = Field(default_factory=dict)
    domains: list[DomainClosureSummary] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    blocker_details: list[ClosureBlockerDetail] = Field(default_factory=list)
    domain_insights: list[DomainClosureInsight] = Field(default_factory=list)
    driver_details: list[ClosureDriverDetail] = Field(default_factory=list)
    architecture_summaries: list[ArchitectureClosureSummary] = Field(default_factory=list)


class PlotFigureResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    plot_id: str
    concept: str
    mode: str
    figure: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class OrbitalAccessOpportunityResponse(BaseModel):
    """Read-only projection of one P2 opportunity attempt."""

    model_config = ConfigDict(extra="forbid")

    candidate_index: int
    burn_epoch_utc: str
    status: str
    rejection_reason: str | None = None
    eip_epoch_utc: str | None = None
    eip_reference_frame: str | None = None
    eip_latitude_deg: float | None = None
    eip_longitude_deg: float | None = None
    applied_retrograde_delta_v_m_s: float | None = None
    osculating_perigee_altitude_m: float | None = None
    geometrically_reachable: bool
    entry_committed: bool


class MissionOrbitAccessEvidenceResponse(BaseModel):
    """Typed P2 Mission projection; values are computed upstream only."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    status: AnalysisStatus
    body_id: str
    mode: str
    model_version: str
    attempted_candidate_count: int
    reachable_opportunity_count: int
    geometrically_reachable_opportunity_count: int
    rejected_opportunity_count: int
    opportunities: list[OrbitalAccessOpportunityResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    input_sha256: str | None = None


class FiniteBurnOpportunityResponse(BaseModel):
    """Read-only projection of one P3 finite-burn candidate."""

    model_config = ConfigDict(extra="forbid")

    lineage_id: str
    injection_case_id: str
    execution_case_id: str
    delta_v_error_m_s: float
    burn_duration_fraction: float
    candidate_index: int
    burn_epoch_utc: str
    ignition_epoch_utc: str | None = None
    status: str
    rejection_reason: str | None = None
    burn_duration_s: float | None = None
    propellant_consumed_kg: float | None = None
    delivered_delta_v_m_s: float | None = None
    ideal_delta_v_m_s: float | None = None
    integrated_delta_v_m_s: float | None = None
    gravity_steering_loss_m_s: float | None = None
    eip_latitude_deg: float | None = None
    eip_longitude_deg: float | None = None


class BurnExecutionCaseResponse(BaseModel):
    """Declared P3 execution case projected from native screening evidence."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    maturity: str
    source: str
    thrust_scale: float
    specific_impulse_scale: float
    pointing_offset_deg: float
    ignition_delay_s: float
    minimum_burn_duration_s: float
    pre_burn_position_offset_rtn_m: list[float]
    pre_burn_velocity_offset_rtn_m_s: list[float]


class BurnOpportunityOutcomeSummaryRow(BaseModel):
    """One aggregated P3 outcome group: the decision content of the population.

    The stored record retains every attempted candidate as evidence. Projecting
    all of them made this endpoint 7.4 MB and rendered 10,440 undifferentiated
    table rows, which hid the actual finding rather than showing it. Grouping by
    declared case and terminal outcome states it directly -- for example that the
    `minimum_impulse_floor` execution case is infeasible for all 3,480 of its
    candidates.
    """

    model_config = ConfigDict(extra="forbid")

    injection_case_id: str
    execution_case_id: str
    status: str
    rejection_reason: str | None = None
    count: int
    share_of_attempted: float


class MissionBurnExecutionEvidenceResponse(BaseModel):
    """Typed P3 physical-allocation projection; values are computed upstream only."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    status: AnalysisStatus
    body_id: str
    mode: str
    model_version: str
    attempted_candidate_count: int
    reachable_opportunity_count: int
    rejected_opportunity_count: int
    eligible_opportunity_count: int
    corridor_eligible_opportunity_count: int
    physical_terminal_opportunity_count: int
    numerical_failure_opportunity_count: int
    commanded_delta_v_m_s: float
    delta_v_error_cases_m_s: list[float]
    burn_duration_fraction_cases: list[float]
    programme_contingency_delta_v_m_s: float
    programme_contingency_rationale: str
    execution_cases: list[BurnExecutionCaseResponse] = Field(default_factory=list)
    opportunity_summary: list[BurnOpportunityOutcomeSummaryRow] = Field(default_factory=list)
    # Only the reachable subset is projected. The name says so deliberately: a
    # field called `opportunities` holding a filtered subset is a trap for any
    # consumer computing a denominator from it. Exhaustive accounting lives in
    # the counts above and in `opportunity_summary`; the full population stays
    # in the result store.
    reachable_opportunities: list[FiniteBurnOpportunityResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    input_sha256: str | None = None


class StateVectorTargetingCandidateResponse(BaseModel):
    """Read-only selected F1 candidate, including P5 facts only when propagated."""

    model_config = ConfigDict(extra="forbid")

    burn_epoch_utc: str
    commanded_delta_v_m_s: float
    in_plane_pointing_offset_deg: float
    burn_duration_s: float
    delivered_delta_v_m_s: float
    eip_latitude_deg: float
    eip_longitude_deg: float
    target_miss_m: float
    search_stage: str
    touchdown_latitude_deg: float | None = None
    touchdown_longitude_deg: float | None = None
    touchdown_target_miss_m: float | None = None
    touchdown_inside_permitted_area: bool | None = None
    touchdown_exclusion_violated: bool | None = None


class StateVectorTargetingSensitivityResponse(BaseModel):
    """One fixed-control Cartesian ±1σ miss sensitivity."""

    model_config = ConfigDict(extra="forbid")

    component: str
    standard_deviation: float
    unit: str
    negative_one_sigma_target_miss_m: float | None = None
    positive_one_sigma_target_miss_m: float | None = None


class MissionStateVectorTargetingEvidenceResponse(BaseModel):
    """Typed F1 projection; target selection is computed upstream only."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    status: AnalysisStatus
    body_id: str
    recovery_site_id: str
    mode: str
    model_version: str
    fidelity_rung: str
    state_source_kind: str
    state_source: str
    target_eip_latitude_deg: float
    target_eip_longitude_deg: float
    attempted_candidate_count: int
    feasible_candidate_count: int
    selected_candidate: StateVectorTargetingCandidateResponse | None = None
    sensitivities: list[StateVectorTargetingSensitivityResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    input_sha256: str | None = None


class ControlAllocationTermResponse(BaseModel):
    """One server-derived F1-R allocation term."""

    model_config = ConfigDict(extra="forbid")

    term: str
    delta_v_m_s: float
    method: str
    source: str
    maturity: str


class ControlAllocationVerifierCaseResponse(BaseModel):
    """One retained deterministic P3 → P5 verifier case."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    source_group: str
    outcome: str
    touchdown_latitude_deg: float | None = None
    touchdown_longitude_deg: float | None = None
    touchdown_target_miss_m: float | None = None
    touchdown_boundary_margin_m: float | None = None
    inside_permitted_area: bool | None = None


class MissionControlAllocationEvidenceResponse(BaseModel):
    """Read-only F1-R deterministic allocation; not an F2 probability."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    status: AnalysisStatus
    body_id: str
    recovery_site_id: str
    mode: str
    model_version: str
    fidelity_rung: str
    allocation_status: str
    state_source_kind: str
    covariance_partition_mode: str
    covariance_partition_source: str
    confidence_sigma: float
    selected_burn_epoch_utc: str | None = None
    selected_touchdown_target_miss_m: float | None = None
    terms: list[ControlAllocationTermResponse] = Field(default_factory=list)
    required_capability_delta_v_m_s: float | None = None
    usable_capability_delta_v_m_s: float | None = None
    capability_margin_delta_v_m_s: float | None = None
    capability_status: str | None = None
    verifier_status: str | None = None
    verifier_cases: list[ControlAllocationVerifierCaseResponse] = Field(default_factory=list)
    verifier_attempted_case_count: int | None = None
    verifier_inside_permitted_area_count: int | None = None
    verifier_outside_permitted_area_count: int | None = None
    verifier_touchdown_target_miss_min_m: float | None = None
    verifier_touchdown_boundary_margin_min_m: float | None = None
    verifier_governing_case_id: str | None = None
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    input_sha256: str | None = None


class LaunchInsertionEnvelopeResponse(BaseModel):
    """Sourced product limits used to bound the Q1 acceptance grid."""

    model_config = ConfigDict(extra="forbid")

    vehicle_tag: str
    vehicle_name: str
    catalogue_source: str
    inclination_min_deg: float
    inclination_nominal_deg: float
    inclination_max_deg: float
    altitude_min_km: float
    altitude_nominal_km: float
    altitude_max_km: float


class InsertionAcceptanceCellResponse(BaseModel):
    """One server-derived min/nominal/max P3 reachability cell."""

    model_config = ConfigDict(extra="forbid")

    altitude_axis: str
    inclination_axis: str
    altitude_km: float
    inclination_deg: float
    injection_case_id: str
    attempted_opportunity_count: int
    reachable_opportunity_count: int
    rejected_opportunity_count: int
    status: str


class MissionInsertionAcceptanceEvidenceResponse(BaseModel):
    """Typed Q1 projection; launch-envelope reachability is computed upstream."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    status: AnalysisStatus
    body_id: str
    recovery_site_id: str
    model_version: str
    launch_envelope: LaunchInsertionEnvelopeResponse
    cells: list[InsertionAcceptanceCellResponse] = Field(default_factory=list)
    reachable_cell_count: int
    whole_envelope_disqualified: bool
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    input_sha256: str | None = None


class SyntheticTargetingCampaignCellResponse(BaseModel):
    """Read-only campaign cell; outcome and miss are always server-derived."""

    model_config = ConfigDict(extra="forbid")

    recovery_site_id: str
    vehicle_tag: str
    vehicle_name: str
    altitude_axis: str
    inclination_axis: str
    altitude_km: float
    inclination_deg: float
    synthetic_raan_deg: float
    outcome: str
    touchdown_target_miss_m: float | None = None
    commanded_delta_v_m_s: float | None = None
    in_plane_pointing_offset_deg: float | None = None


class SyntheticTargetingCampaignSiteSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_site_id: str
    inside_preliminary_polygon_count: int
    within_200_km_screening_gate_count: int
    target_miss_count: int
    no_p3_opportunity_count: int


class MissionSyntheticTargetingCampaignResponse(BaseModel):
    """Campaign evidence for Q1; nominal hits are explicitly not containment."""

    model_config = ConfigDict(extra="forbid")

    campaign_version: str
    artifact_sha256: str
    total_cell_count: int
    elapsed_ms: int
    selected_raan_deg: float
    available_raan_deg: list[float] = Field(default_factory=list)
    site_summaries: list[SyntheticTargetingCampaignSiteSummaryResponse] = Field(default_factory=list)
    grid_cells: list[SyntheticTargetingCampaignCellResponse] = Field(default_factory=list)
    nominal_hits: list[SyntheticTargetingCampaignCellResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class MissionSyntheticTargetingCampaignRawResponse(BaseModel):
    """Explicit on-demand access to the immutable standalone campaign artefact."""

    model_config = ConfigDict(extra="forbid")

    artifact_sha256: str
    campaign: SyntheticTargetingCampaignResult


class GeographicEntrySampleResponse(BaseModel):
    """Read-only projection of one P4 atmospheric lineage outcome."""

    model_config = ConfigDict(extra="forbid")

    lineage_id: str
    eip_epoch_utc: str
    eip_reference_frame: str
    outcome: str
    stability_accepted: bool
    initial_fpa_deg: float
    initial_speed_m_s: float
    end_epoch_utc: str | None = None
    end_latitude_deg: float | None = None
    end_longitude_deg: float | None = None
    end_altitude_m: float | None = None
    downrange_m: float | None = None
    crossrange_m: float | None = None
    peak_heating_rate_w_m2: float | None = None
    heat_load_j_m2: float | None = None
    peak_deceleration_g: float | None = None
    peak_dynamic_pressure_pa: float | None = None
    time_to_subsonic_s: float | None = None
    # `trace` is deliberately absent. Each stored sample carries up to 240 trace
    # points, so projecting them made this endpoint 2.6 MB for 55 samples while no
    # consumer read them: the trace is rendered server-side by
    # `build_geographic_entry_plot`, which reads the record directly. The raw trace
    # stays in the result store as evidence and remains reachable through the raw
    # evidence drawer.


class GeographicEntryCorridorComparisonResponse(BaseModel):
    """Stored comparison of P4 intercepts with the upstream P3 EIP screen."""

    model_config = ConfigDict(extra="forbid")

    eip_corridor_minimum_latitude_deg: float
    eip_corridor_maximum_latitude_deg: float
    eip_corridor_central_longitude_deg: float
    eip_corridor_longitude_half_width_deg: float
    surface_intercept_count: int
    surface_intercept_inside_eip_corridor_count: int
    surface_intercept_downrange_min_m: float | None = None
    surface_intercept_downrange_max_m: float | None = None
    surface_intercept_latitude_min_deg: float | None = None
    surface_intercept_latitude_max_deg: float | None = None
    surface_intercept_longitude_min_deg: float | None = None
    surface_intercept_longitude_max_deg: float | None = None


class MissionGeographicEntryEvidenceResponse(BaseModel):
    """Typed P4 geographic-entry evidence projected from body-scoped records."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    entry_interface_result_id: str
    status: AnalysisStatus
    body_id: str
    mode: str
    model_version: str
    reference_frame: str
    attempted_sample_count: int
    surface_intercept_count: int
    skip_out_count: int
    duration_limit_exceeded_count: int
    stability_rejection_count: int
    solver_failure_count: int
    representative_lineage_id: str | None = None
    vehicle_maturity: str
    vehicle_source: str
    atmosphere_model: str
    environment_maturity: str
    environment_source: str
    eip_corridor_intercept_comparison: GeographicEntryCorridorComparisonResponse | None = None
    samples: list[GeographicEntrySampleResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    input_sha256: str | None = None
    frame_transform: str | None = None
    longitudinal_comparison: str | None = None


class GeographicDescentSampleResponse(BaseModel):
    """Read-only projection of one P5 deployment, touchdown and classification outcome."""

    model_config = ConfigDict(extra="forbid")

    lineage_id: str
    outcome: str
    deployment_time_s: float | None = None
    deployment_latitude_deg: float | None = None
    deployment_longitude_deg: float | None = None
    deployment_altitude_m: float | None = None
    deployment_mach: float | None = None
    deployment_dynamic_pressure_pa: float | None = None
    deployment_vertical_rate_m_s: float | None = None
    touchdown_time_s: float | None = None
    touchdown_latitude_deg: float | None = None
    touchdown_longitude_deg: float | None = None
    touchdown_speed_m_s: float | None = None
    footprint_offset_north_m: float | None = None
    footprint_offset_east_m: float | None = None
    wind_drift_north_m: float | None = None
    wind_drift_east_m: float | None = None
    touchdown_inside_permitted_polygon: bool | None = None
    touchdown_inside_exclusion: bool | None = None


class GeographicVertexResponse(BaseModel):
    """One WGS-84 geographic vertex projected from a recovery record."""

    model_config = ConfigDict(extra="forbid")

    latitude_deg: float
    longitude_deg: float


class RecoveryAreaResponse(BaseModel):
    """Declared recovery geometry, including its authority and provenance state."""

    model_config = ConfigDict(extra="forbid")

    area_id: str
    status: str
    permitted_polygon: list[GeographicVertexResponse] = Field(default_factory=list)
    exclusion_polygons: list[list[GeographicVertexResponse]] = Field(default_factory=list)
    target: GeographicVertexResponse | None = None
    authority: str | None = None
    source: str
    limitations: list[str] = Field(default_factory=list)


class RecoveryLinkedEipEnvelopeResponse(BaseModel):
    """Required EIP envelope derived from the declared recovery geometry."""

    model_config = ConfigDict(extra="forbid")

    status: str
    vertices: list[GeographicVertexResponse] = Field(default_factory=list)
    source_recovery_area_id: str
    limitations: list[str] = Field(default_factory=list)


class EvidenceCaveatResponse(BaseModel):
    """One derived reading caveat, evaluated server-side against the record.

    Consumers render `statement` verbatim and map `severity` onto the design
    system's status vocabulary. No consumer authors the text: see
    `schema.oed.EvidenceCaveat`.
    """

    model_config = ConfigDict(extra="forbid")

    severity: str
    statement: str
    basis_fields: list[str]


class RecoveryFunnelResponse(BaseModel):
    """Server-projected P3-to-P5 attrition for the recovery closure funnel."""

    model_config = ConfigDict(extra="forbid")

    attempted_candidate_count: int
    reachable_opportunity_count: int
    corridor_attrition_count: int
    surface_intercept_count: int
    surface_attrition_count: int
    touchdown_count: int
    touchdown_attrition_count: int
    touchdown_inside_permitted_area_count: int | None = None
    containment_attrition_count: int | None = None


class MissionGeographicDescentEvidenceResponse(BaseModel):
    """Typed P5 descent and containment evidence projected from body-scoped records."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    entry_descent_result_id: str
    status: AnalysisStatus
    body_id: str
    mode: str
    model_version: str
    attempted_sample_count: int
    touchdown_inside_permitted_area_count: int
    touchdown_outside_permitted_area_count: int
    recovery_geometry_open_count: int
    deployment_envelope_missed_count: int
    entry_terminal_non_surface_count: int
    solver_failure_count: int
    recovery_area_id: str
    recovery_area_status: str
    recovery_linked_eip_envelope_status: str
    recovery_area: RecoveryAreaResponse
    recovery_linked_eip_envelope: RecoveryLinkedEipEnvelopeResponse
    recovery_corridor_overlaps_declared: bool | None = None
    funnel: RecoveryFunnelResponse
    representative_lineage_id: str | None = None
    # Track characterisation. Present only when the upstream entry record carries
    # the geometry to support it; absent rather than zero when it does not.
    #
    # Both quantities are on one convention: a sphere of radius equal to the
    # WGS-84 semi-major axis, matching the kernel's entry integration. The
    # bearing is a spherical great-circle azimuth, not an ellipsoidal geodesic
    # azimuth, and the downrange is the kernel's own central-angle value.
    track_bearing_median_deg: float | None = None
    downrange_min_m: float | None = None
    downrange_max_m: float | None = None
    samples: list[GeographicDescentSampleResponse] = Field(default_factory=list)
    caveats: list[EvidenceCaveatResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    input_sha256: str | None = None


class CoupledDispersionIntervalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    successes: int
    denominator: int
    confidence_level: float
    lower: float
    upper: float


class CoupledDispersionErrorBudgetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group: str
    standard_deviation: float | None = None
    correlation_basis: str
    variance_fraction: float


class CoupledDispersionSampleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_id: str
    parent_lineage_id: str
    terminal_outcome: str
    eip_latitude_deg: float | None = None
    eip_longitude_deg: float | None = None
    touchdown_latitude_deg: float | None = None
    touchdown_longitude_deg: float | None = None
    touchdown_speed_m_s: float | None = None
    footprint_offset_north_m: float | None = None
    footprint_offset_east_m: float | None = None


class MissionCoupledDispersionEvidenceResponse(BaseModel):
    """Typed P6 full-chain correlated screening evidence."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    status: AnalysisStatus
    body_id: str
    mode: str
    model_version: str
    attempted_sample_count: int
    parent_population_count: int
    opportunity_count: int
    terminal_outcome_counts: dict[str, int]
    opportunity_estimator_basis: str
    opportunity_interval: CoupledDispersionIntervalResponse
    containment_interval: CoupledDispersionIntervalResponse | None = None
    containment_status: str
    convergence_met: bool
    convergence_batches: list[float]
    sample_seed: int
    correlation_variable_order: list[str]
    error_budget: list[CoupledDispersionErrorBudgetResponse]
    detailed_sample_sha256: str
    samples: list[CoupledDispersionSampleResponse] = Field(default_factory=list)
    caveats: list[EvidenceCaveatResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    input_sha256: str | None = None


class SafetyPopulationZoneRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zone_id: str
    name: str
    radius_km: float | None = None
    distance_to_eip_km: float | None = None
    population_density_per_km2: float | None = None
    estimated_population_in_ellipse: float | None = None
    source: str | None = None
    confidence: str | None = None
    matched: bool = False


class SafetyDecisionDriverRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    status: AnalysisStatus
    value: str
    detail: str
    evidence: str
    action_to_close: str


class RecoveryTargetingEvidence(BaseModel):
    """Scenario-native controlled-recovery targeting and containment evidence."""

    model_config = ConfigDict(extra="forbid")

    status: str
    result_id: str
    zone_id: str
    zone_label: str
    zone_maturity: str
    zone_authority: str | None = None
    zone_source_refs: list[str] = Field(default_factory=list)
    zone_boundary: list[dict[str, float]] = Field(default_factory=list)
    zone_radius_km: float
    coastal_keepout_km: float | None = None
    selected_launch_vehicle: str | None = None
    selected_launch_provider: str | None = None
    selected_orbit_altitude_km: float
    selected_orbit_inclination_deg: float
    plane_access: bool
    plane_access_margin_deg: float
    orbit_period_min: float
    nominal_opportunities_per_day: int
    nominal_opportunity_spacing_hr: float | None = None
    launch_state_complete: bool
    missing_launch_state_fields: list[str] = Field(default_factory=list)
    launch_raan_deg: float | None = None
    launch_epoch_utc: str | None = None
    launch_argument_of_latitude_deg: float | None = None
    burn_lat_deg: float
    burn_lon_deg: float
    eip_lat_deg: float
    eip_lon_deg: float
    recovery_lat_deg: float
    recovery_lon_deg: float
    entry_downrange_km: float
    containment_probability: float | None = None
    containment_threshold: float
    containment_pass: bool | None = None
    retained_landing_samples: int
    confidence_sigma: float
    ellipse_major_radius_km: float | None = None
    ellipse_minor_radius_km: float | None = None
    delta_v_margin_ms: float | None = None
    propulsion_margin_pass: bool | None = None
    guidance_dispersion_qualified: bool
    targeting_closed: bool
    warnings: list[str] = Field(default_factory=list)


class SafetyReentryEvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    evidence_authority: Literal["native", "legacy_adapter"] = "legacy_adapter"
    legacy_adapter_id: str | None = None
    verdict: Literal["HOLD", "OPEN", "CLOSED"] | None = None
    confidence: str | None = None
    critical_blocker: str | None = None
    decision_drivers: list[SafetyDecisionDriverRow] = Field(default_factory=list)
    controlled_return: ControlledReturnDecisionEvidence | None = None
    selected_architecture: str = "unknown"
    selected_concept: str = "unknown"
    selected_launch_vehicle: str | None = None
    selected_host_platform_key: str | None = None
    mission_handoff_result_id: str | None = None
    dispersion_result_id: str | None = None
    eip_source_result_ids: list[str] = Field(default_factory=list)
    eip_definition: str | None = None
    eip_confidence_basis: str | None = None
    eip_sigma_level: float | None = None
    entry_interface_altitude_km: float | None = None
    eip_lat_deg: float | None = None
    eip_lon_deg: float | None = None
    nominal_fpa_deg: float | None = None
    nominal_velocity_ms: float | None = None
    ballistic_coefficient_kg_m2: float | None = None
    entry_mass_kg: float | None = None
    drag_coefficient_cd: float | None = None
    reference_diameter_m: float | None = None
    recovery_lat_deg: float | None = None
    recovery_lon_deg: float | None = None
    entry_downrange_km: float | None = None
    recovery_distance_km: float | None = None
    sigma_alongtrack_m: float | None = None
    sigma_crosstrack_m: float | None = None
    sigma_north_m: float | None = None
    sigma_east_m: float | None = None
    sigma_lat_m: float | None = None
    sigma_lon_m: float | None = None
    ellipse_major_sigma_m: float | None = None
    ellipse_minor_sigma_m: float | None = None
    ellipse_azimuth_deg: float | None = None
    ellipse_major_sigma_source: str | None = None
    ellipse_minor_sigma_source: str | None = None
    ellipse_major_assumption_fraction: float | None = None
    ellipse_minor_assumption_fraction: float | None = None
    ellipse_major_axis_m: float | None = None
    ellipse_minor_axis_m: float | None = None
    ellipse_area_km2: float | None = None
    ground_track_azimuth_deg: float | None = None
    assumed_crosstrack_sigma_m: float | None = None
    trajectory_propagation_model: str | None = None
    crosstrack_source: str | None = None
    dispersion_tail_handling_policy: str | None = None
    dispersion_attempted_sample_count: int | None = None
    dispersion_excluded_sample_count: int | None = None
    sample_count: int | None = None
    feasible_count: int | None = None
    expected_casualty_ec: float | None = None
    expected_casualty_threshold: float = 1.0e-4
    expected_casualty_margin: float | None = None
    expected_casualty_entry_downrange_km: float | None = None
    population_zone: str | None = None
    population_density_per_km2: float | None = None
    estimated_population_in_ellipse: float | None = None
    population_zones: list[SafetyPopulationZoneRow] = Field(default_factory=list)
    recovery_targeting: RecoveryTargetingEvidence | None = None
    return_vehicle_guidance_targeting: AnalysisResultRecord | None = None
    notes: list[str] = Field(default_factory=list)


_SAFETY_REENTRY_V2_FIELDS = {
    name: (field.annotation, field)
    for name, field in SafetyReentryEvidenceResponse.model_fields.items()
    if name not in {"schema_version", "selected_architecture"}
}
SafetyReentryEvidenceV2Response = create_model(
    "SafetyReentryEvidenceV2Response",
    __config__=ConfigDict(extra="forbid"),
    __module__=__name__,
    schema_version=(Literal["2.0"], "2.0"),
    selected_scenario=(ScenarioIdentityResponse | None, None),
    **_SAFETY_REENTRY_V2_FIELDS,
)


class MissionClosureDriverRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    status: str
    value: str
    detail: str
    evidence: str
    owner: str
    due_date: str
    action_to_close: str


class MissionClosureAssumptionRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    assumption: str
    value: str
    source: str


class MissionOrbitAccessSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    launch_vehicle: str | None = None
    launch_provider: str | None = None
    launch_schedule: str | None = None
    launch_rideshare: bool | None = None
    selected_launch_nominal_inclination_deg: float | None = None
    selected_launch_nominal_altitude_km: float | None = None
    selected_platform_vendor: str | None = None
    selected_platform_model: str | None = None
    selected_platform_form_factor: str | None = None
    selected_platform_orbit_alt_km: float | None = None
    selected_platform_available_payload_volume_u: float | None = None
    selected_platform_max_payload_mass_kg: float | None = None
    selected_platform_max_prop_kg: float | None = None
    selected_platform_isp_s: float | None = None
    selected_platform_thrust_n: float | None = None
    selected_platform_burn_power_w: float | None = None
    selected_platform_avg_power_w: float | None = None
    payload_volume_required_u: float | None = None
    payload_mass_required_kg: float | None = None
    notes: list[str] = Field(default_factory=list)


class SeparationHandoverEvidence(BaseModel):
    """Rendered P4.4 evidence for a native two-propagated-body handover."""

    model_config = ConfigDict(extra="forbid")

    status: str
    carrier_mass_kg: float
    capsule_mass_kg: float
    pre_separation_mass_kg: float
    post_separation_mass_kg: float
    conserved_quantities: list[str] = Field(default_factory=list)
    continuity_quantities: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    evidence_id: str


class IntegratedReuseScreeningEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    tps_strategy: str
    qualified_reflight_cycles: float
    refurbishment_calendar_days: float
    amortized_tps_cost_per_flight_gbp: float
    replaceable_tps_cost_per_flight_gbp: float
    cost_break_even: bool
    warnings: list[str] = Field(default_factory=list)
    evidence_id: str


class MissionClosureEvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    uq_mode: str = "distribution"
    selected_architecture: str = "unknown"
    selected_concept: str = "unknown"
    principal_question: str
    verdict: str
    confidence: str
    critical_blocker: str
    driver_rows: list[MissionClosureDriverRow] = Field(default_factory=list)
    open_items: list[MissionClosureDriverRow] = Field(default_factory=list)
    assumptions: list[MissionClosureAssumptionRow] = Field(default_factory=list)
    selected_scenario_assumptions: list[MissionClosureAssumptionRow] = Field(default_factory=list)
    orbit_access: MissionOrbitAccessSummary = Field(default_factory=MissionOrbitAccessSummary)
    separation_handover: SeparationHandoverEvidence | None = None
    integrated_reuse_screening: IntegratedReuseScreeningEvidence | None = None
    recovery_targeting: RecoveryTargetingEvidence | None = None
    visibility_handoff_result_id: str | None = None
    safety_handoff_result_id: str | None = None


class MissionClosureEvidenceV2Response(BaseModel):
    """Scenario-native Mission Closure evidence without legacy architecture identity."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0"] = "2.0"
    evidence_authority: Literal["native", "legacy_adapter"]
    legacy_adapter_id: str | None = None
    uq_mode: str = "distribution"
    selected_scenario: ScenarioIdentityResponse | None = None
    selected_concept: str = "unknown"
    principal_question: str
    verdict: str
    confidence: str
    critical_blocker: str
    driver_rows: list[MissionClosureDriverRow] = Field(default_factory=list)
    open_items: list[MissionClosureDriverRow] = Field(default_factory=list)
    assumptions: list[MissionClosureAssumptionRow] = Field(default_factory=list)
    selected_scenario_assumptions: list[MissionClosureAssumptionRow] = Field(default_factory=list)
    orbit_access: MissionOrbitAccessSummary = Field(default_factory=MissionOrbitAccessSummary)
    separation_handover: SeparationHandoverEvidence | None = None
    integrated_reuse_screening: IntegratedReuseScreeningEvidence | None = None
    recovery_targeting: RecoveryTargetingEvidence | None = None
    visibility_handoff_result_id: str | None = None
    safety_handoff_result_id: str | None = None
    controlled_return: ControlledReturnDecisionEvidence | None = None


class ProgrammeCostDriverRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row_id: str
    pbs_item: str
    cost_driver: str
    basis: str
    amount_gbp: float | None = None
    schedule_package: str
    closure_driver: str
    source: str
    confidence: str | None = None
    state: str = "evidence"


class ProgrammeScheduleTaskRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str
    task_name: str
    start_date: str
    end_date: str
    duration_weeks: int
    owner: str
    predecessor_task_id: str | None = None
    successor_task_id: str | None = None
    float_weeks: int = 0
    critical: bool = True
    status: str = "valid"
    linked_cost_rows: list[str] = Field(default_factory=list)
    linked_pbs_items: list[str] = Field(default_factory=list)
    source: str = "derived.programme_template"
    milestone_key: str | None = None


class ProgrammeCostReconciliation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected_concept: str = "unknown"
    launch_mass_basis_kg: float | None = None
    bottom_up_evidence_total_gbp: float | None = None
    topdown_p50_gbp: float | None = None
    direct_config_cost_gbp: float | None = None
    hosted_anchor_gbp: float
    hosted_anchor_delta_gbp: float | None = None
    direct_vs_topdown_delta_gbp: float | None = None
    launch_parametric_low_gbp: float | None = None
    launch_parametric_high_gbp: float | None = None
    mission_launch_cost_gbp: float | None = None
    mait_exposure_gbp: float | None = None
    launch_double_count_risk: bool = False
    launch_double_count_note: str | None = None


class ProgrammeMaturityExposureRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: str
    status: str
    row_count: int
    exposure_gbp: float | None = None
    note: str | None = None


class ProgrammeMethodExposureRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: str
    status: str
    row_count: int
    exposure_gbp: float | None = None
    share_pct: float | None = None
    note: str | None = None


class ProgrammeEvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    uq_mode: str = "distribution"
    uq_cost_factor: float = 1.0
    uq_schedule_factor: float = 1.0
    selected_architecture: str = "unknown"
    cost_topdown: AnalysisResultRecord | None = None
    schedule_critical_path: AnalysisResultRecord | None = None
    risk_gate_readiness: AnalysisResultRecord | None = None
    cost_driver_rows: list[ProgrammeCostDriverRow] = Field(default_factory=list)
    schedule_tasks: list[ProgrammeScheduleTaskRow] = Field(default_factory=list)
    launch_cost_per_kg_low_gbp: float
    launch_cost_per_kg_high_gbp: float
    hosted_all_up_anchor_gbp: float
    hosted_all_up_anchor_half_range_gbp: float
    trade_study_topdown_p50_gbp: float | None = None
    trade_study_best_config_cost_gbp: float | None = None
    integrated_reuse_screening: IntegratedReuseScreeningEvidence | None = None
    mission_programme_inputs: dict[str, float] = Field(default_factory=dict)
    cost_reconciliation: ProgrammeCostReconciliation
    procurement_maturity: list[ProgrammeMaturityExposureRow] = Field(default_factory=list)
    method_exposure: list[ProgrammeMethodExposureRow] = Field(default_factory=list)


_PROGRAMME_EVIDENCE_V2_FIELDS = {
    name: (field.annotation, field)
    for name, field in ProgrammeEvidenceResponse.model_fields.items()
    if name not in {"schema_version", "selected_architecture"}
}
ProgrammeEvidenceV2Response = create_model(
    "ProgrammeEvidenceV2Response",
    __config__=ConfigDict(extra="forbid"),
    __module__=__name__,
    schema_version=(Literal["2.0"], "2.0"),
    selected_scenario=(ScenarioIdentityResponse | None, None),
    **_PROGRAMME_EVIDENCE_V2_FIELDS,
)


class TPSCandidateRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material: str
    source: str
    density_kg_m3: float | None = None
    h_abl_j_kg: float | None = None
    k_w_mk: float | None = None
    min_gauge_m: float | None = None
    engineering_correlation_thickness_mm: float | None = None
    penetration_heuristic_thickness_mm: float | None = None
    conduction_constant_property_thickness_mm: float | None = None
    recommended_thickness_mm: float | None = None
    estimated_mass_kg: float | None = None
    recession_depth_mm: float | None = None
    char_depth_mm: float | None = None
    fidelity_method: str | None = None
    fidelity_label: str | None = None
    state: str = "open"
    note: str | None = None


class EntryTPSEvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    uq_mode: str = "distribution"
    uq_thickness_factor: float = 1.0
    selected_architecture: str = "unknown"
    selected_concept: str = "unknown"
    fidelity_method: str | None = None
    fidelity_method_requested: str | None = None
    fidelity_rung: str | None = None
    fidelity_label: str | None = None
    sizing_criterion: str | None = None
    available_fidelity_methods: list[str] = Field(default_factory=list)
    physics_claims: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    deprecation_warnings: list[str] = Field(default_factory=list)
    transient_thermal_response_available: bool | None = None
    surface_boundary_model: str | None = None
    surface_emissivity: float | None = None
    selected_material: str | None = None
    selected_material_requested: str | None = None
    selected_material_evaluated: str | None = None
    required_inputs: list[str] = Field(default_factory=list)
    missing_inputs: list[str] = Field(default_factory=list)
    external_adapter_name: str | None = None
    external_adapter_status: str | None = None
    external_required_outputs: list[str] = Field(default_factory=list)
    material_readiness: dict[str, dict[str, Any]] = Field(default_factory=dict)
    peak_heat_flux_w_m2: float | None = None
    total_heat_load_j_m2: float | None = None
    reference_diameter_m: float | None = None
    entry_duration_s: float | None = None
    selected_trajectory_driver: str | None = None
    recommended_thickness_m: float | None = None
    estimated_tps_mass_kg: float | None = None
    bondline_temperature_limit_k: float | None = None
    payload_temperature_limit_k: float | None = None
    payload_temperature_limit_pass: bool | None = None
    sizing_convergence: dict[str, Any] = Field(default_factory=dict)
    recession_model: str | None = None
    recession_threshold_k: float | None = None
    recession_active_time_s: float | None = None
    recession_depth_m: float | None = None
    recession_coupled_sizing: bool | None = None
    recession_coupling_mode: str | None = None
    char_depth_m: float | None = None
    thermal_depth_basis: str | None = None
    effective_thermal_thickness_m: float | None = None
    remaining_thickness_m: float | None = None
    wall_temperature_time_s: list[float] = Field(default_factory=list)
    wall_temperature_surface_k: list[float] = Field(default_factory=list)
    wall_temperature_backface_k: list[float] = Field(default_factory=list)
    wall_temperature_sample_count: int | None = None
    wall_temperature_time_span_s: float | None = None
    peak_surface_temperature_time_s: float | None = None
    peak_backface_temperature_time_s: float | None = None
    surface_temperature_rise_k: float | None = None
    backface_temperature_rise_k: float | None = None
    in_depth_sensor_depths_m: list[float] = Field(default_factory=list)
    in_depth_temperature_profiles_k: list[list[float]] = Field(default_factory=list)
    in_depth_sensor_count: int | None = None
    in_depth_profile_sample_count: int | None = None
    in_depth_max_depth_m: float | None = None
    in_depth_peak_temperature_k: float | None = None
    in_depth_peak_temperature_time_s: float | None = None
    in_depth_peak_temperature_depth_m: float | None = None
    in_depth_char_fraction_profiles: list[list[float]] = Field(default_factory=list)
    in_depth_char_final_profile: list[float] = Field(default_factory=list)
    in_depth_char_profile_available: bool | None = None
    in_depth_char_peak_fraction: float | None = None
    in_depth_char_peak_depth_m: float | None = None
    peak_surface_temperature_k: float | None = None
    surface_balance_converged: bool | None = None
    max_surface_balance_residual_k: float | None = None
    max_surface_balance_iterations: int | None = None
    pre_recession_peak_backface_temperature_k: float | None = None
    peak_backface_temperature_k: float | None = None
    time_to_biology_limit_s: float | None = None
    candidates: list[TPSCandidateRow] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


_ENTRY_TPS_EVIDENCE_V2_FIELDS = {
    name: (field.annotation, field)
    for name, field in EntryTPSEvidenceResponse.model_fields.items()
    if name not in {"schema_version", "selected_architecture"}
}
EntryTPSEvidenceV2Response = create_model(
    "EntryTPSEvidenceV2Response",
    __config__=ConfigDict(extra="forbid"),
    __module__=__name__,
    schema_version=(Literal["2.0"], "2.0"),
    selected_scenario=(ScenarioIdentityResponse | None, None),
    **_ENTRY_TPS_EVIDENCE_V2_FIELDS,
)


class SystemPBSRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str
    item_name: str
    pbs_code: str | None = None
    parent_item_id: str | None = None
    level: int = 0
    is_rollup: bool = False
    domain: str
    mass_kg: float | None = None
    power_w: float | None = None
    thermal_role: str = "n/a"
    comms_role: str = "n/a"
    procurement_state: str = "open"
    cost_basis: str = "pending"
    closure_driver: str = "system"
    allocation_basis: str = "screening allocation"
    source: str = "mission + analysis evidence"


class ThermalModeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode_id: str
    short: str
    power_peak_w: float | None = None
    power_mean_w: float | None = None
    thermal_min_c: float | None = None
    thermal_max_c: float | None = None
    status: str = "open"
    notes: str | None = None


class PowerModeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode_id: str
    duty_cycle_frac: float
    regime: str = "nominal"
    thermal_case_id: str | None = None
    thermal_case_source: str | None = None
    heater_duty_fraction: float | None = None
    payload_w: float | None = None
    heater_w: float | None = None
    bus_w: float | None = None
    comms_w: float | None = None
    adcs_w: float | None = None
    propulsion_w: float | None = None
    total_w: float | None = None
    average_w: float | None = None
    peak_w: float | None = None
    peak_components_w: dict[str, float] = Field(default_factory=dict)
    margin_w: float | None = None
    basis: str | None = None
    source: str | None = None
    concern: str | None = None
    status: str = "open"


class KitVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    form_factor: str | None = None
    power_budget_w: float | None = None
    power_budget_source: str | None = None
    power_budget_placeholder: bool = False
    peak_margin_w: float | None = None
    peak_status: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    required_survival_energy_wh: float | None = None
    available_survival_energy_wh: float | None = None
    survival_energy_margin_wh: float | None = None
    survival_status: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    closes_at_kit_class: bool | None = None
    battery_capacity_source: str | None = None


class CommsPayloadOpsRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase: str
    payload_mode: str
    thermal_state: str
    link_path: str
    data_rate_kbps: float | None = None
    contact_windows_per_day: float | None = None
    link_margin_db: float | None = None
    owner: str = "host + payload team"
    constraint: str = "pending"


class SystemTraceRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    function_label: str
    logical_label: str
    physical_label: str
    evidence: str
    status: str = "not_run"
    requirement_ids: list[str] = Field(default_factory=list)


class RequirementTierRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier: str
    min_c: float | None = None
    max_c: float | None = None
    max_duration_h: float | None = None
    recoverable: bool | None = None
    kind: Literal["hard_stop", "preference"] = "hard_stop"
    source: str = ""
    is_sourced: bool = False
    applied_case_ids: list[str] = Field(default_factory=list)


class ExcursionBarRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier: str
    delta_c: float
    max_dwell_h: float
    observed_case_id: str | None = None
    observed_time_to_limit_h: float | None = None


class ThermalCaseRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    name: str
    powered: bool
    operating_mode: str | None = None
    heater_enabled: bool | None = None
    host_env_c: float | None = None
    host_env_amplitude_k: float | None = None
    host_env_period_min: float | None = None
    host_eq_sunlit_c: float | None = None
    host_eq_eclipse_c: float | None = None
    orbit_altitude_km: float | None = None
    inclination_deg: float | None = None
    beta_deg: float | None = None
    attitude: str | None = None
    eclipse_fraction: float | None = None
    host_profile_source: str | None = None
    source: str | None = None
    assumption_class: str | None = None
    provider_kind: str | None = None
    boundary_source: str | None = None
    host_authority_state: str | None = None
    fidelity_method: str | None = None
    fidelity_rung: str | None = None
    regime: str | None = None
    situation: str | None = None
    tier_applied: str
    sample_min_c: float | None = None
    sample_max_c: float | None = None
    final_mean_c: float | None = None
    heater_duty_fraction: float | None = None
    time_to_limit_h: float | None = None
    binds: Literal["hot", "cold"] | None = None
    tier_min_c: float | None = None
    tier_max_c: float | None = None
    margin_k: float | None = None
    hot_margin_k: float | None = None
    cold_margin_k: float | None = None
    simulated_duration_h: float | None = None
    no_crossing_within_simulated: bool = False


class HeaterDutyRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    heater_duty_fraction: float | None = None


class HeaterEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    installed_w: float | None = None
    required_w: float | None = None
    sufficient: bool | None = None
    reference_case_id: str | None = None
    reference_duty_fraction: float | None = None
    source: str | None = None
    basis: str = "conservative first-order bound (setpoint-host delta, single conduction path)"
    per_case_duty: list[HeaterDutyRow] = Field(default_factory=list)


class SunPointingStateRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str | None = None
    cold_margin_k: float | None = None
    time_to_limit_h: float | None = None


class SunPointingCaseRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    nadir_cold_margin_k: float | None = None
    sun_pointing_cold_margin_k: float | None = None
    nadir_time_to_limit_h: float | None = None
    sun_pointing_time_to_limit_h: float | None = None
    delta_cold_margin_k: float | None = None
    delta_time_to_limit_h: float | None = None


class SunPointingWhatIf(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basis: str = "host-boundary-temperature proxy for attitude"
    host_boundary_delta_c: float | None = None
    case_summaries: list[SunPointingCaseRow] = Field(default_factory=list)
    nadir: SunPointingStateRow | None = None
    sun_pointing: SunPointingStateRow | None = None
    delta: SunPointingStateRow | None = None


class FreeSurfaceFluxSensitivityRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attitude: str
    radiator_area_m2: float
    host_mean_c: float | None = None
    hot_margin_k: float | None = None
    cold_margin_k: float | None = None


class FreeSurfaceFluxSensitivity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hot_case_id: str | None = None
    cold_case_id: str | None = None
    optics_source: str | None = None
    nominal_radiator_area_m2: float | None = None
    note: str | None = None
    rows: list[FreeSurfaceFluxSensitivityRow] = Field(default_factory=list)


class ThermalInterfaceRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    icd_item: str
    payload_demand: str
    platform_basis: str
    state: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    is_backed: bool = False
    action_to_close: str | None = None
    evidence_result_id: str | None = None
    coupling_from_node: int | None = None
    coupling_to_node: int | None = None
    g_low_w_k: float | None = None
    g_nominal_w_k: float | None = None
    g_high_w_k: float | None = None
    rationale: str | None = None


class ConductanceVariantRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant: Literal["low", "nominal", "high"]
    cold_margin_k: float | None = None
    hot_margin_k: float | None = None
    binds: Literal["hot", "cold"] | None = None
    note: str | None = None


class ThermalClosureEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fidelity_method: str | None = None
    fidelity_rung: str | None = None
    provider_kind: str | None = None
    catalogue_maturity: str | None = None
    stiffness_ratio: float | None = None
    force_radau_used: bool | None = None
    physics_claims: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    hot_margin_k: float | None = None
    hot_case_id: str | None = None
    cold_margin_k: float | None = None
    cold_case_id: str | None = None
    summary_margin_k: float | None = None
    band_status: str | None = None
    binding_side: Literal["hot", "cold"] | None = None
    binding_response: str | None = None
    sensitivity_kind: Literal["conductance", "radiator"] | None = None
    conductance_sensitivity: list[ConductanceVariantRow] = Field(default_factory=list)
    radiator_sensitivity: FreeSurfaceFluxSensitivity | None = None
    interface_demand: list[ThermalInterfaceRow] = Field(default_factory=list)


class PayloadSubverdictRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    science_quality: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    survival: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"


class ThreeTierVerdictRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bus: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    payload: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    science: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    confidence: str = "medium"
    critical_blocker: str = ""


class ScienceReturnStoragePoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: float
    fill_mb: float | None = None
    fill_pct: float | None = None


class ScienceReturnTierReturn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    l0: float | None = None
    l1: float | None = None
    l2: float | None = None
    l3: float | None = None
    l0_state: Literal["returns", "partial", "best_effort", "na"] = "na"
    l1_state: Literal["returns", "partial", "best_effort", "na"] = "na"
    l2_state: Literal["returns", "partial", "best_effort", "na"] = "na"
    l3_state: Literal["returns", "partial", "best_effort", "na"] = "na"


class ScienceReturnGenerationSourceRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    rate_mb: float | None = None
    tier: str | None = None
    source: str | None = None


class ScienceReturnTierBreakdownRow(BaseModel):
    """Per-priority-level data accounting behind the return percentage.

    generated/returned/dropped are mission-total decimal megabytes (MB); the
    return_pct is returned/generated. This is the arithmetic that justifies the
    L0->L3 summary shown in the primary evidence region.
    """

    model_config = ConfigDict(extra="forbid")

    tier: str
    content: str
    generated_mb: float | None = None
    returned_mb: float | None = None
    dropped_mb: float | None = None
    return_pct: float | None = None
    state: Literal["returns", "partial", "best_effort", "na"] = "na"


class ScienceReturnEvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    uq_mode: str = "distribution"
    selected_architecture: str = "unknown"
    selected_concept: str = "unknown"
    verdict: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    confidence: str = "medium"
    critical_blocker: str = ""
    storage_peak_pct: float | None = None
    storage_series: list[ScienceReturnStoragePoint] = Field(default_factory=list)
    generation_sources: list[ScienceReturnGenerationSourceRow] = Field(default_factory=list)
    gen_per_orbit_mb: float | None = Field(
        default=None,
        description="Generated data per orbit in decimal megabytes (MB).",
    )
    downlink_per_orbit_mb: float | None = Field(
        default=None,
        description="Downlinked data per orbit in decimal megabytes (MB).",
    )
    net_per_orbit_mb: float | None = Field(
        default=None,
        description="Generation minus downlink per orbit in decimal megabytes (MB).",
    )
    tiers: ScienceReturnTierReturn = Field(default_factory=ScienceReturnTierReturn)
    tier_breakdown: list[ScienceReturnTierBreakdownRow] = Field(default_factory=list)
    mvp_returns: bool | None = None
    link_margin_db: float | None = None
    downlink_rate_kbps: float | None = None
    operational_period_days: float | None = Field(default=None, gt=0)
    contact_windows_per_day: float | None = Field(default=None, ge=0)
    contact_duration_min: float | None = Field(default=None, ge=0)
    contact_minutes_per_day: float | None = Field(default=None, ge=0)
    contact_time_basis: Literal["explicit_daily", "not_available"] = "not_available"
    storage_capacity_gb: float | None = None
    total_generation_kbps: float | None = None
    tier_split_source: str | None = None
    sources: list[str] = Field(default_factory=list)
    open_actions: list[str] = Field(default_factory=list)


_SCIENCE_RETURN_V2_FIELDS = {
    name: (field.annotation, field)
    for name, field in ScienceReturnEvidenceResponse.model_fields.items()
    if name not in {"schema_version", "selected_architecture"}
}
ScienceReturnEvidenceV2Response = create_model(
    "ScienceReturnEvidenceV2Response",
    __config__=ConfigDict(extra="forbid"),
    __module__=__name__,
    schema_version=(Literal["2.0"], "2.0"),
    selected_scenario=(ScenarioIdentityResponse | None, None),
    **_SCIENCE_RETURN_V2_FIELDS,
)


class PayloadSurvivalEvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    uq_mode: str = "distribution"
    selected_architecture: str = "unknown"
    selected_concept: str = "unknown"
    envelope_display_name: str = "Mission spec"
    envelope_provenance: Literal[
        "catalogue_preset",
        "mission_declared",
        "mission_derived",
    ] = "mission_derived"
    verdict: ThreeTierVerdictRow = Field(default_factory=ThreeTierVerdictRow)
    payload_subverdicts: PayloadSubverdictRow = Field(default_factory=PayloadSubverdictRow)
    ladder: list[RequirementTierRow] = Field(default_factory=list)
    excursion: list[ExcursionBarRow] = Field(default_factory=list)
    thermal_fidelity_method: str | None = None
    thermal_fidelity_rung: str | None = None
    available_thermal_fidelities: list[str] = Field(default_factory=list)
    thermal_physics_claims: list[str] = Field(default_factory=list)
    thermal_limitations: list[str] = Field(default_factory=list)
    thermal_required_inputs: list[str] = Field(default_factory=list)
    cases: list[ThermalCaseRow] = Field(default_factory=list)
    heater: HeaterEvidence = Field(default_factory=HeaterEvidence)
    sun_pointing_whatif: SunPointingWhatIf = Field(default_factory=SunPointingWhatIf)
    free_surface_flux_sensitivity: FreeSurfaceFluxSensitivity | None = None
    hot_margin_k: float | None = None
    cold_margin_k: float | None = None
    gradient_k: float | None = None
    gradient_tolerance_k: float | None = None
    hot_limit_c: float | None = None
    cold_limit_c: float | None = None
    hot_worst_case_id: str | None = None
    cold_worst_case_id: str | None = None
    band_status: str | None = None
    biology_limits_source: str | None = None
    survival_energy_required_wh: float | None = None
    survival_energy_available_wh: float | None = None
    survival_energy_margin_wh: float | None = None
    survival_energy_pass: bool | None = None
    survival_energy_basis: str | None = None
    power_modes: list[PowerModeRow] = Field(default_factory=list)
    kit_verdict: KitVerdict = Field(default_factory=KitVerdict)
    open_actions: list[str] = Field(default_factory=list)


_PAYLOAD_SURVIVAL_V2_FIELDS = {
    name: (field.annotation, field)
    for name, field in PayloadSurvivalEvidenceResponse.model_fields.items()
    if name not in {"schema_version", "selected_architecture"}
}
PayloadSurvivalEvidenceV2Response = create_model(
    "PayloadSurvivalEvidenceV2Response",
    __config__=ConfigDict(extra="forbid"),
    __module__=__name__,
    schema_version=(Literal["2.0"], "2.0"),
    selected_scenario=(ScenarioIdentityResponse | None, None),
    **_PAYLOAD_SURVIVAL_V2_FIELDS,
)


class ThermalCaseTransientResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    tier_applied: str = "science_quality"
    tier_min_c: float | None = None
    tier_max_c: float | None = None
    time_to_limit_h: float | None = None
    simulated_duration_h: float | None = None
    crossing_side: Literal["hot", "cold"] | None = None
    crossing_temp_c: float | None = None
    t_h: list[float] = Field(default_factory=list)
    sample_c: list[float] = Field(default_factory=list)


class SystemPhysicalEvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    uq_mode: str = "distribution"
    uq_margin_factor: float = 1.0
    selected_architecture: str = "unknown"
    selected_concept: str = "unknown"
    envelope_display_name: str = "Mission spec"
    envelope_provenance: Literal[
        "catalogue_preset",
        "mission_declared",
        "mission_derived",
    ] = "mission_derived"
    thermal_fidelity_method: str | None = None
    thermal_fidelity_rung: str | None = None
    available_thermal_fidelities: list[str] = Field(default_factory=list)
    thermal_physics_claims: list[str] = Field(default_factory=list)
    thermal_limitations: list[str] = Field(default_factory=list)
    mass_budget: AnalysisResultRecord | None = None
    power_budget: AnalysisResultRecord | None = None
    pointing_budget: AnalysisResultRecord | None = None
    comms_link_margin: AnalysisResultRecord | None = None
    science_return_result: AnalysisResultRecord | None = None
    deorbit_disposal: AnalysisResultRecord | None = None
    payload_thermal_control: AnalysisResultRecord | None = None
    return_vehicle_mass_fraction: AnalysisResultRecord | None = None
    return_vehicle_subsystem_survivability: AnalysisResultRecord | None = None
    thermal_closure: ThermalClosureEvidence | None = None
    pbs_rows: list[SystemPBSRow] = Field(default_factory=list)
    thermal_modes: list[ThermalModeRow] = Field(default_factory=list)
    power_modes: list[PowerModeRow] = Field(default_factory=list)
    kit_verdict: KitVerdict = Field(default_factory=KitVerdict)
    trace_rows: list[SystemTraceRow] = Field(default_factory=list)
    payload_temp_target_c: float = 37.0
    payload_temp_tolerance_c: float = 2.0
    open_actions: list[str] = Field(default_factory=list)


_SYSTEM_PHYSICAL_V2_FIELDS = {
    name: (field.annotation, field)
    for name, field in SystemPhysicalEvidenceResponse.model_fields.items()
    if name not in {"schema_version", "selected_architecture"}
}
SystemPhysicalEvidenceV2Response = create_model(
    "SystemPhysicalEvidenceV2Response",
    __config__=ConfigDict(extra="forbid"),
    __module__=__name__,
    schema_version=(Literal["2.0"], "2.0"),
    selected_scenario=(ScenarioIdentityResponse | None, None),
    **_SYSTEM_PHYSICAL_V2_FIELDS,
)


class AnalysisStackSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "default"
    uq_mode_default: str = "distribution"
    entry_tps_fidelity: str | None = None
    thermal_fidelity: str | None = None
    selected_tps_material: str | None = None
    module_methods: dict[str, str] = Field(default_factory=dict)


class AccommodationBasisRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    interface_area: str
    platform_basis: str
    source: str
    status: str = "not_run"
    note: str | None = None


class CompatibilityRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    area: str
    label: str
    criticality: str = "important"
    state: str = "not_run"
    is_backed: bool = False
    has_workaround: bool = False
    display_state: str = "NO DATA"
    payload_demand: str
    platform_basis: str
    limiting_factor: str | None = None
    performance_impact: str | None = None
    evidence_result_id: str | None = None
    route: str | None = None
    action_to_close: str | None = None


class OpenInterfaceChallenge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    area: str
    severity: str = "open"
    challenge: str
    action_to_close: str
    owner: str = "systems"
    route: str | None = None
    evidence_result_id: str | None = None


class ConopsTimelineRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    lane: str
    phase_index_start: int
    phase_index_end: int
    start_day: float | None = None
    end_day: float | None = None
    timing_basis: str = "ordinal-only"
    mode: str
    state: str = "not_run"
    related_areas: list[str] = Field(default_factory=list)
    evidence_result_id: str | None = None
    duration_basis: str = "Mission phase declaration"
    source_evidence_ids: list[str] = Field(default_factory=list)
    power_demand_w: float | None = None
    power_available_w: float | None = None
    data_generated_mb: float | None = None
    downlink_capacity_mb: float | None = None
    recurring_activity: bool = False


class ConopsServiceBindingRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    provider: str | None = None


class ConopsPhaseServicesRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment: ConopsServiceBindingRow
    thermal_boundary: ConopsServiceBindingRow
    power: ConopsServiceBindingRow
    data: ConopsServiceBindingRow


class ConopsPhaseRolesRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner: str
    operator: str
    manoeuvre_executor: str
    licence_holder: str


class ConopsPhaseRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase_id: str
    label: str
    sequence_index: int
    phase_type: str | None = None
    body_id: str | None = None
    phase_kind: str | None = None
    predecessor_ids: list[str] = Field(default_factory=list)
    services: ConopsPhaseServicesRow | None = None
    roles: ConopsPhaseRolesRow | None = None
    start_day: float | None = None
    end_day: float | None = None
    duration_days: float | None = None
    duration_lower_days: float | None = None
    duration_upper_days: float | None = None
    timing_basis: str = "ordinal-only"
    owner: str | None = None
    host_role: str | None = None
    payload_role: str | None = None
    entry_condition: str | None = None
    exit_condition: str | None = None
    linked_mode_ids: list[str] = Field(default_factory=list)
    interface_focus: list[str] = Field(default_factory=list)
    source: str = "mission.mission_phases"
    duration_basis: str = "Mission phase declaration"
    source_evidence_ids: list[str] = Field(default_factory=list)
    power_mode_id: str | None = None
    power_average_w: float | None = None
    power_peak_w: float | None = None
    power_demand_w: float | None = None
    power_available_w: float | None = None
    power_margin_w: float | None = None
    data_generated_mb: float | None = None
    downlink_capacity_mb: float | None = None
    data_margin_mb: float | None = None
    recurring_activity: bool = False


class ConopsModeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode_id: str
    mode_label: str
    mode_type: str = "payload"
    active_phase_ids: list[str] = Field(default_factory=list)
    criticality: str | None = None
    thermal_state: str | None = None
    power_state: str | None = None
    comms_state: str | None = None
    actions: str | None = None
    entry_condition: str | None = None
    exit_conditions: list[str] = Field(default_factory=list)
    evidence_source: str = "MISSION operational_states"


class ConopsTraceLinkRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    phase_id: str
    mode_id: str | None = None
    function_label: str
    logical_label: str
    physical_label: str
    requirement_ids: list[str] = Field(default_factory=list)
    evidence_result_ids: list[str] = Field(default_factory=list)
    status: str = "not_run"
    action_to_close: str | None = None


class ConopsInterfaceRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    phase_id: str
    interface_area: str
    payload_demand: str
    host_or_provider_authority: str
    compatibility_area: str
    state: str = "not_run"
    display_state: str = "NO DATA"
    is_backed: bool = False
    impact: str | None = None
    evidence_result_id: str | None = None
    route: str | None = None
    action_to_close: str | None = None


class VisibilityStationGeometryRow(BaseModel):
    """Typed station evidence over the visibility analysis sample."""

    model_config = ConfigDict(extra="forbid")

    station_id: str = Field(min_length=1)
    sample_contact_minutes: float | None = Field(default=None, ge=0)
    sample_window_count: int | None = Field(default=None, ge=0)
    max_elevation_deg: float | None = Field(default=None, ge=0, le=90)


class VisibilityClosureResponse(BaseModel):
    """Typed operational closure contract consumed by the Visibility route.

    Geometry, cadence, ConOps coverage, and data-return evidence have separate
    fields so a geometrically valid result cannot be mistaken for operational
    closure. Nullable fields are explicit missing evidence, not permission for
    an API or UI consumer to derive a replacement value.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    run_context: ScenarioRunContext | None = None
    operational_verdict: Literal["CLOSED", "OPEN"] = "OPEN"
    confidence: Literal["high", "medium", "low"] = "low"
    critical_blocker: str | None = None
    geometry_verdict: Literal["CONTACT_AVAILABLE", "NO_CONTACT", "UNAVAILABLE"] = (
        "UNAVAILABLE"
    )
    geometry_status: AnalysisStatus | None = None
    geometry_result_id: str | None = None
    geometry_station_count: int = Field(default=0, ge=0)
    geometry_station_ids: list[str] = Field(default_factory=list)
    geometry_sample_basis: Literal["analysis_sample", "not_available"] = (
        "not_available"
    )
    geometry_station_rows: list[VisibilityStationGeometryRow] = Field(
        default_factory=list
    )
    best_sample_contact_minutes: float | None = Field(default=None, ge=0)
    stations_with_contact_count: int | None = Field(default=None, ge=0)
    window_population_count: int | None = Field(default=None, ge=0)
    window_population_source: str | None = None
    operational_period_days: float | None = Field(default=None, gt=0)
    operational_period_source: str | None = None
    time_basis: Literal["explicit_daily", "derived_over_period", "not_available"] = (
        "not_available"
    )
    contact_windows_per_day: float | None = Field(default=None, ge=0)
    contact_minutes_per_window: float | None = Field(default=None, ge=0)
    contact_minutes_per_window_source: str | None = None
    contact_minutes_per_day: float | None = Field(default=None, ge=0)
    contact_minutes_per_day_source: str | None = None
    cadence_source: str | None = None
    required_conops_phase_ids: list[str] = Field(default_factory=list)
    commandability_coverage: Literal["COVERED", "OPEN"] = "OPEN"
    commandability_phase_ids: list[str] = Field(default_factory=list)
    payload_comms_coverage: Literal["COVERED", "OPEN"] = "OPEN"
    payload_comms_phase_ids: list[str] = Field(default_factory=list)
    link_result_id: str | None = None
    link_status: AnalysisStatus | None = None
    link_margin_db: float | None = None
    science_return_result_id: str | None = None
    data_return_result_id: str | None = None
    data_return_status: AnalysisStatus | None = None
    data_return_verdict: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    source_result_ids: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    missing_inputs: list[str] = Field(default_factory=list)
    open_actions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_identity_and_verdicts(self) -> VisibilityClosureResponse:
        if self.run_context is not None and self.run_context.kind != "active_workspace":
            raise ValueError("visibility closure requires an active workspace run context")
        if (
            self.geometry_verdict == "CONTACT_AVAILABLE"
            and (
                self.geometry_status != AnalysisStatus.valid
                or self.geometry_sample_basis != "analysis_sample"
                or not self.geometry_station_rows
            )
        ):
            raise ValueError(
                "contact-available geometry requires valid, sample-scoped station evidence"
            )
        if (
            self.geometry_verdict == "NO_CONTACT"
            and self.geometry_status != AnalysisStatus.warning
        ):
            raise ValueError("no-contact geometry requires warning geometry evidence")
        if self.geometry_station_rows:
            row_ids = [row.station_id for row in self.geometry_station_rows]
            if self.geometry_sample_basis != "analysis_sample":
                raise ValueError("station geometry rows require an analysis sample basis")
            if self.geometry_station_count != len(row_ids):
                raise ValueError("geometry station count must match projected station rows")
            if sorted(self.geometry_station_ids) != sorted(row_ids):
                raise ValueError("geometry station IDs must match projected station rows")
        if self.operational_verdict == "CLOSED":
            closure_complete = all(
                (
                    self.run_context is not None,
                    self.geometry_verdict == "CONTACT_AVAILABLE",
                    self.geometry_status == AnalysisStatus.valid,
                    self.geometry_sample_basis == "analysis_sample",
                    bool(self.geometry_station_rows),
                    self.window_population_count is not None
                    and self.window_population_count > 0,
                    self.operational_period_days is not None,
                    self.time_basis == "explicit_daily",
                    self.contact_windows_per_day is not None
                    and self.contact_windows_per_day > 0,
                    self.contact_minutes_per_window is not None
                    and self.contact_minutes_per_window > 0,
                    self.contact_minutes_per_day is not None
                    and self.contact_minutes_per_day > 0,
                    self.commandability_coverage == "COVERED",
                    bool(self.commandability_phase_ids),
                    self.payload_comms_coverage == "COVERED",
                    bool(self.payload_comms_phase_ids),
                    self.link_status == AnalysisStatus.valid,
                    self.link_margin_db is not None and self.link_margin_db >= 0,
                    self.data_return_status == AnalysisStatus.valid,
                    self.data_return_verdict == "CLOSED",
                    not self.missing_inputs,
                    not self.open_actions,
                )
            )
            if not closure_complete:
                raise ValueError(
                    "closed operational visibility requires complete geometry, cadence, "
                    "ConOps, link, data-return, and context evidence"
                )
        return self


class ConopsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    evidence_authority: Literal["scenario_definition", "legacy_adapter"]
    legacy_adapter_id: str | None = None
    uq_mode: str = "distribution"
    selected_architecture: str = "unknown"
    selected_concept: str = "unknown"
    selected_launch_vehicle: str | None = None
    selected_host_platform_key: str | None = None
    analysis_stack: AnalysisStackSummary
    phases: list[ConopsPhaseRow] = Field(default_factory=list)
    modes: list[ConopsModeRow] = Field(default_factory=list)
    trace_links: list[ConopsTraceLinkRow] = Field(default_factory=list)
    interface_rows: list[ConopsInterfaceRow] = Field(default_factory=list)
    timeline: list[ConopsTimelineRow] = Field(default_factory=list)
    visibility_readiness: VisibilityClosureResponse = Field(
        default_factory=VisibilityClosureResponse
    )
    open_actions: list[str] = Field(default_factory=list)
    data_quality_notes: list[str] = Field(default_factory=list)


_CONOPS_V2_FIELDS = {
    name: (field.annotation, field)
    for name, field in ConopsResponse.model_fields.items()
    if name not in {"schema_version", "selected_architecture"}
}
ConopsV2Response = create_model(
    "ConopsV2Response",
    __config__=ConfigDict(extra="forbid"),
    __module__=__name__,
    schema_version=(Literal["2.0"], "2.0"),
    selected_scenario=(ScenarioIdentityResponse | None, None),
    **_CONOPS_V2_FIELDS,
)


class ArchitectureCompatibilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    uq_mode: str = "distribution"
    selected_architecture: str = "unknown"
    selected_concept: str = "unknown"
    selected_launch_vehicle: str | None = None
    selected_host_platform_key: str | None = None
    decision: str = "incomplete"
    decision_reasons: list[str] = Field(default_factory=list)
    analysis_stack: AnalysisStackSummary
    accommodation_basis: list[AccommodationBasisRow] = Field(default_factory=list)
    compatibility_rows: list[CompatibilityRow] = Field(default_factory=list)
    open_interface_challenges: list[OpenInterfaceChallenge] = Field(default_factory=list)


_ARCHITECTURE_COMPATIBILITY_V2_FIELDS = {
    name: (field.annotation, field)
    for name, field in ArchitectureCompatibilityResponse.model_fields.items()
    if name not in {"schema_version", "selected_architecture"}
}
ArchitectureCompatibilityV2Response = create_model(
    "ArchitectureCompatibilityV2Response",
    __config__=ConfigDict(extra="forbid"),
    __module__=__name__,
    schema_version=(Literal["2.0"], "2.0"),
    selected_scenario=(ScenarioIdentityResponse | None, None),
    **_ARCHITECTURE_COMPATIBILITY_V2_FIELDS,
)


class EntryDescentMissingEvidenceResponse(BaseModel):
    """Stored missing-evidence statement; it carries no API-derived conclusion."""

    model_config = ConfigDict(extra="forbid")

    code: str
    statement: str
    consequence: str
    affected_section: str
    evidence_reference: str


class EntryDescentFigureReferenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    figure_id: Literal[
        "orbit_envelope",
        "recovery_map",
        "entry_angle_sensitivity",
        "propulsion_requirement",
    ]
    href: str
    run_id: str
    dependency_digest: str


class EntryDescentPageResponse(BaseModel):
    """Coherent read-only projection of one atomically stored end-state run."""

    model_config = ConfigDict(extra="forbid")

    context: EntryDescentIdentity
    run_context: ScenarioRunContext
    purpose: str
    recovery_requirements: RecoveryRequirementResult
    insertion_orbit_envelope: InsertionOrbitEnvelopeResult
    entry_landing_response: EntryDescentPopulationResult
    entry_tps: EntryTPSResult
    propulsion_requirement: PropulsionRequirementResult
    summary: EntryDescentAnalysisSummary
    missing_evidence: list[EntryDescentMissingEvidenceResponse] = Field(default_factory=list)
    figures: list[EntryDescentFigureReferenceResponse] = Field(default_factory=list)


class EntryDescentSelectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: EntryDescentIdentity
    run_context: ScenarioRunContext
    summary_record_id: str
    summary_digest: str
    state: Literal["complete"]
    materialization: Literal["restored_cached_run", "materialized_run"]
    elapsed_ms: float = Field(ge=0.0)


class EntryDescentScenarioOptionResponse(BaseModel):
    """A reviewed scenario/body pair valid for the end-state selection."""

    model_config = ConfigDict(extra="forbid")

    scenario_key: str
    body_id: str


class EntryDescentLaunchOptionResponse(BaseModel):
    """Reviewed launch product presentation; the stable product ID is the input."""

    model_config = ConfigDict(extra="forbid")

    product_id: str
    display_name: str
    source_digest: str
    nominal_altitude_km: float | None = None
    nominal_inclination_deg: float | None = None
    minimum_altitude_km: float | None = None
    maximum_altitude_km: float | None = None
    minimum_inclination_deg: float | None = None
    maximum_inclination_deg: float | None = None
    bound_basis: str


class EntryDescentRecoveryOptionResponse(BaseModel):
    """Reviewed recovery-package presentation; no geometry is reconstructed here."""

    model_config = ConfigDict(extra="forbid")

    package_id: str
    display_name: str
    maturity: str
    source_digest: str
    scenario_keys: list[str]
    body_ids: list[str]


class EntryDescentDefaultSelectionResponse(BaseModel):
    """Reviewed stable-ID starting selection for the Hosted Return workspace."""

    model_config = ConfigDict(extra="forbid")

    scenario_key: str
    body_id: str
    launch_product_id: str
    recovery_package_id: str


class EntryDescentSelectionOptionsResponse(BaseModel):
    """Read-only reviewed options used by the Entry & Descent workspace controls."""

    model_config = ConfigDict(extra="forbid")

    scenarios: list[EntryDescentScenarioOptionResponse]
    launch_products: list[EntryDescentLaunchOptionResponse]
    recovery_packages: list[EntryDescentRecoveryOptionResponse]
    default_selection: EntryDescentDefaultSelectionResponse


class EntryDescentFigureResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    figure_id: str
    context: EntryDescentIdentity
    run_context: ScenarioRunContext
    dependency_digest: str
    figure: dict[str, Any]
    notes: list[str] = Field(default_factory=list)


class EntryDescentCaseListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: EntryDescentIdentity
    run_context: ScenarioRunContext
    population_record_id: str
    dependency_digest: str
    total_count: int
    terminal_outcome_counts: dict[str, int]
    cursor: int
    next_cursor: int | None = None
    cases: list[EntryDescentDispersedCase] = Field(default_factory=list)


class EntryDescentCaseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: EntryDescentIdentity
    run_context: ScenarioRunContext
    population_record_id: str
    dependency_digest: str
    case: EntryDescentDispersedCase


class EntryDescentTPSCaseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: EntryDescentIdentity
    run_context: ScenarioRunContext
    tps_record_id: str
    dependency_digest: str
    tps: EntryTPSResult
    case: EntryTPSCaseResult | None = None
