import type {
  AnalysisResultRecord,
  AnalysisStatus,
  ArchitectureCompatibilityV2Response,
  ClosureResponse,
  ConopsV2Response,
  EntryTPSEvidenceV2Response,
  EntryDescentFigureResponse,
  EntryDescentCaseListResponse,
  EntryDescentCaseResponse,
  EntryDescentPageResponse,
  EntryDescentTPSCaseResponse,
  EntryDescentSelectionOptionsResponse,
  EntryDescentSelectionResponse,
  MissionBurnExecutionEvidenceResponse,
  MissionClosureEvidenceV2Response,
  MissionControlAllocationEvidenceResponse,
  MissionCoupledDispersionEvidenceResponse,
  MissionGeographicEntryEvidenceResponse,
  MissionGeographicDescentEvidenceResponse,
  MissionInsertionAcceptanceEvidenceResponse,
  MissionSyntheticTargetingCampaignResponse,
  MissionSyntheticTargetingCampaignRawResponse,
  MissionOrbitAccessEvidenceResponse,
  MissionStateVectorTargetingEvidenceResponse,
  ModulesResponse,
  PayloadSurvivalEvidenceV2Response,
  PlotFigureResponse,
  ProgrammeEvidenceV2Response,
  ScienceReturnEvidenceV2Response,
  ResultsResponse,
  RunSummaryV2Response,
  SafetyReentryEvidenceV2Response,
  ThermalCaseTransientResponse,
  SystemPhysicalEvidenceV2Response,
  TerminalDispositionSummaryResponse,
  WorkspaceSelectionOptionsResponse,
} from "./contracts";

type FetchOptions = {
  moduleId?: string;
  status?: AnalysisStatus;
};

export type UqApiMode = "nominal" | "range" | "distribution" | "sensitivity";
export type EntryTpsFidelityApiMethod =
  | "engineering_correlation"
  | "engineering_penetration_heuristic"
  | "conduction_constant_property"
  | "dec_braun_decomposing"
  | "cma_charring";
export type ThermalFidelityApiMethod =
  | "asserted_profile"
  | "analytic_orbital_flux";

export class PlatformApiClient {
  constructor(
    private readonly baseUrl = normalizeBaseUrl(import.meta.env.VITE_API_BASE_URL),
  ) {}

  async getRunSummaryV2(): Promise<RunSummaryV2Response> {
    return this.fetchJson<RunSummaryV2Response>(`${this.v2BaseUrl}/run/summary`);
  }

  async getWorkspaceSelectionOptions(): Promise<WorkspaceSelectionOptionsResponse> {
    return this.fetchJson<WorkspaceSelectionOptionsResponse>(
      `${this.v2BaseUrl}/workspace/selection-options`,
    );
  }

  async getEntryDescentSelectionOptions(): Promise<EntryDescentSelectionOptionsResponse> {
    return this.fetchJson<EntryDescentSelectionOptionsResponse>(
      `${this.v2BaseUrl}/mission/entry-descent/options`,
    );
  }

  async selectEntryDescentRun(input: {
    scenarioKey: string;
    bodyId: string;
    launchProductId: string;
    recoveryPackageId: string;
  }): Promise<EntryDescentSelectionResponse> {
    const query = new URLSearchParams({
      scenario_key: input.scenarioKey,
      body_id: input.bodyId,
      launch_product_id: input.launchProductId,
      recovery_package_id: input.recoveryPackageId,
    });
    return this.fetchJson<EntryDescentSelectionResponse>(
      `${this.v2BaseUrl}/mission/entry-descent/select?${query.toString()}`,
      { method: "POST" },
    );
  }

  async getEntryDescentPage(bodyId: string, expectedRunId: string): Promise<EntryDescentPageResponse> {
    const query = new URLSearchParams({ body_id: bodyId, expected_run_id: expectedRunId });
    return this.fetchJson<EntryDescentPageResponse>(
      `${this.v2BaseUrl}/mission/entry-descent?${query.toString()}`,
    );
  }

  async getEntryDescentFigure(href: string): Promise<EntryDescentFigureResponse> {
    return this.fetchJson<EntryDescentFigureResponse>(this.resolveApiHref(href));
  }

  async getEntryDescentCases(
    bodyId: string,
    expectedRunId: string,
    limit = 8,
    cursor = 0,
  ): Promise<EntryDescentCaseListResponse> {
    const query = new URLSearchParams({
      body_id: bodyId,
      expected_run_id: expectedRunId,
      limit: String(limit),
      cursor: String(cursor),
    });
    return this.fetchJson<EntryDescentCaseListResponse>(
      `${this.v2BaseUrl}/mission/entry-descent/cases?${query.toString()}`,
    );
  }

  async getEntryDescentCase(
    bodyId: string,
    expectedRunId: string,
    caseId: string,
  ): Promise<EntryDescentCaseResponse> {
    const query = new URLSearchParams({ body_id: bodyId, expected_run_id: expectedRunId });
    return this.fetchJson<EntryDescentCaseResponse>(
      `${this.v2BaseUrl}/mission/entry-descent/cases/${encodeURIComponent(caseId)}?${query.toString()}`,
    );
  }

  async getEntryDescentTPS(
    bodyId: string,
    expectedRunId: string,
    lineageId?: string,
  ): Promise<EntryDescentTPSCaseResponse> {
    const query = new URLSearchParams({ body_id: bodyId, expected_run_id: expectedRunId });
    if (lineageId) query.set("lineage_id", lineageId);
    return this.fetchJson<EntryDescentTPSCaseResponse>(
      `${this.v2BaseUrl}/mission/entry-descent/tps?${query.toString()}`,
    );
  }

  async selectScenario(
    concept: string,
    launchVehicle?: string,
    launchProvider?: string,
    hostPlatformKey?: string,
    requirementEnvelope?: string,
    thermalFidelity?: ThermalFidelityApiMethod,
    entryTpsFidelity?: EntryTpsFidelityApiMethod,
    selectedTpsMaterial?: string,
    scenarioSlug?: string,
    scenarioConfiguration?: string,
    propulsionSystemKey?: string,
  ): Promise<RunSummaryV2Response> {
    const query = new URLSearchParams({ concept });
    if (launchVehicle) query.set("launch_vehicle", launchVehicle);
    if (launchProvider) query.set("launch_provider", launchProvider);
    if (hostPlatformKey) query.set("host_platform_key", hostPlatformKey);
    if (requirementEnvelope) query.set("requirement_envelope", requirementEnvelope);
    if (thermalFidelity) query.set("thermal_fidelity", thermalFidelity);
    if (entryTpsFidelity) query.set("entry_tps_fidelity", entryTpsFidelity);
    if (selectedTpsMaterial) query.set("selected_tps_material", selectedTpsMaterial);
    if (scenarioSlug) query.set("scenario_slug", scenarioSlug);
    if (scenarioConfiguration) query.set("scenario_configuration", scenarioConfiguration);
    if (propulsionSystemKey) query.set("propulsion_system_key", propulsionSystemKey);
    return this.fetchJson<RunSummaryV2Response>(
      `${this.baseUrl}/scenario/select?${query.toString()}`,
      {
        method: "POST",
      },
    );
  }

  async getModules(): Promise<ModulesResponse> {
    return this.fetchJson<ModulesResponse>(`${this.v2BaseUrl}/modules`);
  }

  async getResults(options: FetchOptions = {}): Promise<ResultsResponse> {
    const query = new URLSearchParams();
    if (options.moduleId) query.set("module_id", options.moduleId);
    if (options.status) query.set("status", options.status);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<ResultsResponse>(`${this.v2BaseUrl}/results${suffix}`);
  }

  async getResultById(resultId: string): Promise<AnalysisResultRecord> {
    return this.fetchJson<AnalysisResultRecord>(
      `${this.v2BaseUrl}/results/${encodeURIComponent(resultId)}`,
    );
  }

  async getTerminalDispositions(): Promise<TerminalDispositionSummaryResponse> {
    return this.fetchJson<TerminalDispositionSummaryResponse>(
      `${this.v2BaseUrl}/mission/terminal-dispositions`,
    );
  }

  async getMissionOrbitAccess(bodyId?: string): Promise<MissionOrbitAccessEvidenceResponse> {
    const query = new URLSearchParams();
    if (bodyId) query.set("body_id", bodyId);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionOrbitAccessEvidenceResponse>(
      `${this.v2BaseUrl}/mission/orbit-access${suffix}`,
    );
  }

  async getMissionBurnExecution(bodyId?: string): Promise<MissionBurnExecutionEvidenceResponse> {
    const query = new URLSearchParams();
    if (bodyId) query.set("body_id", bodyId);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionBurnExecutionEvidenceResponse>(
      `${this.v2BaseUrl}/mission/burn-execution${suffix}`,
    );
  }

  async getMissionStateVectorTargeting(bodyId?: string): Promise<MissionStateVectorTargetingEvidenceResponse> {
    const query = new URLSearchParams();
    if (bodyId) query.set("body_id", bodyId);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionStateVectorTargetingEvidenceResponse>(
      `${this.v2BaseUrl}/mission/state-vector-targeting${suffix}`,
    );
  }

  async getMissionControlAllocation(bodyId?: string): Promise<MissionControlAllocationEvidenceResponse> {
    const query = new URLSearchParams();
    if (bodyId) query.set("body_id", bodyId);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionControlAllocationEvidenceResponse>(
      `${this.v2BaseUrl}/mission/control-allocation${suffix}`,
    );
  }

  async getMissionInsertionAcceptance(bodyId?: string): Promise<MissionInsertionAcceptanceEvidenceResponse> {
    const query = new URLSearchParams();
    if (bodyId) query.set("body_id", bodyId);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionInsertionAcceptanceEvidenceResponse>(
      `${this.v2BaseUrl}/mission/insertion-acceptance${suffix}`,
    );
  }

  async getMissionSyntheticTargetingCampaign(
    raanDeg = 0,
    recoverySiteId?: string,
  ): Promise<MissionSyntheticTargetingCampaignResponse> {
    const site = recoverySiteId ? `&recovery_site_id=${encodeURIComponent(recoverySiteId)}` : "";
    return this.fetchJson<MissionSyntheticTargetingCampaignResponse>(
      `${this.v2BaseUrl}/mission/synthetic-targeting-campaign?raan_deg=${encodeURIComponent(raanDeg)}${site}`,
    );
  }

  async getMissionSyntheticTargetingCampaignRaw(
    recoverySiteId?: string,
  ): Promise<MissionSyntheticTargetingCampaignRawResponse> {
    const site = recoverySiteId ? `?recovery_site_id=${encodeURIComponent(recoverySiteId)}` : "";
    return this.fetchJson<MissionSyntheticTargetingCampaignRawResponse>(
      `${this.v2BaseUrl}/mission/synthetic-targeting-campaign/raw${site}`,
    );
  }

  async getMissionSyntheticTargetingCampaignPlot(raanDeg = 0, recoverySiteId?: string): Promise<PlotFigureResponse> {
    const site = recoverySiteId ? `&recovery_site_id=${encodeURIComponent(recoverySiteId)}` : "";
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/synthetic-targeting-campaign?raan_deg=${encodeURIComponent(raanDeg)}${site}`,
    );
  }

  async getMissionGeographicEntry(bodyId?: string): Promise<MissionGeographicEntryEvidenceResponse> {
    const query = new URLSearchParams();
    if (bodyId) query.set("body_id", bodyId);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionGeographicEntryEvidenceResponse>(
      `${this.v2BaseUrl}/mission/geographic-entry${suffix}`,
    );
  }

  async getMissionGeographicDescent(bodyId?: string): Promise<MissionGeographicDescentEvidenceResponse> {
    const query = new URLSearchParams();
    if (bodyId) query.set("body_id", bodyId);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionGeographicDescentEvidenceResponse>(
      `${this.v2BaseUrl}/mission/geographic-descent${suffix}`,
    );
  }

  async getMissionCoupledDispersion(bodyId?: string): Promise<MissionCoupledDispersionEvidenceResponse> {
    const query = new URLSearchParams();
    if (bodyId) query.set("body_id", bodyId);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionCoupledDispersionEvidenceResponse>(
      `${this.v2BaseUrl}/mission/coupled-dispersion${suffix}`,
    );
  }

  async getClosure(): Promise<ClosureResponse> {
    return this.fetchJson<ClosureResponse>(`${this.v2BaseUrl}/closure`);
  }

  async getArchitectureCompatibility(
    concept?: string,
    launchVehicle?: string,
    hostPlatformKey?: string,
    uqMode?: UqApiMode,
  ): Promise<ArchitectureCompatibilityV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (launchVehicle) query.set("launch_vehicle", launchVehicle);
    if (hostPlatformKey) query.set("host_platform_key", hostPlatformKey);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<ArchitectureCompatibilityV2Response>(
      `${this.v2BaseUrl}/architecture/compatibility${suffix}`,
    );
  }

  async getConops(
    concept?: string,
    launchVehicle?: string,
    hostPlatformKey?: string,
    uqMode?: UqApiMode,
  ): Promise<ConopsV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (launchVehicle) query.set("launch_vehicle", launchVehicle);
    if (hostPlatformKey) query.set("host_platform_key", hostPlatformKey);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<ConopsV2Response>(`${this.v2BaseUrl}/conops${suffix}`);
  }

  async getMissionClosureEvidence(
    concept?: string,
    uqMode?: UqApiMode,
  ): Promise<MissionClosureEvidenceV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<MissionClosureEvidenceV2Response>(
      `${this.v2BaseUrl}/mission/closure-evidence${suffix}`,
    );
  }

  async getProgrammeEvidence(concept?: string, uqMode?: UqApiMode): Promise<ProgrammeEvidenceV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<ProgrammeEvidenceV2Response>(`${this.v2BaseUrl}/programme/evidence${suffix}`);
  }

  async getEntryTPSEvidence(concept?: string, uqMode?: UqApiMode): Promise<EntryTPSEvidenceV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<EntryTPSEvidenceV2Response>(`${this.v2BaseUrl}/entry/tps-evidence${suffix}`);
  }

  async getSystemPhysicalEvidence(concept?: string, uqMode?: UqApiMode): Promise<SystemPhysicalEvidenceV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<SystemPhysicalEvidenceV2Response>(
      `${this.v2BaseUrl}/system/physical-evidence${suffix}`,
    );
  }

  async getPayloadSurvivalEvidence(
    concept?: string,
    uqMode?: UqApiMode,
  ): Promise<PayloadSurvivalEvidenceV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<PayloadSurvivalEvidenceV2Response>(
      `${this.v2BaseUrl}/payload/survival-evidence${suffix}`,
    );
  }

  async getPayloadScienceReturn(
    concept?: string,
    uqMode?: UqApiMode,
  ): Promise<ScienceReturnEvidenceV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<ScienceReturnEvidenceV2Response>(
      `${this.v2BaseUrl}/payload/science-return${suffix}`,
    );
  }

  async getPayloadThermalCase(
    caseId: string,
    concept?: string,
    uqMode?: UqApiMode,
  ): Promise<ThermalCaseTransientResponse> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    if (uqMode) query.set("uq_mode", uqMode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<ThermalCaseTransientResponse>(
      `${this.v2BaseUrl}/payload/thermal-case/${encodeURIComponent(caseId)}${suffix}`,
    );
  }

  async getMissionGroundtrackPlot(concept?: string): Promise<PlotFigureResponse> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/groundtrack${suffix}`,
    );
  }

  async getMissionOrbitAccessPlot(): Promise<PlotFigureResponse> {
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/orbit-access`,
    );
  }

  async getMissionFiniteBurnAccessPlot(): Promise<PlotFigureResponse> {
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/finite-burn-access`,
    );
  }

  async getMissionInsertionAcceptancePlot(): Promise<PlotFigureResponse> {
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/insertion-acceptance`,
    );
  }

  async getMissionGeographicEntryPlot(): Promise<PlotFigureResponse> {
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/geographic-entry`,
    );
  }

  async getMissionGeographicDescentPlot(): Promise<PlotFigureResponse> {
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/geographic-descent`,
    );
  }

  async getMissionCorridorOverlapPlot(): Promise<PlotFigureResponse> {
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/corridor-overlap`,
    );
  }

  async getMissionCoupledDispersionPlot(): Promise<PlotFigureResponse> {
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/coupled-dispersion`,
    );
  }

  async getMissionEntryProfilePlot(
    mode: "nom" | "range" | "distribution" = "range",
    concept?: string,
  ): Promise<PlotFigureResponse> {
    const query = new URLSearchParams();
    query.set("mode", mode);
    if (concept) query.set("concept", concept);
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/entry-profile?${query.toString()}`,
    );
  }

  async getMissionTrajectoryStoryPlot(
    mode: "nom" | "range" | "distribution" | "sensitivity" = "distribution",
    concept?: string,
  ): Promise<PlotFigureResponse> {
    const query = new URLSearchParams();
    query.set("mode", mode);
    if (concept) query.set("concept", concept);
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/mission/trajectory-story?${query.toString()}`,
    );
  }

  async getSafetyReentryDispersionPlot(
    mode: "nom" | "range" | "distribution" | "sensitivity" = "distribution",
    concept?: string,
  ): Promise<PlotFigureResponse> {
    const query = new URLSearchParams();
    query.set("mode", mode);
    if (concept) query.set("concept", concept);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<PlotFigureResponse>(
      `${this.v2BaseUrl}/plots/safety/reentry-dispersion${suffix}`,
    );
  }

  async getSafetyReentryEvidence(concept?: string): Promise<SafetyReentryEvidenceV2Response> {
    const query = new URLSearchParams();
    if (concept) query.set("concept", concept);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.fetchJson<SafetyReentryEvidenceV2Response>(
      `${this.v2BaseUrl}/safety/reentry-evidence${suffix}`,
    );
  }

  private async fetchJson<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers ?? {});
    if (!headers.has("Accept")) {
      headers.set("Accept", "application/json");
    }
    const response = await fetch(path, {
      ...init,
      headers,
    });
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(`API ${response.status}: ${detail}`);
    }
    return (await response.json()) as T;
  }

  private get v2BaseUrl(): string {
    return this.baseUrl;
  }

  private resolveApiHref(href: string): string {
    if (!href.startsWith("/")) return href;
    if (!this.baseUrl.startsWith("http://") && !this.baseUrl.startsWith("https://")) return href;
    return new URL(href, this.baseUrl).toString();
  }
}

export const platformApiClient = new PlatformApiClient();

function normalizeBaseUrl(raw: string | undefined): string {
  const fallback = "/api/v2";
  const value = raw?.trim();
  if (!value) return fallback;

  const noTrailing = value.replace(/\/+$/, "");
  if (noTrailing.endsWith("/api/v2")) return noTrailing;
  if (noTrailing.endsWith("/api")) return `${noTrailing}/v2`;

  if (noTrailing.startsWith("http://") || noTrailing.startsWith("https://")) {
    try {
      const url = new URL(noTrailing);
      if (url.pathname === "/" || url.pathname === "") {
        url.pathname = "/api/v2";
      } else if (url.pathname === "/api") {
        url.pathname = "/api/v2";
      }
      return url.toString().replace(/\/+$/, "");
    } catch {
      return fallback;
    }
  }

  if (noTrailing === "/") return fallback;
  return noTrailing;
}
