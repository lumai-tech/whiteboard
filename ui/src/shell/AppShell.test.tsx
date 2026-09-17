import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RouterProvider, createMemoryRouter, useOutletContext } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppShell } from "./AppShell";
import type { WorkspaceContext } from "./workspaceContext";

const getRunSummaryV2Mock = vi.fn();
const getWorkspaceSelectionOptionsMock = vi.fn();
const selectScenarioMock = vi.fn();
const getEntryDescentSelectionOptionsMock = vi.fn();
const selectEntryDescentRunMock = vi.fn();

vi.mock("../api/client", () => ({
  platformApiClient: {
    getRunSummaryV2: (...args: unknown[]) => getRunSummaryV2Mock(...args),
    getWorkspaceSelectionOptions: (...args: unknown[]) => getWorkspaceSelectionOptionsMock(...args),
    selectScenario: (...args: unknown[]) => selectScenarioMock(...args),
    getEntryDescentSelectionOptions: (...args: unknown[]) => getEntryDescentSelectionOptionsMock(...args),
    selectEntryDescentRun: (...args: unknown[]) => selectEntryDescentRunMock(...args),
  },
}));

const baseSummary = {
  schema_version: "2.0",
  run_metadata: {
    selected_architecture: "hosted_cubelab_iod",
    selected_concept: "Hosted Demonstrator",
    available_concepts: [
      "Hosted Demonstrator",
      "Hosted Demonstrator Return",
      "Upper-Stage Demonstrator",
      "Bus + Capsule Return",
      "Integrated Return Vehicle",
    ],
    available_launch_vehicles: ["Falcon 9 Transporter"],
    selected_launch_vehicle: "Falcon 9 Transporter",
    available_host_platforms: [
      {
        key: "EnduroSat::8U Platform + IFM Nano",
        label: "EnduroSat 8U Platform + IFM Nano",
      },
    ],
    selected_host_platform_key: "EnduroSat::8U Platform + IFM Nano",
    scenario_parameter_controls: [
      {
        id: "platform_key",
        label: "CubeSat Platform",
        surface: "workspace",
        selection_field: "selected_host_platform_key",
        option_source: "mission.cubesat_platforms",
        option_labels: {},
      },
    ],
    available_requirement_envelopes: ["nominal_37±2", "relaxed_survival_72h"],
    selected_requirement_envelope: "nominal_37±2",
    available_entry_tps_fidelity_methods: [
      "engineering_correlation",
      "engineering_penetration_heuristic",
      "conduction_constant_property",
      "dec_braun_decomposing",
      "cma_charring",
    ],
    selected_entry_tps_fidelity: "engineering_correlation",
    available_tps_materials: ["HARLEM", "P50"],
    selected_tps_material: "HARLEM",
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
  selected_scenario: { slug: "hosted_reentry", configuration: "data_only" },
  available_scenarios: [{ slug: "hosted_reentry", configuration: "data_only" }],
  selected_concept: "Hosted Demonstrator",
  run_context: {
    kind: "active_workspace",
    run_id: "wsr-test-active-run",
    scenario_key: "hosted_reentry",
    scenario_configuration: "data_only",
    body_id: null,
    parent_run_id: null,
    selection_digest: "a".repeat(64),
    dependency_digests: ["b".repeat(64)],
  },
};

const recoverySummary = {
  ...baseSummary,
  run_metadata: {
    ...baseSummary.run_metadata,
    selected_concept: "Hosted Demonstrator Return — Koonibba targeting (synthetic)",
    available_concepts: [
      "Hosted Demonstrator",
      "Hosted Demonstrator Return",
      "Hosted Demonstrator Return — Koonibba (synthetic)",
      "Hosted Demonstrator Return — Azores (synthetic)",
      "Hosted Demonstrator Return — Koonibba targeting (synthetic)",
      "Hosted Demonstrator Return — Azores targeting (synthetic)",
      "Upper-Stage Demonstrator",
      "Bus + Capsule Return",
      "Integrated Return Vehicle",
    ],
  },
  selected_scenario: {
    slug: "hosted_reentry",
    configuration: "controlled_recovery_koonibba_targeting_synthetic",
  },
  selected_concept: "Hosted Demonstrator Return — Koonibba targeting (synthetic)",
};

const workspaceSelectionOptions = {
  schema_version: "2.0" as const,
  families: [
    {
      family: "Hosted Demonstrator",
      default_scenario: { slug: "hosted_reentry", configuration: "data_only" },
      configurations: [{ scenario: { slug: "hosted_reentry", configuration: "data_only" }, display_name: "Hosted Demonstrator" }],
    },
    {
      family: "Hosted Demonstrator Return",
      default_scenario: { slug: "hosted_reentry", configuration: "controlled_land_recovery" },
      configurations: [
        { scenario: { slug: "hosted_reentry", configuration: "controlled_land_recovery" }, display_name: "Hosted Demonstrator Return" },
        { scenario: { slug: "hosted_reentry", configuration: "controlled_recovery_koonibba_targeting_synthetic" }, display_name: "Koonibba review package" },
        { scenario: { slug: "hosted_reentry", configuration: "controlled_recovery_azores_targeting_synthetic" }, display_name: "Azores (synthetic)" },
      ],
    },
    {
      family: "Upper-Stage Demonstrator",
      default_scenario: { slug: "upper_stage_entry_demo", configuration: "nominal" },
      configurations: [{ scenario: { slug: "upper_stage_entry_demo", configuration: "nominal" }, display_name: "Upper-Stage Demonstrator" }],
    },
    {
      family: "Bus + Capsule Return",
      default_scenario: { slug: "bus_capsule_return", configuration: "pioneer" },
      configurations: [{ scenario: { slug: "bus_capsule_return", configuration: "pioneer" }, display_name: "Bus + Capsule Return" }],
    },
    {
      family: "Integrated Return Vehicle",
      default_scenario: { slug: "integrated_return_vehicle", configuration: "replaceable_tps" },
      configurations: [{ scenario: { slug: "integrated_return_vehicle", configuration: "replaceable_tps" }, display_name: "Integrated Return Vehicle" }],
    },
  ],
};

function SelectionRaceHarness(): JSX.Element {
  const workspace = useOutletContext<WorkspaceContext>();
  return (
    <button
      type="button"
      onClick={() => {
        void workspace.applyScenarioSelection("Upper-Stage Demonstrator");
        void workspace.applyScenarioSelection("Integrated Return Vehicle");
      }}
    >
      Start selection race
    </button>
  );
}

function renderShell(initialEntry = "/", indexElement: JSX.Element = <div>Workspace</div>): void {
  const router = createMemoryRouter(
    [
      {
        path: "/",
        element: <AppShell />,
        children: [
          { index: true, element: indexElement },
          { path: "mission/mission-closure", element: <div>Mission Closure workspace</div> },
          { path: "mission/entry-descent", element: <div>Entry &amp; Descent workspace</div> },
        ],
      },
    ],
    { initialEntries: [initialEntry] },
  );
  render(<RouterProvider router={router} />);
}

describe("AppShell", () => {
  beforeEach(() => {
    getRunSummaryV2Mock.mockReset();
    getWorkspaceSelectionOptionsMock.mockReset();
    selectScenarioMock.mockReset();
    getEntryDescentSelectionOptionsMock.mockReset();
    selectEntryDescentRunMock.mockReset();
    getRunSummaryV2Mock.mockImplementation(async () => baseSummary);
    getWorkspaceSelectionOptionsMock.mockResolvedValue(workspaceSelectionOptions);
    selectScenarioMock.mockImplementation(async (...args: unknown[]) => {
      const selectedEnvelope =
        typeof args[4] === "string"
          ? args[4]
          : baseSummary.run_metadata.selected_requirement_envelope;
      return {
        ...baseSummary,
        run_metadata: {
          ...baseSummary.run_metadata,
          selected_tps_material: "P50",
          selected_requirement_envelope: selectedEnvelope,
        },
      };
    });
    getEntryDescentSelectionOptionsMock.mockResolvedValue({
      scenarios: [{ scenario_key: "hosted_reentry", body_id: "reentry_cubesat" }],
      launch_products: [{ product_id: "falcon9_transporter", display_name: "Falcon 9 Transporter", source_digest: "a".repeat(64), nominal_altitude_km: 525, nominal_inclination_deg: 97.5, minimum_altitude_km: 500, maximum_altitude_km: 600, minimum_inclination_deg: 97, maximum_inclination_deg: 98, bound_basis: "catalogue_quoted" }],
      recovery_packages: [{ package_id: "synthetic:koonibba_region_demo_v0", display_name: "Koonibba (synthetic)", maturity: "synthetic_test", source_digest: "b".repeat(64), scenario_keys: ["hosted_reentry"], body_ids: ["reentry_cubesat"] }],
      default_selection: { scenario_key: "hosted_reentry", body_id: "reentry_cubesat", launch_product_id: "falcon9_transporter", recovery_package_id: "synthetic:koonibba_region_demo_v0" },
    });
  });

  it("renders only scenario/launch/host controls and keeps envelope in recompute payload", async () => {
    renderShell();

    const scenarioSelect = (await screen.findByLabelText("Scenario")) as HTMLSelectElement;
    expect(screen.getByText("Workspace run wsr-test-active-run")).toBeInTheDocument();
    const launchSelect = screen.getByLabelText("Launch Vehicle") as HTMLSelectElement;
    const hostSelect = screen.getByLabelText("CubeSat Platform") as HTMLSelectElement;
    await waitFor(() => {
      expect(scenarioSelect.value).toBe("Hosted Demonstrator");
      expect(launchSelect.value).toBe("Falcon 9 Transporter");
      expect(hostSelect.value).toBe("EnduroSat::8U Platform + IFM Nano");
    });
    expect(Array.from(scenarioSelect.options).map((option) => option.text)).toEqual([
      "Hosted Demonstrator",
      "Hosted Demonstrator Return",
      "Upper-Stage Demonstrator",
      "Bus + Capsule Return",
      "Integrated Return Vehicle",
    ]);
    expect(screen.queryByLabelText("UQ")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("TPS Fidelity")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("TPS Material")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Envelope")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Configuration")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Carrier")).not.toBeInTheDocument();
    fireEvent.change(scenarioSelect, { target: { value: "Upper-Stage Demonstrator" } });

    await waitFor(() => {
      expect(selectScenarioMock).toHaveBeenCalledWith(
        "Upper-Stage Demonstrator",
        "Falcon 9 Transporter",
        undefined,
        "EnduroSat::8U Platform + IFM Nano",
        "nominal_37±2",
        "asserted_profile",
        undefined,
        undefined,
        "upper_stage_entry_demo",
        "nominal",
        undefined,
      );
    });
  });

  it("disables shell controls while selection recompute is in flight", async () => {
    let resolveSelect!: (value: typeof baseSummary) => void;
    selectScenarioMock.mockImplementationOnce(
      () =>
        new Promise<typeof baseSummary>((resolve) => {
          resolveSelect = resolve as (value: typeof baseSummary) => void;
        }),
    );

    renderShell();
    const scenarioSelect = await screen.findByLabelText("Scenario");
    const launchSelect = screen.getByLabelText("Launch Vehicle");
    const hostSelect = screen.getByLabelText("CubeSat Platform");

    fireEvent.change(scenarioSelect, { target: { value: "Upper-Stage Demonstrator" } });

    await waitFor(() => {
      expect(scenarioSelect).toBeDisabled();
      expect(launchSelect).toBeDisabled();
      expect(hostSelect).toBeDisabled();
      expect(screen.queryByLabelText("Envelope")).not.toBeInTheDocument();
      expect(screen.getByText(/Refreshing evidence for/i)).toBeInTheDocument();
      expect(document.querySelector(".wb-refresh-banner")?.textContent).toContain(
        "nominal_37±2",
      );
    });

    resolveSelect({
      ...baseSummary,
      run_metadata: {
        ...baseSummary.run_metadata,
        selected_concept: "Upper-Stage Demonstrator",
      },
    });

    await waitFor(() => {
      expect(scenarioSelect).not.toBeDisabled();
    });
  });

  it("uses server-owned stable IDs when a configuration presentation name changes", async () => {
    selectScenarioMock.mockImplementation(async () => {
      getRunSummaryV2Mock.mockImplementation(async () => recoverySummary);
      return recoverySummary;
    });

    renderShell();

    const scenarioSelect = (await screen.findByLabelText("Scenario")) as HTMLSelectElement;
    fireEvent.change(scenarioSelect, { target: { value: "Hosted Demonstrator Return" } });

    const configurationSelect = await screen.findByLabelText("Configuration") as HTMLSelectElement;
    await waitFor(() => {
      expect(scenarioSelect.value).toBe("Hosted Demonstrator Return");
      expect(configurationSelect.value).toBe("controlled_recovery_koonibba_targeting_synthetic");
    });
    expect(Array.from(scenarioSelect.options).map((option) => option.text)).toEqual([
      "Hosted Demonstrator",
      "Hosted Demonstrator Return",
      "Upper-Stage Demonstrator",
      "Bus + Capsule Return",
      "Integrated Return Vehicle",
    ]);
    expect(Array.from(configurationSelect.options).map((option) => option.text)).toEqual([
      "Hosted Demonstrator Return",
      "Koonibba review package",
      "Azores (synthetic)",
    ]);
    expect(selectScenarioMock).toHaveBeenNthCalledWith(
      1,
      "Hosted Demonstrator Return",
      "Falcon 9 Transporter",
      undefined,
      "EnduroSat::8U Platform + IFM Nano",
      "nominal_37±2",
      "asserted_profile",
      undefined,
      undefined,
      "hosted_reentry",
      "controlled_land_recovery",
      undefined,
    );

    fireEvent.change(configurationSelect, {
      target: { value: "controlled_recovery_azores_targeting_synthetic" },
    });

    await waitFor(() => {
      expect(selectScenarioMock).toHaveBeenCalledWith(
        "Hosted Demonstrator Return",
        "Falcon 9 Transporter",
        undefined,
        "EnduroSat::8U Platform + IFM Nano",
        "nominal_37±2",
        "asserted_profile",
        undefined,
        undefined,
        "hosted_reentry",
      "controlled_recovery_azores_targeting_synthetic",
        undefined,
      );
    });
  });

  it("renders a selection API failure and restores the previous validated selection", async () => {
    selectScenarioMock.mockRejectedValueOnce(
      new Error("API 400: selected scenario does not belong to the requested concept"),
    );
    renderShell();

    const scenarioSelect = (await screen.findByLabelText("Scenario")) as HTMLSelectElement;
    fireEvent.change(scenarioSelect, { target: { value: "Upper-Stage Demonstrator" } });

    await waitFor(() => {
      expect(
        screen.getByText("API 400: selected scenario does not belong to the requested concept"),
      ).toBeInTheDocument();
      expect(scenarioSelect.value).toBe("Hosted Demonstrator");
    });
  });

  it("ignores an older generic selection response after a newer selection completes", async () => {
    let resolveOlder!: (value: typeof baseSummary) => void;
    let resolveNewer!: (value: typeof baseSummary) => void;
    const integratedSummary = {
      ...baseSummary,
      run_metadata: {
        ...baseSummary.run_metadata,
        selected_concept: "Integrated Return Vehicle",
      },
      selected_scenario: {
        slug: "integrated_return_vehicle",
        configuration: "replaceable_tps",
      },
      selected_concept: "Integrated Return Vehicle",
    };
    selectScenarioMock
      .mockImplementationOnce(
        () =>
          new Promise<typeof baseSummary>((resolve) => {
            resolveOlder = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise<typeof baseSummary>((resolve) => {
            resolveNewer = resolve;
          }),
      );
    renderShell("/", <SelectionRaceHarness />);

    fireEvent.click(await screen.findByRole("button", { name: "Start selection race" }));
    await waitFor(() => expect(selectScenarioMock).toHaveBeenCalledTimes(2));

    resolveNewer(integratedSummary);
    const scenarioSelect = screen.getByLabelText("Scenario") as HTMLSelectElement;
    await waitFor(() => {
      expect(scenarioSelect.value).toBe("Integrated Return Vehicle");
      expect(scenarioSelect).not.toBeDisabled();
    });

    resolveOlder({
      ...baseSummary,
      run_metadata: { ...baseSummary.run_metadata, selected_concept: "Upper-Stage Demonstrator" },
      selected_scenario: { slug: "upper_stage_entry_demo", configuration: "nominal" },
      selected_concept: "Upper-Stage Demonstrator",
    });
    await waitFor(() => expect(scenarioSelect.value).toBe("Integrated Return Vehicle"));
  });

  it("hydrates and retains the reviewed Entry & Descent stable-ID default", async () => {
    getRunSummaryV2Mock.mockRejectedValue(new Error("generic summary unavailable"));
    selectEntryDescentRunMock.mockResolvedValue({
      context: {
        run_id: "edr-test-run",
        scenario_key: "hosted_reentry",
        body_id: "reentry_cubesat",
        launch_product_id: "falcon9_transporter",
        recovery_package_id: "synthetic:koonibba_region_demo_v0",
        model_versions: ["entry-descent-context-v1"],
        dependency_digests: [],
      },
      summary_record_id: "mission.entry_descent_v2.summary.reentry_cubesat",
      summary_digest: "c".repeat(64),
      state: "complete",
      materialization: "restored_cached_run",
      elapsed_ms: 4,
    });
    renderShell("/mission/entry-descent/");

    await waitFor(() => expect(selectEntryDescentRunMock).toHaveBeenCalledWith({
      scenarioKey: "hosted_reentry",
      bodyId: "reentry_cubesat",
      launchProductId: "falcon9_transporter",
      recoveryPackageId: "synthetic:koonibba_region_demo_v0",
    }));
    expect((screen.getByLabelText("Scenario") as HTMLSelectElement).value).toBe("hosted_reentry");
    expect((screen.getByLabelText("Launch vehicle") as HTMLSelectElement).value).toBe("falcon9_transporter");
    expect((screen.getByLabelText("Target recovery zone") as HTMLSelectElement).value).toBe("synthetic:koonibba_region_demo_v0");
    expect(screen.queryByText("API Error")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("CubeSat Platform")).not.toBeInTheDocument();
    expect(Array.from((screen.getByLabelText("Scenario") as HTMLSelectElement).options).map((option) => option.text)).toEqual([
      "Select reviewed scenario",
      "hosted reentry",
    ]);

    await waitFor(() => {
      expect((screen.getByLabelText("Scenario") as HTMLSelectElement).disabled).toBe(false);
    });
    fireEvent.click(screen.getByRole("link", { name: "Mission Closure" }));
    await screen.findByText("Mission Closure workspace");
    fireEvent.click(screen.getByRole("link", { name: "Entry & Descent" }));
    await screen.findByText("Entry & Descent workspace");
    await waitFor(() => {
      expect((screen.getByLabelText("Scenario") as HTMLSelectElement).value).toBe("hosted_reentry");
    });
    expect(selectEntryDescentRunMock).toHaveBeenCalledTimes(1);
  });
});
