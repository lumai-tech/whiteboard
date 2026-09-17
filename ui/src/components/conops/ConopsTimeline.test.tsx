import { render, screen } from "@testing-library/react";
import { vi } from "vitest";

import { ConopsTimeline } from "./ConopsTimeline";

vi.mock("../charts/PlotlyFigure", () => ({
  PlotlyFigure: () => <div data-testid="plotly-figure" />,
}));

describe("ConopsTimeline", () => {
  it("uses phase-order axis when timing basis is ordinal-only", () => {
    render(
      <ConopsTimeline
        rows={[
          {
            id: "phase-orbit",
            label: "Orbit",
            lane: "operations",
            phase_index_start: 0,
            phase_index_end: 1,
            start_day: 0,
            end_day: 60,
            timing_basis: "ordinal-only",
            mode: "Orbit",
            state: "warning",
            related_areas: ["thermal"],
            evidence_result_id: "system.payload_thermal_control",
            duration_basis: "test",
            source_evidence_ids: [],
            power_demand_w: null,
            power_available_w: null,
            data_generated_mb: null,
            downlink_capacity_mb: null,
            recurring_activity: false,
          },
        ]}
      />,
    );

    expect(screen.getByText(/Axis: Phase Order\./i)).toBeInTheDocument();
    expect(screen.getByText(/phase order only/i)).toBeInTheDocument();
    expect(screen.getByTestId("plotly-figure")).toBeInTheDocument();
  });

  it("uses mission-day axis for day-based timing evidence", () => {
    render(
      <ConopsTimeline
        rows={[
          {
            id: "phase-orbit",
            label: "Orbit",
            lane: "operations",
            phase_index_start: 0,
            phase_index_end: 1,
            start_day: 0,
            end_day: 60,
            timing_basis: "actual",
            mode: "Orbit",
            state: "valid",
            related_areas: ["thermal"],
            evidence_result_id: "system.payload_thermal_control",
            duration_basis: "test",
            source_evidence_ids: [],
            power_demand_w: null,
            power_available_w: null,
            data_generated_mb: null,
            downlink_capacity_mb: null,
            recurring_activity: false,
          },
        ]}
      />,
    );

    expect(screen.getByText(/Axis: Mission Day\./i)).toBeInTheDocument();
    expect(screen.getByText(/mission day bounds/i)).toBeInTheDocument();
  });
});
