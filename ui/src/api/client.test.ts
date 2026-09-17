import { describe, expect, it, vi } from "vitest";

import { PlatformApiClient } from "./client";

describe("PlatformApiClient", () => {
  it("reads the server-owned workspace selector catalogue", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ schema_version: "2.0", families: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await new PlatformApiClient("/api/v2").getWorkspaceSelectionOptions();

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v2/workspace/selection-options",
      expect.anything(),
    );
    vi.unstubAllGlobals();
  });

  it("selects scenarios through the scenario-native v2 contract", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ schema_version: "2.0" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await new PlatformApiClient("/api/v2").selectScenario(
      "Bus + Capsule Return",
      undefined,
      undefined,
      undefined,
      undefined,
      undefined,
      undefined,
      undefined,
      "bus_capsule_return",
      "pioneer",
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v2/scenario/select?concept=Bus+%2B+Capsule+Return&scenario_slug=bus_capsule_return&scenario_configuration=pioneer",
      expect.objectContaining({ method: "POST" }),
    );
    vi.unstubAllGlobals();
  });

  it("passes the selected IRV propulsion system through scenario recomposition", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ schema_version: "2.0" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await new PlatformApiClient("/api/v2").selectScenario(
      "Integrated Return Vehicle",
      undefined,
      undefined,
      undefined,
      undefined,
      undefined,
      undefined,
      undefined,
      "integrated_return_vehicle",
      "replaceable_tps",
      "enpulsion_nexus_dual",
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v2/scenario/select?concept=Integrated+Return+Vehicle&scenario_slug=integrated_return_vehicle&scenario_configuration=replaceable_tps&propulsion_system_key=enpulsion_nexus_dual",
      expect.objectContaining({ method: "POST" }),
    );
    vi.unstubAllGlobals();
  });

  it("reads the neutral result-store surface through v2", async () => {
    const fetchMock = vi.fn().mockImplementation(
      async () => new Response(JSON.stringify({ count: 0 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = new PlatformApiClient("/api/v2");

    await client.getModules();
    await client.getResults({ status: "blocked" });
    await client.getResultById("mission.entry_trajectory");
    await client.getClosure();

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      "/api/v2/modules",
      "/api/v2/results?status=blocked",
      "/api/v2/results/mission.entry_trajectory",
      "/api/v2/closure",
    ]);
    vi.unstubAllGlobals();
  });

  it("reads Mission Closure evidence through the scenario-native v2 contract", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ schema_version: "2.0" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await new PlatformApiClient("/api/v2").getMissionClosureEvidence(
      "Bus + Capsule Return",
      "distribution",
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v2/mission/closure-evidence?concept=Bus+%2B+Capsule+Return&uq_mode=distribution",
      expect.anything(),
    );
    vi.unstubAllGlobals();
  });

  it("reads Safety re-entry evidence through the scenario-native v2 contract", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ schema_version: "2.0" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await new PlatformApiClient("/api/v2").getSafetyReentryEvidence("Bus + Capsule Return");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v2/safety/reentry-evidence?concept=Bus+%2B+Capsule+Return",
      expect.anything(),
    );
    vi.unstubAllGlobals();
  });

  it("reads System Physical evidence through the scenario-native v2 contract", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ schema_version: "2.0" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await new PlatformApiClient("/api/v2").getSystemPhysicalEvidence(
      "Bus + Capsule Return",
      "distribution",
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v2/system/physical-evidence?concept=Bus+%2B+Capsule+Return&uq_mode=distribution",
      expect.anything(),
    );
    vi.unstubAllGlobals();
  });

  it("reads Payload evidence through the scenario-native v2 contract", async () => {
    const fetchMock = vi.fn().mockImplementation(
      async () => new Response(JSON.stringify({ schema_version: "2.0" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = new PlatformApiClient("/api/v2");

    await client.getPayloadSurvivalEvidence("Hosted_IOD", "range");
    await client.getPayloadScienceReturn("Hosted_IOD", "distribution");
    await client.getPayloadThermalCase("C2", "Hosted_IOD", "nominal");

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      "/api/v2/payload/survival-evidence?concept=Hosted_IOD&uq_mode=range",
      "/api/v2/payload/science-return?concept=Hosted_IOD&uq_mode=distribution",
      "/api/v2/payload/thermal-case/C2?concept=Hosted_IOD&uq_mode=nominal",
    ]);
    vi.unstubAllGlobals();
  });

  it("reads the remaining primary evidence through scenario-native v2 contracts", async () => {
    const fetchMock = vi.fn().mockImplementation(
      async () => new Response(JSON.stringify({ schema_version: "2.0" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = new PlatformApiClient("/api/v2");

    await client.getArchitectureCompatibility("Hosted_IOD", "Falcon 9", undefined, "range");
    await client.getConops("Hosted_IOD", "Falcon 9", undefined, "range");
    await client.getProgrammeEvidence(undefined, "sensitivity");
    await client.getEntryTPSEvidence("Hosted_IOD", "range");

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      "/api/v2/architecture/compatibility?concept=Hosted_IOD&launch_vehicle=Falcon+9&uq_mode=range",
      "/api/v2/conops?concept=Hosted_IOD&launch_vehicle=Falcon+9&uq_mode=range",
      "/api/v2/programme/evidence?uq_mode=sensitivity",
      "/api/v2/entry/tps-evidence?concept=Hosted_IOD&uq_mode=range",
    ]);
    vi.unstubAllGlobals();
  });

  it("reads primary plot evidence through v2", async () => {
    const fetchMock = vi.fn().mockImplementation(
      async () => new Response(JSON.stringify({}), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = new PlatformApiClient("/api/v2");

    await client.getMissionGroundtrackPlot("Hosted_IOD");
    await client.getMissionEntryProfilePlot("range", "Hosted_IOD");
    await client.getMissionTrajectoryStoryPlot("distribution", "Hosted_IOD");
    await client.getSafetyReentryDispersionPlot("distribution", "Hosted_IOD");

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      "/api/v2/plots/mission/groundtrack?concept=Hosted_IOD",
      "/api/v2/plots/mission/entry-profile?mode=range&concept=Hosted_IOD",
      "/api/v2/plots/mission/trajectory-story?mode=distribution&concept=Hosted_IOD",
      "/api/v2/plots/safety/reentry-dispersion?mode=distribution&concept=Hosted_IOD",
    ]);
    vi.unstubAllGlobals();
  });

  it("reads the server-derived Q1 insertion acceptance evidence and plot", async () => {
    const fetchMock = vi.fn().mockImplementation(
      async () => new Response(JSON.stringify({}), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = new PlatformApiClient("/api/v2");

    await client.getMissionInsertionAcceptance("reentry_cubesat");
    await client.getMissionInsertionAcceptancePlot();

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      "/api/v2/mission/insertion-acceptance?body_id=reentry_cubesat",
      "/api/v2/plots/mission/insertion-acceptance",
    ]);
    vi.unstubAllGlobals();
  });

  it("resolves advertised Entry & Descent figure references against an absolute API base", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await new PlatformApiClient("http://127.0.0.1:8061/api/v2").getEntryDescentFigure(
      "/api/v2/plots/mission/entry-descent/orbit-envelope?body_id=reentry_cubesat",
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8061/api/v2/plots/mission/entry-descent/orbit-envelope?body_id=reentry_cubesat",
      expect.anything(),
    );
    vi.unstubAllGlobals();
  });

  it("reads one stored Entry & Descent case through its immutable run URL", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await new PlatformApiClient("/api/v2").getEntryDescentCase(
      "reentry_cubesat",
      "edr-test-run",
      "case-001",
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v2/mission/entry-descent/cases/case-001?body_id=reentry_cubesat&expected_run_id=edr-test-run",
      expect.anything(),
    );
    vi.unstubAllGlobals();
  });

  it("reads campaign summary, server-rendered grid, and raw matrix from distinct routes", async () => {
    const fetchMock = vi.fn().mockImplementation(
      async () => new Response(JSON.stringify({}), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = new PlatformApiClient("/api/v2");

    await client.getMissionSyntheticTargetingCampaign(30, "synthetic:azores");
    await client.getMissionSyntheticTargetingCampaignPlot(30, "synthetic:azores");
    await client.getMissionSyntheticTargetingCampaignRaw("synthetic:azores");

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      "/api/v2/mission/synthetic-targeting-campaign?raan_deg=30&recovery_site_id=synthetic%3Aazores",
      "/api/v2/plots/mission/synthetic-targeting-campaign?raan_deg=30&recovery_site_id=synthetic%3Aazores",
      "/api/v2/mission/synthetic-targeting-campaign/raw?recovery_site_id=synthetic%3Aazores",
    ]);
    vi.unstubAllGlobals();
  });
});
