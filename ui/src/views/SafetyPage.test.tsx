import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, vi } from "vitest";

import { platformApiClient } from "../api/client";
import { clearApiResourceCache } from "../hooks/useApiResource";
import { expectWorkflowPageContractZones } from "../test/pageContract";
import SafetyPage from "./SafetyPage";

vi.mock("../components/charts/PlotlyFigure", () => ({
  PlotlyFigure: () => <div data-testid="reentry-dispersion-figure" />,
}));

vi.mock("../api/client", () => ({
  platformApiClient: {
    getRunSummaryV2: vi.fn(async () => ({
      schema_version: "2.0",
      run_metadata: {},
      stack_metadata: {},
      result_count: 16,
      status_counts: {
        valid: 2,
        warning: 1,
        failed: 0,
        not_applicable: 0,
        not_run: 0,
        blocked: 1,
        unsupported: 0,
      },
      warning_count: 0,
      error_count: 0,
      selected_scenario: null,
      available_scenarios: [],
      selected_concept: "Bus + Capsule Return",
    })),
    getClosure: vi.fn(async () => ({
      schema_version: "1.0",
      result_count: 16,
      status_counts: {
        valid: 2,
        warning: 1,
        failed: 0,
        not_applicable: 0,
        not_run: 0,
        blocked: 1,
        unsupported: 0,
      },
      domains: [],
      blockers: ["regulatory.debris_lifetime"],
    })),
    getResultById: vi.fn(async (id: string) => ({
      id,
      module_id: `${id}.low`,
      status: "warning",
      values: { sample_metric: 1.2 },
      units: { sample_metric: "n/a" },
      warnings: [],
      assumptions: [],
      provenance: {},
      dependencies: [],
    })),
    getMissionClosureEvidence: vi.fn(async () => ({
      schema_version: "1.0",
      uq_mode: "distribution",
      selected_architecture: "free_flyer_bus",
      selected_concept: "Free_Flyer_Bus",
      principal_question: "mission closure",
      verdict: "OPEN",
      confidence: "medium",
      critical_blocker: "EIP confidence",
      driver_rows: [],
      open_items: [],
      assumptions: [],
      selected_scenario_assumptions: [],
      orbit_access: {
        launch_vehicle: "Transporter",
        launch_provider: "Provider",
        launch_schedule: "TBD",
        launch_rideshare: true,
        selected_launch_nominal_inclination_deg: 97.5,
        selected_launch_nominal_altitude_km: 525,
        selected_platform_vendor: "EnduroSat",
        selected_platform_model: "8U",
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
        notes: [],
      },
      visibility_handoff_result_id: "mission.visibility_contact_windows",
      safety_handoff_result_id: "regulatory.debris_lifetime",
    })),
    getSafetyReentryDispersionPlot: vi.fn(async () => ({
      schema_version: "1.0",
      plot_id: "safety.reentry_dispersion",
      concept: "Hosted_IOD",
      mode: "distribution",
      figure: { data: [], layout: {} },
      notes: [],
    })),
    getSafetyReentryEvidence: vi.fn(async () => ({
      schema_version: "1.0",
      evidence_authority: "legacy_adapter" as const,
      legacy_adapter_id: "controlled_return_v1",
      verdict: null,
      confidence: null,
      critical_blocker: null,
      decision_drivers: [],
      controlled_return: null,
      selected_architecture: "free_flyer_bus",
      selected_concept: "Free_Flyer_Bus",
      selected_launch_vehicle: "Transporter",
      selected_host_platform_key: "EnduroSat::8U",
      mission_handoff_result_id: "mission.visibility_contact_windows",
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
      eip_lat_deg: 36.97,
      eip_lon_deg: -25.17,
      nominal_fpa_deg: -1.8,
      nominal_velocity_ms: 7836,
      ballistic_coefficient_kg_m2: 32.1,
      entry_mass_kg: 1.4,
      drag_coefficient_cd: 1.6,
      reference_diameter_m: 0.2,
      recovery_lat_deg: 36.97,
      recovery_lon_deg: -25.17,
      entry_downrange_km: 2100,
      recovery_distance_km: 14.2,
      sigma_lat_m: 285,
      sigma_lon_m: 165,
      ellipse_major_axis_m: 1140,
      ellipse_minor_axis_m: 660,
      ellipse_area_km2: 0.59,
      sample_count: 40,
      feasible_count: 38,
      expected_casualty_ec: 8.7e-5,
      expected_casualty_threshold: 1e-4,
      expected_casualty_margin: 1.3e-5,
      population_zone: "Santa Maria",
      population_density_per_km2: 12.4,
      estimated_population_in_ellipse: 7.3,
      population_zones: [
        {
          zone_id: "azores",
          name: "Santa Maria",
          radius_km: 50,
          distance_to_eip_km: 12,
          population_density_per_km2: 12.4,
          estimated_population_in_ellipse: 7.3,
          source: "census",
          confidence: "HIGH",
          matched: true,
        },
      ],
      recovery_targeting: {
        status: "warning",
        result_id: "mission.recovery_targeting",
        zone_id: "azores_maritime_recovery_zone",
        zone_label: "Azores Maritime Recovery Zone",
        zone_maturity: "provisional_screening",
        plane_access: true,
        plane_access_margin_deg: 46.15,
        containment_probability: 0.1833333333,
        containment_threshold: 0.95,
        targeting_closed: false,
      },
      return_vehicle_guidance_targeting: {
        id: "safety.return_vehicle_guidance_targeting",
        module_id: "safety.return_vehicle_guidance_targeting.screening",
        status: "warning",
        values: {
          boundary: "generic ballistic dispersion is not guidance-qualified cross-range closure",
        },
        units: {},
        warnings: ["guidance authority remains open"],
        assumptions: [],
        provenance: {},
        dependencies: ["mission.recovery_targeting"],
      },
      notes: [],
    })),
  },
}));

describe("SafetyPage", () => {
  beforeEach(() => {
    clearApiResourceCache();
  });

  it("fails closed when Re-entry Safety is not applicable", async () => {
    const getSafetyReentryEvidenceMock = vi.mocked(
      platformApiClient.getSafetyReentryEvidence,
    );
    const baseline = await getSafetyReentryEvidenceMock();
    getSafetyReentryEvidenceMock.mockRejectedValueOnce(
      new Error(
        'API 404: {"detail":"Re-entry Safety is not applicable to the selected scenario"}',
      ),
    );

    render(<SafetyPage view="reentry-safety" />);

    expect(await screen.findByTestId("zone-decision-header")).toHaveTextContent(
      "Verdict: NOT APPLICABLE",
    );
    expect(screen.getByTestId("zone-primary-evidence")).toHaveTextContent(
      "Re-entry Safety is not applicable to the selected scenario",
    );
    expect(screen.queryByText("Ec Headline")).not.toBeInTheDocument();
    expect(screen.queryByText("Regulator Threshold Snapshot")).not.toBeInTheDocument();
    expect(screen.queryByTestId("reentry-dispersion-figure")).not.toBeInTheDocument();
    getSafetyReentryEvidenceMock.mockResolvedValue(baseline);
  });

  it("renders native trajectory evidence without a legacy landing ellipse", async () => {
    const getSafetyReentryEvidenceMock = vi.mocked(
      platformApiClient.getSafetyReentryEvidence,
    );
    const baseline = await getSafetyReentryEvidenceMock();
    getSafetyReentryEvidenceMock.mockResolvedValueOnce({
      ...baseline,
      evidence_authority: "native",
      legacy_adapter_id: null,
      verdict: "HOLD",
      confidence: "low",
      critical_blocker: "Recovery geometry authority",
      decision_drivers: [
        {
          key: "trajectory_population",
          label: "Entry/descent trajectory population",
          status: "warning",
          value: "55 retained parent lineages",
          detail: "The same body-owned lineage population is used by entry, descent and Safety.",
          evidence: "mission.entry_interface.reentry_cubesat + mission.entry_descent.reentry_cubesat",
          action_to_close: "Replace screening inputs with provider evidence.",
        },
        {
          key: "recovery_geometry",
          label: "Recovery geometry authority",
          status: "blocked",
          value: "open:koonibba_region_australia | open",
          detail: "No landing ellipse is authorised while geometry is OPEN.",
          evidence: "safety.landing_containment.reentry_cubesat",
          action_to_close: "Supply an approved recovery polygon.",
        },
      ],
      controlled_return: {
        schema_version: "1.0",
        authority: "native",
        run_context: {
          kind: "active_workspace",
          run_id: "wsr-native-test",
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
      dispersion_result_id: "mission.coupled_dispersion.reentry_cubesat",
      eip_source_result_ids: [
        "mission.entry_interface.reentry_cubesat",
        "mission.entry_descent.reentry_cubesat",
        "safety.landing_containment.reentry_cubesat",
        "mission.coupled_dispersion.reentry_cubesat",
      ],
      ellipse_major_axis_m: null,
      ellipse_minor_axis_m: null,
      ellipse_area_km2: null,
      population_zone: null,
      population_zones: [],
      recovery_targeting: null,
      return_vehicle_guidance_targeting: null,
    });

    render(<SafetyPage view="reentry-safety" />);

    expect(await screen.findByText("Native body-scoped chain")).toBeInTheDocument();
    expect(screen.getByTestId("zone-decision-header")).toHaveTextContent("Verdict: HOLD");
    expect(screen.getAllByText(/55 retained parent lineages/).length).toBeGreaterThan(0);
    expect(screen.getByText(/128 samples from 55 parent lineages/)).toBeInTheDocument();
    expect(screen.getAllByText(/open:koonibba_region_australia/).length).toBeGreaterThan(0);
    expect(screen.queryByText("2σ landing ellipse (major x minor)")).not.toBeInTheDocument();
    expect(screen.queryByText("Santa Maria")).not.toBeInTheDocument();
    expect(screen.queryByText(/Legacy controlled-return projection/)).not.toBeInTheDocument();
    getSafetyReentryEvidenceMock.mockResolvedValue(baseline);
  });

  it("removes prior dispersion evidence when the current request is unavailable", async () => {
    const getSafetyReentryEvidenceMock = vi.mocked(
      platformApiClient.getSafetyReentryEvidence,
    );
    const baseline = await getSafetyReentryEvidenceMock();
    getSafetyReentryEvidenceMock
      .mockResolvedValueOnce(baseline)
      .mockResolvedValueOnce({
        ...baseline,
        eip_lat_deg: null,
        eip_lon_deg: null,
        ellipse_area_km2: null,
        population_zone: null,
        population_zones: baseline.population_zones,
      });
    const getDispersionPlotMock = vi.mocked(
      platformApiClient.getSafetyReentryDispersionPlot,
    );
    getDispersionPlotMock
      .mockResolvedValueOnce({
        schema_version: "1.0",
        plot_id: "safety.reentry_dispersion",
        concept: "Hosted_IOD",
        mode: "distribution",
        figure: { data: [], layout: {} },
        notes: [],
      })
      .mockRejectedValueOnce(
        new Error(
          "API 404: no applicable safety.reentry_dispersion result for the active scenario",
        ),
      );
    render(<SafetyPage view="reentry-safety" />);

    expect(
      await screen.findByTestId("reentry-dispersion-figure"),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("UQ Filter"), {
      target: { value: "Sensitivity" },
    });

    expect(
      await screen.findByText(
        /no applicable safety\.reentry_dispersion result for the active scenario/i,
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("reentry-dispersion-figure"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Population-zone basis unavailable; active EIP, footprint, and regulator-facing density evidence are required.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("Santa Maria")).not.toBeInTheDocument();
    getSafetyReentryEvidenceMock.mockResolvedValue(baseline);
  });

  it("renders re-entry safety workflow page contract", async () => {
    render(<SafetyPage view="reentry-safety" />);

    expect(await screen.findByText("Re-entry Safety")).toBeInTheDocument();
    expect(
      screen.getByText("PRIMARY EVIDENCE: EIP -> LANDING ELLIPSE REGULATORY CHAIN"),
    ).toBeInTheDocument();
    expect(screen.getByText("Regulator Threshold Snapshot")).toBeInTheDocument();
    expect(screen.getByText("Footprint Coupling Snapshot")).toBeInTheDocument();
    expect(screen.getByText(/Legacy controlled-return projection/)).toHaveTextContent(
      "controlled_return_v1",
    );
    expect(screen.getByText(/Azores Maritime Recovery Zone/)).toBeInTheDocument();
    expect(screen.getByTestId("zone-decision-header")).toHaveTextContent(
      "Verdict: OPEN",
    );
    expect(screen.getByText("Recovery Targeting")).toBeInTheDocument();
    expect(screen.getByText("18.3% inside")).toBeInTheDocument();
    expect(screen.getByText("18.3% vs 95% threshold")).toBeInTheDocument();
    expect(
      screen.getByText(/Screening only — provider state vector/),
    ).toBeInTheDocument();
    expect(screen.getByText("Guidance-targeting boundary")).toBeInTheDocument();
    expect(screen.getByText("Population Zone Basis")).toBeInTheDocument();
    expect(screen.getByText("Engineering Evidence Gaps")).toBeInTheDocument();
    expect(screen.queryByText("Regulatory Critical Path")).not.toBeInTheDocument();
    expect(screen.queryByText(/Critical path:/i)).not.toBeInTheDocument();
    expectWorkflowPageContractZones();
  });

  it("renders orbital/spectrum workflow page contract", async () => {
    render(<SafetyPage view="orbital-spectrum" />);

    expect(await screen.findByText("Orbital / Spectrum")).toBeInTheDocument();
    expect(
      screen.getByText("PRIMARY EVIDENCE: ORBITAL + SPECTRUM COMPLIANCE ARGUMENT"),
    ).toBeInTheDocument();
    expect(screen.getByText("Orbital Compliance Chain")).toBeInTheDocument();
    expect(screen.getByText("Technical Evidence Inspection")).toBeInTheDocument();
    expect(screen.getByText("Orbital/Spectrum Delivery Snapshot")).toBeInTheDocument();
    expect(screen.getByText("Regulator Threshold Snapshot")).toBeInTheDocument();
    expectWorkflowPageContractZones();
  });

  it("re-queries safety evidence when local UQ filter changes", async () => {
    const getMissionClosureEvidenceMock = vi.mocked(platformApiClient.getMissionClosureEvidence);
    render(<SafetyPage view="reentry-safety" />);

    await screen.findByText("Re-entry Safety");
    fireEvent.change(screen.getByLabelText("UQ Filter"), {
      target: { value: "Sensitivity" },
    });

    await waitFor(() => {
      expect(getMissionClosureEvidenceMock).toHaveBeenLastCalledWith(
        undefined,
        "sensitivity",
      );
    });
  });
});
