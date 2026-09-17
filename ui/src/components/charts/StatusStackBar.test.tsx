import { render, screen } from "@testing-library/react";

import { StatusStackBar } from "./StatusStackBar";

describe("StatusStackBar", () => {
  it("renders legend items for non-zero statuses", () => {
    render(
      <StatusStackBar
        title="Status Mix"
        counts={{
          valid: 3,
          warning: 1,
          blocked: 2,
          failed: 0,
          not_applicable: 0,
          not_run: 0,
          unsupported: 0,
        }}
      />,
    );
    expect(screen.getByText("Status Mix")).toBeInTheDocument();
    expect(screen.getByText("valid")).toBeInTheDocument();
    expect(screen.getByText("warning")).toBeInTheDocument();
    expect(screen.getByText("blocked")).toBeInTheDocument();
  });
});
