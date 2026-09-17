import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RecoveryConstraintHierarchy } from "./RecoveryConstraintHierarchy";

describe("RecoveryConstraintHierarchy", () => {
  it("renders the specified absence hierarchy for open geometry", () => {
    render(
      <RecoveryConstraintHierarchy
        recovery_area={{
          area_id: "open:koonibba_region_australia",
          status: "open",
          permitted_polygon: [],
          exclusion_polygons: [],
          target: null,
          authority: null,
          source: "withheld",
          limitations: [],
        }}
        recovery_linked_eip_envelope={{
          status: "blocked_recovery_geometry_open",
          vertices: [],
          source_recovery_area_id: "open:koonibba_region_australia",
          limitations: [],
        }}
      />,
    );

    expect(screen.getByText("Recovery range boundary").nextElementSibling).toHaveTextContent("ABSENT");
    expect(screen.getByText("Permitted polygon").nextElementSibling).toHaveTextContent("ABSENT");
    expect(screen.getByText("Nominal target").nextElementSibling).toHaveTextContent("ABSENT");
    expect(screen.getByText("Required landing ellipse").nextElementSibling).toHaveTextContent("ABSENT");
    expect(screen.getByText("Permitted interface corridor").nextElementSibling).toHaveTextContent("BLOCKED");
    expect(screen.getByText("Permitted post-burn envelope").nextElementSibling).toHaveTextContent("ABSENT");
  });
});
