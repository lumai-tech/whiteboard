export type AnalysisStatus =
  | "valid"
  | "warning"
  | "failed"
  | "not_applicable"
  | "not_run"
  | "blocked"
  | "unsupported";

export interface AnalysisResultRecord {
  id: string;
  module_id: string;
  status: AnalysisStatus;
  values: Record<string, unknown>;
  units: Record<string, string>;
  warnings: string[];
  assumptions: string[];
  provenance: Record<string, unknown>;
  dependencies: string[];
}

export interface ScenarioIdentity {
  slug: string;
  configuration: string;
}

export interface WorkspaceScenarioConfigurationResponse {
  scenario: ScenarioIdentity;
  display_name: string;
}

export interface WorkspaceScenarioFamilyResponse {
  family: string;
  default_scenario: ScenarioIdentity;
  configurations: WorkspaceScenarioConfigurationResponse[];
}

export interface WorkspaceSelectionOptionsResponse {
  schema_version: "2.0";
  families: WorkspaceScenarioFamilyResponse[];
}

export interface RunSummaryResponse {
  schema_version: string;
  run_metadata: Record<string, unknown>;
  stack_metadata: Record<string, unknown>;
  result_count: number;
  status_counts: Record<AnalysisStatus, number>;
  warning_count: number;
  error_count: number;
  selected_scenario: ScenarioIdentity | null;
  available_scenarios: ScenarioIdentity[];
}

export interface RunSummaryV2Response extends RunSummaryResponse {
  schema_version: "2.0";
  selected_concept: string;
  run_context: ScenarioRunContextResponse | null;
}

export type EntryDescentProductState =
  | "available"
  | "preliminary"
  | "blocked"
  | "not_derived"
  | "no_solution";

export interface EntryDescentIdentityResponse {
  run_id: string;
  scenario_key: string;
  body_id: string;
  launch_product_id: string;
  recovery_package_id: string;
  model_versions: string[];
  dependency_digests: Array<{ name: string; digest: string }>;
}

export interface ScenarioRunContextResponse {
  kind: "active_workspace" | "exploratory_child";
  run_id: string;
  scenario_key: string;
  scenario_configuration: string | null;
  body_id: string | null;
  parent_run_id: string | null;
  selection_digest: string;
  dependency_digests: string[];
}

export interface EntryDescentScenarioOptionResponse {
  scenario_key: string;
  body_id: string;
}

export interface EntryDescentLaunchOptionResponse {
  product_id: string;
  display_name: string;
  source_digest: string;
  nominal_altitude_km: number | null;
  nominal_inclination_deg: number | null;
  minimum_altitude_km: number | null;
  maximum_altitude_km: number | null;
  minimum_inclination_deg: number | null;
  maximum_inclination_deg: number | null;
  bound_basis: string;
}

export interface EntryDescentRecoveryOptionResponse {
  package_id: string;
  display_name: string;
  maturity: string;
  source_digest: string;
  scenario_keys: string[];
  body_ids: string[];
}

export interface EntryDescentDefaultSelectionResponse {
  scenario_key: string;
  body_id: string;
  launch_product_id: string;
  recovery_package_id: string;
}

export interface EntryDescentSelectionOptionsResponse {
  scenarios: EntryDescentScenarioOptionResponse[];
  launch_products: EntryDescentLaunchOptionResponse[];
  recovery_packages: EntryDescentRecoveryOptionResponse[];
  default_selection: EntryDescentDefaultSelectionResponse;
}

export interface EntryDescentSelectionResponse {
  context: EntryDescentIdentityResponse;
  run_context: ScenarioRunContextResponse;
  summary_record_id: string;
  summary_digest: string;
  state: "complete";
  materialization: "restored_cached_run" | "materialized_run";
  elapsed_ms: number;
}

export interface EntryDescentMissingEvidenceResponse {
  code: string;
  statement: string;
  consequence: string;
  affected_section: string;
  evidence_reference: string;
}

export interface EntryDescentFigureReferenceResponse {
  figure_id: "orbit_envelope" | "recovery_map" | "entry_angle_sensitivity" | "propulsion_requirement";
  href: string;
  run_id: string;
  dependency_digest: string;
}

export interface EntryDescentNumericIntervalResponse {
  lower: number;
  upper: number;
  unit: string;
}

export interface EntryDescentUtcWindowResponse {
  start_utc: string;
  end_utc: string;
}

export interface EntryDescentRequirementLevelResponse {
  level: number;
  name: string;
  state: "available" | "blocked" | "not_derived";
  source_ids: string[];
  quantities: Array<{
    label: string;
    requirement_kind: "required" | "achieved";
    interval: EntryDescentNumericIntervalResponse;
    confidence_basis: string;
  }>;
  blocked_reason: string | null;
  limitations: string[];
}

export interface EntryDescentUncertaintyDistributionResponse {
  distribution_id: string;
  quantity: string;
  interval: EntryDescentNumericIntervalResponse;
  distribution_family: "bounded_range" | "normal" | "empirical";
  correlation_basis: string;
  source_reference: string;
}

export interface EntryDescentDurationOpportunityResponse {
  duration_s: number;
  attempted_opportunity_count: number;
  viable_opportunity_count: number;
}

export interface EntryDescentInsertionAccessAtlasResponse {
  state: "available" | "not_derived";
  coordinate_treatment: "eccentricity_vector_and_mean_argument_of_latitude" | "classical_elements" | null;
  singularity_threshold_e: number | null;
  cells: Array<{
    cell_id: string;
    raan_deg: number;
    deployment_window: EntryDescentUtcWindowResponse;
    accepted_phase_arcs_deg: EntryDescentNumericIntervalResponse[];
    required_ideal_delta_v_m_s: EntryDescentNumericIntervalResponse | null;
    attempted_sample_count: number;
    retained_sample_count: number;
    retained_fraction_confidence_interval: EntryDescentNumericIntervalResponse;
    confidence_method: string;
    minimum_viable_opportunity_count: number;
    duration_opportunities: EntryDescentDurationOpportunityResponse[];
    terminal_counts: Record<string, number>;
    governing_rejection_reason: string | null;
  }>;
  payload_sha256: string | null;
  blocked_reason: string | null;
}

export interface EntryDescentInsertionDecisionEvidenceResponse {
  deployment_uncertainties: EntryDescentUncertaintyDistributionResponse[];
  mass_uncertainties: EntryDescentUncertaintyDistributionResponse[];
  duration_opportunities: EntryDescentDurationOpportunityResponse[];
  access_atlas: EntryDescentInsertionAccessAtlasResponse;
}

export interface EntryDescentLandingDecisionEvidenceResponse {
  recovery_boundary: EntryDescentGeodeticPolygonResponse;
  permitted_landing_polygon: EntryDescentGeodeticPolygonResponse;
  exclusion_zones: EntryDescentGeodeticPolygonResponse[];
  preferred_target: EntryDescentGeodeticPointResponse;
  required_landing_ellipse: EntryDescentLandingEllipseResponse;
  achieved_landing_ellipse: EntryDescentLandingEllipseResponse;
  entry_angle_sensitivity: EntryDescentEntryAngleSensitivityStudyResponse;
}

export interface EntryDescentGeodeticPointResponse {
  latitude_deg: number;
  longitude_deg: number;
}

export interface EntryDescentGeodeticPolygonResponse {
  polygon_id: string;
  vertices: EntryDescentGeodeticPointResponse[];
  source_reference: string;
}

export interface EntryDescentLandingEllipseResponse {
  kind: "required" | "achieved";
  centre: EntryDescentGeodeticPointResponse;
  semi_major_m: number;
  semi_minor_m: number;
  bearing_deg: number;
  confidence_level: number;
  method: string;
}

export interface EntryDescentEntryAngleSensitivityStudyResponse {
  state: "available" | "not_derived";
  source_case_id: string | null;
  populations: Array<{
    population_id: string;
    flight_path_angle_uncertainty_deg: EntryDescentNumericIntervalResponse;
    case_count: number;
    downrange_m: EntryDescentNumericIntervalResponse;
    footprint_width_m: EntryDescentNumericIntervalResponse;
    terminal_outcome_counts: Record<string, number>;
    cases: Array<{
      case_id: string;
      flight_path_angle_deg: number;
      flight_path_angle_perturbation_deg: number;
      terminal_outcome: string;
      downrange_m: number | null;
      crossrange_m: number | null;
    }>;
    footprint_width_basis: string;
  }>;
  payload_sha256: string | null;
  blocked_reason: string | null;
}

export interface EntryDescentTPSDecisionEvidenceResponse {
  peak_heat_flux_w_m2: EntryDescentNumericIntervalResponse;
  integrated_heat_load_j_m2: EntryDescentNumericIntervalResponse;
  lineage_responses: Array<{
    lineage_id: string;
    aerothermal_history_ref: string;
    aerothermal_history_digest: string;
    response_ref: string;
    response_digest: string;
    response_state: "evaluated" | "ineligible" | "failed";
  }>;
}

export interface EntryDescentInterfaceStateErrorContributionResponse {
  epoch_s: number;
  along_track_m: number;
  cross_track_m: number;
  altitude_m: number;
  speed_m_s: number;
  flight_path_angle_deg: number;
  heading_deg: number;
  covariance_contribution_basis: string;
}

export interface EntryDescentPropulsionDecisionEvidenceResponse {
  entry_state_error_allocations: Array<{
    source: "burn_magnitude" | "burn_timing" | "burn_pointing" | "state_vector" | "vehicle_mass" | "thruster_transient";
    allocated_source_bound: EntryDescentNumericIntervalResponse;
    propagation_method: string;
    interface_contribution: EntryDescentInterfaceStateErrorContributionResponse;
    architecture_response: string;
    verification_method: string;
  }>;
  reconstructed_interface_requirement: {
    pre_burn_covariance_reference: string;
    manoeuvre_set_reference: string;
    corridor_reference: string;
    corridor_version: string;
    required_confidence_level: number;
    confidence_method: string;
    reconstruction_deadline_s: number;
    irrevocable_entry_condition: string;
    reconstructed_interface_covariance_digest: string;
  };
  design_region: {
    state: "available" | "not_derived";
    thrust_n: EntryDescentNumericIntervalResponse | null;
    burn_duration_s: EntryDescentNumericIntervalResponse | null;
    payload_ref: string | null;
    payload_sha256: string | null;
    cells: Array<{
      thrust_n: number;
      burn_duration_s: number;
      state: "feasible" | "infeasible";
      governing_boundary_ids: string[];
    }>;
    curves: Array<{
      curve_id: string;
      label: string;
      thrust_n: number[];
      burn_duration_s: number[];
    }>;
    boundaries: Array<{ boundary_id: string; kind: string; governing_case_id: string; description: string }>;
    blocked_reason: string | null;
  };
}

export interface EntryDescentTPSCaseResponse {
  context: EntryDescentIdentityResponse;
  run_context: ScenarioRunContextResponse;
  tps_record_id: string;
  dependency_digest: string;
  tps: EntryDescentPageResponse["entry_tps"];
  case: {
    lineage_id: string;
    state: "evaluated" | "ineligible" | "failed";
    peak_heat_flux_w_m2: number | null;
    integrated_heat_load_j_m2: number | null;
    required_total_thickness_m: number | null;
    estimated_mass_kg: number | null;
    blocked_or_failure_reason: string | null;
  } | null;
}

export interface EntryDescentPageResponse {
  context: EntryDescentIdentityResponse;
  run_context: ScenarioRunContextResponse;
  purpose: string;
  recovery_requirements: {
    levels: EntryDescentRequirementLevelResponse[];
  };
  insertion_orbit_envelope: {
    state: EntryDescentProductState;
    launch_delivery: {
      quoted_nominal_altitude_m: number | null;
      quoted_nominal_inclination_deg: number | null;
      altitude_m: EntryDescentNumericIntervalResponse | null;
      inclination_deg: EntryDescentNumericIntervalResponse | null;
      deployment_windows: EntryDescentUtcWindowResponse[];
      raan_deg: EntryDescentNumericIntervalResponse[];
      bound_basis: string;
      screening_altitude_tolerance_m: number | null;
      screening_inclination_tolerance_deg: number | null;
      source: string;
    };
    acceptance_rule: {
      no_plane_change: true;
      permitted_interface_corridor_record_id: string;
      target_perigee_altitude_m: number;
      maximum_committed_perigee_altitude_m: number;
      minimum_viable_opportunity_count: number;
      nominal_duration_s: number;
      minimum_duration_s: number;
      maximum_duration_s: number;
    };
    accepted_orbit: {
      altitude_m: EntryDescentNumericIntervalResponse[];
      inclination_deg: EntryDescentNumericIntervalResponse[];
      raan_deg: EntryDescentNumericIntervalResponse[];
      eccentricity: EntryDescentNumericIntervalResponse[];
      argument_of_perigee_deg: EntryDescentNumericIntervalResponse[];
      mean_anomaly_deg: EntryDescentNumericIntervalResponse[];
      deployment_windows: EntryDescentUtcWindowResponse[];
      joint_region_digest: string;
    } | null;
    near_circular_phase: {
      singularity_threshold_e: number;
      representation: "eccentricity_vector_and_mean_argument_of_latitude";
      eccentricity_cos_argument_of_perigee: EntryDescentNumericIntervalResponse[];
      eccentricity_sin_argument_of_perigee: EntryDescentNumericIntervalResponse[];
      mean_argument_of_latitude_deg: EntryDescentNumericIntervalResponse[];
    } | null;
    decision_evidence: EntryDescentInsertionDecisionEvidenceResponse | null;
    attempted_case_count: number;
    accepted_case_count: number;
    blocked_reason: string | null;
    limitations: string[];
  };
  entry_landing_response: {
    state: EntryDescentProductState;
    sampling_seed: number;
    attempted_case_count: number;
    terminal_outcome_counts: Record<string, number>;
    sampled_landing_statistics: {
      touchdown_case_count: number;
      preferred_target_zone_count: number;
      recovery_polygon_count: number;
      outside_range_count: number;
      keep_out_area_count: number;
      target_distance_m: EntryDescentNumericIntervalResponse | null;
      basis: string;
    } | null;
    entry_angle_sensitivity: {
      state: "available" | "not_derived";
      sample_count: number;
      heat_flux_gradient_w_m2_per_deg: number | null;
      blocked_reason: string | null;
    } | null;
    decision_evidence: EntryDescentLandingDecisionEvidenceResponse | null;
    selected_reference_case_id: string | null;
    blocked_reason: string | null;
  };
  entry_tps: {
    state: EntryDescentProductState;
    fidelity_rung: string;
    effective_method: string;
    selected_material_id: string;
    attempted_history_count: number;
    evaluated_count: number;
    ineligible_count: number;
    failed_count: number;
    governing_case_ids: Partial<Record<"peak_flux" | "heat_load" | "thickness" | "mass", string>>;
    required_tps_envelope: {
      thickness_m: number;
      mass_kg: number;
      allocated_tps_mass_kg: number;
      allocation_state: string;
    } | null;
    decision_evidence: EntryDescentTPSDecisionEvidenceResponse | null;
    blocked_reason: string | null;
  };
  propulsion_requirement: {
    state: EntryDescentProductState;
    delta_v: {
      nominal_m_s: number;
      insertion_dispersion_m_s: number;
      execution_m_s: number;
      state_knowledge_m_s: number;
      reserve_m_s: number;
      total_required_m_s: number;
    } | null;
    required_performance: {
      thrust_min_n: number;
      thrust_max_n: number;
      burn_duration_min_s: number;
      burn_duration_max_s: number;
      required_usable_propellant_kg: number;
      timing_error_s: number;
      pointing_error_deg: number;
    } | null;
    decision_evidence: EntryDescentPropulsionDecisionEvidenceResponse | null;
    blocked_reason: string | null;
  };
  summary: {
    created_utc: string;
    purpose_statement: string;
    insertion_orbit_envelope: "available" | "preliminary" | "blocked" | "not_derived";
    entry_landing_response: "available" | "preliminary" | "blocked" | "not_derived";
    entry_tps_response: "available" | "preliminary" | "blocked" | "not_derived";
    propulsion_requirement: "available" | "preliminary" | "blocked" | "not_derived";
  };
  missing_evidence: EntryDescentMissingEvidenceResponse[];
  figures: EntryDescentFigureReferenceResponse[];
}

export interface EntryDescentFigureResponse {
  figure_id: string;
  context: EntryDescentIdentityResponse;
  run_context: ScenarioRunContextResponse;
  dependency_digest: string;
  figure: PlotFigureResponse["figure"];
  notes: string[];
}

export interface EntryDescentCaseListResponse {
  context: EntryDescentIdentityResponse;
  run_context: ScenarioRunContextResponse;
  population_record_id: string;
  dependency_digest: string;
  total_count: number;
  terminal_outcome_counts: Record<string, number>;
  cursor: number;
  next_cursor: number | null;
  cases: Array<{
    case_id: string;
    sample_weight: number;
    dispersion: {
      source_insertion_lineage_id: string;
      density_log_scale: number;
      canopy_cda_fraction: number;
      wind_north_m_s: number;
      wind_east_m_s: number;
    };
    terminal_outcome: string;
    terminal_reason: string;
    atmospheric_interface: {
      epoch_utc: string;
      latitude_deg: number;
      longitude_deg: number;
      altitude_m: number;
      velocity_m_s: number;
      flight_path_angle_deg: number;
      heading_deg: number;
      reference_frame: string;
    } | null;
    entry_response: {
      peak_heating_proxy_w_m2: number;
      peak_deceleration_m_s2: number;
      integrated_heat_load_proxy_j_m2: number;
      time_to_subsonic_s: number;
    } | null;
    stability_accepted: boolean | null;
    parachute_deployed: boolean | null;
    parachute_deployment: {
      mach: number;
      dynamic_pressure_pa: number;
      altitude_m: number;
      vertical_rate_m_s: number;
    } | null;
    parachute_drift: { distance_m: number; direction_deg: number } | null;
    landing: {
      epoch_utc: string;
      latitude_deg: number;
      longitude_deg: number;
      speed_m_s: number;
      elapsed_time_s: number;
    } | null;
    containment: "preferred_target_zone" | "recovery_polygon" | "outside_range" | "keep_out_area" | null;
  }>;
}

export interface EntryDescentCaseResponse {
  context: EntryDescentIdentityResponse;
  run_context: ScenarioRunContextResponse;
  population_record_id: string;
  dependency_digest: string;
  case: EntryDescentCaseListResponse["cases"][number];
}

export interface TerminalDispositionBodyResponse {
  body_id: string;
  terminal_node_id: string;
  disposition_kind: "controlled_recovery" | "passive_decay" | "burn_dictated_reentry" | string;
  evidence_version: string;
  status: AnalysisStatus;
  recovery_zone_ref: string | null;
  warnings: string[];
  decay_envelope: TerminalDecayEnvelopeResponse | null;
}

export interface TerminalDecayEnvelopeResponse {
  evidence_status: AnalysisStatus;
  duration_lower_yr: number | null;
  duration_upper_yr: number | null;
  altitude_profile_km: Record<string, number>;
  latitude_band_limit_deg: number | null;
  longitude_unconstrained: boolean;
  crosses_land_and_ocean: boolean;
  casualty_localised: boolean;
  model_scope: string;
  source_result_ids: string[];
  warnings: string[];
}

export interface TerminalDispositionSummaryResponse {
  schema_version: "1.0";
  selected_scenario: ScenarioIdentity | null;
  bodies: TerminalDispositionBodyResponse[];
}

export interface ModuleSummary {
  module_id: string;
  result_ids: string[];
  status_counts: Record<AnalysisStatus, number>;
}

export interface ModulesResponse {
  count: number;
  modules: ModuleSummary[];
}

export interface ResultsResponse {
  count: number;
  results: AnalysisResultRecord[];
}

export interface DomainClosureSummary {
  domain: string;
  total: number;
  valid: number;
  warning: number;
  failed: number;
  blocked: number;
  not_applicable: number;
  not_run: number;
  unsupported: number;
}

export interface ArchitecturePayloadTriad {
  bus: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  payload: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  science: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  evidence_level: "full" | "screening";
  payload_deferred: boolean;
  science_deferred: boolean;
  note: string;
}

export interface ArchitectureClosureSummary {
  architecture: string;
  selected: boolean;
  mission_status: AnalysisStatus;
  mission_warning_count: number;
  mission_total_count: number;
  system_status: AnalysisStatus;
  system_warning_count: number;
  system_total_count: number;
  safety_reg_status: AnalysisStatus;
  safety_reg_warning_count: number;
  safety_reg_total_count: number;
  programme_status: AnalysisStatus;
  programme_warning_count: number;
  programme_total_count: number;
  payload_triad: ArchitecturePayloadTriad;
  source: string;
  note: string;
}

export interface ClosureDriverDetail {
  domain: string;
  result_id: string;
  module_id: string;
  status: AnalysisStatus;
  driver: string;
  action_hint: string;
  evidence_path: string;
}

export interface ClosureBlockerDetail {
  domain: string;
  result_id: string;
  module_id: string;
  status: AnalysisStatus;
  blocker: string;
  action_hint: string;
  evidence_path: string;
}

export interface DomainClosureInsight {
  domain: string;
  top_status: AnalysisStatus;
  top_result_id: string | null;
  top_driver: string;
  warning_count: number;
  blocker_count: number;
}

export interface GateConclusion {
  status: AnalysisStatus;
  verdict: "CARRY-FORWARD" | "CONDITIONAL" | "HOLD";
  confidence: "high" | "medium" | "low";
  open_domain_count: number;
  blocker_count: number;
  controlling_domain: "mission" | "system" | "safety_reg" | "programme" | null;
  controlling_result_id: string | null;
  controlling_driver: string;
  controlled_return_status: AnalysisStatus | null;
  controlled_return_result_id: string | null;
  controlled_return_driver: string | null;
  domain_statuses: Record<
    "mission" | "system" | "safety_reg" | "programme",
    AnalysisStatus
  >;
}

export interface ClosureResponse {
  schema_version: string;
  gate_name: string;
  gate_definition: string;
  gate_conclusion: GateConclusion;
  run_context: ScenarioRunContextResponse | null;
  controlled_return: ControlledReturnDecisionEvidence | null;
  result_count: number;
  status_counts: Record<AnalysisStatus, number>;
  domains: DomainClosureSummary[];
  blockers: string[];
  blocker_details: ClosureBlockerDetail[];
  domain_insights: DomainClosureInsight[];
  driver_details: ClosureDriverDetail[];
  architecture_summaries: ArchitectureClosureSummary[];
}

export interface PlotFigureResponse {
  schema_version: string;
  plot_id: string;
  concept: string;
  mode: string;
  figure: {
    data: unknown[];
    layout: Record<string, unknown>;
  };
  notes: string[];
}

export interface OrbitalAccessOpportunityResponse {
  candidate_index: number;
  burn_epoch_utc: string;
  status: string;
  rejection_reason: string | null;
  eip_epoch_utc: string | null;
  eip_reference_frame: string | null;
  eip_latitude_deg: number | null;
  eip_longitude_deg: number | null;
  applied_retrograde_delta_v_m_s: number | null;
  osculating_perigee_altitude_m: number | null;
  geometrically_reachable: boolean;
  entry_committed: boolean;
}

export interface MissionOrbitAccessEvidenceResponse {
  result_id: string;
  status: AnalysisStatus;
  body_id: string;
  mode: string;
  model_version: string;
  attempted_candidate_count: number;
  reachable_opportunity_count: number;
  geometrically_reachable_opportunity_count: number;
  rejected_opportunity_count: number;
  opportunities: OrbitalAccessOpportunityResponse[];
  limitations: string[];
  warnings: string[];
  input_sha256: string | null;
}

export interface FiniteBurnOpportunityResponse {
  lineage_id: string;
  injection_case_id: string;
  execution_case_id: string;
  delta_v_error_m_s: number;
  burn_duration_fraction: number;
  candidate_index: number;
  burn_epoch_utc: string;
  ignition_epoch_utc: string | null;
  status: string;
  rejection_reason: string | null;
  burn_duration_s: number | null;
  propellant_consumed_kg: number | null;
  delivered_delta_v_m_s: number | null;
  ideal_delta_v_m_s: number | null;
  integrated_delta_v_m_s: number | null;
  gravity_steering_loss_m_s: number | null;
  eip_latitude_deg: number | null;
  eip_longitude_deg: number | null;
}

export interface BurnExecutionCaseResponse {
  case_id: string;
  maturity: string;
  source: string;
  thrust_scale: number;
  specific_impulse_scale: number;
  pointing_offset_deg: number;
  ignition_delay_s: number;
  minimum_burn_duration_s: number;
  pre_burn_position_offset_rtn_m: number[];
  pre_burn_velocity_offset_rtn_m_s: number[];
}

export interface BurnOpportunityOutcomeSummaryRow {
  injection_case_id: string;
  execution_case_id: string;
  status: string;
  rejection_reason: string | null;
  count: number;
  share_of_attempted: number;
}

export interface MissionBurnExecutionEvidenceResponse {
  result_id: string;
  status: AnalysisStatus;
  body_id: string;
  mode: string;
  model_version: string;
  attempted_candidate_count: number;
  reachable_opportunity_count: number;
  rejected_opportunity_count: number;
  eligible_opportunity_count: number;
  corridor_eligible_opportunity_count: number;
  physical_terminal_opportunity_count: number;
  numerical_failure_opportunity_count: number;
  commanded_delta_v_m_s: number;
  delta_v_error_cases_m_s: number[];
  burn_duration_fraction_cases: number[];
  programme_contingency_delta_v_m_s: number;
  programme_contingency_rationale: string;
  execution_cases: BurnExecutionCaseResponse[];
  opportunity_summary: BurnOpportunityOutcomeSummaryRow[];
  reachable_opportunities: FiniteBurnOpportunityResponse[];
  limitations: string[];
  warnings: string[];
  input_sha256: string | null;
}

export interface StateVectorTargetingCandidateResponse {
  burn_epoch_utc: string;
  commanded_delta_v_m_s: number;
  in_plane_pointing_offset_deg: number;
  burn_duration_s: number;
  delivered_delta_v_m_s: number;
  eip_latitude_deg: number;
  eip_longitude_deg: number;
  target_miss_m: number;
  search_stage: string;
  touchdown_latitude_deg?: number | null;
  touchdown_longitude_deg?: number | null;
  touchdown_target_miss_m?: number | null;
  touchdown_inside_permitted_area?: boolean | null;
  touchdown_exclusion_violated?: boolean | null;
}

export interface StateVectorTargetingSensitivityResponse {
  component: string;
  standard_deviation: number;
  unit: string;
  negative_one_sigma_target_miss_m: number | null;
  positive_one_sigma_target_miss_m: number | null;
}

/** Server-derived F1 target-selection evidence. The client never re-ranks it. */
export interface MissionStateVectorTargetingEvidenceResponse {
  result_id: string;
  status: AnalysisStatus;
  body_id: string;
  recovery_site_id: string;
  mode: string;
  model_version: string;
  fidelity_rung: string;
  state_source_kind: string;
  state_source: string;
  target_eip_latitude_deg: number;
  target_eip_longitude_deg: number;
  attempted_candidate_count: number;
  feasible_candidate_count: number;
  selected_candidate: StateVectorTargetingCandidateResponse | null;
  sensitivities: StateVectorTargetingSensitivityResponse[];
  limitations: string[];
  warnings: string[];
  input_sha256: string | null;
}

export interface ControlAllocationTermResponse {
  term: string;
  delta_v_m_s: number;
  method: string;
  source: string;
  maturity: string;
}

export interface ControlAllocationVerifierCaseResponse {
  case_id: string;
  source_group: string;
  outcome: string;
  touchdown_latitude_deg: number | null;
  touchdown_longitude_deg: number | null;
  touchdown_target_miss_m: number | null;
  touchdown_boundary_margin_m: number | null;
  inside_permitted_area: boolean | null;
}

/** Server-derived F1-R allocation. Deterministic screening is never F2 probability evidence. */
export interface MissionControlAllocationEvidenceResponse {
  result_id: string;
  status: AnalysisStatus;
  body_id: string;
  recovery_site_id: string;
  mode: string;
  model_version: string;
  fidelity_rung: string;
  allocation_status: string;
  state_source_kind: string;
  covariance_partition_mode: string;
  covariance_partition_source: string;
  confidence_sigma: number;
  selected_burn_epoch_utc: string | null;
  selected_touchdown_target_miss_m: number | null;
  terms: ControlAllocationTermResponse[];
  required_capability_delta_v_m_s: number | null;
  usable_capability_delta_v_m_s: number | null;
  capability_margin_delta_v_m_s: number | null;
  capability_status: string | null;
  verifier_status: string | null;
  verifier_cases: ControlAllocationVerifierCaseResponse[];
  verifier_attempted_case_count: number | null;
  verifier_inside_permitted_area_count: number | null;
  verifier_outside_permitted_area_count: number | null;
  verifier_touchdown_target_miss_min_m: number | null;
  verifier_touchdown_boundary_margin_min_m: number | null;
  verifier_governing_case_id: string | null;
  limitations: string[];
  warnings: string[];
  input_sha256: string | null;
}

export interface LaunchInsertionEnvelopeResponse {
  vehicle_tag: string;
  vehicle_name: string;
  catalogue_source: string;
  inclination_min_deg: number;
  inclination_nominal_deg: number;
  inclination_max_deg: number;
  altitude_min_km: number;
  altitude_nominal_km: number;
  altitude_max_km: number;
}

export interface InsertionAcceptanceCellResponse {
  altitude_axis: string;
  inclination_axis: string;
  altitude_km: number;
  inclination_deg: number;
  injection_case_id: string;
  attempted_opportunity_count: number;
  reachable_opportunity_count: number;
  rejected_opportunity_count: number;
  status: string;
}

export interface MissionInsertionAcceptanceEvidenceResponse {
  result_id: string;
  status: AnalysisStatus;
  body_id: string;
  recovery_site_id: string;
  model_version: string;
  launch_envelope: LaunchInsertionEnvelopeResponse;
  cells: InsertionAcceptanceCellResponse[];
  reachable_cell_count: number;
  whole_envelope_disqualified: boolean;
  limitations: string[];
  warnings: string[];
  input_sha256: string | null;
}

export interface SyntheticTargetingCampaignCellResponse {
  recovery_site_id: string;
  vehicle_tag: string;
  vehicle_name: string;
  altitude_axis: string;
  inclination_axis: string;
  altitude_km: number;
  inclination_deg: number;
  synthetic_raan_deg: number;
  outcome: string;
  touchdown_target_miss_m: number | null;
  commanded_delta_v_m_s: number | null;
  in_plane_pointing_offset_deg: number | null;
}

export interface SyntheticTargetingCampaignSiteSummaryResponse {
  recovery_site_id: string;
  inside_preliminary_polygon_count: number;
  within_200_km_screening_gate_count: number;
  target_miss_count: number;
  no_p3_opportunity_count: number;
}

export interface MissionSyntheticTargetingCampaignResponse {
  campaign_version: string;
  artifact_sha256: string;
  total_cell_count: number;
  elapsed_ms: number;
  selected_raan_deg: number;
  available_raan_deg: number[];
  site_summaries: SyntheticTargetingCampaignSiteSummaryResponse[];
  grid_cells: SyntheticTargetingCampaignCellResponse[];
  nominal_hits: SyntheticTargetingCampaignCellResponse[];
  limitations: string[];
}

export interface MissionSyntheticTargetingCampaignRawResponse {
  artifact_sha256: string;
  campaign: Record<string, unknown>;
}


export interface GeographicEntrySampleResponse {
  lineage_id: string;
  eip_epoch_utc: string;
  eip_reference_frame: string;
  outcome: string;
  stability_accepted: boolean;
  initial_fpa_deg: number;
  initial_speed_m_s: number;
  end_epoch_utc: string | null;
  end_latitude_deg: number | null;
  end_longitude_deg: number | null;
  end_altitude_m: number | null;
  downrange_m: number | null;
  crossrange_m: number | null;
  peak_heating_rate_w_m2: number | null;
  heat_load_j_m2: number | null;
  peak_deceleration_g: number | null;
  peak_dynamic_pressure_pa: number | null;
  time_to_subsonic_s: number | null;
}

export interface GeographicEntryCorridorComparisonResponse {
  eip_corridor_minimum_latitude_deg: number;
  eip_corridor_maximum_latitude_deg: number;
  eip_corridor_central_longitude_deg: number;
  eip_corridor_longitude_half_width_deg: number;
  surface_intercept_count: number;
  surface_intercept_inside_eip_corridor_count: number;
  surface_intercept_downrange_min_m: number | null;
  surface_intercept_downrange_max_m: number | null;
  surface_intercept_latitude_min_deg: number | null;
  surface_intercept_latitude_max_deg: number | null;
  surface_intercept_longitude_min_deg: number | null;
  surface_intercept_longitude_max_deg: number | null;
}

export interface MissionGeographicEntryEvidenceResponse {
  result_id: string;
  entry_interface_result_id: string;
  status: AnalysisStatus;
  body_id: string;
  mode: string;
  model_version: string;
  reference_frame: string;
  attempted_sample_count: number;
  surface_intercept_count: number;
  skip_out_count: number;
  duration_limit_exceeded_count: number;
  stability_rejection_count: number;
  solver_failure_count: number;
  representative_lineage_id: string | null;
  vehicle_maturity: string;
  vehicle_source: string;
  atmosphere_model: string;
  environment_maturity: string;
  environment_source: string;
  eip_corridor_intercept_comparison: GeographicEntryCorridorComparisonResponse | null;
  samples: GeographicEntrySampleResponse[];
  limitations: string[];
  warnings: string[];
  input_sha256: string | null;
  frame_transform: string | null;
  longitudinal_comparison: string | null;
}

/**
 * A derived reading caveat emitted by the API projection.
 *
 * The statement is computed server-side from the record and rendered verbatim:
 * no component authors caveat text, because a conclusion about live numbers goes
 * stale silently. `severity` maps onto the design-system status vocabulary.
 */
export interface EvidenceCaveatResponse {
  severity: string;
  statement: string;
  basis_fields: string[];
}

export interface GeographicDescentSampleResponse {
  lineage_id: string;
  outcome: string;
  deployment_time_s: number | null;
  deployment_latitude_deg: number | null;
  deployment_longitude_deg: number | null;
  deployment_altitude_m: number | null;
  deployment_mach: number | null;
  deployment_dynamic_pressure_pa: number | null;
  touchdown_time_s: number | null;
  touchdown_latitude_deg: number | null;
  touchdown_longitude_deg: number | null;
  touchdown_speed_m_s: number | null;
  wind_drift_north_m: number | null;
  wind_drift_east_m: number | null;
}

export interface GeographicVertexResponse {
  latitude_deg: number;
  longitude_deg: number;
}

export interface RecoveryAreaResponse {
  area_id: string;
  status: string;
  permitted_polygon: GeographicVertexResponse[];
  exclusion_polygons: GeographicVertexResponse[][];
  target: GeographicVertexResponse | null;
  authority: string | null;
  source: string;
  limitations: string[];
}

export interface RecoveryLinkedEipEnvelopeResponse {
  status: string;
  vertices: GeographicVertexResponse[];
  source_recovery_area_id: string;
  limitations: string[];
}

export interface RecoveryFunnelResponse {
  attempted_candidate_count: number;
  reachable_opportunity_count: number;
  corridor_attrition_count: number;
  surface_intercept_count: number;
  surface_attrition_count: number;
  touchdown_count: number;
  touchdown_attrition_count: number;
  touchdown_inside_permitted_area_count: number | null;
  containment_attrition_count: number | null;
}

export interface MissionGeographicDescentEvidenceResponse {
  result_id: string;
  entry_descent_result_id: string;
  status: AnalysisStatus;
  body_id: string;
  mode: string;
  model_version: string;
  attempted_sample_count: number;
  touchdown_inside_permitted_area_count: number;
  touchdown_outside_permitted_area_count: number;
  recovery_geometry_open_count: number;
  deployment_envelope_missed_count: number;
  entry_terminal_non_surface_count: number;
  solver_failure_count: number;
  recovery_area_id: string;
  recovery_area_status: string;
  recovery_linked_eip_envelope_status: string;
  recovery_area: RecoveryAreaResponse;
  recovery_linked_eip_envelope: RecoveryLinkedEipEnvelopeResponse;
  recovery_corridor_overlaps_declared: boolean | null;
  funnel: RecoveryFunnelResponse;
  representative_lineage_id: string | null;
  track_bearing_median_deg: number | null;
  downrange_min_m: number | null;
  downrange_max_m: number | null;
  samples: GeographicDescentSampleResponse[];
  caveats: EvidenceCaveatResponse[];
  limitations: string[];
  warnings: string[];
  input_sha256: string | null;
}

export interface CoupledDispersionIntervalResponse {
  successes: number;
  denominator: number;
  confidence_level: number;
  lower: number;
  upper: number;
}

export interface CoupledDispersionErrorBudgetResponse {
  group: string;
  standard_deviation: number | null;
  correlation_basis: string;
  variance_fraction: number;
}

export interface CoupledDispersionSampleResponse {
  sample_id: string;
  parent_lineage_id: string;
  terminal_outcome: string;
  eip_latitude_deg: number | null;
  eip_longitude_deg: number | null;
  touchdown_latitude_deg: number | null;
  touchdown_longitude_deg: number | null;
  touchdown_speed_m_s: number | null;
  footprint_offset_north_m: number | null;
  footprint_offset_east_m: number | null;
}

export interface MissionCoupledDispersionEvidenceResponse {
  result_id: string;
  status: AnalysisStatus;
  body_id: string;
  mode: string;
  model_version: string;
  attempted_sample_count: number;
  parent_population_count: number;
  opportunity_count: number;
  terminal_outcome_counts: Record<string, number>;
  opportunity_estimator_basis: string;
  opportunity_interval: CoupledDispersionIntervalResponse;
  containment_interval: CoupledDispersionIntervalResponse | null;
  containment_status: string;
  convergence_met: boolean;
  convergence_batches: number[];
  sample_seed: number;
  correlation_variable_order: string[];
  error_budget: CoupledDispersionErrorBudgetResponse[];
  detailed_sample_sha256: string;
  samples: CoupledDispersionSampleResponse[];
  caveats: EvidenceCaveatResponse[];
  limitations: string[];
  warnings: string[];
  input_sha256: string | null;
}

export interface SafetyPopulationZoneRow {
  zone_id: string;
  name: string;
  radius_km: number | null;
  distance_to_eip_km: number | null;
  population_density_per_km2: number | null;
  estimated_population_in_ellipse: number | null;
  source: string | null;
  confidence: string | null;
  matched: boolean;
}

export interface RecoveryTargetingEvidence {
  status: AnalysisStatus;
  result_id: string;
  zone_id: string;
  zone_label: string;
  zone_maturity: string;
  zone_authority: string | null;
  zone_source_refs: string[];
  zone_boundary: Array<{ lat_deg: number; lon_deg: number }>;
  zone_radius_km: number;
  coastal_keepout_km: number | null;
  selected_launch_vehicle: string | null;
  selected_launch_provider: string | null;
  selected_orbit_altitude_km: number;
  selected_orbit_inclination_deg: number;
  plane_access: boolean;
  plane_access_margin_deg: number;
  orbit_period_min: number;
  nominal_opportunities_per_day: number;
  nominal_opportunity_spacing_hr: number | null;
  launch_state_complete: boolean;
  missing_launch_state_fields: string[];
  launch_raan_deg: number | null;
  launch_epoch_utc: string | null;
  launch_argument_of_latitude_deg: number | null;
  burn_lat_deg: number;
  burn_lon_deg: number;
  eip_lat_deg: number;
  eip_lon_deg: number;
  recovery_lat_deg: number;
  recovery_lon_deg: number;
  entry_downrange_km: number;
  containment_probability: number | null;
  containment_threshold: number;
  containment_pass: boolean | null;
  retained_landing_samples: number;
  confidence_sigma: number;
  ellipse_major_radius_km: number | null;
  ellipse_minor_radius_km: number | null;
  delta_v_margin_ms: number | null;
  propulsion_margin_pass: boolean | null;
  guidance_dispersion_qualified: boolean;
  targeting_closed: boolean;
  warnings: string[];
}

export interface SafetyReentryEvidenceResponse {
  schema_version: string;
  evidence_authority: "native" | "legacy_adapter";
  legacy_adapter_id: string | null;
  verdict: "HOLD" | "OPEN" | "CLOSED" | null;
  confidence: string | null;
  critical_blocker: string | null;
  decision_drivers: Array<{
    key: string;
    label: string;
    status: AnalysisStatus;
    value: string;
    detail: string;
    evidence: string;
    action_to_close: string;
  }>;
  controlled_return: ControlledReturnDecisionEvidence | null;
  selected_architecture: string;
  selected_concept: string;
  selected_launch_vehicle: string | null;
  selected_host_platform_key: string | null;
  mission_handoff_result_id: string | null;
  dispersion_result_id: string | null;
  eip_source_result_ids: string[];
  eip_definition: string | null;
  eip_confidence_basis: string | null;
  eip_sigma_level: number | null;
  entry_interface_altitude_km: number | null;
  eip_lat_deg: number | null;
  eip_lon_deg: number | null;
  nominal_fpa_deg: number | null;
  nominal_velocity_ms: number | null;
  ballistic_coefficient_kg_m2: number | null;
  entry_mass_kg: number | null;
  drag_coefficient_cd: number | null;
  reference_diameter_m: number | null;
  recovery_lat_deg: number | null;
  recovery_lon_deg: number | null;
  entry_downrange_km: number | null;
  recovery_distance_km: number | null;
  sigma_alongtrack_m: number | null;
  sigma_crosstrack_m: number | null;
  sigma_north_m: number | null;
  sigma_east_m: number | null;
  sigma_lat_m: number | null;
  sigma_lon_m: number | null;
  ellipse_major_sigma_m: number | null;
  ellipse_minor_sigma_m: number | null;
  ellipse_azimuth_deg: number | null;
  ellipse_major_sigma_source: string | null;
  ellipse_minor_sigma_source: string | null;
  ellipse_major_assumption_fraction: number | null;
  ellipse_minor_assumption_fraction: number | null;
  ellipse_major_axis_m: number | null;
  ellipse_minor_axis_m: number | null;
  ellipse_area_km2: number | null;
  ground_track_azimuth_deg: number | null;
  assumed_crosstrack_sigma_m: number | null;
  trajectory_propagation_model: string | null;
  crosstrack_source: string | null;
  dispersion_tail_handling_policy: string | null;
  dispersion_attempted_sample_count: number | null;
  dispersion_excluded_sample_count: number | null;
  sample_count: number | null;
  feasible_count: number | null;
  expected_casualty_ec: number | null;
  expected_casualty_threshold: number;
  expected_casualty_margin: number | null;
  expected_casualty_entry_downrange_km: number | null;
  population_zone: string | null;
  population_density_per_km2: number | null;
  estimated_population_in_ellipse: number | null;
  population_zones: SafetyPopulationZoneRow[];
  recovery_targeting: RecoveryTargetingEvidence | null;
  return_vehicle_guidance_targeting?: AnalysisResultRecord | null;
  notes: string[];
}

export type SafetyReentryEvidenceV2Response = Omit<
  SafetyReentryEvidenceResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  selected_scenario: ScenarioIdentity | null;
};

export interface MissionClosureDriverRow {
  key: string;
  label: string;
  status: string;
  value: string;
  detail: string;
  evidence: string;
  owner: string;
  due_date: string;
  action_to_close: string;
}

export interface MissionClosureAssumptionRow {
  key: string;
  assumption: string;
  value: string;
  source: string;
}

export interface MissionOrbitAccessSummary {
  launch_vehicle: string | null;
  launch_provider: string | null;
  launch_schedule: string | null;
  launch_rideshare: boolean | null;
  selected_launch_nominal_inclination_deg: number | null;
  selected_launch_nominal_altitude_km: number | null;
  selected_platform_vendor: string | null;
  selected_platform_model: string | null;
  selected_platform_form_factor: string | null;
  selected_platform_orbit_alt_km: number | null;
  selected_platform_available_payload_volume_u: number | null;
  selected_platform_max_payload_mass_kg: number | null;
  selected_platform_max_prop_kg: number | null;
  selected_platform_isp_s: number | null;
  selected_platform_thrust_n: number | null;
  selected_platform_burn_power_w: number | null;
  selected_platform_avg_power_w: number | null;
  payload_volume_required_u: number | null;
  payload_mass_required_kg: number | null;
  notes: string[];
}

export interface SeparationHandoverEvidence {
  status: string;
  carrier_mass_kg: number;
  capsule_mass_kg: number;
  pre_separation_mass_kg: number;
  post_separation_mass_kg: number;
  conserved_quantities: string[];
  continuity_quantities: string[];
  warnings: string[];
  evidence_id: string;
}

export interface IntegratedReuseScreeningEvidence {
  status: string;
  tps_strategy: string;
  qualified_reflight_cycles: number;
  refurbishment_calendar_days: number;
  amortized_tps_cost_per_flight_gbp: number;
  replaceable_tps_cost_per_flight_gbp: number;
  cost_break_even: boolean;
  warnings: string[];
  evidence_id: string;
}

export interface MissionClosureEvidenceResponse {
  schema_version: string;
  uq_mode: "nominal" | "range" | "distribution" | "sensitivity";
  selected_architecture: string;
  selected_concept: string;
  principal_question: string;
  verdict: string;
  confidence: string;
  critical_blocker: string;
  driver_rows: MissionClosureDriverRow[];
  open_items: MissionClosureDriverRow[];
  assumptions: MissionClosureAssumptionRow[];
  selected_scenario_assumptions: MissionClosureAssumptionRow[];
  orbit_access: MissionOrbitAccessSummary;
  separation_handover: SeparationHandoverEvidence | null;
  integrated_reuse_screening: IntegratedReuseScreeningEvidence | null;
  recovery_targeting: RecoveryTargetingEvidence | null;
  visibility_handoff_result_id: string | null;
  safety_handoff_result_id: string | null;
}

export interface ControlledReturnDecisionEvidence {
  schema_version: "1.0";
  authority: "native";
  run_context: ScenarioRunContextResponse;
  body_id: string;
  terminal_disposition_result_id: string;
  recovery_zone_ref: string;
  evidence: Array<{
    logical_output_id: string;
    record_ids: string[];
    statuses: AnalysisStatus[];
  }>;
  populations: {
    entry_descent_lineage_count: number;
    coupled_parent_lineage_count: number;
    coupled_sample_count: number;
  };
  recovery: {
    area_id: string;
    geometry_status: string;
    authority: string | null;
    containment_status: string;
    confidence_level: number;
  };
  group_digest: string;
  limitations: string[];
}

export type MissionClosureEvidenceV2Response = Omit<
  MissionClosureEvidenceResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  evidence_authority: "native" | "legacy_adapter";
  legacy_adapter_id: string | null;
  selected_scenario: ScenarioIdentity | null;
  controlled_return: ControlledReturnDecisionEvidence | null;
};

export interface ProgrammeCostDriverRow {
  row_id: string;
  pbs_item: string;
  cost_driver: string;
  basis: string;
  amount_gbp: number | null;
  schedule_package: string;
  closure_driver: string;
  source: string;
  confidence: string | null;
  state: string;
}

export interface ProgrammeScheduleTaskRow {
  task_id: string;
  task_name: string;
  start_date: string;
  end_date: string;
  duration_weeks: number;
  owner: string;
  predecessor_task_id: string | null;
  successor_task_id: string | null;
  float_weeks: number;
  critical: boolean;
  status: string;
  linked_cost_rows: string[];
  linked_pbs_items: string[];
  source?: string;
  milestone_key?: string | null;
}

export interface ProgrammeCostReconciliation {
  selected_concept: string;
  launch_mass_basis_kg: number | null;
  bottom_up_evidence_total_gbp: number | null;
  topdown_p50_gbp: number | null;
  direct_config_cost_gbp: number | null;
  hosted_anchor_gbp: number;
  hosted_anchor_delta_gbp: number | null;
  direct_vs_topdown_delta_gbp: number | null;
  launch_parametric_low_gbp: number | null;
  launch_parametric_high_gbp: number | null;
  mission_launch_cost_gbp: number | null;
  mait_exposure_gbp: number | null;
  launch_double_count_risk: boolean;
  launch_double_count_note: string | null;
}

export interface ProgrammeMaturityExposureRow {
  stage: string;
  status: string;
  row_count: number;
  exposure_gbp: number | null;
  note: string | null;
}

export interface ProgrammeMethodExposureRow {
  method: string;
  status: string;
  row_count: number;
  exposure_gbp: number | null;
  share_pct: number | null;
  note: string | null;
}

export interface ProgrammeEvidenceResponse {
  schema_version: string;
  uq_mode?: "nominal" | "range" | "distribution" | "sensitivity";
  uq_cost_factor?: number;
  uq_schedule_factor?: number;
  selected_architecture: string;
  cost_topdown: AnalysisResultRecord | null;
  schedule_critical_path: AnalysisResultRecord | null;
  risk_gate_readiness: AnalysisResultRecord | null;
  cost_driver_rows: ProgrammeCostDriverRow[];
  schedule_tasks: ProgrammeScheduleTaskRow[];
  launch_cost_per_kg_low_gbp: number;
  launch_cost_per_kg_high_gbp: number;
  hosted_all_up_anchor_gbp: number;
  hosted_all_up_anchor_half_range_gbp: number;
  trade_study_topdown_p50_gbp: number | null;
  trade_study_best_config_cost_gbp: number | null;
  integrated_reuse_screening: IntegratedReuseScreeningEvidence | null;
  mission_programme_inputs: Record<string, number>;
  cost_reconciliation: ProgrammeCostReconciliation;
  procurement_maturity: ProgrammeMaturityExposureRow[];
  method_exposure: ProgrammeMethodExposureRow[];
}

export type ProgrammeEvidenceV2Response = Omit<
  ProgrammeEvidenceResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  selected_scenario: ScenarioIdentity | null;
};

export interface TPSCandidateRow {
  material: string;
  source: string;
  density_kg_m3: number | null;
  h_abl_j_kg: number | null;
  k_w_mk: number | null;
  min_gauge_m: number | null;
  engineering_correlation_thickness_mm?: number | null;
  penetration_heuristic_thickness_mm?: number | null;
  conduction_constant_property_thickness_mm?: number | null;
  recommended_thickness_mm: number | null;
  estimated_mass_kg: number | null;
  recession_depth_mm?: number | null;
  char_depth_mm?: number | null;
  fidelity_method?: string | null;
  fidelity_label?: string | null;
  state: string;
  note: string | null;
}

export interface EntryTPSEvidenceResponse {
  schema_version: string;
  uq_mode?: "nominal" | "range" | "distribution" | "sensitivity";
  uq_thickness_factor?: number;
  selected_architecture: string;
  selected_concept: string;
  fidelity_method?: string | null;
  fidelity_method_requested?: string | null;
  fidelity_rung?: string | null;
  fidelity_label?: string | null;
  sizing_criterion?: string | null;
  available_fidelity_methods?: string[];
  physics_claims?: string[];
  limitations?: string[];
  deprecation_warnings?: string[];
  transient_thermal_response_available?: boolean | null;
  surface_boundary_model?: string | null;
  surface_emissivity?: number | null;
  selected_material: string | null;
  selected_material_requested?: string | null;
  selected_material_evaluated?: string | null;
  required_inputs?: string[];
  missing_inputs?: string[];
  external_adapter_name?: string | null;
  external_adapter_status?: string | null;
  external_required_outputs?: string[];
  material_readiness?: Record<string, Record<string, unknown>>;
  peak_heat_flux_w_m2: number | null;
  total_heat_load_j_m2: number | null;
  reference_diameter_m: number | null;
  entry_duration_s?: number | null;
  selected_trajectory_driver?: string | null;
  recommended_thickness_m?: number | null;
  estimated_tps_mass_kg?: number | null;
  bondline_temperature_limit_k?: number | null;
  payload_temperature_limit_k?: number | null;
  payload_temperature_limit_pass?: boolean | null;
  sizing_convergence?: Record<string, unknown>;
  recession_model?: string | null;
  recession_threshold_k?: number | null;
  recession_active_time_s?: number | null;
  recession_depth_m?: number | null;
  recession_coupled_sizing?: boolean | null;
  recession_coupling_mode?: string | null;
  char_depth_m?: number | null;
  thermal_depth_basis?: string | null;
  effective_thermal_thickness_m?: number | null;
  remaining_thickness_m?: number | null;
  wall_temperature_time_s?: number[];
  wall_temperature_surface_k?: number[];
  wall_temperature_backface_k?: number[];
  wall_temperature_sample_count?: number | null;
  wall_temperature_time_span_s?: number | null;
  peak_surface_temperature_time_s?: number | null;
  peak_backface_temperature_time_s?: number | null;
  surface_temperature_rise_k?: number | null;
  backface_temperature_rise_k?: number | null;
  in_depth_sensor_depths_m?: number[];
  in_depth_temperature_profiles_k?: number[][];
  in_depth_sensor_count?: number | null;
  in_depth_profile_sample_count?: number | null;
  in_depth_max_depth_m?: number | null;
  in_depth_peak_temperature_k?: number | null;
  in_depth_peak_temperature_time_s?: number | null;
  in_depth_peak_temperature_depth_m?: number | null;
  in_depth_char_fraction_profiles?: number[][];
  in_depth_char_final_profile?: number[];
  in_depth_char_profile_available?: boolean | null;
  in_depth_char_peak_fraction?: number | null;
  in_depth_char_peak_depth_m?: number | null;
  peak_surface_temperature_k?: number | null;
  surface_balance_converged?: boolean | null;
  max_surface_balance_residual_k?: number | null;
  max_surface_balance_iterations?: number | null;
  pre_recession_peak_backface_temperature_k?: number | null;
  peak_backface_temperature_k?: number | null;
  time_to_biology_limit_s?: number | null;
  candidates: TPSCandidateRow[];
  warnings: string[];
}

export type EntryTPSEvidenceV2Response = Omit<
  EntryTPSEvidenceResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  selected_scenario: ScenarioIdentity | null;
};

export interface SystemPBSRow {
  item_id: string;
  item_name: string;
  pbs_code: string | null;
  parent_item_id: string | null;
  level: number;
  is_rollup: boolean;
  domain: string;
  mass_kg: number | null;
  power_w: number | null;
  thermal_role: string;
  comms_role: string;
  procurement_state: string;
  cost_basis: string;
  closure_driver: string;
  allocation_basis: string;
  source: string;
}

export interface ThermalModeRow {
  mode_id: string;
  short: string;
  power_peak_w: number | null;
  power_mean_w: number | null;
  thermal_min_c: number | null;
  thermal_max_c: number | null;
  status: string;
  notes: string | null;
}

export interface PowerModeRow {
  mode_id: string;
  duty_cycle_frac: number;
  regime: string;
  thermal_case_id: string | null;
  thermal_case_source: string | null;
  heater_duty_fraction: number | null;
  payload_w: number | null;
  heater_w: number | null;
  bus_w: number | null;
  comms_w: number | null;
  adcs_w: number | null;
  propulsion_w: number | null;
  total_w: number | null;
  average_w: number | null;
  peak_w: number | null;
  peak_components_w: Record<string, number>;
  margin_w: number | null;
  basis: string | null;
  source: string | null;
  concern: string | null;
  status: string;
}

export interface KitVerdict {
  form_factor: string | null;
  power_budget_w: number | null;
  power_budget_source: string | null;
  power_budget_placeholder: boolean;
  peak_margin_w: number | null;
  peak_status: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  required_survival_energy_wh: number | null;
  available_survival_energy_wh: number | null;
  survival_energy_margin_wh: number | null;
  survival_status: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  closes_at_kit_class: boolean | null;
  battery_capacity_source: string | null;
}

export interface CommsPayloadOpsRow {
  phase: string;
  payload_mode: string;
  thermal_state: string;
  link_path: string;
  data_rate_kbps: number | null;
  contact_windows_per_day: number | null;
  link_margin_db: number | null;
  owner: string;
  constraint: string;
}

export interface SystemTraceRow {
  key: string;
  function_label: string;
  logical_label: string;
  physical_label: string;
  evidence: string;
  status: string;
  requirement_ids: string[];
}

export interface RequirementTierRow {
  tier: string;
  min_c: number | null;
  max_c: number | null;
  max_duration_h: number | null;
  recoverable: boolean | null;
  kind: "hard_stop" | "preference";
  source: string;
  is_sourced: boolean;
  applied_case_ids: string[];
}

export interface ExcursionBarRow {
  tier: string;
  delta_c: number;
  max_dwell_h: number;
  observed_case_id: string | null;
  observed_time_to_limit_h: number | null;
}

export interface ThermalCaseRow {
  case_id: string;
  name: string;
  powered: boolean;
  operating_mode: string | null;
  heater_enabled: boolean | null;
  host_env_c: number | null;
  host_env_amplitude_k: number | null;
  host_env_period_min: number | null;
  host_eq_sunlit_c: number | null;
  host_eq_eclipse_c: number | null;
  orbit_altitude_km: number | null;
  inclination_deg: number | null;
  beta_deg: number | null;
  attitude: string | null;
  eclipse_fraction: number | null;
  host_profile_source: string | null;
  source: string | null;
  assumption_class: string | null;
  provider_kind: string | null;
  boundary_source: string | null;
  host_authority_state: string | null;
  fidelity_method: string | null;
  fidelity_rung: string | null;
  regime: string | null;
  situation: string | null;
  tier_applied: string;
  sample_min_c: number | null;
  sample_max_c: number | null;
  final_mean_c: number | null;
  heater_duty_fraction: number | null;
  time_to_limit_h: number | null;
  binds: "hot" | "cold" | null;
  tier_min_c: number | null;
  tier_max_c: number | null;
  margin_k: number | null;
  hot_margin_k: number | null;
  cold_margin_k: number | null;
  simulated_duration_h: number | null;
  no_crossing_within_simulated: boolean;
}

export interface HeaterDutyRow {
  case_id: string;
  heater_duty_fraction: number | null;
}

export interface HeaterEvidence {
  installed_w: number | null;
  required_w: number | null;
  sufficient: boolean | null;
  reference_case_id: string | null;
  reference_duty_fraction: number | null;
  source: string | null;
  basis: string;
  per_case_duty: HeaterDutyRow[];
}

export interface SunPointingStateRow {
  case_id: string | null;
  cold_margin_k: number | null;
  time_to_limit_h: number | null;
}

export interface SunPointingCaseRow {
  case_id: string;
  nadir_cold_margin_k: number | null;
  sun_pointing_cold_margin_k: number | null;
  nadir_time_to_limit_h: number | null;
  sun_pointing_time_to_limit_h: number | null;
  delta_cold_margin_k: number | null;
  delta_time_to_limit_h: number | null;
}

export interface SunPointingWhatIf {
  basis: string;
  host_boundary_delta_c: number | null;
  case_summaries: SunPointingCaseRow[];
  nadir: SunPointingStateRow | null;
  sun_pointing: SunPointingStateRow | null;
  delta: SunPointingStateRow | null;
}

export interface FreeSurfaceFluxSensitivityRow {
  attitude: string;
  radiator_area_m2: number;
  host_mean_c: number | null;
  hot_margin_k: number | null;
  cold_margin_k: number | null;
}

export interface FreeSurfaceFluxSensitivity {
  hot_case_id: string | null;
  cold_case_id: string | null;
  optics_source: string | null;
  nominal_radiator_area_m2: number | null;
  note: string | null;
  rows: FreeSurfaceFluxSensitivityRow[];
}

export interface ThermalInterfaceRow {
  icd_item: string;
  payload_demand: string;
  platform_basis: string;
  state: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  is_backed: boolean;
  action_to_close: string | null;
  evidence_result_id: string | null;
  coupling_from_node: number | null;
  coupling_to_node: number | null;
  g_low_w_k: number | null;
  g_nominal_w_k: number | null;
  g_high_w_k: number | null;
  rationale: string | null;
}

export interface ConductanceVariantRow {
  variant: "low" | "nominal" | "high";
  cold_margin_k: number | null;
  hot_margin_k: number | null;
  binds: "hot" | "cold" | null;
  note: string | null;
}

export interface ThermalClosureEvidence {
  fidelity_method: string | null;
  fidelity_rung: string | null;
  provider_kind: string | null;
  catalogue_maturity: string | null;
  stiffness_ratio: number | null;
  force_radau_used: boolean | null;
  physics_claims: string[];
  limitations: string[];
  hot_margin_k: number | null;
  hot_case_id: string | null;
  cold_margin_k: number | null;
  cold_case_id: string | null;
  summary_margin_k: number | null;
  band_status: string | null;
  binding_side: "hot" | "cold" | null;
  binding_response: string | null;
  sensitivity_kind: "conductance" | "radiator" | null;
  conductance_sensitivity: ConductanceVariantRow[];
  radiator_sensitivity: FreeSurfaceFluxSensitivity | null;
  interface_demand: ThermalInterfaceRow[];
}

export interface PayloadSubverdictRow {
  science_quality: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  survival: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
}

export interface ThreeTierVerdictRow {
  bus: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  payload: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  science: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  confidence: string;
  critical_blocker: string;
}

export interface ScienceReturnStoragePoint {
  day: number;
  fill_mb: number | null;
  fill_pct: number | null;
}

export interface ScienceReturnTierReturn {
  l0: number | null;
  l1: number | null;
  l2: number | null;
  l3: number | null;
  l0_state: "returns" | "partial" | "best_effort" | "na";
  l1_state: "returns" | "partial" | "best_effort" | "na";
  l2_state: "returns" | "partial" | "best_effort" | "na";
  l3_state: "returns" | "partial" | "best_effort" | "na";
}

export interface ScienceReturnGenerationSourceRow {
  name: string;
  rate_mb: number | null;
  tier: string | null;
  source: string | null;
}

export interface ScienceReturnTierBreakdownRow {
  tier: string;
  content: string;
  // Mission-total decimal megabytes (MB).
  generated_mb: number | null;
  returned_mb: number | null;
  dropped_mb: number | null;
  return_pct: number | null;
  state: "returns" | "partial" | "best_effort" | "na";
}

export interface ScienceReturnEvidenceResponse {
  schema_version: string;
  uq_mode: "nominal" | "range" | "distribution" | "sensitivity";
  selected_architecture: string;
  selected_concept: string;
  verdict: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  confidence: string;
  critical_blocker: string;
  storage_peak_pct: number | null;
  storage_series: ScienceReturnStoragePoint[];
  generation_sources: ScienceReturnGenerationSourceRow[];
  // Per-orbit data volumes are decimal megabytes (MB), not megabits.
  gen_per_orbit_mb: number | null;
  downlink_per_orbit_mb: number | null;
  net_per_orbit_mb: number | null;
  tiers: ScienceReturnTierReturn;
  tier_breakdown: ScienceReturnTierBreakdownRow[];
  mvp_returns: boolean | null;
  link_margin_db: number | null;
  downlink_rate_kbps: number | null;
  operational_period_days: number | null;
  contact_windows_per_day: number | null;
  contact_duration_min: number | null;
  contact_minutes_per_day: number | null;
  contact_time_basis: "explicit_daily" | "not_available";
  storage_capacity_gb: number | null;
  total_generation_kbps: number | null;
  tier_split_source: string | null;
  sources: string[];
  open_actions: string[];
}

export type ScienceReturnEvidenceV2Response = Omit<
  ScienceReturnEvidenceResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  selected_scenario: ScenarioIdentity | null;
};

export interface PayloadSurvivalEvidenceResponse {
  schema_version: string;
  uq_mode: "nominal" | "range" | "distribution" | "sensitivity";
  selected_architecture: string;
  selected_concept: string;
  envelope_display_name: string;
  envelope_provenance: "catalogue_preset" | "mission_declared" | "mission_derived";
  payload_subverdicts: PayloadSubverdictRow;
  verdict: ThreeTierVerdictRow;
  ladder: RequirementTierRow[];
  excursion: ExcursionBarRow[];
  thermal_fidelity_method: string | null;
  thermal_fidelity_rung: string | null;
  available_thermal_fidelities: string[];
  thermal_physics_claims: string[];
  thermal_limitations: string[];
  thermal_required_inputs: string[];
  cases: ThermalCaseRow[];
  heater: HeaterEvidence;
  sun_pointing_whatif: SunPointingWhatIf;
  free_surface_flux_sensitivity: FreeSurfaceFluxSensitivity | null;
  hot_margin_k: number | null;
  cold_margin_k: number | null;
  gradient_k: number | null;
  gradient_tolerance_k: number | null;
  hot_limit_c: number | null;
  cold_limit_c: number | null;
  hot_worst_case_id: string | null;
  cold_worst_case_id: string | null;
  band_status: string | null;
  biology_limits_source: string | null;
  survival_energy_required_wh: number | null;
  survival_energy_available_wh: number | null;
  survival_energy_margin_wh: number | null;
  survival_energy_pass: boolean | null;
  survival_energy_basis: string | null;
  power_modes: PowerModeRow[];
  kit_verdict: KitVerdict;
  open_actions: string[];
}

export type PayloadSurvivalEvidenceV2Response = Omit<
  PayloadSurvivalEvidenceResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  selected_scenario: ScenarioIdentity | null;
};

export interface ThermalCaseTransientResponse {
  case_id: string;
  tier_applied: string;
  tier_min_c: number | null;
  tier_max_c: number | null;
  time_to_limit_h: number | null;
  simulated_duration_h: number | null;
  crossing_side: "hot" | "cold" | null;
  crossing_temp_c: number | null;
  t_h: number[];
  sample_c: number[];
}

export interface SystemPhysicalEvidenceResponse {
  schema_version: string;
  uq_mode?: "nominal" | "range" | "distribution" | "sensitivity";
  uq_margin_factor?: number;
  selected_architecture: string;
  selected_concept: string;
  envelope_display_name: string;
  envelope_provenance: "catalogue_preset" | "mission_declared" | "mission_derived";
  thermal_fidelity_method: string | null;
  thermal_fidelity_rung: string | null;
  available_thermal_fidelities: string[];
  thermal_physics_claims: string[];
  thermal_limitations: string[];
  mass_budget: AnalysisResultRecord | null;
  power_budget: AnalysisResultRecord | null;
  pointing_budget: AnalysisResultRecord | null;
  comms_link_margin: AnalysisResultRecord | null;
  science_return_result?: AnalysisResultRecord | null;
  deorbit_disposal: AnalysisResultRecord | null;
  payload_thermal_control?: AnalysisResultRecord | null;
  return_vehicle_mass_fraction?: AnalysisResultRecord | null;
  return_vehicle_subsystem_survivability?: AnalysisResultRecord | null;
  thermal_closure: ThermalClosureEvidence | null;
  pbs_rows: SystemPBSRow[];
  thermal_modes: ThermalModeRow[];
  power_modes: PowerModeRow[];
  kit_verdict: KitVerdict;
  trace_rows?: SystemTraceRow[];
  payload_temp_target_c: number;
  payload_temp_tolerance_c: number;
  open_actions: string[];
}

export type SystemPhysicalEvidenceV2Response = Omit<
  SystemPhysicalEvidenceResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  selected_scenario: ScenarioIdentity | null;
};

export interface AnalysisStackSummary {
  name: string;
  uq_mode_default: "nominal" | "range" | "distribution" | "sensitivity";
  entry_tps_fidelity: string | null;
  thermal_fidelity: string | null;
  selected_tps_material: string | null;
  module_methods: Record<string, string>;
}

export interface AccommodationBasisRow {
  key: string;
  interface_area: string;
  platform_basis: string;
  source: string;
  status: string;
  note: string | null;
}

export interface CompatibilityRow {
  area: string;
  label: string;
  criticality: "critical" | "important" | "informational";
  state: "valid" | "warning" | "blocked" | "failed" | "not_run";
  is_backed: boolean;
  has_workaround: boolean;
  display_state: "PASS" | "OPEN" | "WORKAROUND" | "FAIL" | "NO DATA";
  payload_demand: string;
  platform_basis: string;
  limiting_factor: string | null;
  performance_impact: string | null;
  evidence_result_id: string | null;
  route: string | null;
  action_to_close: string | null;
}

export interface OpenInterfaceChallenge {
  key: string;
  area: string;
  severity: string;
  challenge: string;
  action_to_close: string;
  owner: string;
  route: string | null;
  evidence_result_id: string | null;
}

export interface ConopsTimelineRow {
  id: string;
  label: string;
  lane: string;
  phase_index_start: number;
  phase_index_end: number;
  start_day: number | null;
  end_day: number | null;
  timing_basis: "actual" | "estimated" | "duration-derived" | "ordinal-only" | "no-data";
  mode: string;
  state: "valid" | "warning" | "blocked" | "failed" | "not_run";
  related_areas: string[];
  evidence_result_id: string | null;
  duration_basis: string;
  source_evidence_ids: string[];
  power_demand_w: number | null;
  power_available_w: number | null;
  data_generated_mb: number | null;
  downlink_capacity_mb: number | null;
  recurring_activity: boolean;
}

export interface ConopsPhaseRow {
  phase_id: string;
  label: string;
  sequence_index: number;
  phase_type: string | null;
  body_id: string | null;
  phase_kind: string | null;
  predecessor_ids: string[];
  services: {
    environment: { kind: string; provider: string | null };
    thermal_boundary: { kind: string; provider: string | null };
    power: { kind: string; provider: string | null };
    data: { kind: string; provider: string | null };
  } | null;
  roles: {
    owner: string;
    operator: string;
    manoeuvre_executor: string;
    licence_holder: string;
  } | null;
  start_day: number | null;
  end_day: number | null;
  duration_days: number | null;
  duration_lower_days: number | null;
  duration_upper_days: number | null;
  timing_basis: "actual" | "estimated" | "duration-derived" | "ordinal-only" | "no-data";
  owner: string | null;
  host_role: string | null;
  payload_role: string | null;
  entry_condition: string | null;
  exit_condition: string | null;
  linked_mode_ids: string[];
  interface_focus: string[];
  source: string;
  duration_basis: string;
  source_evidence_ids: string[];
  power_mode_id: string | null;
  power_average_w: number | null;
  power_peak_w: number | null;
  power_demand_w: number | null;
  power_available_w: number | null;
  power_margin_w: number | null;
  data_generated_mb: number | null;
  downlink_capacity_mb: number | null;
  data_margin_mb: number | null;
  recurring_activity: boolean;
}

export interface ConopsModeRow {
  mode_id: string;
  mode_label: string;
  mode_type: "host" | "payload" | "safety" | "comms" | "recovery";
  active_phase_ids: string[];
  criticality: string | null;
  thermal_state: string | null;
  power_state: string | null;
  comms_state: string | null;
  actions: string | null;
  entry_condition: string | null;
  exit_conditions: string[];
  evidence_source: string;
}

export interface ConopsTraceLinkRow {
  key: string;
  phase_id: string;
  mode_id: string | null;
  function_label: string;
  logical_label: string;
  physical_label: string;
  requirement_ids: string[];
  evidence_result_ids: string[];
  status: "valid" | "warning" | "blocked" | "failed" | "not_run";
  action_to_close: string | null;
}

export interface ConopsInterfaceRow {
  key: string;
  phase_id: string;
  interface_area: string;
  payload_demand: string;
  host_or_provider_authority: string;
  compatibility_area: string;
  state: "valid" | "warning" | "blocked" | "failed" | "not_run";
  display_state: "PASS" | "OPEN" | "WORKAROUND" | "FAIL" | "NO DATA";
  is_backed: boolean;
  impact: string | null;
  evidence_result_id: string | null;
  route: string | null;
  action_to_close: string | null;
}

export interface VisibilityClosureResponse {
  schema_version: "1.0";
  run_context: ScenarioRunContextResponse | null;
  operational_verdict: "CLOSED" | "OPEN";
  confidence: "high" | "medium" | "low";
  critical_blocker: string | null;
  geometry_verdict: "CONTACT_AVAILABLE" | "NO_CONTACT" | "UNAVAILABLE";
  geometry_status: AnalysisStatus | null;
  geometry_result_id: string | null;
  geometry_station_count: number;
  geometry_station_ids: string[];
  geometry_sample_basis: "analysis_sample" | "not_available";
  geometry_station_rows: Array<{
    station_id: string;
    sample_contact_minutes: number | null;
    sample_window_count: number | null;
    max_elevation_deg: number | null;
  }>;
  best_sample_contact_minutes: number | null;
  stations_with_contact_count: number | null;
  window_population_count: number | null;
  window_population_source: string | null;
  operational_period_days: number | null;
  operational_period_source: string | null;
  time_basis: "explicit_daily" | "derived_over_period" | "not_available";
  contact_windows_per_day: number | null;
  contact_minutes_per_window: number | null;
  contact_minutes_per_window_source: string | null;
  contact_minutes_per_day: number | null;
  contact_minutes_per_day_source: string | null;
  cadence_source: string | null;
  required_conops_phase_ids: string[];
  commandability_coverage: "COVERED" | "OPEN";
  commandability_phase_ids: string[];
  payload_comms_coverage: "COVERED" | "OPEN";
  payload_comms_phase_ids: string[];
  link_result_id: string | null;
  link_status: AnalysisStatus | null;
  link_margin_db: number | null;
  science_return_result_id: string | null;
  data_return_result_id: string | null;
  data_return_status: AnalysisStatus | null;
  data_return_verdict: "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
  source_result_ids: string[];
  assumptions: string[];
  limitations: string[];
  missing_inputs: string[];
  open_actions: string[];
}

export interface ConopsResponse {
  schema_version: string;
  evidence_authority: "scenario_definition" | "legacy_adapter";
  legacy_adapter_id: string | null;
  uq_mode: "nominal" | "range" | "distribution" | "sensitivity";
  selected_architecture: string;
  selected_concept: string;
  selected_launch_vehicle: string | null;
  selected_host_platform_key: string | null;
  analysis_stack: AnalysisStackSummary;
  phases: ConopsPhaseRow[];
  modes: ConopsModeRow[];
  trace_links: ConopsTraceLinkRow[];
  interface_rows: ConopsInterfaceRow[];
  timeline: ConopsTimelineRow[];
  visibility_readiness: VisibilityClosureResponse;
  open_actions: string[];
  data_quality_notes: string[];
}

export type ConopsV2Response = Omit<
  ConopsResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  selected_scenario: ScenarioIdentity | null;
};

export interface ArchitectureCompatibilityResponse {
  schema_version: string;
  uq_mode: "nominal" | "range" | "distribution" | "sensitivity";
  selected_architecture: string;
  selected_concept: string;
  selected_launch_vehicle: string | null;
  selected_host_platform_key: string | null;
  decision: "compatible" | "conditional" | "incompatible" | "incomplete";
  decision_reasons: string[];
  analysis_stack: AnalysisStackSummary;
  accommodation_basis: AccommodationBasisRow[];
  compatibility_rows: CompatibilityRow[];
  open_interface_challenges: OpenInterfaceChallenge[];
}

export type ArchitectureCompatibilityV2Response = Omit<
  ArchitectureCompatibilityResponse,
  "schema_version" | "selected_architecture"
> & {
  schema_version: "2.0";
  selected_scenario: ScenarioIdentity | null;
};
