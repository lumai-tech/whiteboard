import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, vi } from "vitest";

import { platformApiClient } from "../api/client";
import { expectWorkflowPageContractZones } from "../test/pageContract";
import PayloadPage from "./PayloadPage";

const applyScenarioSelectionMock = vi.fn(async () => true);
const setInspectorItemMock = vi.fn();
const workspaceContextMock = {
  scenario: "Hosted_IOD",
  uqMode: "Distribution" as const,
  refreshToken: 0,
  launchVehicle: "Falcon 9 Transporter",
  hostPlatformKey: "EnduroSat::8U Platform + IFM Nano",
  requirementEnvelope: "mission-spec",
  requirementEnvelopeOptions: ["nominal_37±2", "relaxed_survival_72h"],
  thermalFidelity: "asserted_profile" as const,
  thermalFidelityOptions: ["asserted_profile", "analytic_orbital_flux"],
  tpsMaterial: "HARLEM",
  entryTpsFidelity: "engineering_correlation" as const,
  applyScenarioSelection: applyScenarioSelectionMock,
  inspectorItem: null,
  setInspectorItem: setInspectorItemMock,
};

vi.mock("../api/client", () => ({
  platformApiClient: {
    getPayloadSurvivalEvidence: vi.fn(async () => ({
      schema_version: "2.0",
      uq_mode: "distribution",
      selected_scenario: { slug: "hosted_reentry", configuration: "data_only" },
      selected_concept: "Hosted_IOD",
      envelope_display_name: "Mission spec",
      envelope_provenance: "mission_derived",
      payload_subverdicts: {
        science_quality: "OPEN",
        survival: "OPEN",
      },
      verdict: {
        bus: "NA",
        payload: "OPEN",
        science: "NA",
        confidence: "medium",
        critical_blocker: "Survival tier source is {placeholder}; obtain sourced requirement.",
      },
      ladder: [
        {
          tier: "science",
          min_c: 35.0,
          max_c: 39.0,
          max_duration_h: null,
          recoverable: null,
          kind: "hard_stop",
          source: "science source",
          is_sourced: true,
          applied_case_ids: ["H1"],
        },
        {
          tier: "survival",
          min_c: 31.0,
          max_c: 43.0,
          max_duration_h: 72.0,
          recoverable: true,
          kind: "hard_stop",
          source: "",
          is_sourced: false,
          applied_case_ids: ["C2", "D2"],
        },
      ],
      excursion: [
        {
          tier: "science",
          delta_c: 2.0,
          max_dwell_h: 0.0,
          observed_case_id: "H1",
          observed_time_to_limit_h: 0.2,
        },
      ],
      thermal_fidelity_method: "asserted_profile",
      thermal_fidelity_rung: "rung 0",
      available_thermal_fidelities: ["asserted_profile", "analytic_orbital_flux"],
      thermal_physics_claims: ["Two-sided margin over bounded host profiles."],
      thermal_limitations: ["Host boundary asserted (first-pass)."],
      thermal_required_inputs: ["standard_case_catalogue host profile"],
      cases: [
        {
          case_id: "H1",
          name: "Steady hot operational",
          powered: true,
          operating_mode: "SCIENCE",
          heater_enabled: true,
          host_env_c: 42,
          host_env_amplitude_k: null,
          host_env_period_min: null,
          host_eq_sunlit_c: null,
          host_eq_eclipse_c: null,
          orbit_altitude_km: 550,
          inclination_deg: 45,
          beta_deg: null,
          attitude: null,
          eclipse_fraction: null,
          host_profile_source: "asserted_profile",
          source: "asserted_profile",
          assumption_class: "rung0_asserted_profile",
          provider_kind: null,
          boundary_source: "asserted_profile",
          host_authority_state: null,
          fidelity_method: "asserted_profile",
          fidelity_rung: "rung 0",
          regime: "hot",
          situation: "Powered hot operational case.",
          tier_applied: "science_quality",
          sample_min_c: 35.0,
          sample_max_c: 67.0,
          final_mean_c: 60.0,
          heater_duty_fraction: 0.0,
          time_to_limit_h: 0.2,
          binds: "hot",
          tier_min_c: 35.0,
          tier_max_c: 39.0,
          margin_k: -28.0,
          hot_margin_k: -28.0,
          cold_margin_k: 0.1,
          simulated_duration_h: 8.0,
          no_crossing_within_simulated: false,
        },
      ],
      heater: {
        installed_w: 2.3,
        required_w: 3.4,
        sufficient: false,
        reference_case_id: "C1",
        reference_duty_fraction: 1.0,
        source: "biological_requirements.thermal_heater_installed_W",
        basis: "first-order steady host-coupling estimate",
        per_case_duty: [{ case_id: "H1", heater_duty_fraction: 0.0 }],
      },
      sun_pointing_whatif: {
        basis: "host-boundary-temperature proxy for attitude",
        host_boundary_delta_c: 8.0,
        case_summaries: [],
        nadir: null,
        sun_pointing: null,
        delta: null,
      },
      free_surface_flux_sensitivity: null,
      hot_margin_k: 1.2,
      cold_margin_k: -4.2,
      gradient_k: 1.2,
      gradient_tolerance_k: 2.0,
      hot_limit_c: 39.0,
      cold_limit_c: 35.0,
      hot_worst_case_id: "H2",
      cold_worst_case_id: "C2",
      band_status: "PENDING",
      biology_limits_source: "requirement_envelope.science_quality (Mission spec)",
      survival_energy_required_wh: 120.0,
      survival_energy_available_wh: 180.0,
      survival_energy_margin_wh: 60.0,
      survival_energy_pass: true,
      survival_energy_basis: "test",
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
          comms_w: 1.5,
          adcs_w: 1.2,
          total_w: 11.54,
          margin_w: -0.54,
          concern: "mode total exceeds kit power budget",
          status: "infeasible",
        },
      ],
      kit_verdict: {
        form_factor: "8U",
        power_budget_w: 11.0,
        power_budget_source: "{placeholder}",
        power_budget_placeholder: true,
        peak_margin_w: -0.54,
        peak_status: "OPEN",
        required_survival_energy_wh: 160.0,
        available_survival_energy_wh: 120.0,
        survival_energy_margin_wh: -40.0,
        survival_status: "OPEN",
        closes_at_kit_class: null,
        battery_capacity_source: "{placeholder}",
      },
      open_actions: [
        "Survival tier source is {placeholder}; obtain sourced requirement.",
      ],
    })),
    getPayloadThermalCase: vi.fn(async () => ({
      case_id: "H1",
      tier_applied: "science_quality",
      tier_min_c: 35.0,
      tier_max_c: 39.0,
      time_to_limit_h: 0.2,
      simulated_duration_h: 8.0,
      crossing_side: "hot",
      crossing_temp_c: 39.0,
      t_h: [0, 1, 2],
      sample_c: [37, 53, 60],
    })),
  },
}));

vi.mock("../shell/workspaceContext", () => ({
  useWorkspaceContext: () => workspaceContextMock,
}));

describe("PayloadPage", () => {
  beforeEach(() => {
    applyScenarioSelectionMock.mockClear();
    setInspectorItemMock.mockClear();
    workspaceContextMock.scenario = "Hosted_IOD";
    workspaceContextMock.requirementEnvelope = "mission-spec";
    workspaceContextMock.requirementEnvelopeOptions = ["nominal_37±2", "relaxed_survival_72h"];
    workspaceContextMock.thermalFidelity = "asserted_profile";
    workspaceContextMock.thermalFidelityOptions = ["asserted_profile", "analytic_orbital_flux"];
  });

  it("renders survival-envelope workflow contract with triad and open action", async () => {
    const { container } = render(
      <MemoryRouter>
        <PayloadPage view="survival-envelope" />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Payload · Survival Envelope")).toBeInTheDocument();
    expect(screen.getByText("PRIMARY EVIDENCE: WORST-CASE GAUGE + LADDER")).toBeInTheDocument();
    expect(screen.getByText("Thermal Worst-Case Gauge")).toBeInTheDocument();
    expect(screen.getByText("Supporting Evidence: Mode-Based Power Ledger")).toBeInTheDocument();
    expect(screen.getByText("Supporting Evidence: Thermal↔Power Coupling")).toBeInTheDocument();
    expect(screen.getByText("Science Hot Margin Remaining")).toBeInTheDocument();
    expect(screen.getByText("+1.2 K")).toBeInTheDocument();
    expect(screen.getByText("Science Cold Limit Missed")).toBeInTheDocument();
    expect(screen.getByText("-4.2 K")).toBeInTheDocument();
    expect(screen.getByText(/35.0 °C minimum/)).toBeInTheDocument();
    expect(screen.queryByText("{PENDING}")).not.toBeInTheDocument();
    expect(screen.getByTestId("zone-supporting-evidence")).toHaveClass(
      "wb-zone-supporting-grid--stack",
    );
    expect(container.querySelectorAll(".wb-answer-tile")).toHaveLength(5);
    expect(screen.getAllByText("BUS").length).toBeGreaterThan(0);
    expect(screen.getAllByText("SCIENCE").length).toBeGreaterThan(0);
    expect(screen.getByText("Payload Survival Actions")).toBeInTheDocument();
    expect(
      screen.getAllByText("Survival tier source is {placeholder}; obtain sourced requirement.").length,
    ).toBeGreaterThan(0);
    expectWorkflowPageContractZones();
  });

  it("re-queries payload survival evidence when local UQ filter changes", async () => {
    const getPayloadSurvivalEvidenceMock = vi.mocked(platformApiClient.getPayloadSurvivalEvidence);
    render(
      <MemoryRouter>
        <PayloadPage view="survival-envelope" />
      </MemoryRouter>,
    );

    await screen.findByText("Payload · Survival Envelope");
    fireEvent.change(screen.getByLabelText("UQ Filter"), {
      target: { value: "Sensitivity" },
    });

    await waitFor(() => {
      expect(getPayloadSurvivalEvidenceMock).toHaveBeenLastCalledWith(
        "Hosted_IOD",
        "sensitivity",
      );
    });
  });

  it("renders requirement envelope selector on payload board and routes changes through workspace selection", async () => {
    render(
      <MemoryRouter>
        <PayloadPage view="survival-envelope" />
      </MemoryRouter>,
    );

    const envelopeSelect = (await screen.findByLabelText(
      "Requirement Envelope",
    )) as HTMLSelectElement;
    expect(envelopeSelect.value).toBe("mission-spec");
    const optionValues = Array.from(envelopeSelect.options).map((option) => option.value);
    expect(optionValues).toEqual(["mission-spec", "nominal_37±2", "relaxed_survival_72h"]);

    fireEvent.change(envelopeSelect, { target: { value: "relaxed_survival_72h" } });

    await waitFor(() => {
      expect(applyScenarioSelectionMock).toHaveBeenCalledWith(
        "Hosted_IOD",
        undefined,
        undefined,
        "relaxed_survival_72h",
        "asserted_profile",
      );
    });
  });

  it("renders thermal fidelity selector on payload board and routes changes through workspace selection", async () => {
    render(
      <MemoryRouter>
        <PayloadPage view="survival-envelope" />
      </MemoryRouter>,
    );

    const fidelitySelect = (await screen.findByLabelText(
      "Thermal Fidelity",
    )) as HTMLSelectElement;
    expect(fidelitySelect.value).toBe("asserted_profile");
    fireEvent.change(fidelitySelect, { target: { value: "analytic_orbital_flux" } });

    await waitFor(() => {
      expect(applyScenarioSelectionMock).toHaveBeenCalledWith(
        "Hosted_IOD",
        undefined,
        undefined,
        "mission-spec",
        "analytic_orbital_flux",
      );
    });
  });

  it("focuses a case and renders transient plot", async () => {
    render(
      <MemoryRouter>
        <PayloadPage view="survival-envelope" />
      </MemoryRouter>,
    );

    await screen.findByText("Payload · Survival Envelope");
    fireEvent.click(screen.getByRole("button", { name: /H1/i }));

    expect(await screen.findByTestId("thermal-transient-plot")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /< all cases/i })).toBeInTheDocument();
  });
});
