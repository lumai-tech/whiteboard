import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, vi } from "vitest";

import { platformApiClient } from "../api/client";
import { clearApiResourceCache } from "../hooks/useApiResource";
import { expectWorkflowPageContractZones } from "../test/pageContract";
import SystemPage from "./SystemPage";

vi.mock("../api/client", () => ({
  platformApiClient: {
    getSystemPhysicalEvidence: vi.fn(async () => ({
      schema_version: "1.0",
      selected_architecture: "hosted_cubelab_iod",
      selected_concept: "Hosted_IOD",
      payload_temp_target_c: 37,
      payload_temp_tolerance_c: 2,
      open_actions: ["power margin below zero"],
      pbs_rows: [
        {
          item_id: "pbs-root",
          item_name: "Return Vehicle System",
          pbs_code: "1.0",
          parent_item_id: null,
          level: 0,
          is_rollup: true,
          domain: "system",
          mass_kg: 158.4,
          power_w: null,
          thermal_role: "whole-vehicle boundary",
          comms_role: "whole-vehicle boundary",
          procurement_state: "open",
          cost_basis: "PBS roll-up",
          closure_driver: "mass",
          allocation_basis: "sum of PBS children",
          source: "test-pbs",
        },
        {
          item_id: "pbs-payload",
          item_name: "Payload Assembly",
          pbs_code: "10.2",
          parent_item_id: "pbs-payload-system",
          level: 2,
          is_rollup: false,
          domain: "payload",
          mass_kg: 1.2,
          power_w: 15,
          thermal_role: "37C +/- 2C controlled",
          comms_role: "science data source",
          procurement_state: "open",
          cost_basis: "payload BoM",
          closure_driver: "thermal",
          allocation_basis: "payload allocation",
          source: "test-pbs",
        },
      ],
      thermal_modes: [
        {
          mode_id: "mode.bio_ops",
          short: "sci",
          power_peak_w: 15,
          power_mean_w: 11,
          thermal_min_c: 22,
          thermal_max_c: 32,
          status: "covered",
          notes: "science mode",
        },
      ],
      power_modes: [
        {
          mode_id: "nominal_science",
          duty_cycle_frac: 0.35,
          regime: "daylight",
          thermal_case_id: "C1",
          thermal_case_source: "standard_case_catalogue.C1",
          heater_duty_fraction: 0.8,
          payload_w: 5.0,
          heater_w: 1.84,
          bus_w: 2.0,
          comms_w: 0.0,
          adcs_w: 1.2,
          total_w: 10.04,
          average_w: 10.04,
          peak_w: 12.0,
          peak_components_w: {},
          basis: "test whole-vehicle allocation",
          source: "test power catalogue",
          margin_w: 2.0,
          concern: null,
          status: "closed",
        },
      ],
      kit_verdict: {
        form_factor: "8U",
        power_budget_w: 12.0,
        power_budget_source: "test",
        power_budget_placeholder: false,
        peak_margin_w: 2.0,
        peak_status: "CLOSED",
        required_survival_energy_wh: 120.0,
        available_survival_energy_wh: 180.0,
        survival_energy_margin_wh: 60.0,
        survival_status: "CLOSED",
        closes_at_kit_class: true,
        battery_capacity_source: "test",
      },
      trace_rows: [
        {
          key: "payload-thermal",
          function_label: "Keep payload in thermal ops envelope",
          logical_label: "ConOps thermal mode controller",
          physical_label: "Thermal stack + radiator + heater allocation",
          evidence: "system.power_budget + thermal_modes",
          status: "warning",
          requirement_ids: ["L2-CTQ-02-001"],
        },
      ],
      mass_budget: {
        id: "system.mass_budget",
        module_id: "system.mass_budget.low",
        status: "warning",
        values: {
          mass_margin_kg: 75.82,
          closed_dry_mass_kg: 124.18,
          entry_mass_kg: 200.0,
          vehicle_mass_limit_kg: 160.0,
          payload_mass_allocation_kg: 40.0,
          total_mass_limit_kg: 200.0,
        },
        units: {},
        warnings: [],
        assumptions: [],
        provenance: {},
        dependencies: [],
      },
      return_vehicle_mass_fraction: {
        id: "system.return_vehicle_mass_fraction",
        module_id: "system.return_vehicle_mass_fraction.low",
        status: "warning",
        values: { screening_only: true, payload_mass_fraction: 0.25 },
        units: {},
        warnings: ["screening only"],
        assumptions: [],
        provenance: {},
        dependencies: ["system.mass_budget"],
      },
      return_vehicle_subsystem_survivability: {
        id: "system.return_vehicle_subsystem_survivability",
        module_id: "system.return_vehicle_subsystem_survivability.screening",
        status: "warning",
        values: {
          required_subsystems: [
            { pbs_code: "3.1", subsystem: "Thermal Protection System", screening_status: "warning" },
          ],
        },
        units: {},
        warnings: ["qualification remains open"],
        assumptions: [],
        provenance: {},
        dependencies: ["mission.entry_tps"],
      },
      power_budget: {
        id: "system.power_budget",
        module_id: "system.power_budget.low",
        status: "warning",
        values: { average_power_W: 15.0, peak_W: 10.0, power_margin_fraction: -0.1 },
        units: {},
        warnings: [],
        assumptions: [],
        provenance: {},
        dependencies: [],
      },
      pointing_budget: {
        id: "system.pointing_budget",
        module_id: "system.pointing_budget.low",
        status: "valid",
        values: { pointing_accuracy_deg: 0.2, pointing_requirement_deg: 0.5, margin_deg: 0.3 },
        units: {},
        warnings: [],
        assumptions: [],
        provenance: {},
        dependencies: [],
      },
      comms_link_margin: {
        id: "system.comms_link_margin",
        module_id: "system.comms_link_margin.low",
        status: "valid",
        values: {
          frequency_MHz: 2200,
          range_km: 550,
          tx_power_W: 2,
          tx_gain_dBi: 4,
          eirp_dBW: 7.01,
          free_space_path_loss_dB: 154.1,
          gt_dB_K: 10,
          data_rate_kbps: 100,
          achieved_eb_n0_dB: 27,
          required_eb_n0_dB: 10,
          implementation_margin_dB: 3,
          margin_dB: 14.0,
        },
        units: {},
        warnings: [],
        assumptions: [],
        provenance: {},
        dependencies: [],
      },
      deorbit_disposal: {
        id: "mission.deorbit_disposal",
        module_id: "mission.deorbit_disposal.low",
        status: "warning",
        values: {
          propellant_mass_kg: 14.66,
          propulsion_max_prop_kg: 30.0,
          propulsion_propellant_margin_kg: 15.34,
          propulsion_burn_power_W: 0.0,
          selected_propulsion_system_key: "dawn_sd70",
        },
        units: {},
        warnings: ["selected propulsion firing power is not public; de-orbit EPS closure remains OPEN"],
        assumptions: [],
        provenance: {},
        dependencies: [],
      },
      thermal_closure: {
        fidelity_method: "analytic_orbital_flux",
        fidelity_rung: "rung 1",
        provider_kind: "host_regulated",
        catalogue_maturity: "sourced",
        stiffness_ratio: 112.2,
        force_radau_used: true,
        physics_claims: ["Host boundary uses provider-kind dispatch."],
        limitations: ["Orbit-average analytic balance; not full transient external flux."],
        hot_margin_k: -0.8,
        hot_case_id: "H1",
        cold_margin_k: 0.2,
        cold_case_id: "C1",
        summary_margin_k: -0.8,
        band_status: "warning",
        binding_side: "hot",
        binding_response: "Hot-side is binding; increase rejection authority.",
        sensitivity_kind: "conductance",
        conductance_sensitivity: [
          {
            variant: "low",
            hot_margin_k: -1.6,
            cold_margin_k: 0.7,
            binds: "hot",
            note: "Lower conductance isolates payload.",
          },
          {
            variant: "nominal",
            hot_margin_k: -0.8,
            cold_margin_k: 0.2,
            binds: "hot",
            note: "Nominal baseline.",
          },
          {
            variant: "high",
            hot_margin_k: -0.2,
            cold_margin_k: -0.5,
            binds: "cold",
            note: "Higher conductance improves hot rejection but hurts cold.",
          },
        ],
        radiator_sensitivity: null,
        interface_demand: [
          {
            icd_item: "Payload mount conductance (29→30)",
            payload_demand: "Close two-sided science thermal margins.",
            platform_basis: "g_low/g_nominal/g_high = 0.3/1.5/5.0 W/K",
            state: "CLOSED",
            is_backed: true,
            action_to_close: null,
            evidence_result_id: "system.payload_thermal_control",
            coupling_from_node: 29,
            coupling_to_node: 30,
            g_low_w_k: 0.3,
            g_nominal_w_k: 1.5,
            g_high_w_k: 5.0,
            rationale: "mount foot to host boundary (PRIMARY sensitivity driver)",
          },
          {
            icd_item: "Host boundary temperature range",
            payload_demand: "Sourced host ICD range.",
            platform_basis: "10.0 to 30.0 C",
            state: "CLOSED",
            is_backed: true,
            action_to_close: null,
            evidence_result_id: "system.payload_thermal_control",
            coupling_from_node: null,
            coupling_to_node: null,
            g_low_w_k: null,
            g_nominal_w_k: null,
            g_high_w_k: null,
            rationale: null,
          },
        ],
      },
    })),
    getMissionBurnExecution: vi.fn(async () => ({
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
      opportunities: [],
      limitations: ["Finite-burn screening only."],
      warnings: [],
      input_sha256: "burn123",
    })),
    getResultById: vi.fn(async () => ({
      id: "mission.burn_execution.reentry_cubesat",
      module_id: "mission.oed_burn_execution.screening",
      status: "warning",
      values: {},
      units: {},
      warnings: [],
      assumptions: [],
      provenance: {},
      dependencies: [],
    })),
    getConops: vi.fn(async () => ({
      schema_version: "1.0",
      evidence_authority: "scenario_definition" as const,
      legacy_adapter_id: null,
      uq_mode: "distribution",
      selected_architecture: "hosted_cubelab_iod",
      selected_concept: "Hosted_IOD",
      selected_launch_vehicle: "Falcon 9 Transporter",
      selected_host_platform_key: "EnduroSat::8U Platform + IFM Nano",
      analysis_stack: {
        name: "default",
        uq_mode_default: "distribution",
        entry_tps_fidelity: "engineering_correlation",
        selected_tps_material: "P50",
        module_methods: {},
      },
      phases: [
        {
          phase_id: "orbit",
          label: "Orbit",
          sequence_index: 0,
          phase_type: null,
          body_id: "reentry_cubesat",
          phase_kind: "on_orbit",
          predecessor_ids: ["t_separation"],
          services: {
            environment: { kind: "host_provided", provider: "hosted_service_provider" },
            thermal_boundary: { kind: "host_provided", provider: "hosted_service_provider" },
            power: { kind: "host_provided", provider: "hosted_service_provider" },
            data: { kind: "host_provided", provider: "hosted_service_provider" },
          },
          roles: {
            owner: "Lumai",
            operator: "Lumai",
            manoeuvre_executor: "hosted_service_provider",
            licence_holder: "Lumai",
          },
          start_day: 0,
          end_day: 60,
          duration_days: 60,
          timing_basis: "duration-derived",
          owner: "payload",
          host_role: "power + thermal",
          payload_role: "bio ops",
          entry_condition: null,
          exit_condition: null,
          linked_mode_ids: ["BIO_OPS"],
          interface_focus: ["thermal", "power", "link", "data"],
          source: "scenario.definition.phases",
          duration_basis: "test duration basis",
          source_evidence_ids: ["system.power_budget", "system.science_return"],
          power_mode_id: null,
          power_average_w: null,
          power_peak_w: null,
          power_demand_w: 12,
          power_available_w: 12,
          power_margin_w: 2,
          data_generated_mb: 4,
          downlink_capacity_mb: 6,
          data_margin_mb: 2,
          recurring_activity: false,
        },
      ],
      modes: [
        {
          mode_id: "BIO_OPS",
          mode_label: "Biology operations",
          mode_type: "payload",
          active_phase_ids: ["orbit"],
          criticality: "nominal",
          thermal_state: "37 C +/- 2 C control active",
          power_state: "peak payload duty-cycle",
          comms_state: "housekeeping telemetry",
          actions: "Maintain biology envelope",
          entry_condition: null,
          exit_conditions: [],
          evidence_source: "MISSION operational_states",
        },
      ],
      trace_links: [
        {
          key: "payload-thermal:orbit",
          phase_id: "orbit",
          mode_id: "BIO_OPS",
          function_label: "Keep payload in thermal ops envelope",
          logical_label: "ConOps thermal mode controller",
          physical_label: "Thermal stack + radiator + heater allocation",
          requirement_ids: ["L2-CTQ-02-001"],
          evidence_result_ids: ["system.power_budget", "thermal_modes"],
          status: "warning",
          action_to_close: "Close function/logical/physical trace evidence for this phase.",
        },
      ],
      interface_rows: [
        {
          key: "orbit:thermal",
          phase_id: "orbit",
          interface_area: "Live biology thermal compatibility (37 C +/- 2 C)",
          payload_demand: "Maintain 37 C +/- 2 C",
          host_or_provider_authority: "Computed thermal margin below zero.",
          compatibility_area: "thermal",
          state: "warning",
          display_state: "WORKAROUND",
          is_backed: true,
          impact: "Biology operations need duty-cycle workaround windows.",
          evidence_result_id: "system.payload_thermal_control",
          route: "/system/physical-closure",
          action_to_close: "Close thermal authority and workaround with host provider.",
        },
      ],
      timeline: [
        {
          id: "phase-orbit",
          label: "Orbit",
          lane: "operations",
          phase_index_start: 0,
          phase_index_end: 1,
          start_day: 0,
          end_day: 60,
          timing_basis: "duration-derived",
          mode: "Orbit",
          state: "warning",
          related_areas: ["thermal"],
          evidence_result_id: "system.payload_thermal_control",
        },
      ],
      open_actions: ["Close thermal authority and workaround with host provider."],
      data_quality_notes: [],
    })),
  },
}));

describe("SystemPage", () => {
  beforeEach(() => {
    clearApiResourceCache();
    vi.clearAllMocks();
  });

  it("renders physical closure workflow page contract", async () => {
    render(
      <MemoryRouter>
        <SystemPage view="physical-closure" />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Physical Closure")).toBeInTheDocument();
    expect(
      screen.getByText("PRIMARY EVIDENCE: PBS + PHYSICAL CLOSURE BOARD"),
    ).toBeInTheDocument();
    expect(screen.getByText("Product Breakdown Structure — Flight-System Hierarchy")).toBeInTheDocument();
    expect(screen.getByText("PBS Mass Closure")).toBeInTheDocument();
    expect(screen.getByText("Return-System Screening")).toBeInTheDocument();
    expect(screen.getByText("Controlled-Return Allocation Audit")).toBeInTheDocument();
    expect(screen.getByText("Visible reserve; excluded from propagation")).toBeInTheDocument();
    expect(screen.getByText("25.0%")).toBeInTheDocument();
    expect(screen.getByText("PBS Total Mass Margin")).toBeInTheDocument();
    expect(screen.getAllByText("+41.60 kg").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText("+75.82 kg")).not.toBeInTheDocument();
    expect(
      screen.getByText("PBS 1.0 158.40 kg against 200.00 kg total allocation"),
    ).toBeInTheDocument();
    expect(screen.getByText("Vehicle mass")).toBeInTheDocument();
    expect(screen.getByText("157.20 kg")).toBeInTheDocument();
    expect(screen.getAllByText("158.40 kg").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("Required De-orbit Propellant")).toBeInTheDocument();
    expect(screen.getByText("14.66 kg")).toBeInTheDocument();
    expect(screen.getByText("30.00 kg available · +15.34 kg margin")).toBeInTheDocument();
    expect(screen.getByText("De-orbit EPS Closure")).toBeInTheDocument();
    expect(screen.getByText("selected propulsion firing power is not publicly sourced")).toBeInTheDocument();
    expect(screen.queryByText("Deorbit Kit")).not.toBeInTheDocument();
    expect(screen.queryByText("Power Aggregate")).not.toBeInTheDocument();
    expect(screen.queryByText("Comms Link Margin")).not.toBeInTheDocument();
    expect(screen.queryByText("Orbit operations power")).not.toBeInTheDocument();
    expect(
      screen.getByText("Supporting Evidence: Thermal Control Closure"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Constraint-matrix cited result: hot -0\.80 K/),
    ).toBeInTheDocument();
    expect(screen.queryByText("{PENDING}")).not.toBeInTheDocument();
    expect(screen.queryByText("Supporting Evidence: System Constraint Matrix")).not.toBeInTheDocument();
    expect(screen.getByText("Binding Response")).toBeInTheDocument();
    expect(screen.getByText(/Interface ICD Ledger/i)).toBeInTheDocument();
    expectWorkflowPageContractZones();
  });

  it("renders functional/logical workflow page contract", async () => {
    render(
      <MemoryRouter>
        <SystemPage view="functional-logical" />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Functional / Logical")).toBeInTheDocument();
    expect(
      screen.getByText("PRIMARY EVIDENCE: FULL CONOPS OVERVIEW"),
    ).toBeInTheDocument();
    expect(screen.getByText("ConOps Summary")).toBeInTheDocument();
    expect(screen.getByText("Mission Timeline")).toBeInTheDocument();
    expect(screen.getByText("Select Mission Phase")).toBeInTheDocument();
    expect(screen.getByText("Select a mission phase")).toBeInTheDocument();
    expect(screen.queryByText("Trace Focus")).not.toBeInTheDocument();
    expect(screen.queryByText("Supporting Evidence: Requirement Linkage Register")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Orbit" }));

    expect(await screen.findByText("SELECTED PHASE: ORBIT")).toBeInTheDocument();
    expect(screen.getByText("Functional Chain")).toBeInTheDocument();
    expect(screen.getByText("Power Derivation")).toBeInTheDocument();
    expect(screen.getByText("RF Link and Data Return")).toBeInTheDocument();
    expect(screen.getByText("IRV Interface Authority")).toBeInTheDocument();
    expect(screen.getByText("Integrated vehicle · onboard systems")).toBeInTheDocument();
    const phaseAuthority = screen.getByLabelText("Selected ConOps phase authority");
    expect(phaseAuthority).toHaveTextContent("Scenario definition");
    expect(phaseAuthority).toHaveTextContent("reentry_cubesat");
    expect(phaseAuthority).toHaveTextContent("hosted service provider");
    expect(screen.getAllByText("10.0 W").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("12.0 W").length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText("AVAILABLE")).not.toBeInTheDocument();
    expect(screen.queryByText("REQUIREMENTS")).not.toBeInTheDocument();
    expect(screen.getByTestId("zone-decision-header")).toBeInTheDocument();
    expect(screen.getByTestId("zone-driver-strip")).toBeInTheDocument();
    expect(screen.getAllByTestId("zone-primary-evidence").length).toBeGreaterThanOrEqual(2);
    expect(platformApiClient.getMissionBurnExecution).not.toHaveBeenCalled();
  });

  it("falls back when ConOps cockpit feature flag is disabled", async () => {
    vi.stubEnv("VITE_ENABLE_CONOPS_COCKPIT", "0");
    try {
      render(
        <MemoryRouter>
          <SystemPage view="functional-logical" />
        </MemoryRouter>,
      );

      expect(await screen.findByText("Functional / Logical")).toBeInTheDocument();
      expect(screen.getAllByText(/disabled by feature flag/i).length).toBeGreaterThanOrEqual(1);
    } finally {
      vi.unstubAllEnvs();
    }
  });

  it("re-queries system evidence when local UQ filter changes", async () => {
    const getSystemPhysicalEvidenceMock = vi.mocked(platformApiClient.getSystemPhysicalEvidence);
    render(
      <MemoryRouter>
        <SystemPage view="physical-closure" />
      </MemoryRouter>,
    );

    await screen.findByText("Physical Closure");
    fireEvent.change(screen.getByLabelText("UQ Filter"), {
      target: { value: "Sensitivity" },
    });

    await waitFor(() => {
      expect(getSystemPhysicalEvidenceMock).toHaveBeenLastCalledWith(
        undefined,
        "sensitivity",
      );
    });
  });
});
