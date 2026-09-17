import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, vi } from "vitest";

import { platformApiClient } from "../api/client";
import { expectWorkflowPageContractZones } from "../test/pageContract";
import ProgrammePage from "./ProgrammePage";

const applyScenarioConfigurationMock = vi.hoisted(() => vi.fn(async () => true));
const workspaceMock = vi.hoisted(() => ({
  scenario: "Hosted Demonstrator",
  scenarioSlug: "hosted_reentry",
  scenarioConfiguration: "data_only",
  scenarioParameterControls: [] as Array<{
    id: string;
    label: string;
    surface: "workspace" | "programme";
    selection_field: "selected_host_platform_key" | "scenario_configuration";
    option_source: string;
    option_labels: Record<string, string>;
  }>,
  uqMode: "Distribution" as const,
  refreshToken: 0,
  setInspectorItem: vi.fn(),
  applyScenarioConfiguration: applyScenarioConfigurationMock,
}));

vi.mock("../shell/workspaceContext", () => ({
  useWorkspaceContext: () => workspaceMock,
}));

vi.mock("../api/client", () => ({
  platformApiClient: {
    getProgrammeEvidence: vi.fn(async () => ({
      schema_version: "1.0",
      selected_architecture: "hosted_cubelab_iod",
      cost_topdown: {
        id: "programme.cost_topdown",
        module_id: "programme.cost_topdown.low",
        status: "warning",
        values: {
          total_GBP: 1740000,
          funding_envelope_GBP: 2000000,
        },
        units: {
          total_GBP: "GBP",
          funding_envelope_GBP: "GBP",
        },
        warnings: [],
        assumptions: [],
        provenance: {},
        dependencies: [],
      },
      schedule_critical_path: {
        id: "programme.schedule_critical_path",
        module_id: "programme.schedule_critical_path.low",
        status: "warning",
        values: {
          critical_path_weeks: 58,
        },
        units: {
          critical_path_weeks: "weeks",
        },
        warnings: ["critical path above planning threshold"],
        assumptions: [],
        provenance: {},
        dependencies: [],
      },
      risk_gate_readiness: {
        id: "programme.risk_gate_readiness",
        module_id: "programme.risk_gate_readiness.screening",
        status: "valid",
        values: {
          open_risk_count: 2,
        },
        units: {},
        warnings: [],
        assumptions: [],
        provenance: {},
        dependencies: [],
      },
      cost_driver_rows: [
        {
          row_id: "host-anchor",
          pbs_item: "Host Mission Service",
          cost_driver: "All-up hosted payload mission benchmark",
          basis: "Provider engagement context",
          amount_gbp: 1200000,
          schedule_package: "host contract package",
          closure_driver: "mission",
          source: "programme.actions.assumption",
          confidence: "context",
          state: "assumption",
        },
        {
          row_id: "mait",
          pbs_item: "MAIT Aggregate",
          cost_driver: "Manufacture, assembly, integration, and test exposure",
          basis: "programme_direct_costs aggregate",
          amount_gbp: 350000,
          schedule_package: "manufacture -> assembly -> integration -> test",
          closure_driver: "programme",
          source: "mission.cost_model.programme_direct_costs",
          confidence: "mixed",
          state: "evidence",
        },
      ],
      schedule_tasks: [
        {
          task_id: "supplier_downselect",
          task_name: "Supplier Downselect",
          start_date: "2026-07-01",
          end_date: "2026-07-22",
          duration_weeks: 3,
          owner: "Supply Chain Lead",
          predecessor_task_id: "srr_package",
          successor_task_id: "manufacture",
          float_weeks: 0,
          critical: true,
          status: "warning",
          linked_cost_rows: ["host-anchor"],
          linked_pbs_items: ["Host Mission Service"],
        },
      ],
      launch_cost_per_kg_low_gbp: 8000,
      launch_cost_per_kg_high_gbp: 15000,
      hosted_all_up_anchor_gbp: 1200000,
      hosted_all_up_anchor_half_range_gbp: 300000,
      trade_study_topdown_p50_gbp: 1736500,
      trade_study_best_config_cost_gbp: 480000,
      integrated_reuse_screening: null,
      mission_programme_inputs: {
        funding_envelope_GBP: 3000000,
      },
      cost_reconciliation: {
        selected_concept: "Hosted_IOD",
        launch_mass_basis_kg: 84,
        bottom_up_evidence_total_gbp: 1640000,
        topdown_p50_gbp: 1736500,
        direct_config_cost_gbp: 480000,
        hosted_anchor_gbp: 1200000,
        hosted_anchor_delta_gbp: 536500,
        direct_vs_topdown_delta_gbp: 1256500,
        launch_parametric_low_gbp: 672000,
        launch_parametric_high_gbp: 1260000,
        mission_launch_cost_gbp: 250000,
        mait_exposure_gbp: 350000,
        launch_double_count_risk: true,
        launch_double_count_note:
          "Hosted all-up anchor includes launch scope; reconcile standalone launch line items before gate pack closure.",
      },
      procurement_maturity: [
        {
          stage: "RFQ Needed",
          status: "blocked",
          row_count: 1,
          exposure_gbp: 250000,
          note: "No supplier-backed evidence in current record.",
        },
        {
          stage: "Milestone-Linked Evidence",
          status: "valid",
          row_count: 2,
          exposure_gbp: 950000,
          note: "Mapped to mission milestone packages and gate sequencing.",
        },
      ],
      method_exposure: [
        {
          method: "Milestone Bottom-Up",
          status: "valid",
          row_count: 3,
          exposure_gbp: 960000,
          share_pct: 55.3,
          note: "Work-package grounded rows linked to milestone schedule evidence.",
        },
        {
          method: "Context / Anchor Assumption",
          status: "warning",
          row_count: 2,
          exposure_gbp: 780000,
          share_pct: 44.7,
          note: "Context anchors support decision framing but are not closeout evidence.",
        },
      ],
    })),
  },
}));

describe("ProgrammePage", () => {
  beforeEach(() => {
    workspaceMock.scenario = "Hosted Demonstrator";
    workspaceMock.scenarioSlug = "hosted_reentry";
    workspaceMock.scenarioConfiguration = "data_only";
    workspaceMock.scenarioParameterControls = [];
    workspaceMock.refreshToken = 0;
    applyScenarioConfigurationMock.mockClear();
  });

  it("renders the programme workflow evidence surfaces", async () => {
    render(<ProgrammePage view="actions-schedule" />);
    expect(await screen.findByText("Actions & Schedule")).toBeInTheDocument();
    expect(
      screen.getByText("PRIMARY EVIDENCE: COST MODEL CLOSURE BOARD"),
    ).toBeInTheDocument();
    expect(screen.getByText("Bottom-Up Cost Structure")).toBeInTheDocument();
    expect(screen.getByText("Top-Down Reconciliation")).toBeInTheDocument();
    expect(screen.getByText("Cost Model Confidence Profile")).toBeInTheDocument();
    expect(screen.getByText("Supporting Evidence: Schedule Coupling")).toBeInTheDocument();
    expect(
      screen.getByText("Supporting Evidence: Launch + Procurement Integrity"),
    ).toBeInTheDocument();
    expect(screen.getByText("Schedule Impact Snapshot")).toBeInTheDocument();
    expect(screen.getByText("Launch Assumption Integrity")).toBeInTheDocument();
    expect(screen.getByText("Procurement Maturity Snapshot")).toBeInTheDocument();
    expect(screen.getByText("Largest Cost Drivers")).toBeInTheDocument();
    expect(screen.getAllByText("Programme Open Items").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Host Mission Service").length).toBeGreaterThan(0);
    expectWorkflowPageContractZones();
  });

  it("re-queries programme evidence when local UQ filter changes", async () => {
    const getProgrammeEvidenceMock = vi.mocked(platformApiClient.getProgrammeEvidence);
    render(<ProgrammePage view="actions-schedule" />);

    await screen.findByText("Actions & Schedule");
    fireEvent.change(screen.getByLabelText("UQ Filter"), {
      target: { value: "Sensitivity" },
    });

    await waitFor(() => {
      expect(getProgrammeEvidenceMock).toHaveBeenLastCalledWith(
        "Hosted Demonstrator",
        "sensitivity",
      );
    });
  });

  it("offers reuse strategy as a Programme trade for the integrated vehicle", async () => {
    workspaceMock.scenario = "Integrated Return Vehicle";
    workspaceMock.scenarioSlug = "integrated_return_vehicle";
    workspaceMock.scenarioConfiguration = "replaceable_tps";
    workspaceMock.scenarioParameterControls = [
      {
        id: "reuse_strategy",
        label: "TPS Operations Strategy",
        surface: "programme",
        selection_field: "scenario_configuration",
        option_source: "data/catalogue/reuse/integrated_return_vehicle.yaml#configurations",
        option_labels: {
          replaceable_tps: "Replace after each flight",
          reusable_tps: "Inspect, refurbish, and reuse",
        },
      },
    ];

    render(<ProgrammePage view="actions-schedule" />);
    const strategy = (await screen.findByLabelText("TPS Operations Strategy")) as HTMLSelectElement;

    expect(strategy.value).toBe("replaceable_tps");
    fireEvent.change(strategy, { target: { value: "reusable_tps" } });

    await waitFor(() => {
      expect(applyScenarioConfigurationMock).toHaveBeenCalledWith("reusable_tps");
    });
  });
});
