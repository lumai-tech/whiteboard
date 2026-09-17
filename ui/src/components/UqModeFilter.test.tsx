import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";

import { UqModeFilter } from "./UqModeFilter";

describe("UqModeFilter", () => {
  it("renders default label and all UQ mode options", () => {
    render(<UqModeFilter value="Distribution" onChange={() => {}} />);

    expect(screen.getByLabelText("UQ Filter")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Nominal" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Range" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Distribution" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Sensitivity" })).toBeInTheDocument();
  });

  it("supports label override", () => {
    render(
      <UqModeFilter
        value="Nominal"
        label="Local UQ"
        onChange={() => {}}
      />,
    );

    expect(screen.getByLabelText("Local UQ")).toBeInTheDocument();
  });

  it("emits selected mode via onChange callback", () => {
    const onChange = vi.fn();
    render(<UqModeFilter value="Nominal" onChange={onChange} />);

    fireEvent.change(screen.getByLabelText("UQ Filter"), {
      target: { value: "Sensitivity" },
    });

    expect(onChange).toHaveBeenCalledWith("Sensitivity");
  });
});
