import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";

import { platformApiClient } from "../api/client";
import { expectWorkflowPageContractZones } from "../test/pageContract";
import PayloadScienceReturnPage from "./PayloadScienceReturnPage";

vi.mock("../api/client", () => ({
  platformApiClient: {
    getPayloadScienceReturn: vi.fn(async () => ({
      schema_version: "2.0",
      uq_mode: "distribution",
      selected_scenario: { slug: "hosted_reentry", configuration: "data_only" },
      selected_concept: "Hosted_IOD",
      verdict: "OPEN",
      confidence: "medium",
      critical_blocker:
        "Host cadence unsourced: contact_windows_per_day is null for selected architecture; science return stays OPEN.",
      storage_peak_pct: null,
      storage_series: [],
      gen_per_orbit_mb: 0.25,
      downlink_per_orbit_mb: null,
      net_per_orbit_mb: null,
      tiers: {
        l0: null,
        l1: null,
        l2: null,
        l3: null,
        l0_state: "na",
        l1_state: "na",
        l2_state: "na",
        l3_state: "na",
      },
      generation_sources: [],
      mvp_returns: null,
      link_margin_db: 14.0,
      downlink_rate_kbps: 9.6,
      contact_windows_per_day: null,
      contact_duration_min: 12.0,
      storage_capacity_gb: 2.0,
      total_generation_kbps: 0.55,
      tier_split_source: "data/catalogue/biology/science_return_assumptions.yaml",
      sources: ["mission.vehicle.payload.science_data_rate_kbps"],
      open_actions: [
        "Host cadence unsourced: contact_windows_per_day is null for selected architecture; science return stays OPEN.",
      ],
    })),
  },
}));

describe("PayloadScienceReturnPage", () => {
  it("renders science-return workflow contract and explicit OPEN action", async () => {
    render(<PayloadScienceReturnPage />);

    expect(await screen.findByText("Payload · Science Return")).toBeInTheDocument();
    expect(screen.getByText("PRIMARY EVIDENCE: DATA BUDGET WATERFALL")).toBeInTheDocument();
    expect(screen.getByText("Payload Science Return Actions")).toBeInTheDocument();
    expect(
      screen.getAllByText(
        "Host cadence unsourced: contact_windows_per_day is null for selected architecture; science return stays OPEN.",
      ).length,
    ).toBeGreaterThan(0);
    expectWorkflowPageContractZones();
  });

  it("re-queries science-return evidence when local UQ filter changes", async () => {
    const getPayloadScienceReturnMock = vi.mocked(platformApiClient.getPayloadScienceReturn);
    render(<PayloadScienceReturnPage />);

    await screen.findByText("Payload · Science Return");
    fireEvent.change(screen.getByLabelText("UQ Filter"), {
      target: { value: "Sensitivity" },
    });

    await waitFor(() => {
      expect(getPayloadScienceReturnMock).toHaveBeenLastCalledWith(
        undefined,
        "sensitivity",
      );
    });
  });
});
