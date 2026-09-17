import { render, screen } from "@testing-library/react";

import { ConopsInterfaceTable } from "./ConopsInterfaceTable";

describe("ConopsInterfaceTable", () => {
  it("shows no-data basis for unbacked interface rows", () => {
    render(
      <ConopsInterfaceTable
        selectedPhaseId="all"
        rows={[
          {
            key: "orbit:thermal",
            phase_id: "orbit",
            interface_area: "Thermal authority",
            payload_demand: "Maintain 37 C +/- 2 C",
            host_or_provider_authority: "Host thermal ICD authority unavailable.",
            compatibility_area: "thermal",
            state: "not_run",
            display_state: "NO DATA",
            is_backed: false,
            impact: null,
            evidence_result_id: null,
            route: null,
            action_to_close: "Capture host thermal authority.",
          },
        ]}
      />,
    );

    expect(screen.getAllByText("NO DATA").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Open interface row \(host\/ICD basis missing\)\./i)).toBeInTheDocument();
    expect(screen.getByText("NOT RUN")).toBeInTheDocument();
  });
});
