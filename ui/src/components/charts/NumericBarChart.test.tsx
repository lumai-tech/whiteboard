import { render, screen } from "@testing-library/react";

import { NumericBarChart } from "./NumericBarChart";

describe("NumericBarChart", () => {
  it("renders fallback text when no numeric points exist", () => {
    render(<NumericBarChart title="Signals" points={[]} />);
    expect(
      screen.getByText("No numeric metrics available for charting."),
    ).toBeInTheDocument();
  });

  it("renders bars and values for provided points", () => {
    render(
      <NumericBarChart
        title="Signals"
        points={[
          { key: "alpha", value: 10, unit: "kg" },
          { key: "beta", value: 4, unit: "W" },
        ]}
      />,
    );
    expect(screen.getByText("Signals")).toBeInTheDocument();
    expect(screen.getByText("alpha")).toBeInTheDocument();
    expect(screen.getByText("beta")).toBeInTheDocument();
  });
});
