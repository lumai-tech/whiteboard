import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RecoveryClosureFunnel } from "./RecoveryClosureFunnel";

describe("RecoveryClosureFunnel", () => {
  it("renders the server-projected denominator and attrition at every stage", () => {
    render(
      <RecoveryClosureFunnel
        funnel={{
          attempted_candidate_count: 10440,
          reachable_opportunity_count: 55,
          corridor_attrition_count: 10385,
          surface_intercept_count: 55,
          surface_attrition_count: 0,
          touchdown_count: 55,
          touchdown_attrition_count: 0,
          touchdown_inside_permitted_area_count: 0,
          containment_attrition_count: 55,
        }}
      />,
    );

    expect(screen.getByText("10,440")).toBeInTheDocument();
    expect(screen.getAllByText("55")).toHaveLength(3);
    expect(screen.getAllByText("↓ −0")).toHaveLength(2);
    expect(screen.getByText("land inside the permitted area")).toBeInTheDocument();
  });

  it("renders containment as absent when the recovery geometry is open", () => {
    render(
      <RecoveryClosureFunnel
        funnel={{
          attempted_candidate_count: 10440,
          reachable_opportunity_count: 55,
          corridor_attrition_count: 10385,
          surface_intercept_count: 55,
          surface_attrition_count: 0,
          touchdown_count: 55,
          touchdown_attrition_count: 0,
          touchdown_inside_permitted_area_count: null,
          containment_attrition_count: null,
        }}
      />,
    );

    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText("↓ −—")).toBeInTheDocument();
  });
});
