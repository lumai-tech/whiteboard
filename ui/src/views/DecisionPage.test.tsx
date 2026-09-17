import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, vi } from "vitest";

import { platformApiClient } from "../api/client";
import { clearApiResourceCache } from "../hooks/useApiResource";
import { expectWorkflowPageContractZones } from "../test/pageContract";
import DecisionPage from "./DecisionPage";

vi.mock("../api/client", () => ({
  platformApiClient: {
    getRunSummary: vi.fn(async () => ({
      schema_version: "1.0",
      run_metadata: {
        selected_architecture: "hosted_cubelab_iod",
        selected_concept: "Hosted_IOD",
      },
      stack_metadata: {},
      result_count: 15,
      status_counts: {
        valid: 8,
        warning: 6,
        failed: 0,
        not_applicable: 1,
        not_run: 0,
        blocked: 0,
        unsupported: 0,
      },
      warning_count: 0,
      error_count: 0,
    })),
    getClosure: vi.fn(async () => ({
      schema_version: "1.0",
      gate_name: "SRR Concept Carry-Forward",
      gate_definition:
        "System Requirements Review (SRR) carry-forward gate: mission, system, safety/regulatory, and programme evidence must be credible and closure actions assigned.",
      gate_conclusion: {
        status: "blocked",
        verdict: "HOLD",
        confidence: "low",
        open_domain_count: 3,
        blocker_count: 1,
        controlling_domain: "safety_reg",
        controlling_result_id: "regulatory.debris_lifetime",
        controlling_driver: "debris lifetime exceeds threshold",
        controlled_return_status: null,
        controlled_return_result_id: null,
        controlled_return_driver: null,
        domain_statuses: {
          mission: "warning",
          system: "warning",
          safety_reg: "blocked",
          programme: "valid",
        },
      },
      controlled_return: null,
      result_count: 15,
      status_counts: {
        valid: 8,
        warning: 6,
        failed: 0,
        not_applicable: 1,
        not_run: 0,
        blocked: 0,
        unsupported: 0,
      },
      blockers: ["regulatory.debris_lifetime"],
      blocker_details: [
        {
          domain: "regulatory",
          result_id: "regulatory.debris_lifetime",
          module_id: "regulatory.debris_lifetime.low",
          status: "blocked",
          blocker: "debris lifetime exceeds threshold",
          action_hint: "Resolve threshold breach and rerun.",
          evidence_path: "regulatory.debris_lifetime.warnings[0]",
        },
      ],
      domain_insights: [
        {
          domain: "mission",
          top_status: "warning",
          top_result_id: "mission.entry_corridor",
          top_driver: "entry corridor confidence remains preliminary",
          warning_count: 2,
          blocker_count: 0,
        },
        {
          domain: "system",
          top_status: "warning",
          top_result_id: "system.payload_thermal_control",
          top_driver: "payload thermal margin is negative",
          warning_count: 2,
          blocker_count: 0,
        },
      ],
      driver_details: [],
      domains: [
        {
          domain: "mission",
          total: 4,
          valid: 2,
          warning: 2,
          failed: 0,
          blocked: 0,
          not_applicable: 0,
          not_run: 0,
          unsupported: 0,
        },
        {
          domain: "system",
          total: 4,
          valid: 2,
          warning: 2,
          failed: 0,
          blocked: 0,
          not_applicable: 0,
          not_run: 0,
          unsupported: 0,
        },
        {
          domain: "regulatory",
          total: 3,
          valid: 1,
          warning: 2,
          failed: 0,
          blocked: 0,
          not_applicable: 0,
          not_run: 0,
          unsupported: 0,
        },
        {
          domain: "safety",
          total: 1,
          valid: 1,
          warning: 0,
          failed: 0,
          blocked: 0,
          not_applicable: 0,
          not_run: 0,
          unsupported: 0,
        },
        {
          domain: "programme",
          total: 3,
          valid: 3,
          warning: 0,
          failed: 0,
          blocked: 0,
          not_applicable: 0,
          not_run: 0,
          unsupported: 0,
        },
      ],
      architecture_summaries: [
        {
          architecture: "hosted_cubelab_iod",
          selected: true,
          mission_status: "warning",
          mission_warning_count: 1,
          mission_total_count: 3,
          system_status: "warning",
          system_warning_count: 1,
          system_total_count: 4,
          safety_reg_status: "valid",
          safety_reg_warning_count: 0,
          safety_reg_total_count: 2,
          programme_status: "valid",
          programme_warning_count: 0,
          programme_total_count: 2,
          payload_triad: {
            bus: "OPEN",
            payload: "INFEASIBLE",
            science: "OPEN",
            evidence_level: "full",
            payload_deferred: false,
            science_deferred: false,
            note: "live payload/science verdict for selected architecture",
          },
          source: "outputs/whiteboard_export.platform_adapter.json:architecture_budgets",
          note: "active scenario (full-fidelity result-store evidence)",
        },
        {
          architecture: "free_flyer_bus",
          selected: false,
          mission_status: "warning",
          mission_warning_count: 1,
          mission_total_count: 3,
          system_status: "failed",
          system_warning_count: 2,
          system_total_count: 4,
          safety_reg_status: "warning",
          safety_reg_warning_count: 1,
          safety_reg_total_count: 2,
          programme_status: "warning",
          programme_warning_count: 1,
          programme_total_count: 2,
          payload_triad: {
            bus: "INFEASIBLE",
            payload: "NA",
            science: "NA",
            evidence_level: "screening",
            payload_deferred: true,
            science_deferred: true,
            note: "select architecture to evaluate live payload/science verdicts",
          },
          source: "outputs/whiteboard_export.platform_adapter.json:architecture_budgets",
          note: "screening-level comparative evidence; select this scenario to run full-fidelity module stack",
        },
      ],
    })),
    getArchitectureCompatibility: vi.fn(async () => ({
      schema_version: "1.0",
      uq_mode: "distribution",
      selected_architecture: "hosted_cubelab_iod",
      selected_concept: "Hosted_IOD",
      selected_launch_vehicle: "Falcon 9 Transporter",
      selected_host_platform_key: "EnduroSat::8U Platform + IFM Nano",
      decision: "conditional",
      decision_reasons: ["Live biology thermal compatibility (37 C +/- 2 C): WORKAROUND"],
      analysis_stack: {
        name: "platform default representative stack",
        uq_mode_default: "distribution",
        entry_tps_fidelity: "engineering_correlation",
        selected_tps_material: "P50",
        module_methods: {},
      },
      accommodation_basis: [
        {
          key: "thermal",
          interface_area: "Thermal authority",
          platform_basis: "Host thermal interface authority not explicit in current ICD data.",
          source: "open interface",
          status: "warning",
          note: null,
        },
      ],
      compatibility_rows: [
        {
          area: "thermal",
          label: "Live biology thermal compatibility (37 C +/- 2 C)",
          criticality: "critical",
          state: "warning",
          is_backed: true,
          has_workaround: true,
          display_state: "WORKAROUND",
          payload_demand: "Maintain 37 C +/- 2 C",
          platform_basis: "Computed thermal margin below zero.",
          limiting_factor: "Thermal margin below zero",
          performance_impact: "Biology operations need duty-cycle workaround windows.",
          evidence_result_id: "system.payload_thermal_control",
          route: "/system/physical-closure",
          action_to_close: "Close thermal authority and workaround with host provider.",
        },
      ],
      open_interface_challenges: [
        {
          key: "open-thermal",
          area: "thermal",
          severity: "high",
          challenge: "Host thermal authority not explicit in ICD data.",
          action_to_close: "Capture host thermal interface authority.",
          owner: "chief engineer",
          route: "/system/physical-closure",
          evidence_result_id: "system.payload_thermal_control",
        },
      ],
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
        name: "platform default representative stack",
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
          interface_focus: ["thermal", "power"],
          source: "scenario.definition.phases",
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
      trace_links: [],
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

describe("DecisionPage", () => {
  beforeEach(() => {
    clearApiResourceCache();
  });

  it("renders architecture compatibility cockpit", async () => {
    const { container } = render(
      <MemoryRouter>
        <DecisionPage view="architecture" />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Mission Scenario Compatibility")).toBeInTheDocument();
    expect(screen.getByText("Payload-to-Platform Compatibility Map")).toBeInTheDocument();
    expect(screen.getAllByText("WORKAROUND").length).toBeGreaterThan(0);
    expect(screen.getByText("ConOps Accommodation")).toBeInTheDocument();
    expect(screen.getByText("Phase Accommodation Matrix")).toBeInTheDocument();
    expect(screen.getByText("Mission Scenario Closure Matrix")).toBeInTheDocument();
    expect(screen.getByText("live BUS roll-up")).toBeInTheDocument();
    expect(screen.getByText("select to evaluate")).toBeInTheDocument();
    expect(screen.getByText("Open Interface Challenges")).toBeInTheDocument();
    expect(screen.getByLabelText("UQ Filter")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Orbit" }));
    const phaseAuthority = screen.getByLabelText("Selected ConOps phase authority");
    expect(phaseAuthority).toHaveTextContent("Scenario definition");
    expect(phaseAuthority).toHaveTextContent("reentry_cubesat");
    expect(phaseAuthority).toHaveTextContent("hosted service provider");
    expect(container.querySelectorAll(".wb-table-wrap").length).toBeGreaterThanOrEqual(2);
    expectWorkflowPageContractZones();
  });

  it("renders gate-readiness board with page-contract zones", async () => {
    const { container } = render(
      <MemoryRouter>
        <DecisionPage view="gate-readiness" />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Gate Readiness")).toBeInTheDocument();
    expect(screen.getAllByText("HOLD").length).toBeGreaterThan(0);
    expect(screen.queryByText("SRR CARRY-FORWARD")).not.toBeInTheDocument();
    expect(screen.getByTestId("zone-decision-header")).toHaveTextContent(
      "Confidence: low",
    );
    expect(screen.getAllByText("regulatory.debris_lifetime").length).toBeGreaterThan(0);
    expect(screen.getByText("SRR Concept Carry-Forward Evidence Readiness")).toBeInTheDocument();
    expect(screen.getByText("SRR Concept Carry-Forward Blocker Register")).toBeInTheDocument();
    expect(container.querySelectorAll(".wb-table-wrap").length).toBeGreaterThanOrEqual(2);
    expectWorkflowPageContractZones();
  });

  it("cites the active controlled-return evidence group at Gate Readiness", async () => {
    const getClosureMock = vi.mocked(platformApiClient.getClosure);
    const baseline = await getClosureMock();
    getClosureMock.mockResolvedValueOnce({
      ...baseline,
      controlled_return: {
        schema_version: "1.0",
        authority: "native",
        run_context: {
          kind: "active_workspace",
          run_id: "wsr-gate-native",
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
        limitations: ["Architecture screening only."],
      },
      gate_conclusion: {
        ...baseline.gate_conclusion,
        status: "blocked",
        verdict: "HOLD",
        confidence: "low",
        controlled_return_status: "blocked",
        controlled_return_result_id: "safety.landing_containment.reentry_cubesat",
        controlled_return_driver:
          "Recovery geometry is OPEN; controlled-return containment and landing authority are blocked.",
      },
    });

    render(
      <MemoryRouter>
        <DecisionPage view="gate-readiness" />
      </MemoryRouter>,
    );

    expect(
      await screen.findByText("Controlled-return evidence citation"),
    ).toBeInTheDocument();
    expect(screen.getByText(/wsr-gate-native \/ reentry_cubesat/)).toBeInTheDocument();
    expect(screen.getByText(/55 parent lineages/)).toBeInTheDocument();
    expect(screen.getByText(/128 P6 samples/)).toBeInTheDocument();
    expect(screen.getByText("c".repeat(64))).toBeInTheDocument();
    getClosureMock.mockResolvedValue(baseline);
  });

  it("falls back to gate-readiness when architecture cockpit flag is disabled", async () => {
    vi.stubEnv("VITE_ENABLE_CONOPS_COCKPIT", "0");
    try {
      render(
        <MemoryRouter>
          <DecisionPage view="architecture" />
        </MemoryRouter>,
      );

      expect(await screen.findByText("Gate Readiness")).toBeInTheDocument();
      expect(screen.getByText(/disabled by feature flag/i)).toBeInTheDocument();
    } finally {
      vi.unstubAllEnvs();
    }
  });
});
