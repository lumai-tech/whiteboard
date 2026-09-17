import { render, screen } from "@testing-library/react";

import { StatusChip } from "./StatusChip";

describe("StatusChip", () => {
  it("renders uppercase status labels", () => {
    render(<StatusChip status="blocked" />);
    expect(screen.getByText("BLOCKED")).toBeInTheDocument();
  });
});
