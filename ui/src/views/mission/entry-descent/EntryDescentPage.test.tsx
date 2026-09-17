import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { platformApiClient } from "../../../api/client";
import type {
  EntryDescentInsertionDecisionEvidenceResponse,
  EntryDescentPageResponse,
  EntryDescentSelectionResponse,
  EntryDescentUncertaintyDistributionResponse,
} from "../../../api/contracts";
import EntryDescentPage from "./EntryDescentPage";

const context = {
  run_id: "edr-test-run",
  scenario_key: "hosted_reentry",
  body_id: "reentry_cubesat",
  launch_product_id: "falcon9_transporter",
  recovery_package_id: "synthetic:koonibba_region_demo_v0",
  model_versions: ["entry-descent-context-v1"],
  dependency_digests: [{ name: "launch_catalogue", digest: "a".repeat(64) }],
};

const runContext = {
  kind: "exploratory_child" as const,
  run_id: context.run_id,
  scenario_key: context.scenario_key,
  scenario_configuration: null,
  body_id: context.body_id,
  parent_run_id: null,
  selection_digest: "c".repeat(64),
  dependency_digests: ["a".repeat(64)],
};

const q3DecisionEvidence: NonNullable<EntryDescentPageResponse["propulsion_requirement"]["decision_evidence"]> = {
  entry_state_error_allocations: (["burn_magnitude", "burn_timing", "burn_pointing", "state_vector", "vehicle_mass", "thruster_transient"] as const).map((source) => ({
    source,
    allocated_source_bound: { lower: -1, upper: 1, unit: source === "vehicle_mass" ? "kg" : "m/s" },
    propagation_method: "Reviewed linear mapping",
    interface_contribution: { epoch_s: 1, along_track_m: 1000, cross_track_m: 200, altitude_m: 10, speed_m_s: 1, flight_path_angle_deg: 0.01, heading_deg: 0.01, covariance_contribution_basis: "test bounded source" },
    architecture_response: `Response for ${source}`,
    verification_method: `Verify ${source}`,
  })),
  reconstructed_interface_requirement: { pre_burn_covariance_reference: "test:covariance", manoeuvre_set_reference: "test:manoeuvre", corridor_reference: "test:corridor", corridor_version: "v1", required_confidence_level: 0.95, confidence_method: "bounded screening", reconstruction_deadline_s: 120, irrevocable_entry_condition: "before corrective-burn decision", reconstructed_interface_covariance_digest: "f".repeat(64) },
  design_region: { state: "available", thrust_n: { lower: 2.45, upper: 5, unit: "N" }, burn_duration_s: { lower: 442, upper: 900, unit: "s" }, payload_ref: "inline:test-region", payload_sha256: "f".repeat(64), cells: [{ thrust_n: 2.5, burn_duration_s: 600, state: "feasible", governing_boundary_ids: [] }], curves: [{ curve_id: "test-curve", label: "Required Δv at 10 kg wet mass", thrust_n: [2.5, 3.5], burn_duration_s: [600, 450] }], boundaries: [{ boundary_id: "interface-accuracy", kind: "interface_accuracy", governing_case_id: "q1-case", description: "test boundary" }], blocked_reason: null },
};

const tpsDecisionEvidence: NonNullable<EntryDescentPageResponse["entry_tps"]["decision_evidence"]> = {
  peak_heat_flux_w_m2: { lower: 800000, upper: 1000000, unit: "W/m²" },
  integrated_heat_load_j_m2: { lower: 20000000, upper: 30000000, unit: "J/m²" },
  lineage_responses: [{ lineage_id: "case-001", aerothermal_history_ref: "test:history", aerothermal_history_digest: "e".repeat(64), response_ref: "test:response", response_digest: "f".repeat(64), response_state: "evaluated" }],
};

function screeningDistribution(
  distribution_id: string,
  quantity: string,
  lower: number,
  upper: number,
  unit: string,
): EntryDescentUncertaintyDistributionResponse {
  return {
    distribution_id,
    quantity,
    interval: { lower, upper, unit },
    distribution_family: "bounded_range",
    correlation_basis: "test screening bound",
    source_reference: "test:q1",
  };
}

const q1DecisionEvidence: EntryDescentInsertionDecisionEvidenceResponse = {
  deployment_uncertainties: [
    screeningDistribution("altitude", "insertion altitude", 500000, 600000, "m"),
    screeningDistribution("inclination", "insertion inclination", 97, 98, "deg"),
    screeningDistribution("eccentricity", "insertion eccentricity", 0.001, 0.003, "1"),
    screeningDistribution("epoch", "deployment epoch offset", -600, 600, "s"),
    screeningDistribution("attitude_tumble", "separation tumble rate", 0, 5, "deg/s"),
    screeningDistribution("separation_delta_v", "tangential separation delta-v", -1, 1, "m/s"),
  ],
  mass_uncertainties: [
    screeningDistribution("wet_mass", "initial wet mass", 9.5, 10.5, "kg"),
    screeningDistribution("available_propellant", "available propellant", 0.8, 1, "kg"),
  ],
  duration_opportunities: [
    { duration_s: 86400, attempted_opportunity_count: 4, viable_opportunity_count: 2 },
    { duration_s: 302400, attempted_opportunity_count: 8, viable_opportunity_count: 4 },
    { duration_s: 604800, attempted_opportunity_count: 12, viable_opportunity_count: 6 },
  ],
  access_atlas: {
    state: "available",
    coordinate_treatment: "eccentricity_vector_and_mean_argument_of_latitude",
    singularity_threshold_e: 0.01,
    cells: [
      {
        cell_id: "q1-atlas-raan-015-epoch-00000",
        raan_deg: 15,
        deployment_window: { start_utc: "2030-01-01T00:00:00Z", end_utc: "2030-01-01T00:00:00Z" },
        accepted_phase_arcs_deg: [{ lower: 12, upper: 36, unit: "deg" }],
        required_ideal_delta_v_m_s: { lower: 105, upper: 135, unit: "m/s" },
        attempted_sample_count: 4,
        retained_sample_count: 2,
        retained_fraction_confidence_interval: { lower: 0.5, upper: 0.5, unit: "1" },
        confidence_method: "deterministic screening retention",
        minimum_viable_opportunity_count: 1,
        duration_opportunities: [
          { duration_s: 86400, attempted_opportunity_count: 4, viable_opportunity_count: 2 },
          { duration_s: 302400, attempted_opportunity_count: 8, viable_opportunity_count: 4 },
          { duration_s: 604800, attempted_opportunity_count: 12, viable_opportunity_count: 6 },
        ],
        terminal_counts: { accepted: 2, no_orbital_access: 2 },
        governing_rejection_reason: "no_orbital_access",
      },
    ],
    payload_sha256: "d".repeat(64),
    blocked_reason: null,
  },
};

vi.mock("../../../api/client", () => ({
  platformApiClient: {
    getEntryDescentSelectionOptions: vi.fn(),
    selectEntryDescentRun: vi.fn(),
    getEntryDescentPage: vi.fn(),
    getEntryDescentFigure: vi.fn(),
    getEntryDescentCases: vi.fn(),
    getEntryDescentCase: vi.fn(),
    getEntryDescentTPS: vi.fn(),
  },
}));

function pageResponse(
  insertionDecisionEvidence: EntryDescentInsertionDecisionEvidenceResponse | null = q1DecisionEvidence,
): EntryDescentPageResponse {
  return {
    context,
    run_context: runContext,
    purpose: "Stored architecture-screening evidence.",
    recovery_requirements: {
      levels: [
        {
          level: 1,
          name: "Recovery geometry",
          state: "available" as const,
          source_ids: ["recovery-package:test"],
          quantities: [{ label: "target latitude", requirement_kind: "required" as const, interval: { lower: -31.75, upper: -31.75, unit: "deg" }, confidence_basis: "reviewed" }],
          blocked_reason: null,
          limitations: [],
        },
        ...[2, 3, 4, 5, 6].map((level) => ({ level, name: `Requirement level ${level}`, state: "available" as const, source_ids: [`test:${level}`], quantities: [{ label: `level ${level} value`, requirement_kind: "required" as const, interval: { lower: level, upper: level, unit: "1" }, confidence_basis: "reviewed" }], blocked_reason: null, limitations: [] })),
      ],
    },
    insertion_orbit_envelope: {
      state: "preliminary" as const,
      launch_delivery: { quoted_nominal_altitude_m: 525000, quoted_nominal_inclination_deg: 97.5, altitude_m: { lower: 500000, upper: 600000, unit: "m" }, inclination_deg: { lower: 97, upper: 98, unit: "deg" }, deployment_windows: [{ start_utc: "2030-01-01T00:00:00Z", end_utc: "2030-01-08T00:00:00Z" }], raan_deg: [], bound_basis: "catalogue_quoted", screening_altitude_tolerance_m: null, screening_inclination_tolerance_deg: null, source: "reviewed catalogue" },
      acceptance_rule: { no_plane_change: true, permitted_interface_corridor_record_id: "corridor:test", target_perigee_altitude_m: 40000, maximum_committed_perigee_altitude_m: 80000, minimum_viable_opportunity_count: 1, nominal_duration_s: 604800, minimum_duration_s: 518400, maximum_duration_s: 691200 },
      accepted_orbit: { altitude_m: [{ lower: 500000, upper: 560000, unit: "m" }], inclination_deg: [{ lower: 97, upper: 98, unit: "deg" }], raan_deg: [{ lower: 15, upper: 17, unit: "deg" }], eccentricity: [{ lower: 0.001, upper: 0.003, unit: "1" }], argument_of_perigee_deg: [{ lower: 0, upper: 0, unit: "deg" }], mean_anomaly_deg: [{ lower: 0, upper: 0, unit: "deg" }], deployment_windows: [{ start_utc: "2030-01-01T00:00:00Z", end_utc: "2030-01-08T00:00:00Z" }], joint_region_digest: "d".repeat(64) },
      near_circular_phase: { singularity_threshold_e: 0.01, representation: "eccentricity_vector_and_mean_argument_of_latitude" as const, eccentricity_cos_argument_of_perigee: [{ lower: 0.001, upper: 0.003, unit: "1" }], eccentricity_sin_argument_of_perigee: [{ lower: 0, upper: 0, unit: "1" }], mean_argument_of_latitude_deg: [{ lower: 0, upper: 12, unit: "deg" }] },
      decision_evidence: insertionDecisionEvidence,
      attempted_case_count: 16,
      accepted_case_count: 16,
      blocked_reason: null,
      limitations: ["Screening limitation."],
    },
    entry_landing_response: { state: "preliminary" as const, sampling_seed: 417, attempted_case_count: 128, terminal_outcome_counts: { recovery_polygon: 1, outside_range: 55, entry_failure: 72 }, sampled_landing_statistics: { touchdown_case_count: 56, preferred_target_zone_count: 0, recovery_polygon_count: 1, outside_range_count: 55, keep_out_area_count: 0, target_distance_m: { lower: 1000, upper: 2000, unit: "m" }, basis: "screening" }, entry_angle_sensitivity: { state: "available", sample_count: 56, heat_flux_gradient_w_m2_per_deg: -1000, blocked_reason: null }, decision_evidence: {
      recovery_boundary: { polygon_id: "boundary", vertices: [{ latitude_deg: -31.6, longitude_deg: 133.0 }, { latitude_deg: -31.6, longitude_deg: 133.8 }, { latitude_deg: -32.1, longitude_deg: 133.8 }], source_reference: "reviewed" },
      permitted_landing_polygon: { polygon_id: "permitted", vertices: [{ latitude_deg: -31.6, longitude_deg: 133.0 }, { latitude_deg: -31.6, longitude_deg: 133.8 }, { latitude_deg: -32.1, longitude_deg: 133.8 }], source_reference: "reviewed" },
      exclusion_zones: [{ polygon_id: "keep-out", vertices: [{ latitude_deg: -31.8, longitude_deg: 133.3 }, { latitude_deg: -31.8, longitude_deg: 133.4 }, { latitude_deg: -31.9, longitude_deg: 133.4 }], source_reference: "reviewed" }],
      preferred_target: { latitude_deg: -31.75, longitude_deg: 133.5 },
      required_landing_ellipse: { kind: "required", centre: { latitude_deg: -31.75, longitude_deg: 133.5 }, semi_major_m: 6800, semi_minor_m: 6800, bearing_deg: 348, confidence_level: 0.95, method: "reviewed" },
      achieved_landing_ellipse: { kind: "achieved", centre: { latitude_deg: -31.8, longitude_deg: 133.6 }, semi_major_m: 190000, semi_minor_m: 20000, bearing_deg: 5, confidence_level: 0.95, method: "sample covariance" },
      entry_angle_sensitivity: { state: "available", source_case_id: "case-001", payload_sha256: "e".repeat(64), blocked_reason: null, populations: [
        { population_id: "narrow", flight_path_angle_uncertainty_deg: { lower: -0.002, upper: 0.002, unit: "deg" }, case_count: 3, downrange_m: { lower: 2453000, upper: 2458000, unit: "m" }, footprint_width_m: { lower: 5000, upper: 5000, unit: "m" }, terminal_outcome_counts: { recovery_polygon: 3 }, cases: [{ case_id: "narrow-1", flight_path_angle_deg: -1.702, flight_path_angle_perturbation_deg: -0.002, terminal_outcome: "recovery_polygon", downrange_m: 2453000, crossrange_m: -37000 }, { case_id: "narrow-2", flight_path_angle_deg: -1.7, flight_path_angle_perturbation_deg: 0, terminal_outcome: "recovery_polygon", downrange_m: 2455500, crossrange_m: -37000 }, { case_id: "narrow-3", flight_path_angle_deg: -1.698, flight_path_angle_perturbation_deg: 0.002, terminal_outcome: "recovery_polygon", downrange_m: 2458000, crossrange_m: -37000 }], footprint_width_basis: "propagated" },
        { population_id: "wide", flight_path_angle_uncertainty_deg: { lower: -0.08, upper: 0.08, unit: "deg" }, case_count: 3, downrange_m: { lower: 2360000, upper: 2550000, unit: "m" }, footprint_width_m: { lower: 190000, upper: 190000, unit: "m" }, terminal_outcome_counts: { recovery_polygon: 1, outside_range: 2 }, cases: [{ case_id: "wide-1", flight_path_angle_deg: -1.78, flight_path_angle_perturbation_deg: -0.08, terminal_outcome: "outside_range", downrange_m: 2360000, crossrange_m: -34000 }, { case_id: "wide-2", flight_path_angle_deg: -1.7, flight_path_angle_perturbation_deg: 0, terminal_outcome: "recovery_polygon", downrange_m: 2455000, crossrange_m: -37000 }, { case_id: "wide-3", flight_path_angle_deg: -1.62, flight_path_angle_perturbation_deg: 0.08, terminal_outcome: "outside_range", downrange_m: 2550000, crossrange_m: -40000 }], footprint_width_basis: "propagated" },
      ] },
    }, selected_reference_case_id: "case-001", blocked_reason: null },
    entry_tps: { state: "preliminary" as const, fidelity_rung: "L2", effective_method: "dec_braun_decomposing", selected_material_id: "harlem", attempted_history_count: 128, evaluated_count: 56, ineligible_count: 72, failed_count: 0, governing_case_ids: { peak_flux: "case-001", heat_load: "case-001", thickness: "case-001", mass: "case-001" }, required_tps_envelope: { thickness_m: 0.0626, mass_kg: 0.703, allocated_tps_mass_kg: 0.5, allocation_state: "mass_envelope_reanalysis_required" }, decision_evidence: tpsDecisionEvidence, blocked_reason: null },
    propulsion_requirement: { state: "preliminary" as const, delta_v: { nominal_m_s: 180, insertion_dispersion_m_s: 12, execution_m_s: 5, state_knowledge_m_s: 2, reserve_m_s: 19.1, total_required_m_s: 218.1 }, required_performance: { thrust_min_n: 2.45, thrust_max_n: 5, burn_duration_min_s: 442, burn_duration_max_s: 900, required_usable_propellant_kg: 0.724, timing_error_s: 5, pointing_error_deg: 0.5 }, decision_evidence: q3DecisionEvidence, blocked_reason: null },
    missing_evidence: [{ code: "tps_mass_envelope_reanalysis_required", statement: "The required TPS mass lies outside the dispersed entry mass allocation.", consequence: "Reanalyse.", affected_section: "entry_tps", evidence_reference: "mission.entry_descent_v2.tps.reentry_cubesat" }],
    summary: { created_utc: "2030-01-01T00:00:00Z", purpose_statement: "Stored architecture-screening evidence.", insertion_orbit_envelope: "preliminary", entry_landing_response: "preliminary", entry_tps_response: "preliminary", propulsion_requirement: "preliminary" },
    figures: ["orbit_envelope", "recovery_map", "entry_angle_sensitivity", "propulsion_requirement"].map((figure_id) => ({ figure_id: figure_id as "orbit_envelope" | "recovery_map" | "entry_angle_sensitivity" | "propulsion_requirement", href: `/api/v2/plots/mission/entry-descent/${figure_id}`, run_id: context.run_id, dependency_digest: "b".repeat(64) })),
  };
}

function renderPage(initialEntry = "/mission/entry-descent"): void {
  render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes><Route path="/mission/entry-descent" element={<EntryDescentPage />} /></Routes>
    </MemoryRouter>,
  );
}

describe("EntryDescentPage", () => {
  afterEach(() => cleanup());

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(platformApiClient.getEntryDescentSelectionOptions).mockResolvedValue({
      scenarios: [{ scenario_key: "hosted_reentry", body_id: "reentry_cubesat" }],
      launch_products: [{ product_id: "falcon9_transporter", display_name: "Falcon 9 Transporter", source_digest: "a".repeat(64), nominal_altitude_km: 525, nominal_inclination_deg: 97.5, minimum_altitude_km: 500, maximum_altitude_km: 600, minimum_inclination_deg: 97, maximum_inclination_deg: 98, bound_basis: "catalogue_quoted" }],
      recovery_packages: [{ package_id: "synthetic:koonibba_region_demo_v0", display_name: "Koonibba (synthetic)", maturity: "synthetic_test", source_digest: "b".repeat(64), scenario_keys: ["hosted_reentry"], body_ids: ["reentry_cubesat"] }],
      default_selection: { scenario_key: "hosted_reentry", body_id: "reentry_cubesat", launch_product_id: "falcon9_transporter", recovery_package_id: "synthetic:koonibba_region_demo_v0" },
    });
    vi.mocked(platformApiClient.selectEntryDescentRun).mockResolvedValue({ context, run_context: runContext, summary_record_id: "mission.entry_descent_v2.runs.edr-test-run.summary.reentry_cubesat", summary_digest: "c".repeat(64), state: "complete", materialization: "restored_cached_run", elapsed_ms: 4 });
    vi.mocked(platformApiClient.getEntryDescentPage).mockResolvedValue(pageResponse());
    vi.mocked(platformApiClient.getEntryDescentFigure).mockImplementation(async (href) => { const figureId = href.split("/").at(-1) ?? "unknown"; const data = figureId === "recovery_map" ? [{ type: "scattergeo", name: "Recovery boundary", lat: [-31.6], lon: [133.0] }] : figureId === "entry_angle_sensitivity" ? [{ type: "scatter", name: "±0.08°", x: [-1.78, -1.62], y: [2360, 2550] }] : figureId === "propulsion_requirement" ? [{ type: "scatter", name: "Required feasible region", x: [2.5], y: [600] }, { type: "scatter", name: "Outside coupled region", x: [2.5], y: [700] }, { type: "scatter", name: "Required Δv at 10 kg wet mass", x: [2.5, 3.5], y: [600, 450] }] : []; return { figure_id: figureId, context, run_context: runContext, dependency_digest: "b".repeat(64), figure: { data, layout: {} }, notes: [] }; });
    vi.mocked(platformApiClient.getEntryDescentCases).mockResolvedValue({ context, run_context: runContext, population_record_id: "mission.entry_descent_v2.population.reentry_cubesat", dependency_digest: "b".repeat(64), total_count: 128, terminal_outcome_counts: { recovery_polygon: 1, outside_range: 55, entry_failure: 72 }, cursor: 0, next_cursor: 8, cases: [{ case_id: "case-001", sample_weight: 1, dispersion: { source_insertion_lineage_id: "q1-case", density_log_scale: 0, canopy_cda_fraction: 1, wind_north_m_s: 2, wind_east_m_s: 3 }, terminal_outcome: "recovery_polygon", terminal_reason: "Touchdown inside range.", atmospheric_interface: { epoch_utc: "2030-01-08T00:00:00Z", latitude_deg: -50, longitude_deg: 140, altitude_m: 120000, velocity_m_s: 7600, flight_path_angle_deg: -6, heading_deg: 348, reference_frame: "ECEF" }, entry_response: { peak_heating_proxy_w_m2: 900000, peak_deceleration_m_s2: 58.84, integrated_heat_load_proxy_j_m2: 25000000, time_to_subsonic_s: 315 }, stability_accepted: true, parachute_deployed: true, parachute_deployment: { mach: 0.35, dynamic_pressure_pa: 420, altitude_m: 2400, vertical_rate_m_s: 88 }, parachute_drift: { distance_m: 1250, direction_deg: 42 }, landing: { epoch_utc: "2030-01-08T00:08:00Z", latitude_deg: -31.8, longitude_deg: 133.6, speed_m_s: 7.2, elapsed_time_s: 480 }, containment: "recovery_polygon" }] });
    vi.mocked(platformApiClient.getEntryDescentCase).mockResolvedValue({ context, run_context: runContext, population_record_id: "mission.entry_descent_v2.population.reentry_cubesat", dependency_digest: "b".repeat(64), case: { case_id: "case-001", sample_weight: 1, dispersion: { source_insertion_lineage_id: "q1-case", density_log_scale: 0, canopy_cda_fraction: 1, wind_north_m_s: 2, wind_east_m_s: 3 }, terminal_outcome: "recovery_polygon", terminal_reason: "Touchdown inside range.", atmospheric_interface: { epoch_utc: "2030-01-08T00:00:00Z", latitude_deg: -50, longitude_deg: 140, altitude_m: 120000, velocity_m_s: 7600, flight_path_angle_deg: -6, heading_deg: 348, reference_frame: "ECEF" }, entry_response: { peak_heating_proxy_w_m2: 900000, peak_deceleration_m_s2: 58.84, integrated_heat_load_proxy_j_m2: 25000000, time_to_subsonic_s: 315 }, stability_accepted: true, parachute_deployed: true, parachute_deployment: { mach: 0.35, dynamic_pressure_pa: 420, altitude_m: 2400, vertical_rate_m_s: 88 }, parachute_drift: { distance_m: 1250, direction_deg: 42 }, landing: { epoch_utc: "2030-01-08T00:08:00Z", latitude_deg: -31.8, longitude_deg: 133.6, speed_m_s: 7.2, elapsed_time_s: 480 }, containment: "recovery_polygon" } });
    vi.mocked(platformApiClient.getEntryDescentTPS).mockResolvedValue({ context, run_context: runContext, tps_record_id: "mission.entry_descent_v2.tps.reentry_cubesat", dependency_digest: "b".repeat(64), tps: pageResponse().entry_tps, case: null });
    window.Plotly = {
      react: vi.fn().mockImplementation(async (root: HTMLDivElement) => {
        Object.assign(root, {
          on: (_event: string, handler: (event: { points?: Array<Record<string, unknown>> }) => void) => {
            (root as HTMLDivElement & { entryDescentPointClick?: (event: { points?: Array<Record<string, unknown>> }) => void }).entryDescentPointClick = handler;
          },
        });
      }),
      purge: vi.fn(),
    };
  });

  it("uses reviewed stable IDs to replace all primary evidence with one run", async () => {
    renderPage();

    expect(await screen.findByText("Selection required")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Scenario"), { target: { value: "hosted_reentry" } });
    fireEvent.change(screen.getByLabelText("Launch vehicle"), { target: { value: "falcon9_transporter" } });
    fireEvent.change(screen.getByLabelText("Recovery zone"), { target: { value: "synthetic:koonibba_region_demo_v0" } });

    expect(await screen.findByText("1. Insertion-orbit envelope")).toBeInTheDocument();
    expect(screen.getByText("2. Entry corridor & landing footprint")).toBeInTheDocument();
    expect(screen.getByText("3. Required propulsion capability")).toBeInTheDocument();
    expect(screen.getAllByText(/The required TPS mass lies outside/)).not.toHaveLength(0);
    expect(screen.getByText(/Exploratory child run/)).toHaveTextContent(
      "isolated from workspace Gate Readiness until explicitly promoted",
    );
    expect(screen.getByText("edr-test-run")).toBeInTheDocument();
    expect(screen.queryByText("Q1")).not.toBeInTheDocument();
    await waitFor(() => expect(platformApiClient.selectEntryDescentRun).toHaveBeenCalledWith({ scenarioKey: "hosted_reentry", bodyId: "reentry_cubesat", launchProductId: "falcon9_transporter", recoveryPackageId: "synthetic:koonibba_region_demo_v0" }));
    await waitFor(() => expect(platformApiClient.getEntryDescentPage).toHaveBeenCalledWith("reentry_cubesat", "edr-test-run"));
  });

  it("restores only a complete stable-ID URL selection", async () => {
    renderPage("/mission/entry-descent?scenario=hosted_reentry&launch=falcon9_transporter&recovery=synthetic%3Akoonibba_region_demo_v0");

    expect(await screen.findByText("Entry & Descent")).toBeInTheDocument();
    await waitFor(() => expect(platformApiClient.selectEntryDescentRun).toHaveBeenCalledTimes(1));
    expect(platformApiClient.selectEntryDescentRun).toHaveBeenCalledWith(expect.objectContaining({ recoveryPackageId: "synthetic:koonibba_region_demo_v0" }));
  });

  it("reports cold materialisation progress without exposing partial evidence", async () => {
    let completeSelection: ((response: EntryDescentSelectionResponse) => void) | undefined;
    vi.mocked(platformApiClient.selectEntryDescentRun).mockImplementationOnce(() => new Promise((resolve) => {
      completeSelection = resolve;
    }));

    renderPage("/mission/entry-descent?scenario=hosted_reentry&launch=falcon9_transporter&recovery=synthetic%3Akoonibba_region_demo_v0");

    expect(await screen.findByText(/Materialising a coherent Entry & Descent run/)).toBeInTheDocument();
    expect(screen.queryByText("1. Insertion-orbit envelope")).not.toBeInTheDocument();

    await act(async () => {
      completeSelection?.({ context, run_context: runContext, summary_record_id: "mission.entry_descent_v2.runs.edr-test-run.summary.reentry_cubesat", summary_digest: "c".repeat(64), state: "complete", materialization: "materialized_run", elapsed_ms: 1250 });
    });
    expect(await screen.findByText("1. Insertion-orbit envelope")).toBeInTheDocument();
  });

  it("presents the complete decision sequence and rejects underspecified figures", async () => {
    renderPage("/mission/entry-descent?scenario=hosted_reentry&launch=falcon9_transporter&recovery=synthetic%3Akoonibba_region_demo_v0");

    expect(await screen.findByText("Orbit altitude band")).toBeInTheDocument();
    expect(screen.getByText("Epoch / RAAN flexibility")).toBeInTheDocument();
    expect(screen.getByText("Deployment dispersion")).toBeInTheDocument();
    expect(screen.getByText("Initial mass and propellant uncertainty")).toBeInTheDocument();
    expect(screen.getByText("One-week orbital duration")).toBeInTheDocument();
    expect(screen.getByText(/128 of 128 dispersed cases evaluated and classified/)).toBeInTheDocument();
    expect(screen.getByLabelText("Spatial requirement constraint handoff")).toBeInTheDocument();
    expect(screen.getByText("Entry-state execution-accuracy budget")).toBeInTheDocument();
    expect(screen.getByText("Thruster Transient")).toBeInTheDocument();
    expect(await screen.findByText(/not the required RAAN × deployment-epoch robustness atlas/)).toBeInTheDocument();
    expect(screen.queryByText(/does not yet retain the recovery boundary/)).not.toBeInTheDocument();
    expect(screen.getByText("Semi-major × semi-minor")).toBeInTheDocument();
    expect(screen.getByText("γ input half-width")).toBeInTheDocument();
    expect(screen.queryByText(/only a rectangular min\/max envelope/)).not.toBeInTheDocument();

    const casesDrawer = screen.getByText("Inspect dispersed cases").closest("details");
    expect(casesDrawer).not.toBeNull();
    casesDrawer!.open = true;
    fireEvent(casesDrawer!, new Event("toggle", { bubbles: true }));
    const caseButton = await screen.findByRole("button", { name: "Inspect" });
    fireEvent.click(caseButton);
    await waitFor(() => expect(platformApiClient.getEntryDescentCase).toHaveBeenCalledWith("reentry_cubesat", "edr-test-run", "case-001"));
    expect(await screen.findByText("Selected case")).toBeInTheDocument();
    expect(document.querySelector('tr[aria-current="true"]')).toHaveTextContent("case-001");
    expect(await screen.findByText(/q̇ peak 0.900 MW\/m²/)).toBeInTheDocument();
    expect(screen.getByText(/Mach 0.350 · q 420.0 Pa/)).toBeInTheDocument();
    expect(screen.getByText(/drift 1.25 km @ 42.0°/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("Inspect thermal response"));
    await waitFor(() => expect(platformApiClient.getEntryDescentTPS).toHaveBeenCalledWith("reentry_cubesat", "edr-test-run", "case-001"));
  });

  it("presents an upstream Q1 block without requesting unavailable dispersed cases", async () => {
    const blocked = pageResponse();
    blocked.context = { ...blocked.context, run_id: "edr-blocked-run" };
    blocked.run_context = { ...blocked.run_context, run_id: "edr-blocked-run" };
    blocked.figures = blocked.figures.map((figure) => ({
      ...figure,
      run_id: "edr-blocked-run",
    }));
    blocked.entry_landing_response = {
      ...blocked.entry_landing_response,
      state: "blocked",
      attempted_case_count: 0,
      terminal_outcome_counts: {},
      sampled_landing_statistics: null,
      entry_angle_sensitivity: null,
      decision_evidence: null,
      selected_reference_case_id: null,
      blocked_reason: "Q1 has no accepted insertion-orbit envelope.",
    };
    blocked.entry_tps = {
      ...blocked.entry_tps,
      state: "blocked",
      attempted_history_count: 0,
      evaluated_count: 0,
      ineligible_count: 0,
      failed_count: 0,
      governing_case_ids: {},
      required_tps_envelope: null,
      decision_evidence: null,
      blocked_reason: "T5 has no complete dispersed population to supply TPS histories.",
    };
    blocked.propulsion_requirement = {
      ...blocked.propulsion_requirement,
      state: "blocked",
      delta_v: null,
      required_performance: null,
      decision_evidence: null,
      blocked_reason: "Q1 has no accepted insertion-orbit envelope.",
    };
    vi.mocked(platformApiClient.selectEntryDescentRun).mockResolvedValueOnce({
      context: blocked.context,
      run_context: blocked.run_context,
      summary_record_id: "mission.entry_descent_v2.runs.edr-blocked-run.summary.reentry_cubesat",
      summary_digest: "c".repeat(64),
      state: "complete",
      materialization: "materialized_run",
      elapsed_ms: 5,
    });
    vi.mocked(platformApiClient.getEntryDescentPage).mockResolvedValue(blocked);

    renderPage("/mission/entry-descent?scenario=hosted_reentry&launch=falcon9_transporter&recovery=synthetic%3Akoonibba_region_demo_v0");

    expect(await screen.findByText("2. Entry corridor & landing footprint")).toBeInTheDocument();
    expect(screen.getAllByText(/Q1 has no accepted insertion-orbit envelope/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/does not yet retain the recovery boundary/)).not.toBeInTheDocument();
    expect(screen.queryByText(/single heat-flux gradient/)).not.toBeInTheDocument();
    expect(screen.queryByText("Inspect dispersed cases")).not.toBeInTheDocument();
    expect(platformApiClient.getEntryDescentCases).not.toHaveBeenCalled();
    expect(platformApiClient.getEntryDescentCase).not.toHaveBeenCalled();
  });

  it("projects stored Q1 uncertainty and lets a user inspect a selected atlas cell", async () => {
    vi.mocked(platformApiClient.getEntryDescentPage).mockResolvedValue(
      pageResponse(q1DecisionEvidence),
    );
    vi.mocked(platformApiClient.getEntryDescentFigure).mockImplementation(async (href) => {
      const figureId = href.split("/").at(-1) ?? "unknown";
      const data = figureId === "orbit_envelope"
        ? [{ type: "heatmap", name: "Retained screening-sample fraction", x: ["2030-01-01T00:00:00+00:00"], y: [15], z: [[0.5]], customdata: [["q1-atlas-raan-015-epoch-00000"]] }]
        : [];
      return { figure_id: figureId, context, run_context: runContext, dependency_digest: "b".repeat(64), figure: { data, layout: {} }, notes: [] };
    });

    renderPage("/mission/entry-descent?scenario=hosted_reentry&launch=falcon9_transporter&recovery=synthetic%3Akoonibba_region_demo_v0");

    expect(await screen.findByText(/tumble 0.0–5.0 deg\/s/)).toBeInTheDocument();
    expect(screen.getByText(/Wet mass 9.50–10.50 kg/)).toBeInTheDocument();
    expect(screen.getByText(/1 d: 2\/4 viable/)).toBeInTheDocument();
    expect(screen.getByText(/does not model attitude dynamics, mass depletion or finite burn/)).toBeInTheDocument();

    const atlasSelect = screen.getByLabelText("Inspect atlas cell");
    fireEvent.change(atlasSelect, { target: { value: "q1-atlas-raan-015-epoch-00000" } });
    expect(await screen.findByText("Selected atlas cell")).toBeInTheDocument();
    expect(screen.getByText(/Accepted phase arcs/)).toBeInTheDocument();
    expect(screen.getByText(/12.0–36.0 °/)).toBeInTheDocument();
    expect(screen.getAllByText(/No Orbital Access/)).toHaveLength(2);
  });

  it("synchronises a recovery-map touchdown selection with its stored case table and detail", async () => {
    renderPage("/mission/entry-descent?scenario=hosted_reentry&launch=falcon9_transporter&recovery=synthetic%3Akoonibba_region_demo_v0");

    await screen.findByText("2. Entry corridor & landing footprint");
    const recoveryMap = (await waitFor(() => {
      const root = Array.from(document.querySelectorAll('[aria-label="plotly-figure"]')).find((item) =>
        typeof (item as HTMLDivElement & { entryDescentPointClick?: unknown }).entryDescentPointClick === "function",
      ) as (HTMLDivElement & {
        entryDescentPointClick?: (event: { points?: Array<Record<string, unknown>> }) => void;
      }) | undefined;
      expect(root).toBeDefined();
      expect(root?.entryDescentPointClick).toBeTypeOf("function");
      return root;
    }))!;
    act(() => {
      recoveryMap.entryDescentPointClick?.({
        points: [{ customdata: ["case-001", "recovery_polygon", 0] }],
      });
    });

    expect(await screen.findByText("Selected case")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Selected" })).toBeInTheDocument();
    expect(document.querySelector('tr[aria-current="true"]')).toHaveTextContent("case-001");
  });
});
