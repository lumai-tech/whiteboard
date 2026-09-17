import { describe, expect, it } from "vitest";

import { recoverySiteForConfiguration } from "./recoveryZones";

describe("recovery-site compatibility mapping", () => {
  it("maps only retained configuration identities to their recovery-site IDs", () => {
    expect(recoverySiteForConfiguration("controlled_recovery_koonibba_targeting_synthetic")).toBe(
      "synthetic:koonibba_region_demo_v0",
    );
    expect(recoverySiteForConfiguration("controlled_recovery_azores_targeting_synthetic")).toBe(
      "synthetic:azores_region_demo_v0",
    );
    expect(recoverySiteForConfiguration("controlled_land_recovery")).toBeUndefined();
  });
});
