import { render, screen } from "@testing-library/react";

import type { AnalysisResultRecord } from "../api/contracts";
import { ResultRecordCard } from "./ResultRecordCard";

function record(values: Record<string, unknown>): AnalysisResultRecord {
  return {
    id: "mission.coupled_dispersion.reentry_cubesat",
    module_id: "mission.oed_coupled_dispersion.screening",
    status: "warning",
    values,
    units: {},
    warnings: [],
    assumptions: [],
    dependencies: [],
    provenance: {},
  } as unknown as AnalysisResultRecord;
}

describe("ResultRecordCard", () => {
  it("renders a small object array as a table rather than stringified JSON", () => {
    render(
      <ResultRecordCard
        title="P6 Coupled Dispersion — Detailed Evidence"
        record={record({
          error_budget: [
            { group: "Injection", standard_deviation: 0.01, variance_fraction: 0.0081 },
            { group: "Wind north", standard_deviation: 1.0, variance_fraction: 0.0177 },
          ],
        })}
      />,
    );

    expect(screen.getByText("ERROR BUDGET · 2 rows")).toBeInTheDocument();
    expect(screen.getByText("STANDARD DEVIATION")).toBeInTheDocument();
    expect(screen.getByText("Injection")).toBeInTheDocument();
    expect(screen.getByText("Wind north")).toBeInTheDocument();
  });

  it("describes a large sample population instead of enumerating it", () => {
    const samples = Array.from({ length: 128 }, (_, index) => ({
      sample_id: `p6-${index}`,
      terminal_outcome: "recovery_geometry_open",
    }));

    render(<ResultRecordCard title="P6" record={record({ samples })} />);

    expect(screen.getByText("SAMPLES · 128 rows")).toBeInTheDocument();
    expect(
      screen.getByText(/128 items · fields: sample_id, terminal_outcome/),
    ).toBeInTheDocument();
    // The population must not be enumerated: that is what pushed the card past
    // the page width and made the section unreadable.
    expect(screen.queryByText("p6-0")).not.toBeInTheDocument();
    expect(screen.queryByText("p6-127")).not.toBeInTheDocument();
  });

  it("never emits stringified JSON into a cell", () => {
    const { container } = render(
      <ResultRecordCard
        title="P5"
        record={record({
          samples: Array.from({ length: 55 }, () => ({ touchdown_speed_m_s: 4.0 })),
          recovery_area: { area_id: "open:koonibba_region_australia", status: "open" },
        })}
      />,
    );

    expect(container.textContent).not.toContain('{"');
    expect(container.textContent).not.toContain('":');
  });

  it("keeps scalars in the metric table and structures in their own blocks", () => {
    render(
      <ResultRecordCard
        title="P6"
        record={record({
          attempted_sample_count: 128,
          sampling_plan: { seed: 8, sample_count: 128 },
        })}
      />,
    );

    expect(screen.getByText("METRIC")).toBeInTheDocument();
    expect(screen.getByText("attempted_sample_count")).toBeInTheDocument();
    expect(screen.getByText("SAMPLING PLAN · 2 fields")).toBeInTheDocument();
    expect(screen.getByText("seed")).toBeInTheDocument();
  });

  it("bullets long prose lists rather than joining them into one wide line", () => {
    render(
      <ResultRecordCard
        title="P5"
        record={record({
          limitations: [
            "Architecture-envelope screening only; no range authorisation or landing probability is represented.",
            "Flat terrain is a declared screening interface, not terrain or obstacle clearance evidence.",
          ],
          convergence_batches: [1, 1, 1, 1],
        })}
      />,
    );

    expect(screen.getByText("LIMITATIONS · 2")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    // Short numeric lists stay inline; only prose gets bulleted.
    expect(screen.getByText("CONVERGENCE BATCHES · 4")).toBeInTheDocument();
    expect(screen.getByText("1 · 1 · 1 · 1")).toBeInTheDocument();
  });

  it("demotes content hashes out of the metric table and abbreviates them", () => {
    const digest = "bdb721a4d5a82f2590de912b289ea1817cd6b0e00f4dd5d6ef3ed457ad4956ce";
    render(
      <ResultRecordCard
        title="P6"
        record={record({
          attempted_sample_count: 128,
          detailed_sample_sha256: digest,
        })}
      />,
    );

    expect(screen.getByText("PROVENANCE")).toBeInTheDocument();
    expect(screen.getByText("bdb721a4…56ce")).toBeInTheDocument();
    // The 64-character digest is no longer rendered at full width anywhere, and
    // no longer sits among the metrics as though it were a result.
    expect(screen.queryByText(digest)).not.toBeInTheDocument();
    const metricTable = screen.getByText("METRIC").closest("table");
    expect(metricTable?.textContent).not.toContain("detailed_sample_sha256");
    expect(metricTable?.textContent).toContain("attempted_sample_count");
  });

  it("leaves a non-hash string in the metric table", () => {
    // The demotion is shape-driven, so a short or non-hex value must not be
    // mistaken for provenance and hidden from the metrics.
    render(
      <ResultRecordCard
        title="P6"
        record={record({ model_version: "oed-p6-coupled-dispersion-v1" })}
      />,
    );

    expect(screen.queryByText("PROVENANCE")).not.toBeInTheDocument();
    expect(screen.getByText("oed-p6-coupled-dispersion-v1")).toBeInTheDocument();
  });
});
