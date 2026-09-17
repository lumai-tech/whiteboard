import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { beforeEach, vi } from "vitest";

import { platformApiClient } from "../api/client";
import { clearApiResourceCache } from "../hooks/useApiResource";
import type { WorkspaceContext } from "../shell/workspaceContext";
import { expectWorkflowPageContractZones } from "../test/pageContract";
import MissionPage, { recoverySiteForConfiguration } from "./MissionPage";

vi.mock("../api/client", () => ({
  platformApiClient: {
    getRunSummaryV2: vi.fn(async () => ({
      schema_version: "2.0",
      run_metadata: {},
      stack_metadata: {},
      result_count: 12,
      status_counts: {
        valid: 1,
        warning: 1,
        failed: 0,
        not_applicable: 0,
        not_run: 0,
        blocked: 0,
        unsupported: 0,
      },
      warning_count: 0,
      error_count: 0,
      selected_scenario: null,
      available_scenarios: [],
      selected_concept: "Bus + Capsule Return",
    })),
    getResultById: vi.fn(async (id: string) => ({
      id,
      module_id: `${id}.low`,
      status: "valid",
      values: { sample_metric: 42 },
      units: { sample_metric: "dB" },
      warnings: [],
      assumptions: [],
      provenance: {},
      dependencies: [],
    })),
    getTerminalDispositions: vi.fn(async () => ({
      schema_version: "1.0",
      selected_scenario: null,
      bodies: [
        {
          body_id: "bus",
          terminal_node_id: "p_bus_disposal",
          disposition_kind: "passive_decay",
          evidence_version: "1.0",
          status: "warning",
          recovery_zone_ref: null,
          warnings: ["non-localised screening evidence"],
          decay_envelope: {
            evidence_status: "warning",
            duration_lower_yr: null,
            duration_upper_yr: null,
            altitude_profile_km: {},
            latitude_band_limit_deg: 97.6,
            longitude_unconstrained: true,
            crosses_land_and_ocean: true,
            casualty_localised: false,
            model_scope: "per_body_decay_inputs_pending",
            source_result_ids: [],
            warnings: ["per-body inputs pending"],
          },
        },
        {
          body_id: "capsule",
          terminal_node_id: "p_capsule_recovery",
          disposition_kind: "controlled_recovery",
          evidence_version: "1.0",
          status: "valid",
          recovery_zone_ref: "mission.recovery_zone",
          warnings: [],
          decay_envelope: null,
        },
      ],
    })),
    getMissionOrbitAccess: vi.fn(async () => {
      throw new Error("API 404: P2 orbit-access evidence is not available");
    }),
    getMissionBurnExecution: vi.fn(async () => {
      throw new Error("API 404: P3 burn-execution evidence is not available");
    }),
    getMissionStateVectorTargeting: vi.fn(async () => {
      throw new Error("API 404: F1 state-vector-targeting evidence is not available");
    }),
    getMissionControlAllocation: vi.fn(async () => {
      throw new Error("API 404: F1-R control-allocation evidence is not available");
    }),
    getMissionInsertionAcceptance: vi.fn(async () => {
      throw new Error("API 404: Q1 insertion-acceptance evidence is not available");
    }),
    getMissionSyntheticTargetingCampaign: vi.fn(async () => {
      throw new Error("API 404: Recovery-targeting campaign evidence is unavailable");
    }),
    getMissionSyntheticTargetingCampaignPlot: vi.fn(async () => {
      throw new Error("API 404: Recovery-targeting campaign evidence is unavailable");
    }),
    getMissionSyntheticTargetingCampaignRaw: vi.fn(async () => {
      throw new Error("API 404: Recovery-targeting campaign evidence is unavailable");
    }),
    getMissionGeographicEntry: vi.fn(async () => {
      throw new Error("API 404: P4 geographic-entry evidence is not available");
    }),
    getMissionGeographicDescent: vi.fn(async () => {
      throw new Error("API 404: P5 geographic-descent evidence is not available");
    }),
    getMissionCoupledDispersion: vi.fn(async () => {
      throw new Error("API 404: P6 coupled-dispersion evidence is not available");
    }),
    getMissionFiniteBurnAccessPlot: vi.fn(async () => ({
      plot_id: "mission.finite_burn_access",
      concept: "Hosted_IOD",
      mode: "architecture_envelope_screening",
      figure: { data: [], layout: {} },
      notes: ["P3 stored finite-burn EIP cases."],
    })),
    getMissionInsertionAcceptancePlot: vi.fn(async () => ({
      plot_id: "mission.insertion_acceptance",
      concept: "Hosted_IOD",
      mode: "architecture_envelope_screening",
      figure: { data: [], layout: {} },
      notes: ["P3 sourced launch-envelope cases."],
    })),
    getMissionGeographicEntryPlot: vi.fn(async () => ({
      plot_id: "mission.geographic_entry",
      concept: "Hosted Demonstrator Return",
      mode: "architecture_envelope_screening",
      figure: { data: [], layout: {} },
      notes: ["P4 stored geographic zero-lift entry trace."],
    })),
    getMissionGeographicDescentPlot: vi.fn(async () => ({
      plot_id: "mission.geographic_descent",
      concept: "Hosted Demonstrator Return",
      mode: "architecture_envelope_screening",
      figure: { data: [], layout: {} },
      // The absence note is server-derived, like the annotation on the figure.
      notes: [
        "55 stored P5 touchdown locations on WGS-84.",
        "No recovery polygon is drawn: open:koonibba_region_australia is declared OPEN.",
      ],
    })),
    getMissionCoupledDispersionPlot: vi.fn(async () => ({
      plot_id: "mission.coupled_dispersion",
      concept: "Hosted Demonstrator Return",
      mode: "architecture_envelope_screening",
      figure: { data: [], layout: {} },
      notes: ["128 stored P6 footprint offsets, each measured from its own parent's nominal."],
    })),
    getMissionClosureEvidence: vi.fn(async () => ({
      schema_version: "1.0",
      evidence_authority: "legacy_adapter" as const,
      legacy_adapter_id: "mission_closure_v1",
      selected_scenario: null,
      controlled_return: null,
      uq_mode: "distribution",
      selected_architecture: "hosted_cubelab_iod",
      selected_concept: "Hosted_IOD",
      principal_question:
        "Can the selected mission reach a defensible EIP and operational closure with the available de-orbit authority?",
      verdict: "OPEN",
      confidence: "medium",
      critical_blocker: "EIP confidence",
      driver_rows: [
        {
          key: "deorbit_authority",
          label: "De-orbit authority",
          status: "warning",
          value: "152.5 m/s, 0.400 kg",
          detail: "Execution authority and burn budget for disposal trajectory.",
          evidence: "mission.deorbit_disposal",
          owner: "Mission analysis lead",
          due_date: "Before mission closure review",
          action_to_close: "Close burn authority and ownership evidence.",
        },
      ],
      open_items: [
        {
          key: "eip_confidence",
          label: "EIP confidence",
          status: "warning",
          value: "range-backed",
          detail: "Trajectory artifact readiness for EIP confidence statement.",
          evidence: "plots/mission/trajectory-story",
          owner: "Mission analysis lead",
          due_date: "Before safety handoff",
          action_to_close: "Promote to distribution-backed evidence.",
        },
      ],
      assumptions: [
        {
          key: "solar_decay_bracket",
          assumption: "Solar/atmospheric conditions bound natural-decay timeline.",
          value: "36.4–140.7 yr",
          source: "mission.orbital_lifetime",
        },
      ],
      selected_scenario_assumptions: [
        {
          key: "selected_launch_vehicle",
          assumption: "Launch vehicle selection used for mission geometry assumptions.",
          value: "Falcon 9 Transporter",
          source: "run_metadata.selected_launch_vehicle",
        },
      ],
      orbit_access: {
        launch_vehicle: "Falcon 9 Transporter",
        launch_provider: "Rocket Lab",
        launch_schedule: "TBD",
        launch_rideshare: true,
        selected_launch_nominal_inclination_deg: 97.5,
        selected_launch_nominal_altitude_km: 525,
        selected_platform_vendor: "EnduroSat",
        selected_platform_model: "8U Platform + IFM Nano",
        selected_platform_form_factor: "8U",
        selected_platform_orbit_alt_km: 550,
        selected_platform_available_payload_volume_u: 4,
        selected_platform_max_prop_kg: 0.22,
        selected_platform_isp_s: 3000,
        selected_platform_thrust_n: 0.35,
        selected_platform_burn_power_w: 40,
        selected_platform_avg_power_w: 30,
        payload_volume_required_u: 2,
        payload_mass_required_kg: 2,
        notes: ["Volume fit: 4.0U >= 2.0U requirement."],
      },
      separation_handover: null,
      integrated_reuse_screening: null,
      recovery_targeting: {
        status: "warning",
        result_id: "mission.recovery_targeting",
        zone_id: "azores_maritime_recovery_zone",
        zone_label: "Azores Maritime Recovery Zone",
        zone_maturity: "provisional_screening",
        zone_authority: "Portuguese coordination required",
        zone_source_refs: [],
        zone_boundary: [],
        zone_radius_km: 30,
        coastal_keepout_km: 25,
        selected_launch_vehicle: "Falcon 9 Transporter",
        selected_launch_provider: "SpaceX",
        selected_orbit_altitude_km: 525,
        selected_orbit_inclination_deg: 97.5,
        plane_access: true,
        plane_access_margin_deg: 46.15,
        orbit_period_min: 95.2,
        nominal_opportunities_per_day: 2,
        nominal_opportunity_spacing_hr: 12,
        launch_state_complete: false,
        missing_launch_state_fields: ["RAAN", "epoch", "argument_of_latitude"],
        launch_raan_deg: null,
        launch_epoch_utc: null,
        launch_argument_of_latitude_deg: null,
        burn_lat_deg: 58.2,
        burn_lon_deg: -20.1,
        eip_lat_deg: 45.1,
        eip_lon_deg: -22.4,
        recovery_lat_deg: 36.35,
        recovery_lon_deg: -24.65,
        entry_downrange_km: 1050,
        containment_probability: 0.1833333333,
        containment_threshold: 0.95,
        containment_pass: true,
        retained_landing_samples: 180,
        confidence_sigma: 2,
        ellipse_major_radius_km: 4.2,
        ellipse_minor_radius_km: 0.8,
        delta_v_margin_ms: 24,
        propulsion_margin_pass: true,
        guidance_dispersion_qualified: false,
        targeting_closed: false,
        warnings: ["Provider state vector remains open."],
      },
      visibility_handoff_result_id: "mission.visibility_contact_windows",
      safety_handoff_result_id: "regulatory.debris_lifetime",
    })),
    getConops: vi.fn(async () => ({
      schema_version: "2.0",
      selected_scenario: null,
      uq_mode: "distribution",
      selected_concept: "Hosted_IOD",
      selected_launch_vehicle: null,
      selected_host_platform_key: "bartolomeo",
      analysis_stack: {
        name: "default",
        uq_mode_default: "distribution",
        entry_tps_fidelity: null,
        thermal_fidelity: null,
        selected_tps_material: null,
        module_methods: {},
      },
      phases: [
        {
          phase_id: "orbit",
          label: "Orbit",
          sequence_index: 0,
          phase_type: "operations",
          start_day: 0,
          end_day: 60,
          duration_days: 60,
          duration_lower_days: null,
          duration_upper_days: null,
          timing_basis: "actual",
          owner: "payload_ops",
          host_role: "Provide thermal, power, and comms windows",
          payload_role: "Biology operations and data collection",
          entry_condition: "Payload commissioning complete",
          exit_condition: "De-orbit preparation start",
          linked_mode_ids: [],
          interface_focus: ["link", "data"],
          source: "MISSION.yaml mission_phases",
          duration_basis: "Mission phase declaration",
          source_evidence_ids: ["system.science_return"],
          power_mode_id: null,
          power_average_w: null,
          power_peak_w: null,
          power_demand_w: null,
          power_available_w: null,
          power_margin_w: null,
          data_generated_mb: null,
          downlink_capacity_mb: null,
          data_margin_mb: null,
          recurring_activity: false,
        },
      ],
      modes: [],
      trace_links: [],
      interface_rows: [],
      timeline: [],
      visibility_readiness: {
        schema_version: "1.0",
        run_context: null,
        operational_verdict: "OPEN",
        geometry_verdict: "CONTACT_AVAILABLE",
        geometry_status: "valid",
        confidence: "low",
        critical_blocker:
          "Source a positive contact_windows_per_day value in system.science_return.",
        geometry_result_id: "mission.visibility_contact_windows",
        geometry_station_count: 1,
        geometry_station_ids: ["Svalbard"],
        geometry_sample_basis: "analysis_sample",
        geometry_station_rows: [
          {
            station_id: "Svalbard",
            sample_contact_minutes: 12.0,
            sample_window_count: 4,
            max_elevation_deg: 40.0,
          },
        ],
        best_sample_contact_minutes: 12.0,
        stations_with_contact_count: 1,
        window_population_count: 4,
        window_population_source:
          "mission.visibility_contact_windows.station_summaries[*].window_count",
        operational_period_days: null,
        operational_period_source: null,
        time_basis: "not_available",
        contact_windows_per_day: null,
        contact_minutes_per_window: null,
        contact_minutes_per_window_source: null,
        contact_minutes_per_day: null,
        contact_minutes_per_day_source: null,
        cadence_source: null,
        required_conops_phase_ids: ["orbit"],
        commandability_coverage: "OPEN",
        commandability_phase_ids: [],
        payload_comms_coverage: "OPEN",
        payload_comms_phase_ids: [],
        link_result_id: "system.comms_link_margin",
        link_status: "valid",
        link_margin_db: 3.2,
        science_return_result_id: "system.science_return",
        data_return_result_id: "system.science_return",
        data_return_status: "warning",
        data_return_verdict: "OPEN",
        source_result_ids: [
          "mission.visibility_contact_windows",
          "system.science_return",
          "system.comms_link_margin",
        ],
        assumptions: [],
        limitations: [],
        missing_inputs: ["system.science_return.contact_windows_per_day"],
        open_actions: [
          "Source a positive contact_windows_per_day value in system.science_return.",
        ],
      },
      open_actions: [],
      data_quality_notes: [],
    })),
    getMissionGroundtrackPlot: vi.fn(async () => ({
      schema_version: "1.0",
      plot_id: "mission.groundtrack",
      concept: "Hosted_IOD",
      mode: "nom",
      figure: { data: [], layout: {} },
      notes: [],
    })),
    getMissionOrbitAccessPlot: vi.fn(async () => ({
      schema_version: "1.0",
      plot_id: "mission.orbit_access",
      concept: "Hosted Demonstrator Return",
      mode: "architecture_envelope_screening",
      figure: { data: [], layout: {} },
      notes: ["P2 stored orbital-access screening."],
    })),
    getMissionTrajectoryStoryPlot: vi.fn(async () => ({
      schema_version: "1.0",
      plot_id: "mission.trajectory_story",
      concept: "Hosted_IOD",
      mode: "distribution",
      figure: { data: [], layout: {} },
      notes: [],
    })),
    getMissionEntryProfilePlot: vi.fn(async () => ({
      schema_version: "1.0",
      plot_id: "mission.entry_profile",
      concept: "Hosted_IOD",
      mode: "distribution",
      figure: { data: [], layout: {} },
      notes: [
        "Interpretation note: for negative entry FPA values, a steeper trajectory is more negative; a shallower trajectory is closer to zero.",
      ],
    })),
    getSafetyReentryEvidence: vi.fn(async () => ({
      schema_version: "1.0",
      selected_architecture: "hosted_cubelab_iod",
      selected_concept: "Hosted_IOD",
      selected_launch_vehicle: "Falcon 9 Transporter",
      selected_host_platform_key: "endurosat_8u_ifm",
      mission_handoff_result_id: "mission.entry_corridor",
      dispersion_result_id: "safety.reentry_dispersion",
      eip_source_result_ids: [
        "mission.deorbit_disposal",
        "mission.entry_corridor",
        "safety.reentry_dispersion",
      ],
      eip_definition:
        "Entry Interface Point is the Earth-relative state at 120 km altitude used to seed landing dispersion.",
      eip_confidence_basis:
        "Landing confidence basis uses a 2.0 sigma ellipse derived from safety.reentry_dispersion.",
      eip_sigma_level: 2.0,
      entry_interface_altitude_km: 120.0,
      eip_lat_deg: 54.64,
      eip_lon_deg: -20.17,
      nominal_fpa_deg: -1.8,
      nominal_velocity_ms: 7836,
      ballistic_coefficient_kg_m2: 32.1,
      entry_mass_kg: 1.4,
      drag_coefficient_cd: 1.6,
      reference_diameter_m: 0.2,
      recovery_lat_deg: 38.0,
      recovery_lon_deg: -25.0,
      entry_downrange_km: 2001.4,
      recovery_distance_km: 1900.0,
      sigma_lat_m: 320.0,
      sigma_lon_m: 280.0,
      ellipse_major_axis_m: 1280.0,
      ellipse_minor_axis_m: 1120.0,
      ellipse_area_km2: 1.1,
      sample_count: 220,
      feasible_count: 210,
      expected_casualty_ec: 5.0e-6,
      expected_casualty_threshold: 1.0e-4,
      expected_casualty_margin: 9.5e-5,
      population_zone: "Open ocean",
      population_density_per_km2: 0.01,
      estimated_population_in_ellipse: 0,
      population_zones: [],
      notes: [],
    })),
    getEntryTPSEvidence: vi.fn(async () => ({
      schema_version: "1.0",
      selected_architecture: "hosted_cubelab_iod",
      selected_concept: "Hosted_IOD",
      fidelity_method: "dec_braun_decomposing",
      fidelity_rung: "L2",
      fidelity_label: "Dec/Braun decomposing",
      selected_material: "HARLEM",
      selected_trajectory_driver: "hf_sizing",
      peak_heat_flux_w_m2: 1.6e6,
      total_heat_load_j_m2: 3.2e8,
      reference_diameter_m: 0.2,
      payload_temperature_limit_k: 310,
      payload_temperature_limit_pass: false,
      wall_temperature_time_s: [0, 5, 10],
      wall_temperature_surface_k: [300, 500, 450],
      wall_temperature_backface_k: [295, 320, 340],
      wall_temperature_sample_count: 3,
      wall_temperature_time_span_s: 10,
      peak_surface_temperature_k: 500,
      peak_surface_temperature_time_s: 5,
      peak_backface_temperature_k: 340,
      peak_backface_temperature_time_s: 10,
      surface_temperature_rise_k: 200,
      backface_temperature_rise_k: 45,
      surface_balance_converged: true,
      max_surface_balance_residual_k: 0.31,
      max_surface_balance_iterations: 6,
      in_depth_sensor_depths_m: [0, 0.001, 0.002],
      in_depth_temperature_profiles_k: [
        [300, 450, 420],
        [292, 352, 361],
        [286, 323, 342],
      ],
      in_depth_sensor_count: 3,
      in_depth_profile_sample_count: 3,
      in_depth_max_depth_m: 0.002,
      in_depth_peak_temperature_k: 450,
      in_depth_peak_temperature_time_s: 5,
      in_depth_peak_temperature_depth_m: 0,
      in_depth_char_fraction_profiles: [
        [0.1, 0.35, 0.9],
        [0.05, 0.2, 0.4],
        [0.0, 0.05, 0.1],
      ],
      in_depth_char_final_profile: [0.9, 0.4, 0.1],
      in_depth_char_profile_available: true,
      in_depth_char_peak_fraction: 0.9,
      in_depth_char_peak_depth_m: 0,
      thermal_depth_basis: "Sensor depths reference surviving insulation thickness.",
      warnings: [],
      candidates: [
        {
          material: "HARLEM",
          source: "catalogue",
          density_kg_m3: 270,
          h_abl_j_kg: 4.17e8,
          k_w_mk: 0.3,
          min_gauge_m: 0.002,
          recommended_thickness_mm: 2.4,
          estimated_mass_kg: 0.2,
          state: "evidence",
          note: null,
        },
      ],
    })),
    getSystemPhysicalEvidence: vi.fn(async () => ({
      schema_version: "1.0",
      selected_architecture: "hosted_cubelab_iod",
      selected_concept: "Hosted_IOD",
      mass_budget: null,
      power_budget: null,
      pointing_budget: null,
      comms_link_margin: null,
      deorbit_disposal: null,
      pbs_rows: [],
      thermal_modes: [],
      comms_payload_ops: [
        {
          phase: "OnOrbit payload ops",
          payload_mode: "Science",
          thermal_state: "Controlled",
          link_path: "Payload -> OBC -> S-band",
          data_rate_kbps: 512,
          contact_windows_per_day: 6,
          link_margin_db: 3.2,
          owner: "Comms lead",
          constraint: "Station geometry",
        },
      ],
      payload_temp_target_c: 37,
      payload_temp_tolerance_c: 2,
      open_actions: [],
    })),
  },
}));

const controlledWorkspace: WorkspaceContext = {
  scenario: "Hosted Demonstrator Return",
  scenarioSlug: "hosted_reentry",
  scenarioConfiguration: "controlled_land_recovery",
  scenarioParameterControls: [],
  uqMode: "Distribution",
  refreshToken: 0,
  launchVehicle: "",
  hostPlatformKey: "",
  propulsionSystemKey: "",
  requirementEnvelope: "",
  requirementEnvelopeOptions: [],
  thermalFidelity: "asserted_profile",
  thermalFidelityOptions: [],
  tpsMaterial: "",
  entryTpsFidelity: "engineering_correlation",
  applyScenarioSelection: async () => false,
  applyPropulsionSystem: async () => false,
  applyScenarioConfiguration: async () => false,
  inspectorItem: null,
  setInspectorItem: () => {},
};

// `useApiResource` caches by a key containing `refreshToken`, and that cache is
// module-scoped, so it survives between tests in this file. A test that needs a
// different response for the same endpoint must therefore render under its own
// token, or it silently asserts against the previous test's cached data.
function renderControlledMission(workspace: WorkspaceContext = controlledWorkspace): void {
  render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route element={<Outlet context={workspace} />}>
          <Route path="/" element={<MissionPage view="entry-descent" />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe("MissionPage", () => {
  beforeEach(() => {
    clearApiResourceCache();
    vi.clearAllMocks();
  });

  it("maps every reviewed synthetic recovery package to its campaign site", () => {
    expect(recoverySiteForConfiguration("controlled_recovery_koonibba_synthetic")).toBe(
      "synthetic:koonibba_region_demo_v0",
    );
    expect(recoverySiteForConfiguration("controlled_recovery_koonibba_targeting_synthetic")).toBe(
      "synthetic:koonibba_region_demo_v0",
    );
    expect(recoverySiteForConfiguration("controlled_recovery_azores_synthetic")).toBe(
      "synthetic:azores_region_demo_v0",
    );
    expect(recoverySiteForConfiguration("controlled_recovery_azores_targeting_synthetic")).toBe(
      "synthetic:azores_region_demo_v0",
    );
    expect(recoverySiteForConfiguration("controlled_land_recovery")).toBeUndefined();
  });

  it("explains when selected recovery-zone campaign evidence is not configured", async () => {
    vi.mocked(platformApiClient.getMissionOrbitAccess).mockResolvedValueOnce({
      result_id: "mission.orbit_access.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      mode: "architecture_envelope_screening",
      model_version: "oed-p2-two-body-v3",
      attempted_candidate_count: 1,
      reachable_opportunity_count: 1,
      geometrically_reachable_opportunity_count: 1,
      rejected_opportunity_count: 0,
      opportunities: [],
      limitations: [],
      warnings: [],
      input_sha256: "orbit-access-test",
    });
    vi.mocked(platformApiClient.getMissionGeographicEntry).mockResolvedValueOnce({
      result_id: "mission.entry_descent.reentry_cubesat",
      entry_interface_result_id: "mission.entry_interface.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      mode: "architecture_envelope_screening",
      model_version: "oed-p4-geographic-entry-v2",
      reference_frame: "WGS84_EARTH_FIXED",
      attempted_sample_count: 0,
      surface_intercept_count: 0,
      skip_out_count: 0,
      duration_limit_exceeded_count: 0,
      stability_rejection_count: 0,
      solver_failure_count: 0,
      representative_lineage_id: null,
      vehicle_maturity: "declared_screening",
      vehicle_source: "test",
      atmosphere_model: "exponential",
      environment_maturity: "declared_screening",
      environment_source: "test",
      eip_corridor_intercept_comparison: null,
      samples: [],
      limitations: [],
      warnings: [],
      input_sha256: "geographic-entry-test",
      frame_transform: null,
      longitudinal_comparison: null,
    });
    renderControlledMission({
      ...controlledWorkspace,
      scenarioConfiguration: "controlled_recovery_azores_targeting_synthetic",
      refreshToken: 903,
    });

    expect(await screen.findByText("Campaign evidence is unavailable.")).toBeInTheDocument();
    expect(
      screen.getByText(/the selected recovery zone is valid, but its bundled recovery-targeting evidence could not be loaded/),
    ).toBeInTheDocument();
    expect(screen.getByText(/API 404: Recovery-targeting campaign evidence is unavailable/)).toBeInTheDocument();
    expect(screen.queryByText(/select a reviewed synthetic recovery-site package/i)).not.toBeInTheDocument();
  });

  it("renders mission closure workflow page contract", async () => {
    render(<MissionPage view="mission-closure" />);

    expect(await screen.findByText("Mission Closure")).toBeInTheDocument();
    expect(screen.getByText(/Legacy mission projection/)).toHaveTextContent(
      "mission_closure_v1",
    );
    expect(
      screen.getByText("PRIMARY EVIDENCE: AZORES RECOVERY TARGETING"),
    ).toBeInTheDocument();
    expect(screen.getByText("Azores Maritime Recovery Zone")).toBeInTheDocument();
    expect(screen.getByText("Targeting Closure Ledger")).toBeInTheDocument();
    expect(screen.getByText("Terminal disposition")).toBeInTheDocument();
    expect(screen.getByText("passive decay")).toBeInTheDocument();
    expect(screen.getByText("controlled recovery")).toBeInTheDocument();
    expect(screen.getByText("Per-body inputs pending")).toBeInTheDocument();
    expect(screen.getByText("±97.6°; all longitudes")).toBeInTheDocument();
    expect(screen.getByText("18.3% inside zone")).toBeInTheDocument();
    expect(
      screen.getByText("Supporting Evidence: Orbit Access & Interface Constraints"),
    ).toBeInTheDocument();
    expect(screen.getByText("De-orbit burn")).toBeInTheDocument();
    expect(screen.getByText("Mission Open Items")).toBeInTheDocument();
    expectWorkflowPageContractZones();
  });

  it("renders native controlled-return evidence without requesting the legacy trajectory story", async () => {
    const closureMock = vi.mocked(platformApiClient.getMissionClosureEvidence);
    const baseline = await closureMock();
    closureMock.mockResolvedValue({
      ...baseline,
      schema_version: "2.0",
      evidence_authority: "native",
      legacy_adapter_id: null,
      recovery_targeting: null,
      safety_handoff_result_id: "safety.landing_containment.reentry_cubesat",
      controlled_return: {
        schema_version: "1.0",
        authority: "native",
        run_context: {
          kind: "active_workspace",
          run_id: "wsr-mission-native",
          scenario_key: "hosted_reentry",
          scenario_configuration: "controlled_land_recovery",
          body_id: null,
          parent_run_id: null,
          selection_digest: "a".repeat(64),
          dependency_digests: ["b".repeat(64)],
        },
        body_id: "reentry_cubesat",
        terminal_disposition_result_id:
          "mission.terminal_disposition.reentry_cubesat.p_cubesat_recovery",
        recovery_zone_ref: "open:koonibba_region_australia",
        evidence: [
          {
            logical_output_id: "mission.coupled_dispersion",
            record_ids: ["mission.coupled_dispersion.reentry_cubesat"],
            statuses: ["warning"],
          },
        ],
        populations: {
          entry_descent_lineage_count: 55,
          coupled_parent_lineage_count: 55,
          coupled_sample_count: 128,
        },
        recovery: {
          area_id: "open:koonibba_region_australia",
          geometry_status: "open",
          authority: null,
          containment_status: "blocked_recovery_geometry_open",
          confidence_level: 0.95,
        },
        group_digest: "c".repeat(64),
        limitations: [
          "Architecture screening only.",
          "Provider state evidence remains pending.",
          "Recovery authority remains pending.",
        ],
      },
    });

    const { unmount } = render(<MissionPage view="mission-closure" />);

    expect(
      await screen.findByText("PRIMARY EVIDENCE: ACTIVE BODY-SCOPED RETURN CHAIN"),
    ).toBeInTheDocument();
    expect(screen.getByText(/wsr-mission-native \/ reentry_cubesat/)).toBeInTheDocument();
    expect(screen.getByText("55")).toBeInTheDocument();
    expect(screen.getByText("128")).toBeInTheDocument();
    expect(screen.getByText("Architecture screening only.")).toBeInTheDocument();
    expect(
      screen.getByText("2 additional method limitations are retained in the source records."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Provider state evidence remains pending.")).not.toBeInTheDocument();
    expect(screen.queryByText("Mission Trajectory Story")).not.toBeInTheDocument();
    expect(platformApiClient.getMissionTrajectoryStoryPlot).not.toHaveBeenCalled();
    expect(platformApiClient.getMissionGroundtrackPlot).not.toHaveBeenCalled();
    expect(platformApiClient.getMissionEntryProfilePlot).not.toHaveBeenCalled();
    expect(platformApiClient.getMissionStateVectorTargeting).not.toHaveBeenCalled();
    expect(platformApiClient.getMissionControlAllocation).not.toHaveBeenCalled();
    const requestedResultIds = vi.mocked(platformApiClient.getResultById).mock.calls.map(
      ([resultId]) => resultId,
    );
    for (const legacyResultId of [
      "mission.deorbit_disposal",
      "mission.entry_trajectory",
      "mission.entry_corridor",
      "mission.orbital_lifetime",
      "regulatory.debris_lifetime",
    ]) {
      expect(requestedResultIds).not.toContain(legacyResultId);
    }

    unmount();
    render(<MissionPage view="visibility" />);
    expect(await screen.findByText("Visibility & Contact")).toBeInTheDocument();
    expect(
      screen.getByText(/legacy ground-track plot is excluded from the native body-scoped/i),
    ).toBeInTheDocument();
    expect(platformApiClient.getMissionGroundtrackPlot).not.toHaveBeenCalled();
    closureMock.mockResolvedValue(baseline);
  });

  it("renders mission visibility workflow page contract", async () => {
    render(<MissionPage view="visibility" />);

    expect(await screen.findByText("Visibility & Contact")).toBeInTheDocument();
    expect(
      screen.getByText("PRIMARY EVIDENCE: CONOPS PAYLOAD + COMMS TIMELINE"),
    ).toBeInTheDocument();
    expect(screen.getByText("Contact Cadence")).toBeInTheDocument();
    expect(screen.getByText("NOT DERIVED")).toBeInTheDocument();
    expect(screen.queryByText("Passes / Day")).not.toBeInTheDocument();
    expect(screen.getByText("Best Geometry-Sample Contact")).toBeInTheDocument();
    expect(screen.getByText("12.0 min/sample")).toBeInTheDocument();
    expect(screen.getByText("WINDOWS IN SAMPLE")).toBeInTheDocument();
    expect(screen.queryByText("Best Daily Contact")).not.toBeInTheDocument();
    expect(screen.queryByText("GEOMETRIC WINDOWS / DAY")).not.toBeInTheDocument();
    expect(screen.queryByText(/Geometric windows\/day/)).not.toBeInTheDocument();
    expect(screen.getByText("Orbit")).toBeInTheDocument();
    expect(
      screen.getAllByText(
        "Source a positive contact_windows_per_day value in system.science_return.",
      ).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText("Ground Track Dispersion")).toBeInTheDocument();
    expectWorkflowPageContractZones();
  });

  it("shows daily visibility quantities only with the explicit backend time basis", async () => {
    const base = await vi.mocked(platformApiClient.getConops)();
    vi.mocked(platformApiClient.getConops).mockResolvedValueOnce({
      ...base,
      visibility_readiness: {
        ...base.visibility_readiness,
        time_basis: "explicit_daily",
        contact_windows_per_day: 4.0,
        contact_minutes_per_window: 10.0,
        contact_minutes_per_day: 40.0,
        cadence_source: "system.science_return.contact_windows_per_day",
      },
    });

    render(<MissionPage view="visibility" />);

    expect(await screen.findByText("Passes / Day")).toBeInTheDocument();
    expect(screen.getByText("4.0 windows/day")).toBeInTheDocument();
    expect(screen.getByText("40.0 min/day · 10.0 min/window")).toBeInTheDocument();
    expect(screen.getByText("WINDOWS IN SAMPLE")).toBeInTheDocument();
  });

  it("renders mission entry workflow page contract", async () => {
    render(<MissionPage view="entry-descent" />);

    expect(await screen.findByText("Entry & Descent Detail")).toBeInTheDocument();
    expect(
      screen.getByText("PRIMARY EVIDENCE: ENTRY ENVIRONMENT + MATERIAL RESPONSE"),
    ).toBeInTheDocument();
    expect(screen.getByText("Entry Technical Evidence Views")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Trajectory" })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "In-depth Material Response" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Interpretation note: for negative entry FPA values, a steeper trajectory is more negative;/,
      ),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Wall Temperature" }));
    expect(await screen.findByText("Transient Coverage")).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "In-depth Material Response" }),
    );
    expect(await screen.findByText("In-depth Sensors")).toBeInTheDocument();
    expect(await screen.findByText("Thermal Depth Basis")).toBeInTheDocument();
    expectWorkflowPageContractZones();
  });

  it("renders the decision-led controlled-return evidence view", async () => {
    vi.mocked(platformApiClient.getMissionOrbitAccess).mockResolvedValueOnce({
      result_id: "mission.orbit_access.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      mode: "architecture_envelope_screening",
      model_version: "oed-p2-two-body-v3",
      attempted_candidate_count: 3,
      reachable_opportunity_count: 1,
      geometrically_reachable_opportunity_count: 2,
      rejected_opportunity_count: 2,
      opportunities: [
        {
          candidate_index: 0,
          burn_epoch_utc: "2030-01-01T00:00:00Z",
          status: "reachable",
          rejection_reason: null,
          eip_epoch_utc: "2030-01-01T00:15:00Z",
          eip_reference_frame: "ITRF",
          eip_latitude_deg: -30.1,
          eip_longitude_deg: 132.5,
          applied_retrograde_delta_v_m_s: 132.0,
          osculating_perigee_altitude_m: 40_000.0,
          geometrically_reachable: true,
          entry_committed: true,
        },
      ],
      limitations: ["Two-body impulsive screen; no atmospheric or landing model."],
      warnings: ["Architecture-envelope screening only."],
      input_sha256: "abc123",
    });
    vi.mocked(platformApiClient.getMissionBurnExecution).mockResolvedValueOnce({
      result_id: "mission.burn_execution.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      mode: "architecture_envelope_screening",
      model_version: "oed-p3-finite-burn-v2",
      attempted_candidate_count: 18,
      reachable_opportunity_count: 6,
      rejected_opportunity_count: 12,
      eligible_opportunity_count: 18,
      corridor_eligible_opportunity_count: 12,
      physical_terminal_opportunity_count: 0,
      numerical_failure_opportunity_count: 0,
      commanded_delta_v_m_s: 120,
      delta_v_error_cases_m_s: [-5, 0, 5],
      burn_duration_fraction_cases: [0.8, 1],
      programme_contingency_delta_v_m_s: 12,
      programme_contingency_rationale: "P3 screening reserve; excluded from physical burn dynamics.",
      execution_cases: [
        {
          case_id: "nominal",
          maturity: "declared_screening",
          source: "test case",
          thrust_scale: 1,
          specific_impulse_scale: 1,
          pointing_offset_deg: 0,
          ignition_delay_s: 0,
          minimum_burn_duration_s: 0,
          pre_burn_position_offset_rtn_m: [0, 0, 0],
          pre_burn_velocity_offset_rtn_m_s: [0, 0, 0],
        },
      ],
      opportunity_summary: [
        {
          injection_case_id: "nominal",
          execution_case_id: "minimum_impulse_floor",
          status: "burn_infeasible",
          rejection_reason: "minimum_impulse_not_met",
          count: 870,
          share_of_attempted: 0.0833,
        },
      ],
      reachable_opportunities: [
        {
          lineage_id: "nominal:execution=nominal:dv_error=0:epoch=0",
          injection_case_id: "nominal",
          execution_case_id: "nominal",
          delta_v_error_m_s: 0,
          burn_duration_fraction: 1,
          candidate_index: 0,
          burn_epoch_utc: "2030-01-01T00:00:00Z",
          ignition_epoch_utc: "2030-01-01T00:00:00Z",
          status: "reachable",
          rejection_reason: null,
          burn_duration_s: 61.2,
          propellant_consumed_kg: 0.54,
          delivered_delta_v_m_s: 120,
          ideal_delta_v_m_s: 120,
          integrated_delta_v_m_s: 119.8,
          gravity_steering_loss_m_s: 0.2,
          eip_latitude_deg: -30.1,
          eip_longitude_deg: 132.5,
        },
      ],
      limitations: ["Finite-burn screening only."],
      warnings: ["Architecture-envelope screening only."],
      input_sha256: "burn123",
    });
    vi.mocked(platformApiClient.getMissionInsertionAcceptance).mockResolvedValueOnce({
      result_id: "mission.insertion_acceptance.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      recovery_site_id: "synthetic:azores_region_demo_v0",
      model_version: "oed-p3-insertion-acceptance-v1",
      launch_envelope: {
        vehicle_tag: "falcon9_bandwagon",
        vehicle_name: "Falcon 9 Bandwagon (mid-inclination rideshare)",
        catalogue_source: "data/catalogue/launch/falcon9_bandwagon.yaml",
        inclination_min_deg: 45,
        inclination_nominal_deg: 45,
        inclination_max_deg: 45,
        altitude_min_km: 450,
        altitude_nominal_km: 500,
        altitude_max_km: 550,
      },
      cells: [],
      reachable_cell_count: 3,
      whole_envelope_disqualified: false,
      limitations: ["P2/P3-only insertion-envelope screen."],
      warnings: ["Architecture-envelope screening only."],
      input_sha256: "acceptance123",
    });
    vi.mocked(platformApiClient.getMissionInsertionAcceptancePlot).mockResolvedValueOnce({
      schema_version: "1.0",
      plot_id: "mission.insertion_acceptance",
      concept: "Hosted Demonstrator Return",
      mode: "architecture_envelope_screening",
      figure: { data: [], layout: {} },
      notes: [
        "Falcon 9 Bandwagon · synthetic:azores_region_demo_v0: 3 of 9 grid points has sampled P3 access.",
        "NOT DERIVED · finer grid · future",
      ],
    });
    vi.mocked(platformApiClient.getMissionGeographicEntry).mockResolvedValueOnce({
      result_id: "mission.entry_descent.reentry_cubesat",
      entry_interface_result_id: "mission.entry_interface.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      mode: "architecture_envelope_screening",
      model_version: "oed-p4-geographic-entry-v2",
      reference_frame: "WGS84_EARTH_FIXED",
      attempted_sample_count: 1,
      surface_intercept_count: 1,
      skip_out_count: 0,
      duration_limit_exceeded_count: 0,
      stability_rejection_count: 0,
      solver_failure_count: 0,
      representative_lineage_id: "nominal:execution=nominal:dv_error=0:epoch=0",
      vehicle_maturity: "declared_screening",
      vehicle_source: "P4 declared CubeSat architecture-envelope entry model",
      atmosphere_model: "exponential",
      environment_maturity: "declared_screening",
      environment_source: "P4 deterministic exponential-atmosphere basis",
      eip_corridor_intercept_comparison: {
        eip_corridor_minimum_latitude_deg: -40,
        eip_corridor_maximum_latitude_deg: -20,
        eip_corridor_central_longitude_deg: 132,
        eip_corridor_longitude_half_width_deg: 35,
        surface_intercept_count: 1,
        surface_intercept_inside_eip_corridor_count: 0,
        surface_intercept_downrange_min_m: 2050000,
        surface_intercept_downrange_max_m: 2934000,
        surface_intercept_latitude_min_deg: -65.14,
        surface_intercept_latitude_max_deg: -0.52,
        surface_intercept_longitude_min_deg: 92.41,
        surface_intercept_longitude_max_deg: 156.56,
      },
      samples: [
        {
          lineage_id: "nominal:execution=nominal:dv_error=0:epoch=0",
          eip_epoch_utc: "2030-01-01T00:15:00Z",
          eip_reference_frame: "J2000",
          outcome: "surface_intercept",
          stability_accepted: true,
          initial_fpa_deg: -1.56,
          initial_speed_m_s: 7960,
          end_epoch_utc: "2030-01-01T00:21:30Z",
          end_latitude_deg: -31.2,
          end_longitude_deg: 145.4,
          end_altitude_m: 0,
          downrange_m: 1510000,
          crossrange_m: -4200,
          peak_heating_rate_w_m2: 950000,
          heat_load_j_m2: 145000000,
          peak_deceleration_g: 8.2,
          peak_dynamic_pressure_pa: 24000,
          time_to_subsonic_s: 371.7,
        },
      ],
      limitations: [
        "Longitudinal integrate_3dof parity is validated with Earth rotation disabled; the active result is geographic.",
      ],
      warnings: ["Architecture-envelope geographic entry only."],
      input_sha256: "entry123",
      frame_transform: "J2000 to WGS84 Earth-fixed via GMST(1982), UTC≈UT1",
      longitudinal_comparison: "integrate_3dof parity case with Earth rotation disabled",
    });
    vi.mocked(platformApiClient.getMissionGeographicDescent).mockResolvedValueOnce({
      result_id: "safety.landing_containment.reentry_cubesat",
      entry_descent_result_id: "mission.entry_descent.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      mode: "architecture_envelope_screening",
      model_version: "oed-p5-parachute-descent-v1",
      attempted_sample_count: 1,
      touchdown_inside_permitted_area_count: 0,
      touchdown_outside_permitted_area_count: 0,
      recovery_geometry_open_count: 1,
      deployment_envelope_missed_count: 0,
      entry_terminal_non_surface_count: 0,
      solver_failure_count: 0,
      recovery_area_id: "open:koonibba_region_australia",
      recovery_area_status: "open",
      recovery_linked_eip_envelope_status: "blocked_recovery_geometry_open",
      recovery_area: {
        area_id: "open:koonibba_region_australia",
        status: "open",
        permitted_polygon: [],
        exclusion_polygons: [],
        target: null,
        authority: null,
        source: "withheld",
        limitations: [],
      },
      recovery_linked_eip_envelope: {
        status: "blocked_recovery_geometry_open",
        vertices: [],
        source_recovery_area_id: "open:koonibba_region_australia",
        limitations: [],
      },
      recovery_corridor_overlaps_declared: null,
      funnel: {
        attempted_candidate_count: 10440,
        reachable_opportunity_count: 55,
        corridor_attrition_count: 10385,
        surface_intercept_count: 55,
        surface_attrition_count: 0,
        touchdown_count: 55,
        touchdown_attrition_count: 0,
        touchdown_inside_permitted_area_count: null,
        containment_attrition_count: null,
      },
      representative_lineage_id: "nominal:execution=nominal:dv_error=0:epoch=0",
      // Projected server-side; the page formats but never derives these.
      track_bearing_median_deg: 347.8,
      downrange_min_m: 2_050_400.0,
      downrange_max_m: 2_934_200.0,
      samples: [],
      // Caveats are derived server-side; the page renders whatever the
      // projection emitted, with no interpretation of its own.
      caveats: [
        {
          severity: "caution",
          statement: "Containment is blocked: recovery geometry is declared OPEN.",
          basis_fields: ["recovery_area.status", "recovery_linked_eip_envelope.status"],
        },
        {
          severity: "info",
          statement: "Wind is calm, so touchdown equals deployment position.",
          basis_fields: ["samples[].wind_drift_north_m"],
        },
      ],
      limitations: [],
      warnings: ["Recovery geometry is OPEN."],
      input_sha256: "descent123",
    });
    vi.mocked(platformApiClient.getMissionCoupledDispersion).mockResolvedValueOnce({
      result_id: "mission.coupled_dispersion.capsule",
      status: "warning",
      body_id: "capsule",
      mode: "architecture_envelope_screening",
      model_version: "oed-p6-coupled-dispersion-v1",
      attempted_sample_count: 64,
      parent_population_count: 55,
      opportunity_count: 64,
      terminal_outcome_counts: { recovery_geometry_open: 64 },
      opportunity_estimator_basis: "conditional_on_reachable_parent",
      opportunity_interval: { lower: 0.94, upper: 1.0, successes: 64, denominator: 64, confidence_level: 0.95 },
      containment_interval: null,
      containment_status: "blocked_recovery_geometry_open",
      convergence_met: true,
      convergence_batches: [1, 1],
      sample_seed: 17,
      correlation_variable_order: ["injection", "burn", "atmosphere", "deployment", "wind_north", "wind_east"],
      error_budget: [{ group: "Residual and interactions", standard_deviation: null, correlation_basis: "sampled P6 outcomes", variance_fraction: 1 }],
      detailed_sample_sha256: "p7capsulehash",
      samples: [],
      caveats: [],
      limitations: ["P6 architecture screening only."],
      warnings: ["Recovery geometry is OPEN."],
      input_sha256: "p6capsuleinput",
    });
    vi.mocked(platformApiClient.getMissionStateVectorTargeting).mockResolvedValueOnce({
      result_id: "mission.state_vector_targeting.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      recovery_site_id: "synthetic:azores_region_demo_v0",
      mode: "bounded_open_loop_state_vector_targeting",
      model_version: "oed-f1-state-vector-targeting-v1",
      fidelity_rung: "F1",
      state_source_kind: "synthetic_test",
      state_source: "Synthetic J2000 test input.",
      target_eip_latitude_deg: 57.29,
      target_eip_longitude_deg: -20.35,
      attempted_candidate_count: 3_688,
      feasible_candidate_count: 3_370,
      selected_candidate: {
        burn_epoch_utc: "2030-01-01T06:04:30Z",
        commanded_delta_v_m_s: 100,
        in_plane_pointing_offset_deg: 15,
        burn_duration_s: 47,
        delivered_delta_v_m_s: 100,
        eip_latitude_deg: 54.1,
        eip_longitude_deg: -14.6,
        target_miss_m: 652_334,
        search_stage: "refined",
      },
      sensitivities: [],
      limitations: ["F1 target selection only."],
      warnings: ["Synthetic input only."],
      input_sha256: "f1synthetictest",
    });
    vi.mocked(platformApiClient.getMissionControlAllocation).mockResolvedValueOnce({
      result_id: "mission.control_allocation.reentry_cubesat",
      status: "warning",
      body_id: "reentry_cubesat",
      recovery_site_id: "synthetic:azores_region_demo_v0",
      mode: "f1r_deterministic_control_allocation",
      model_version: "oed-f1r-control-allocation-v1",
      fidelity_rung: "F1-R",
      allocation_status: "screened_envelope_violated",
      state_source_kind: "synthetic_test",
      covariance_partition_mode: "independent_declared",
      covariance_partition_source: "Synthetic test input.",
      confidence_sigma: 3,
      selected_burn_epoch_utc: "2030-01-01T06:04:30Z",
      selected_touchdown_target_miss_m: 778_849,
      terms: [
        { term: "nominal", delta_v_m_s: 95.8, method: "selected constrained finite-burn command", source: "synthetic", maturity: "synthetic_test" },
        { term: "insertion", delta_v_m_s: 0.5, method: "full covariance support", source: "synthetic", maturity: "synthetic_test" },
        { term: "execution", delta_v_m_s: 5.0, method: "execution case", source: "synthetic", maturity: "declared_screening" },
        { term: "state", delta_v_m_s: 0.25, method: "full covariance support", source: "synthetic", maturity: "synthetic_test" },
        { term: "reserve", delta_v_m_s: 12.0, method: "programme contingency", source: "synthetic", maturity: "declared_screening" },
      ],
      required_capability_delta_v_m_s: 113.55,
      usable_capability_delta_v_m_s: 206.0,
      capability_margin_delta_v_m_s: 92.45,
      capability_status: "margin_retained",
      verifier_status: "screened_envelope_violated",
      verifier_cases: [],
      verifier_attempted_case_count: 5,
      verifier_inside_permitted_area_count: 0,
      verifier_outside_permitted_area_count: 5,
      verifier_touchdown_target_miss_min_m: 778_849,
      verifier_touchdown_boundary_margin_min_m: -650_000,
      verifier_governing_case_id: "state:positive_support",
      limitations: ["Deterministic screen only."],
      warnings: ["Synthetic input only."],
      input_sha256: "f1rsynthetictest",
    });
    vi.mocked(platformApiClient.getMissionSyntheticTargetingCampaign).mockResolvedValueOnce({
      campaign_version: "synthetic-site-vehicle-v1",
      artifact_sha256: "a".repeat(64),
      total_cell_count: 360,
      elapsed_ms: 4_561_572,
      selected_raan_deg: 0,
      available_raan_deg: [0, 30],
      site_summaries: [{
        recovery_site_id: "synthetic:azores",
        inside_preliminary_polygon_count: 5,
        within_200_km_screening_gate_count: 22,
        target_miss_count: 258,
        no_p3_opportunity_count: 75,
      }],
      grid_cells: [],
      nominal_hits: [
        {
          recovery_site_id: "synthetic:azores",
          vehicle_tag: "ariane6_leo",
          vehicle_name: "Ariane 6",
          altitude_axis: "nominal",
          inclination_axis: "maximum",
          altitude_km: 500,
          inclination_deg: 98,
          synthetic_raan_deg: 180,
          outcome: "inside_preliminary_polygon",
          touchdown_target_miss_m: 21_942,
          commanded_delta_v_m_s: 200,
          in_plane_pointing_offset_deg: 15,
        },
      ],
      limitations: ["Synthetic phasing is not a provider launch opportunity."],
    });
    vi.mocked(platformApiClient.getMissionSyntheticTargetingCampaignPlot).mockResolvedValueOnce({
      schema_version: "1.0",
      plot_id: "mission.synthetic_targeting_campaign",
      concept: "synthetic_test",
      mode: "campaign_screening",
      figure: { data: [], layout: {} },
      notes: ["Colours encode the stored campaign outcome."],
    });
    renderControlledMission({
      ...controlledWorkspace,
      scenarioConfiguration: "controlled_recovery_azores_targeting_synthetic",
      refreshToken: 904,
    });

    expect(
      await screen.findByText("Recovery feasibility"),
    ).toBeInTheDocument();
    expect(await screen.findByText("Insertion geometry feasibility")).toBeInTheDocument();
    expect(platformApiClient.getMissionSyntheticTargetingCampaign).toHaveBeenCalledWith(
      0,
      "synthetic:azores_region_demo_v0",
    );
    expect(await screen.findByText(/1 nominal landing solutions \(no dispersion modelled — not a containment rate\)/)).toBeInTheDocument();
    expect(screen.getByText(/360 screened insertion geometries/)).toBeInTheDocument();
    expect(screen.getByText("NOMINAL LANDING SOLUTIONS")).toBeInTheDocument();
    expect(screen.getByText("Entry-corridor requirement")).toBeInTheDocument();
    expect(screen.getByText("De-orbit control assessment")).toBeInTheDocument();
    expect(screen.getByText("What would close this")).toBeInTheDocument();
    expect(screen.getByText("Supporting · Synthetic state-vector prototype")).toBeInTheDocument();
    expect(screen.getByText(/Targeting fails: 0\/5 stated screening cases are inside/)).toBeInTheDocument();
    expect(screen.getByText(/Δv allocation closes: 113.5 m\/s required/)).toBeInTheDocument();
    expect(screen.getByText("Δv_insertion")).toBeInTheDocument();
    expect(screen.getByText(/screened_envelope_violated/)).toBeInTheDocument();
    expect(screen.getByText(/Best sampled EIP miss: 652.3 km/)).toBeInTheDocument();
    expect(screen.getAllByText(/SYNTHETIC TEST/)).toHaveLength(2);
    expect(await screen.findByText(/body: capsule/)).toBeInTheDocument();
    expect(screen.getByText("Recovery feasibility")).toBeInTheDocument();
    expect(screen.getByText("Raw fixed-orbit access evidence")).toBeInTheDocument();
    expect(screen.getByText("Supporting evidence")).toBeInTheDocument();
    expect(screen.getByText("ACCEPTANCE GRID · SELECTED PHASING")).toBeInTheDocument();
    expect(screen.getByText("Raw campaign evidence")).toBeInTheDocument();
    expect(screen.getByText("Supporting · geographic entry")).toBeInTheDocument();
    expect(screen.getByText("surface intercept")).toBeInTheDocument();
    expect(screen.getByText(/Selected entry-interface locations are not a landing polygon/)).toBeInTheDocument();
    expect(screen.getByText(/J2000 to WGS84 Earth-fixed via GMST\(1982\), UTC≈UT1/)).toBeInTheDocument();
    expect(screen.getByText(/integrate_3dof parity case with Earth rotation disabled/)).toBeInTheDocument();
    expect(screen.getByText("Raw geographic-entry evidence")).toBeInTheDocument();
    expect(screen.getByText(/Recovery geometry: open/)).toBeInTheDocument();
    // The P5 lead answers before showing a number, with counts bound to fields.
    expect(
      screen.getByText(/1 entry lineages were propagated through parachute descent/),
    ).toBeInTheDocument();
    // Caveats render from the projection's data, including the field basis.
    expect(screen.getByText("CAVEATS · 1")).toBeInTheDocument();
    expect(
      screen.getAllByText("Containment is blocked: recovery geometry is declared OPEN."),
    ).toHaveLength(1);
    fireEvent.click(screen.getByText("1 more"));
    expect(
      screen.getByText("Wind is calm, so touchdown equals deployment position."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("samples[].wind_drift_north_m"),
    ).toBeInTheDocument();
    // U4: the measured track, rendered from projected values.
    expect(screen.getByText("WHAT WE CAN SAY WITHOUT GEOMETRY")).toBeInTheDocument();
    expect(screen.getByText("2050")).toBeInTheDocument();
    expect(screen.getByText("2934")).toBeInTheDocument();
    expect(screen.getByText("347.8")).toBeInTheDocument();
    // Both spatial insights are server-rendered figures.
    expect(screen.getByText("WHERE THEY LANDED")).toBeInTheDocument();
    expect(screen.getByText("FOOTPRINT DISPERSION")).toBeInTheDocument();
    await waitFor(() => {
      expect(platformApiClient.getMissionGeographicDescentPlot).toHaveBeenCalled();
      expect(platformApiClient.getMissionCoupledDispersionPlot).toHaveBeenCalled();
    });
    // An absent recovery package reads as an explicit absence, never a default.
    expect(
      await screen.findByText(
        "No recovery polygon is drawn: open:koonibba_region_australia is declared OPEN.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("128 stored P6 footprint offsets, each measured from its own parent's nominal."),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(platformApiClient.getMissionGeographicEntryPlot).toHaveBeenCalled();
      expect(platformApiClient.getResultById).toHaveBeenCalledWith(
        "mission.entry_interface.reentry_cubesat",
      );
    });
    // The two heavy raw records are 10.6 MB and 2.6 MB. They must not be fetched
    // while their drawer is collapsed; previously the page pulled 13.4 MB on mount
    // to populate panels nobody had opened.
    expect(platformApiClient.getResultById).not.toHaveBeenCalledWith(
      "mission.burn_execution.reentry_cubesat",
    );
    expect(platformApiClient.getResultById).not.toHaveBeenCalledWith(
      "mission.entry_descent.reentry_cubesat",
    );
    expect(platformApiClient.getMissionSyntheticTargetingCampaignRaw).not.toHaveBeenCalled();
  });

  it("re-queries mission evidence when local UQ filter changes", async () => {
    const getEntryTPSEvidenceMock = vi.mocked(platformApiClient.getEntryTPSEvidence);
    render(<MissionPage view="entry-descent" />);

    await screen.findByText("Entry & Descent Detail");
    fireEvent.change(screen.getByLabelText("UQ Filter"), {
      target: { value: "Sensitivity" },
    });

    await waitFor(() => {
      expect(getEntryTPSEvidenceMock).toHaveBeenLastCalledWith(
        undefined,
        "sensitivity",
      );
    });
  });
});
