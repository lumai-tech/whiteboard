import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { RequirementLadder } from "./RequirementLadder";

describe("RequirementLadder", () => {
  it("renders sourced tiers and placeholder tiers distinctly", () => {
    render(
      <RequirementLadder
        envelopeDisplayName="nominal_37±2"
        envelopeProvenance="catalogue_preset"
        tiers={[
          {
            tier: "science",
            min_c: 35,
            max_c: 39,
            max_duration_h: null,
            recoverable: null,
            kind: "hard_stop",
            source: "science source",
            is_sourced: true,
            applied_case_ids: ["H1"],
          },
          {
            tier: "survival",
            min_c: 31,
            max_c: 43,
            max_duration_h: 72,
            recoverable: true,
            kind: "hard_stop",
            source: "",
            is_sourced: false,
            applied_case_ids: ["C2", "D2"],
          },
        ]}
        excursion={[
          {
            tier: "science",
            delta_c: 2.0,
            max_dwell_h: 0.0,
            observed_case_id: "H1",
            observed_time_to_limit_h: 0.2,
          },
          {
            tier: "survival",
            delta_c: -6.0,
            max_dwell_h: 72.0,
            observed_case_id: "C2",
            observed_time_to_limit_h: 41.0,
          },
        ]}
      />,
    );

    expect(screen.getByText("SCIENCE")).toBeInTheDocument();
    expect(screen.getAllByText("SURVIVAL").length).toBeGreaterThan(0);
    expect(screen.getByText("science source")).toBeInTheDocument();
    expect(screen.getByText("{placeholder}")).toBeInTheDocument();
    expect(screen.getByText("SOURCED")).toBeInTheDocument();
    expect(screen.getByText("OPEN")).toBeInTheDocument();
    expect(screen.getByText("Excursion Strip (Discrete)")).toBeInTheDocument();
    expect(screen.getByText(/observed C2/i)).toBeInTheDocument();
    expect(screen.getByText("SURVIVAL", { selector: ".wb-code" })).toBeInTheDocument();
    expect(screen.getByText("preset")).toBeInTheDocument();
  });

  it("shows explicit zero-tolerance marker for 0 h excursion rows", () => {
    render(
      <RequirementLadder
        envelopeDisplayName="nominal_37±2"
        envelopeProvenance="catalogue_preset"
        tiers={[
          {
            tier: "science",
            min_c: 35,
            max_c: 39,
            max_duration_h: null,
            recoverable: null,
            kind: "hard_stop",
            source: "science source",
            is_sourced: true,
            applied_case_ids: ["H1"],
          },
        ]}
        excursion={[
          {
            tier: "science",
            delta_c: 2.0,
            max_dwell_h: 0.0,
            observed_case_id: "H1",
            observed_time_to_limit_h: 0.2,
          },
        ]}
      />,
    );

    expect(screen.getByText("0 h hard band")).toBeInTheDocument();
  });

  it("emits selected tier for inspector wiring", () => {
    const onInspectTier = vi.fn();
    render(
      <RequirementLadder
        envelopeDisplayName="Mission spec"
        envelopeProvenance="mission_derived"
        onInspectTier={onInspectTier}
        tiers={[
          {
            tier: "science",
            min_c: 35,
            max_c: 39,
            max_duration_h: null,
            recoverable: null,
            kind: "hard_stop",
            source: "science source",
            is_sourced: true,
            applied_case_ids: ["H1"],
          },
        ]}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /science/i }));
    expect(onInspectTier).toHaveBeenCalledTimes(1);
    expect(onInspectTier.mock.calls[0][0].tier).toBe("science");
  });
});
