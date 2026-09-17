import { useEffect, useMemo, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import { platformApiClient } from "../api/client";
import type {
  EntryDescentSelectionOptionsResponse,
  WorkspaceSelectionOptionsResponse,
} from "../api/contracts";
import { useApiResource } from "../hooks/useApiResource";
import type {
  EntryDescentWorkspaceSelection,
  ScenarioParameterControl,
  WorkspaceContext,
} from "./workspaceContext";
import type { InspectorItem } from "./workspaceContext";

type EntryTpsFidelity =
  | "engineering_correlation"
  | "engineering_penetration_heuristic"
  | "conduction_constant_property"
  | "dec_braun_decomposing"
  | "cma_charring";
type ThermalFidelity = "asserted_profile" | "analytic_orbital_flux";

const MISSION_ENVELOPE_SENTINEL = "mission-spec";

function workspaceFamilyForIdentity(
  options: WorkspaceSelectionOptionsResponse | null,
  identity: { slug: string; configuration: string } | null,
) {
  if (!options || !identity) return undefined;
  return options.families.find((family) =>
    family.configurations.some(
      (configuration) =>
        configuration.scenario.slug === identity.slug &&
        configuration.scenario.configuration === identity.configuration,
    ),
  );
}

const navGroups = [
  {
    label: "Decision",
    items: [
      { to: "/decision/architecture", label: "Architecture" },
      { to: "/decision/gate-readiness", label: "Gate Readiness" },
    ],
  },
  {
    label: "Mission",
    items: [
      { to: "/mission/mission-closure", label: "Mission Closure" },
      { to: "/mission/entry-descent", label: "Entry & Descent" },
      { to: "/mission/visibility", label: "Visibility" },
    ],
  },
  {
    label: "Payload",
    items: [
      { to: "/payload/survival-envelope", label: "Survival Envelope" },
      { to: "/payload/science-return", label: "Science Return" },
    ],
  },
  {
    label: "System",
    items: [
      { to: "/system/physical-closure", label: "Physical Closure" },
      { to: "/system/functional-logical", label: "Functional/Logical" },
    ],
  },
  {
    label: "Safety/Regulatory",
    items: [
      { to: "/safety/reentry-safety", label: "Re-entry Safety" },
      { to: "/safety/orbital-spectrum", label: "Orbital/Spectrum" },
    ],
  },
  {
    label: "Programme",
    items: [
      { to: "/programme/actions-schedule", label: "Action & Schedule" },
    ],
  },
] as const;

type HostPlatformOption = {
  key: string;
  label: string;
  vendor: string | null;
  model: string | null;
};

type PropulsionSystemOption = {
  key: string;
  label: string;
};

function extractLaunchVehicles(runMetadata: Record<string, unknown>): string[] {
  const vehicleCandidates = runMetadata.available_launch_vehicles;
  if (Array.isArray(vehicleCandidates)) {
    const vehicles = vehicleCandidates.filter(
      (item): item is string => typeof item === "string" && item.length > 0,
    );
    if (vehicles.length > 0) return vehicles;
  }
  const candidates = runMetadata.available_launch_providers;
  if (!Array.isArray(candidates)) return [];
  return candidates.filter((item): item is string => typeof item === "string" && item.length > 0);
}

function extractRequirementEnvelopes(runMetadata: Record<string, unknown>): string[] {
  const candidates = runMetadata.available_requirement_envelopes;
  if (!Array.isArray(candidates)) return [];
  return candidates.filter((item): item is string => typeof item === "string" && item.length > 0);
}

function extractThermalFidelities(runMetadata: Record<string, unknown>): string[] {
  const candidates = runMetadata.available_thermal_fidelities;
  if (!Array.isArray(candidates)) return [];
  return candidates.filter((item): item is string => typeof item === "string" && item.length > 0);
}

function normalizeRequirementEnvelopeSelection(
  value: unknown,
  available: readonly string[],
): string {
  const normalized = typeof value === "string" ? value.trim() : "";
  if (!normalized) return MISSION_ENVELOPE_SENTINEL;
  if (normalized === MISSION_ENVELOPE_SENTINEL) return normalized;
  return available.includes(normalized) ? normalized : MISSION_ENVELOPE_SENTINEL;
}

function normalizeThermalFidelitySelection(
  value: unknown,
  available: readonly string[],
): ThermalFidelity {
  const normalized = typeof value === "string" ? value.trim() : "";
  if (normalized === "analytic_orbital_flux" && available.includes("analytic_orbital_flux")) {
    return "analytic_orbital_flux";
  }
  return "asserted_profile";
}

function uqModeFromMetadata(
  runMetadata: Record<string, unknown>,
): "Nominal" | "Range" | "Distribution" | "Sensitivity" {
  const analysisStack = runMetadata.analysis_stack;
  const stackDefault =
    analysisStack &&
    typeof analysisStack === "object" &&
    typeof (analysisStack as Record<string, unknown>).uq_mode_default === "string"
      ? String((analysisStack as Record<string, unknown>).uq_mode_default)
      : null;
  const fallback = typeof runMetadata.uq_mode === "string" ? runMetadata.uq_mode : null;
  const normalized = (stackDefault ?? fallback ?? "distribution").trim().toLowerCase();
  if (normalized === "nominal") return "Nominal";
  if (normalized === "range") return "Range";
  if (normalized === "sensitivity") return "Sensitivity";
  return "Distribution";
}

function extractHostPlatformOptions(runMetadata: Record<string, unknown>): HostPlatformOption[] {
  const candidates = runMetadata.available_host_platforms;
  if (!Array.isArray(candidates)) return [];
  const options: HostPlatformOption[] = [];
  for (const item of candidates) {
    if (!item || typeof item !== "object") continue;
    const raw = item as Record<string, unknown>;
    const key = typeof raw.key === "string" ? raw.key : "";
    const label = typeof raw.label === "string" ? raw.label : "";
    if (!key || !label) continue;
    options.push({
      key,
      label,
      vendor: typeof raw.vendor === "string" ? raw.vendor : null,
      model: typeof raw.model === "string" ? raw.model : null,
    });
  }
  return options;
}

function extractPropulsionSystemOptions(
  runMetadata: Record<string, unknown>,
): PropulsionSystemOption[] {
  const candidates = runMetadata.available_propulsion_systems;
  if (!Array.isArray(candidates)) return [];
  const options: PropulsionSystemOption[] = [];
  for (const item of candidates) {
    if (!item || typeof item !== "object") continue;
    const raw = item as Record<string, unknown>;
    const key = typeof raw.key === "string" ? raw.key : "";
    const label = typeof raw.label === "string" ? raw.label : key;
    if (key) options.push({ key, label });
  }
  return options;
}

function extractScenarioParameterControls(
  runMetadata: Record<string, unknown>,
): ScenarioParameterControl[] {
  const candidates = runMetadata.scenario_parameter_controls;
  if (!Array.isArray(candidates)) return [];
  const controls: ScenarioParameterControl[] = [];
  for (const item of candidates) {
    if (!item || typeof item !== "object") continue;
    const raw = item as Record<string, unknown>;
    if (
      typeof raw.id !== "string" ||
      typeof raw.label !== "string" ||
      (raw.surface !== "workspace" && raw.surface !== "programme") ||
      (raw.selection_field !== "selected_host_platform_key" &&
        raw.selection_field !== "selected_propulsion_system_key" &&
        raw.selection_field !== "scenario_configuration") ||
      typeof raw.option_source !== "string"
    ) {
      continue;
    }
    const optionLabels: Record<string, string> = {};
    if (raw.option_labels && typeof raw.option_labels === "object") {
      for (const [key, value] of Object.entries(raw.option_labels as Record<string, unknown>)) {
        if (typeof value === "string") optionLabels[key] = value;
      }
    }
    controls.push({
      id: raw.id,
      label: raw.label,
      surface: raw.surface,
      selection_field: raw.selection_field,
      option_source: raw.option_source,
      default_value: typeof raw.default_value === "string" ? raw.default_value : undefined,
      option_labels: optionLabels,
    });
  }
  return controls;
}

type EntryDescentPendingSelection = {
  scenarioKey: string;
  bodyId: string;
  launchProductId: string;
  recoveryPackageId: string;
};

function EntryDescentWorkspaceControls({
  options,
  pending,
  isSelecting,
  onSelect,
}: {
  options: EntryDescentSelectionOptionsResponse | null;
  pending: EntryDescentPendingSelection;
  isSelecting: boolean;
  onSelect: (field: "scenarioKey" | "launchProductId" | "recoveryPackageId", value: string) => void;
}): JSX.Element {
  const scenario = options?.scenarios.find((item) => item.scenario_key === pending.scenarioKey);
  const recoveryOptions = (options?.recovery_packages ?? []).filter(
    (item) =>
      !scenario ||
      (item.scenario_keys.includes(scenario.scenario_key) && item.body_ids.includes(scenario.body_id)),
  );
  const disabled = !options || isSelecting;
  return (
    <>
      <label className="wb-shellbar__field">
        <span className="wb-shellbar__label">Scenario</span>
        <select className="wb-shellbar__select" value={pending.scenarioKey} onChange={(event) => onSelect("scenarioKey", event.target.value)} disabled={disabled}>
          <option value="">Select reviewed scenario</option>
          {(options?.scenarios ?? []).map((item) => <option key={`${item.scenario_key}:${item.body_id}`} value={item.scenario_key}>{item.scenario_key.replaceAll("_", " ")}</option>)}
        </select>
      </label>
      <label className="wb-shellbar__field">
        <span className="wb-shellbar__label">Launch vehicle</span>
        <select className="wb-shellbar__select" value={pending.launchProductId} onChange={(event) => onSelect("launchProductId", event.target.value)} disabled={disabled}>
          <option value="">Select reviewed launch vehicle</option>
          {(options?.launch_products ?? []).map((item) => <option key={item.product_id} value={item.product_id}>{item.display_name}</option>)}
        </select>
      </label>
      <label className="wb-shellbar__field">
        <span className="wb-shellbar__label">Target recovery zone</span>
        <select className="wb-shellbar__select" value={pending.recoveryPackageId} onChange={(event) => onSelect("recoveryPackageId", event.target.value)} disabled={disabled}>
          <option value="">Select reviewed recovery zone</option>
          {recoveryOptions.map((item) => <option key={item.package_id} value={item.package_id}>{item.display_name}</option>)}
        </select>
      </label>
    </>
  );
}

export function AppShell(): JSX.Element {
  const location = useLocation();
  const navigate = useNavigate();
  const isEntryDescentRoute = location.pathname.replace(/\/+$/, "") === "/mission/entry-descent";
  const [summaryRefreshToken, setSummaryRefreshToken] = useState(0);
  const summary = useApiResource(
    () => platformApiClient.getRunSummaryV2(),
    [summaryRefreshToken],
    {
      keepPreviousData: true,
      cacheKey: `shell-run-summary:${summaryRefreshToken}`,
      cacheTtlMs: 8000,
    },
  );
  const workspaceSelectionOptions = useApiResource(
    () => platformApiClient.getWorkspaceSelectionOptions(),
    [],
    { cacheKey: "workspace-selection-options", cacheTtlMs: 60000 },
  );
  const [activeScenario, setActiveScenario] = useState<string>("");
  const [selectedScenario, setSelectedScenario] = useState<string>("");
  const [activeScenarioSlug, setActiveScenarioSlug] = useState<string>("");
  const [selectedScenarioConfiguration, setSelectedScenarioConfiguration] = useState<string>("");
  const [uqMode, setUqMode] = useState<"Nominal" | "Range" | "Distribution" | "Sensitivity">(
    "Distribution",
  );
  const [switchingScenario, setSwitchingScenario] = useState(false);
  const [shellError, setShellError] = useState<string | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);
  const [inspectorItem, setInspectorItem] = useState<InspectorItem | null>(null);
  const [activeLaunchVehicle, setActiveLaunchVehicle] = useState<string>("");
  const [selectedLaunchVehicle, setSelectedLaunchVehicle] = useState<string>("");
  const [activeHostPlatformKey, setActiveHostPlatformKey] = useState<string>("");
  const [selectedHostPlatformKey, setSelectedHostPlatformKey] = useState<string>("");
  const [activePropulsionSystemKey, setActivePropulsionSystemKey] = useState<string>("");
  const [selectedPropulsionSystemKey, setSelectedPropulsionSystemKey] = useState<string>("");
  const [activeTpsMaterial, setActiveTpsMaterial] = useState<string>("");
  const [activeRequirementEnvelope, setActiveRequirementEnvelope] = useState<string>("");
  const [selectedRequirementEnvelope, setSelectedRequirementEnvelope] = useState<string>("");
  const [activeThermalFidelity, setActiveThermalFidelity] =
    useState<ThermalFidelity>("asserted_profile");
  const [selectedThermalFidelity, setSelectedThermalFidelity] =
    useState<ThermalFidelity>("asserted_profile");
  const [activeEntryTpsFidelity, setActiveEntryTpsFidelity] =
    useState<EntryTpsFidelity>("engineering_correlation");
  const [switchStartedAtEpochMs, setSwitchStartedAtEpochMs] = useState<number | null>(null);
  const [switchElapsedMs, setSwitchElapsedMs] = useState(0);
  const [lastSwitchDurationMs, setLastSwitchDurationMs] = useState<number | null>(null);
  const entryDescentOptions = useApiResource(
    () => platformApiClient.getEntryDescentSelectionOptions(),
    [],
    { cacheKey: "entry-descent-options", cacheTtlMs: 60000 },
  );
  const [entryDescentSelection, setEntryDescentSelection] = useState<EntryDescentWorkspaceSelection | null>(null);
  const [entryDescentPending, setEntryDescentPending] = useState<EntryDescentPendingSelection>({
    scenarioKey: "",
    bodyId: "",
    launchProductId: "",
    recoveryPackageId: "",
  });
  const [entryDescentSelecting, setEntryDescentSelecting] = useState(false);
  const [entryDescentError, setEntryDescentError] = useState<string | null>(null);
  const [entryDescentMaterialization, setEntryDescentMaterialization] = useState<"restored_cached_run" | "materialized_run" | null>(null);
  const [entryDescentElapsedMs, setEntryDescentElapsedMs] = useState<number | null>(null);
  const [entryDescentStartedAtEpochMs, setEntryDescentStartedAtEpochMs] = useState<number | null>(null);
  const entryDescentRequest = useRef(0);
  const entryDescentRestoredUrl = useRef<string | null>(null);
  const workspaceSelectionRequest = useRef(0);
  const repairedLegacyIrvStore = useRef<string | null>(null);
  const scenarioOptions = useMemo(
    () => workspaceSelectionOptions.data?.families.map((family) => family.family) ?? [],
    [workspaceSelectionOptions.data],
  );
  const launchVehicleOptions = useMemo(
    () => (summary.data ? extractLaunchVehicles(summary.data.run_metadata) : []),
    [summary.data],
  );
  const hostPlatformOptions = useMemo(
    () => (summary.data ? extractHostPlatformOptions(summary.data.run_metadata) : []),
    [summary.data],
  );
  const propulsionSystemOptions = useMemo(
    () => (summary.data ? extractPropulsionSystemOptions(summary.data.run_metadata) : []),
    [summary.data],
  );
  const scenarioParameterControls = useMemo(
    () => (summary.data ? extractScenarioParameterControls(summary.data.run_metadata) : []),
    [summary.data],
  );
  const requirementEnvelopeOptions = useMemo(
    () => (summary.data ? extractRequirementEnvelopes(summary.data.run_metadata) : []),
    [summary.data],
  );
  const thermalFidelityOptions = useMemo(
    () => (summary.data ? extractThermalFidelities(summary.data.run_metadata) : []),
    [summary.data],
  );
  const platformSelectionControl = scenarioParameterControls.find(
    (control) =>
      control.surface === "workspace" &&
      control.selection_field === "selected_host_platform_key",
  );
  const propulsionSelectionControl = scenarioParameterControls.find(
    (control) =>
      control.surface === "workspace" &&
      control.selection_field === "selected_propulsion_system_key",
  );
  const selectedWorkspaceFamily =
    workspaceSelectionOptions.data?.families.find(
      (family) => family.family === selectedScenario,
    ) ??
    workspaceFamilyForIdentity(
      workspaceSelectionOptions.data,
      summary.data?.selected_scenario ?? null,
    );
  const configurationOptions = selectedWorkspaceFamily?.configurations ?? [];

  useEffect(() => {
    if (!summary.data) return;
    const selectedLaunch =
      summary.data.run_metadata.selected_launch_vehicle ??
      summary.data.run_metadata.selected_launch_provider;
    const selectedHostKey = summary.data.run_metadata.selected_host_platform_key;
    const selectedPropulsionKey = summary.data.run_metadata.selected_propulsion_system_key;
    const selectedEnvelope = summary.data.run_metadata.selected_requirement_envelope;
    const selectedThermal = summary.data.run_metadata.selected_thermal_fidelity;
    const selectedTpsMaterialValue = summary.data.run_metadata.selected_tps_material;
    const selectedFidelity = summary.data.run_metadata.selected_entry_tps_fidelity;
    const selectedScenarioIdentity = summary.data.selected_scenario;
    const summarySelectionIsStale =
      !switchingScenario &&
      selectedScenarioConfiguration.length > 0 &&
      selectedScenarioIdentity !== null &&
      selectedScenarioIdentity.configuration !== selectedScenarioConfiguration;
    setUqMode(uqModeFromMetadata(summary.data.run_metadata));
    const selectedFamily = workspaceFamilyForIdentity(
      workspaceSelectionOptions.data,
      selectedScenarioIdentity,
    );
    const resolvedScenario = selectedFamily?.family ?? "";
    if (!summarySelectionIsStale) {
      if (resolvedScenario && resolvedScenario !== activeScenario) {
        setActiveScenario(resolvedScenario);
      }
      if (!switchingScenario && resolvedScenario && resolvedScenario !== selectedScenario) {
        setSelectedScenario(resolvedScenario);
      }
      if (selectedScenarioIdentity) {
        setActiveScenarioSlug(selectedScenarioIdentity.slug);
        if (!switchingScenario) {
          setSelectedScenarioConfiguration(selectedScenarioIdentity.configuration);
        }
      }
    }
    const resolvedLaunch =
      typeof selectedLaunch === "string" && selectedLaunch.length > 0
        ? selectedLaunch
        : launchVehicleOptions.length > 0
          ? launchVehicleOptions[0]
          : "";
    if (resolvedLaunch && resolvedLaunch !== activeLaunchVehicle) {
      setActiveLaunchVehicle(resolvedLaunch);
    }
    if (!switchingScenario && resolvedLaunch && resolvedLaunch !== selectedLaunchVehicle) {
      setSelectedLaunchVehicle(resolvedLaunch);
    }
    const resolvedHost =
      typeof selectedHostKey === "string" && selectedHostKey.length > 0
        ? selectedHostKey
        : hostPlatformOptions.length > 0
          ? hostPlatformOptions[0].key
          : "";
    if (resolvedHost && resolvedHost !== activeHostPlatformKey) {
      setActiveHostPlatformKey(resolvedHost);
    }
    if (!switchingScenario && resolvedHost && resolvedHost !== selectedHostPlatformKey) {
      setSelectedHostPlatformKey(resolvedHost);
    }
    const resolvedPropulsion =
      typeof selectedPropulsionKey === "string" && selectedPropulsionKey.length > 0
        ? selectedPropulsionKey
        : propulsionSystemOptions.length > 0
          ? propulsionSystemOptions[0].key
          : "";
    if (resolvedPropulsion !== activePropulsionSystemKey) {
      setActivePropulsionSystemKey(resolvedPropulsion);
    }
    if (!switchingScenario && resolvedPropulsion !== selectedPropulsionSystemKey) {
      setSelectedPropulsionSystemKey(resolvedPropulsion);
    }
    const resolvedEnvelope = normalizeRequirementEnvelopeSelection(
      selectedEnvelope,
      requirementEnvelopeOptions,
    );
    if (resolvedEnvelope && resolvedEnvelope !== activeRequirementEnvelope) {
      setActiveRequirementEnvelope(resolvedEnvelope);
    }
    if (!switchingScenario && resolvedEnvelope && resolvedEnvelope !== selectedRequirementEnvelope) {
      setSelectedRequirementEnvelope(resolvedEnvelope);
    }
    const resolvedThermal = normalizeThermalFidelitySelection(
      selectedThermal,
      thermalFidelityOptions,
    );
    if (resolvedThermal !== activeThermalFidelity) {
      setActiveThermalFidelity(resolvedThermal);
    }
    if (!switchingScenario && resolvedThermal !== selectedThermalFidelity) {
      setSelectedThermalFidelity(resolvedThermal);
    }
    const resolvedTpsMaterial =
      typeof selectedTpsMaterialValue === "string" && selectedTpsMaterialValue.length > 0
        ? selectedTpsMaterialValue
        : "";
    if (resolvedTpsMaterial && resolvedTpsMaterial !== activeTpsMaterial) {
      setActiveTpsMaterial(resolvedTpsMaterial);
    }
    const resolvedFidelity =
      selectedFidelity === "engineering_correlation" ||
      selectedFidelity === "engineering_penetration_heuristic" ||
      selectedFidelity === "conduction_constant_property" ||
      selectedFidelity === "dec_braun_decomposing" ||
      selectedFidelity === "cma_charring"
        ? selectedFidelity
        : "engineering_correlation";
    if (resolvedFidelity !== activeEntryTpsFidelity) {
      setActiveEntryTpsFidelity(resolvedFidelity);
    }
  }, [
    activeEntryTpsFidelity,
    activeRequirementEnvelope,
    activeThermalFidelity,
    activeHostPlatformKey,
    activePropulsionSystemKey,
    activeLaunchVehicle,
    activeScenario,
    activeTpsMaterial,
    hostPlatformOptions,
    propulsionSystemOptions,
    requirementEnvelopeOptions,
    thermalFidelityOptions,
    launchVehicleOptions,
    scenarioOptions,
    selectedHostPlatformKey,
    selectedPropulsionSystemKey,
    selectedLaunchVehicle,
    selectedRequirementEnvelope,
    selectedThermalFidelity,
    selectedScenario,
    summary.data,
    workspaceSelectionOptions.data,
    switchingScenario,
  ]);

  useEffect(() => {
    if (!switchingScenario) {
      setSwitchElapsedMs(0);
      return;
    }
    if (switchStartedAtEpochMs === null) {
      return;
    }
    setSwitchElapsedMs(Math.max(0, Date.now() - switchStartedAtEpochMs));
    const timer = window.setInterval(() => {
      setSwitchElapsedMs(Math.max(0, Date.now() - switchStartedAtEpochMs));
    }, 250);
    return () => {
      window.clearInterval(timer);
    };
  }, [switchStartedAtEpochMs, switchingScenario]);

  useEffect(() => {
    if (!entryDescentSelecting || entryDescentStartedAtEpochMs === null) return;
    const updateElapsed = (): void => {
      setEntryDescentElapsedMs(Math.max(0, Date.now() - entryDescentStartedAtEpochMs));
    };
    updateElapsed();
    const timer = window.setInterval(updateElapsed, 250);
    return () => window.clearInterval(timer);
  }, [entryDescentSelecting, entryDescentStartedAtEpochMs]);

  const apiHasError = isEntryDescentRoute
    ? !!entryDescentError
    : !!summary.error || !!workspaceSelectionOptions.error || !!shellError;
  const apiStatusClass = apiHasError
    ? "wb-shellbar__status-dot wb-shellbar__status-dot--error"
    : summary.isLoading || workspaceSelectionOptions.isLoading || switchingScenario || (isEntryDescentRoute && (entryDescentOptions.isLoading || entryDescentSelecting))
      ? "wb-shellbar__status-dot wb-shellbar__status-dot--loading"
      : "wb-shellbar__status-dot wb-shellbar__status-dot--ok";
  const scenarioSelectCacheLabel = useMemo(() => {
    const runMetadata = summary.data?.run_metadata;
    if (!runMetadata || typeof runMetadata !== "object") return null;
    const cacheMeta = (runMetadata as Record<string, unknown>).scenario_select_cache;
    if (!cacheMeta || typeof cacheMeta !== "object") return null;
    const cacheMap = cacheMeta as Record<string, unknown>;
    const hit = cacheMap.hit;
    const recomputeMs = cacheMap.recompute_ms;
    const executionProfile = cacheMap.execution_profile;
    const topModule =
      executionProfile &&
      typeof executionProfile === "object" &&
      typeof (executionProfile as Record<string, unknown>).top_module_id === "string"
        ? String((executionProfile as Record<string, unknown>).top_module_id)
        : null;
    const topModuleMs =
      executionProfile &&
      typeof executionProfile === "object" &&
      typeof (executionProfile as Record<string, unknown>).top_module_elapsed_ms === "number"
        ? Number((executionProfile as Record<string, unknown>).top_module_elapsed_ms)
        : null;
    const topModuleLabel =
      topModule && topModuleMs !== null
        ? ` · top ${topModule} ${(topModuleMs / 1000).toFixed(1)}s`
        : "";
    if (hit === true) {
      return `backend cache hit${topModuleLabel}`;
    }
    if (typeof recomputeMs === "number" && Number.isFinite(recomputeMs)) {
      return `backend recompute ${(recomputeMs / 1000).toFixed(1)}s${topModuleLabel}`;
    }
    return null;
  }, [summary.data]);
  const apiStatusLabel = isEntryDescentRoute && entryDescentError
    ? "Entry & Descent selection error"
    : apiHasError
      ? "API Error"
      : isEntryDescentRoute && (entryDescentOptions.isLoading || entryDescentSelecting)
        ? "Updating Entry & Descent evidence"
        : switchingScenario
      ? "Refreshing Evidence"
      : summary.isLoading || workspaceSelectionOptions.isLoading
        ? "API Loading"
        : `API Healthy${
            scenarioSelectCacheLabel ? ` · ${scenarioSelectCacheLabel}` : ""
          }${
            lastSwitchDurationMs !== null
              ? ` · Last recomposition ${(lastSwitchDurationMs / 1000).toFixed(1)}s`
              : ""
          }`;
  const selectedHostPlatformLabel = useMemo(() => {
    const activeOption = hostPlatformOptions.find(
      (option) => option.key === selectedHostPlatformKey,
    );
    return activeOption?.label ?? selectedHostPlatformKey ?? "";
  }, [hostPlatformOptions, selectedHostPlatformKey]);
  const selectedRequirementEnvelopeLabel = useMemo(
    () =>
      selectedRequirementEnvelope === MISSION_ENVELOPE_SENTINEL
        ? "Mission spec"
        : selectedRequirementEnvelope || "—",
    [selectedRequirementEnvelope],
  );
  async function applyEntryDescentSelection(
    next: EntryDescentPendingSelection,
    options: EntryDescentSelectionOptionsResponse,
  ): Promise<void> {
    const scenario = options.scenarios.find((item) => item.scenario_key === next.scenarioKey);
    const recovery = options.recovery_packages.find((item) => item.package_id === next.recoveryPackageId);
    if (
      !scenario ||
      (next.bodyId && next.bodyId !== scenario.body_id) ||
      !options.launch_products.some((item) => item.product_id === next.launchProductId) ||
      !recovery ||
      !recovery.scenario_keys.includes(scenario.scenario_key) ||
      !recovery.body_ids.includes(scenario.body_id)
    ) {
      setEntryDescentError("Select a compatible reviewed scenario, launch vehicle and recovery zone.");
      return;
    }
    const request = entryDescentRequest.current + 1;
    entryDescentRequest.current = request;
    setEntryDescentSelecting(true);
    setEntryDescentError(null);
    setEntryDescentMaterialization(null);
    setEntryDescentStartedAtEpochMs(Date.now());
    setEntryDescentElapsedMs(0);
    try {
      const response = await platformApiClient.selectEntryDescentRun({
        scenarioKey: scenario.scenario_key,
        bodyId: scenario.body_id,
        launchProductId: next.launchProductId,
        recoveryPackageId: next.recoveryPackageId,
      });
      if (entryDescentRequest.current !== request) return;
      setEntryDescentSelection({
        scenarioKey: response.context.scenario_key,
        bodyId: response.context.body_id,
        launchProductId: response.context.launch_product_id,
        recoveryPackageId: response.context.recovery_package_id,
        runId: response.context.run_id,
      });
      setEntryDescentMaterialization(response.materialization);
      setEntryDescentElapsedMs(response.elapsed_ms);
      const search = new URLSearchParams({
        scenario: response.context.scenario_key,
        body: response.context.body_id,
        launch: response.context.launch_product_id,
        recovery: response.context.recovery_package_id,
      });
      entryDescentRestoredUrl.current = search.toString();
      navigate({ pathname: "/mission/entry-descent", search: `?${search.toString()}` }, { replace: true });
    } catch (error: unknown) {
      if (entryDescentRequest.current !== request) return;
      setEntryDescentError(error instanceof Error ? error.message : "Entry & Descent selection failed.");
    } finally {
      if (entryDescentRequest.current === request) {
        setEntryDescentSelecting(false);
        setEntryDescentStartedAtEpochMs(null);
      }
    }
  }

  function handleEntryDescentSelection(
    field: "scenarioKey" | "launchProductId" | "recoveryPackageId",
    value: string,
  ): void {
    const next = {
      ...entryDescentPending,
      [field]: value,
      ...(field === "scenarioKey" ? { bodyId: "" } : {}),
    };
    setEntryDescentPending(next);
    if (
      entryDescentOptions.data &&
      next.scenarioKey &&
      next.launchProductId &&
      next.recoveryPackageId
    ) {
      void applyEntryDescentSelection(next, entryDescentOptions.data);
    }
  }

  useEffect(() => {
    if (!isEntryDescentRoute || !entryDescentOptions.data) return;
    const params = new URLSearchParams(location.search);
    const next: EntryDescentPendingSelection = {
      scenarioKey: params.get("scenario") ?? "",
      bodyId: params.get("body") ?? "",
      launchProductId: params.get("launch") ?? "",
      recoveryPackageId: params.get("recovery") ?? "",
    };
    const restoredKey = params.toString();
    if (!next.scenarioKey || !next.launchProductId || !next.recoveryPackageId) {
      if (entryDescentSelection) {
        setEntryDescentPending({
          scenarioKey: entryDescentSelection.scenarioKey,
          bodyId: entryDescentSelection.bodyId,
          launchProductId: entryDescentSelection.launchProductId,
          recoveryPackageId: entryDescentSelection.recoveryPackageId,
        });
        return;
      }
      const defaultSelection = entryDescentOptions.data.default_selection;
      const defaultKey = `default:${defaultSelection.scenario_key}:${defaultSelection.body_id}:${defaultSelection.launch_product_id}:${defaultSelection.recovery_package_id}`;
      if (entryDescentRestoredUrl.current === defaultKey) return;
      entryDescentRestoredUrl.current = defaultKey;
      const defaultPending: EntryDescentPendingSelection = {
        scenarioKey: defaultSelection.scenario_key,
        bodyId: defaultSelection.body_id,
        launchProductId: defaultSelection.launch_product_id,
        recoveryPackageId: defaultSelection.recovery_package_id,
      };
      setEntryDescentPending(defaultPending);
      void applyEntryDescentSelection(defaultPending, entryDescentOptions.data);
      return;
    }
    if (entryDescentRestoredUrl.current === restoredKey) return;
    entryDescentRestoredUrl.current = restoredKey;
    setEntryDescentPending(next);
    void applyEntryDescentSelection(next, entryDescentOptions.data);
  }, [entryDescentOptions.data, entryDescentSelection, isEntryDescentRoute, location.search]);

  async function applyWorkspaceSelection(
    nextScenario: string,
    nextLaunchVehicle: string,
    nextHostPlatformKey: string,
    nextRequirementEnvelope: string,
    nextThermalFidelity: string,
    nextScenarioConfiguration = "",
    nextPropulsionSystemKey = selectedPropulsionSystemKey,
    nextScenarioSlug = activeScenarioSlug,
    forceRecompute = false,
  ): Promise<boolean> {
    const normalizedRequirementEnvelope = normalizeRequirementEnvelopeSelection(
      nextRequirementEnvelope,
      requirementEnvelopeOptions,
    );
    const normalizedThermalFidelity = normalizeThermalFidelitySelection(
      nextThermalFidelity,
      thermalFidelityOptions,
    );
    if (!nextScenario || switchingScenario) {
      setSelectedScenario(nextScenario);
      setSelectedLaunchVehicle(nextLaunchVehicle);
      setSelectedHostPlatformKey(nextHostPlatformKey);
      setSelectedRequirementEnvelope(normalizedRequirementEnvelope);
      setSelectedThermalFidelity(normalizedThermalFidelity);
      setSelectedScenarioConfiguration(nextScenarioConfiguration);
      setSelectedPropulsionSystemKey(nextPropulsionSystemKey);
      return false;
    }

    setSelectedScenario(nextScenario);
    setSelectedLaunchVehicle(nextLaunchVehicle);
    setSelectedHostPlatformKey(nextHostPlatformKey);
    setSelectedRequirementEnvelope(normalizedRequirementEnvelope);
    setSelectedThermalFidelity(normalizedThermalFidelity);
    setSelectedScenarioConfiguration(nextScenarioConfiguration);
    setSelectedPropulsionSystemKey(nextPropulsionSystemKey);

    const noChange =
      nextScenario === activeScenario &&
      nextLaunchVehicle === activeLaunchVehicle &&
      nextHostPlatformKey === activeHostPlatformKey &&
      normalizedRequirementEnvelope === activeRequirementEnvelope &&
      normalizedThermalFidelity === activeThermalFidelity &&
      nextScenarioConfiguration === selectedScenarioConfiguration &&
      nextPropulsionSystemKey === activePropulsionSystemKey;
    if (noChange && !forceRecompute) return true;

    const request = workspaceSelectionRequest.current + 1;
    workspaceSelectionRequest.current = request;
    setSwitchingScenario(true);
    const switchStart = Date.now();
    setSwitchStartedAtEpochMs(switchStart);
    setSwitchElapsedMs(0);
    setShellError(null);
    try {
      const nextSummary = nextScenarioConfiguration
        ? await platformApiClient.selectScenario(
            nextScenario,
            nextLaunchVehicle || undefined,
            undefined,
            nextHostPlatformKey || undefined,
            normalizedRequirementEnvelope || undefined,
            normalizedThermalFidelity,
            undefined,
            undefined,
            nextScenarioSlug,
            nextScenarioConfiguration,
            nextPropulsionSystemKey || undefined,
          )
        : nextPropulsionSystemKey
          ? await platformApiClient.selectScenario(
              nextScenario,
              nextLaunchVehicle || undefined,
              undefined,
              nextHostPlatformKey || undefined,
              normalizedRequirementEnvelope || undefined,
              normalizedThermalFidelity,
              undefined,
              undefined,
              undefined,
              undefined,
              nextPropulsionSystemKey,
            )
          : await platformApiClient.selectScenario(
              nextScenario,
              nextLaunchVehicle || undefined,
              undefined,
              nextHostPlatformKey || undefined,
              normalizedRequirementEnvelope || undefined,
              normalizedThermalFidelity,
            );
      if (workspaceSelectionRequest.current !== request) return false;
      const nextScenarioIdentity = nextSummary.selected_scenario;
      const resolvedFamily = workspaceFamilyForIdentity(
        workspaceSelectionOptions.data,
        nextScenarioIdentity,
      );
      if (!resolvedFamily) {
        throw new Error("Selected scenario is unavailable in the reviewed workspace catalogue.");
      }
      const resolvedScenario = resolvedFamily.family;
      setActiveScenario(resolvedScenario);
      setSelectedScenario(resolvedScenario);
      if (nextScenarioIdentity) {
        setActiveScenarioSlug(nextScenarioIdentity.slug);
        setSelectedScenarioConfiguration(nextScenarioIdentity.configuration);
      }
      const nextLaunch =
        nextSummary.run_metadata.selected_launch_vehicle ??
        nextSummary.run_metadata.selected_launch_provider;
      let resolvedLaunch = nextLaunchVehicle;
      if (typeof nextLaunch === "string") {
        resolvedLaunch = nextLaunch;
      }
      setActiveLaunchVehicle(resolvedLaunch);
      setSelectedLaunchVehicle(resolvedLaunch);
      const nextHost = nextSummary.run_metadata.selected_host_platform_key;
      let resolvedHost = nextHostPlatformKey;
      if (typeof nextHost === "string") {
        resolvedHost = nextHost;
      }
      setActiveHostPlatformKey(resolvedHost);
      setSelectedHostPlatformKey(resolvedHost);
      const nextPropulsion = nextSummary.run_metadata.selected_propulsion_system_key;
      const resolvedPropulsion =
        typeof nextPropulsion === "string" ? nextPropulsion : "";
      setActivePropulsionSystemKey(resolvedPropulsion);
      setSelectedPropulsionSystemKey(resolvedPropulsion);
      const nextEnvelope = nextSummary.run_metadata.selected_requirement_envelope;
      let resolvedEnvelope = normalizedRequirementEnvelope || activeRequirementEnvelope;
      if (typeof nextEnvelope === "string" && nextEnvelope.length > 0) {
        resolvedEnvelope = nextEnvelope;
      }
      resolvedEnvelope = normalizeRequirementEnvelopeSelection(
        resolvedEnvelope,
        requirementEnvelopeOptions,
      );
      setActiveRequirementEnvelope(resolvedEnvelope);
      setSelectedRequirementEnvelope(resolvedEnvelope);
      const nextThermal = nextSummary.run_metadata.selected_thermal_fidelity;
      let resolvedThermal = normalizedThermalFidelity;
      if (typeof nextThermal === "string" && nextThermal.length > 0) {
        resolvedThermal = normalizeThermalFidelitySelection(
          nextThermal,
          thermalFidelityOptions,
        );
      }
      setActiveThermalFidelity(resolvedThermal);
      setSelectedThermalFidelity(resolvedThermal);
      const nextMaterial = nextSummary.run_metadata.selected_tps_material;
      let resolvedMaterial = activeTpsMaterial;
      if (typeof nextMaterial === "string" && nextMaterial.length > 0) {
        resolvedMaterial = nextMaterial;
      }
      setActiveTpsMaterial(resolvedMaterial);
      const nextFidelity = nextSummary.run_metadata.selected_entry_tps_fidelity;
      let resolvedFidelity: EntryTpsFidelity = activeEntryTpsFidelity;
      if (
        nextFidelity === "engineering_correlation" ||
        nextFidelity === "engineering_penetration_heuristic" ||
        nextFidelity === "conduction_constant_property" ||
        nextFidelity === "dec_braun_decomposing" ||
        nextFidelity === "cma_charring"
      ) {
        resolvedFidelity = nextFidelity;
      }
      setActiveEntryTpsFidelity(resolvedFidelity);
      setUqMode(uqModeFromMetadata(nextSummary.run_metadata));
      setRefreshToken((value) => value + 1);
      setSummaryRefreshToken((value) => value + 1);
      setLastSwitchDurationMs(Date.now() - switchStart);
      return true;
    } catch (error: unknown) {
      if (workspaceSelectionRequest.current !== request) return false;
      const message = error instanceof Error ? error.message : "Scenario switch failed.";
      setShellError(message);
      setSelectedScenario(activeScenario);
      setSelectedLaunchVehicle(activeLaunchVehicle);
      setSelectedHostPlatformKey(activeHostPlatformKey);
      setSelectedPropulsionSystemKey(activePropulsionSystemKey);
      setSelectedRequirementEnvelope(activeRequirementEnvelope);
      setSelectedThermalFidelity(activeThermalFidelity);
      setSelectedScenarioConfiguration("");
      setLastSwitchDurationMs(Date.now() - switchStart);
      return false;
    } finally {
      if (workspaceSelectionRequest.current === request) {
        setSwitchingScenario(false);
        setSwitchStartedAtEpochMs(null);
      }
    }
  }

  useEffect(() => {
    const summaryData = summary.data;
    const identity = summaryData?.selected_scenario;
    const runMetadata = summaryData?.run_metadata;
    if (
      !summaryData ||
      !identity ||
      identity.slug !== "integrated_return_vehicle" ||
      switchingScenario
    ) {
      return;
    }
    const selectedPropulsion = runMetadata?.selected_propulsion_system_key;
    if (typeof selectedPropulsion === "string" && selectedPropulsion.length > 0) return;

    const repairKey = `${identity.slug}/${identity.configuration}`;
    if (repairedLegacyIrvStore.current === repairKey) return;
    const concept = runMetadata?.selected_concept;
    if (typeof concept !== "string" || concept.length === 0) return;

    // A result store created before the IRV propulsion trade was introduced has
    // no selected-propulsion identity, which means its physical evidence is the
    // old six-line projection. Recompose it once with the canonical scenario;
    // the runner applies the declared default propulsion option.
    repairedLegacyIrvStore.current = repairKey;
    void applyWorkspaceSelection(
      concept,
      "",
      "",
      selectedRequirementEnvelope,
      selectedThermalFidelity,
      identity.configuration,
      "",
      identity.slug,
      true,
    );
  }, [
    selectedRequirementEnvelope,
    selectedThermalFidelity,
    summary.data,
    switchingScenario,
  ]);

  async function handleScenarioChange(nextScenario: string): Promise<void> {
    const family = workspaceSelectionOptions.data?.families.find(
      (item) => item.family === nextScenario,
    );
    if (!family) {
      setShellError("Select a reviewed scenario family.");
      return;
    }
    await applyWorkspaceSelection(
      family.family,
      selectedLaunchVehicle,
      selectedHostPlatformKey,
      selectedRequirementEnvelope,
      selectedThermalFidelity,
      family.default_scenario.configuration,
      selectedPropulsionSystemKey,
      family.default_scenario.slug,
    );
  }

  async function handleScenarioConfigurationChange(configuration: string): Promise<void> {
    const selectedConfiguration = selectedWorkspaceFamily?.configurations.find(
      (item) => item.scenario.configuration === configuration,
    );
    if (!selectedWorkspaceFamily || !selectedConfiguration) {
      setShellError("Select a reviewed scenario configuration.");
      return;
    }
    await applyWorkspaceSelection(
      selectedWorkspaceFamily.family,
      selectedLaunchVehicle,
      selectedHostPlatformKey,
      selectedRequirementEnvelope,
      selectedThermalFidelity,
      selectedConfiguration.scenario.configuration,
      selectedPropulsionSystemKey,
      selectedConfiguration.scenario.slug,
    );
  }

  async function handleLaunchVehicleChange(nextVehicle: string): Promise<void> {
    await applyWorkspaceSelection(
      selectedScenario,
      nextVehicle,
      selectedHostPlatformKey,
      selectedRequirementEnvelope,
      selectedThermalFidelity,
      selectedScenarioConfiguration,
    );
  }

  async function handleHostPlatformChange(nextPlatformKey: string): Promise<void> {
    await applyWorkspaceSelection(
      selectedScenario,
      selectedLaunchVehicle,
      nextPlatformKey,
      selectedRequirementEnvelope,
      selectedThermalFidelity,
      selectedScenarioConfiguration,
    );
  }

  async function handlePropulsionSystemChange(nextPropulsionSystemKey: string): Promise<void> {
    await applyWorkspaceSelection(
      selectedScenario,
      selectedLaunchVehicle,
      selectedHostPlatformKey,
      selectedRequirementEnvelope,
      selectedThermalFidelity,
      selectedScenarioConfiguration,
      nextPropulsionSystemKey,
    );
  }

  async function applyScenarioConfiguration(nextConfiguration: string): Promise<boolean> {
    const selectedConfiguration = selectedWorkspaceFamily?.configurations.find(
      (item) => item.scenario.configuration === nextConfiguration,
    );
    if (!selectedWorkspaceFamily || !selectedConfiguration) {
      setShellError("Select a reviewed scenario configuration.");
      return false;
    }
    return applyWorkspaceSelection(
      selectedWorkspaceFamily.family,
      selectedLaunchVehicle,
      selectedHostPlatformKey,
      selectedRequirementEnvelope,
      selectedThermalFidelity,
      selectedConfiguration.scenario.configuration,
      selectedPropulsionSystemKey,
      selectedConfiguration.scenario.slug,
    );
  }

  return (
    <div className="wb-app">
      <header className="wb-shellbar">
        <div className="wb-shellbar__brand">
          <p className="wb-sidebar__logo">Lumai Whiteboard</p>
        </div>
        <div className="wb-shellbar__controls">
          {isEntryDescentRoute ? <EntryDescentWorkspaceControls options={entryDescentOptions.data} pending={entryDescentPending} isSelecting={entryDescentSelecting} onSelect={handleEntryDescentSelection} /> : null}
          {!isEntryDescentRoute ? <label className="wb-shellbar__field">
            <span className="wb-shellbar__label">Scenario</span>
            <select
              className="wb-shellbar__select"
              value={selectedScenario}
              onChange={(event) => {
                void handleScenarioChange(event.target.value);
              }}
              disabled={
                summary.isLoading ||
                !!summary.error ||
                workspaceSelectionOptions.isLoading ||
                !!workspaceSelectionOptions.error ||
                scenarioOptions.length === 0 ||
                switchingScenario
              }
            >
              {scenarioOptions.length === 0 ? <option value="">—</option> : null}
              {scenarioOptions.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label> : null}
          {configurationOptions.length > 1 && !isEntryDescentRoute ? (
            <label className="wb-shellbar__field">
              <span className="wb-shellbar__label">Configuration</span>
              <select
                className="wb-shellbar__select"
                value={selectedScenarioConfiguration}
                onChange={(event) => {
                  void handleScenarioConfigurationChange(event.target.value);
                }}
                disabled={
                  summary.isLoading ||
                  !!summary.error ||
                  workspaceSelectionOptions.isLoading ||
                  !!workspaceSelectionOptions.error ||
                  switchingScenario
                }
              >
                {configurationOptions.map((option) => (
                  <option
                    key={`${option.scenario.slug}:${option.scenario.configuration}`}
                    value={option.scenario.configuration}
                  >
                    {option.display_name}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {!isEntryDescentRoute ? <label className="wb-shellbar__field">
            <span className="wb-shellbar__label">Launch Vehicle</span>
            <select
              className="wb-shellbar__select"
              value={selectedLaunchVehicle}
              onChange={(event) => {
                void handleLaunchVehicleChange(event.target.value);
              }}
              disabled={
                summary.isLoading ||
                !!summary.error ||
                launchVehicleOptions.length === 0 ||
                switchingScenario
              }
            >
              {launchVehicleOptions.length === 0 ? <option value="">—</option> : null}
              {launchVehicleOptions.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label> : null}
          {platformSelectionControl && !isEntryDescentRoute ? (
            <label className="wb-shellbar__field">
              <span className="wb-shellbar__label">{platformSelectionControl.label}</span>
              <select
                className="wb-shellbar__select"
                value={selectedHostPlatformKey}
                onChange={(event) => {
                  void handleHostPlatformChange(event.target.value);
                }}
                disabled={
                  summary.isLoading ||
                  !!summary.error ||
                  hostPlatformOptions.length === 0 ||
                  switchingScenario
                }
              >
                {hostPlatformOptions.length === 0 ? <option value="">—</option> : null}
                {hostPlatformOptions.map((option) => (
                  <option key={option.key} value={option.key}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {propulsionSelectionControl && !isEntryDescentRoute ? (
            <label className="wb-shellbar__field">
              <span className="wb-shellbar__label">{propulsionSelectionControl.label}</span>
              <select
                className="wb-shellbar__select"
                value={selectedPropulsionSystemKey}
                onChange={(event) => {
                  void handlePropulsionSystemChange(event.target.value);
                }}
                disabled={
                  summary.isLoading ||
                  !!summary.error ||
                  propulsionSystemOptions.length === 0 ||
                  switchingScenario
                }
              >
                {propulsionSystemOptions.length === 0 ? <option value="">—</option> : null}
                {propulsionSystemOptions.map((option) => (
                  <option key={option.key} value={option.key}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <div className="wb-shellbar__status" aria-live="polite">
            <span className={apiStatusClass} />
            <span>{shellError ?? apiStatusLabel}</span>
            {!isEntryDescentRoute && summary.data?.run_context ? (
              <span className="wb-code">Workspace run {summary.data.run_context.run_id}</span>
            ) : null}
          </div>
        </div>
      </header>
      <div className="wb-workspace">
        <aside className="wb-sidebar">
          <div className="wb-sidebar__brand">
            <p className="wb-sidebar__subtitle">Decision Workflow</p>
          </div>
          <nav className="wb-nav" aria-label="Primary">
            {navGroups.map((group) => (
              <section className="wb-nav__group" key={group.label}>
                <p className="wb-nav__group-label">{group.label}</p>
                <div className="wb-nav__items">
                  {group.items.map((item) => (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      className={({ isActive }) =>
                        `wb-nav__item${isActive ? " wb-nav__item--active" : ""}`
                      }
                    >
                      {item.label}
                    </NavLink>
                  ))}
                </div>
              </section>
            ))}
          </nav>
        </aside>
        <main className="wb-main">
          {switchingScenario ? (
            <div className="wb-refresh-banner" aria-live="polite">
              Refreshing evidence for{" "}
              <span className="wb-code wb-code--wrap">
                {selectedScenario || "—"} | {selectedLaunchVehicle || "—"} |{" "}
                {selectedHostPlatformLabel || "—"} | {selectedRequirementEnvelopeLabel} |{" "}
                {selectedThermalFidelity}
              </span>{" "}
              ({(switchElapsedMs / 1000).toFixed(1)}s elapsed)
              . Showing previous validated evidence until recomposition completes.
            </div>
          ) : null}
          <Outlet
            context={
              {
                scenario: activeScenario,
                scenarioSlug: activeScenarioSlug,
                scenarioConfiguration: selectedScenarioConfiguration,
                scenarioParameterControls,
                uqMode,
                refreshToken,
                launchVehicle: activeLaunchVehicle,
                hostPlatformKey: activeHostPlatformKey,
                propulsionSystemKey: activePropulsionSystemKey,
                requirementEnvelope: activeRequirementEnvelope,
                requirementEnvelopeOptions,
                thermalFidelity: activeThermalFidelity,
                thermalFidelityOptions,
                tpsMaterial: activeTpsMaterial,
                entryTpsFidelity: activeEntryTpsFidelity,
                entryDescent: {
                  selection: entryDescentSelection,
                  options: entryDescentOptions.data,
                  isLoading: entryDescentOptions.isLoading || entryDescentSelecting,
                  error: entryDescentError ?? entryDescentOptions.error,
                  materialization: entryDescentMaterialization,
                  elapsedMs: entryDescentElapsedMs,
                },
                applyScenarioSelection: async (
                  nextScenario: string,
                  nextLaunchVehicle?: string,
                  nextHostPlatformKey?: string,
                  nextRequirementEnvelope?: string,
                  nextThermalFidelity?: string,
                ) =>
                  applyWorkspaceSelection(
                    nextScenario,
                    nextLaunchVehicle ?? selectedLaunchVehicle,
                    nextHostPlatformKey ?? selectedHostPlatformKey,
                    nextRequirementEnvelope ?? selectedRequirementEnvelope,
                    nextThermalFidelity ?? selectedThermalFidelity,
                  ),
                applyScenarioConfiguration,
                applyPropulsionSystem: async (propulsionSystemKey: string) => {
                  await handlePropulsionSystemChange(propulsionSystemKey);
                  return true;
                },
                inspectorItem,
                setInspectorItem,
              } satisfies WorkspaceContext
            }
          />
        </main>
        <aside className="wb-inspector" aria-label="Inspector">
          <p className="wb-inspector__title">Inspector</p>
          {inspectorItem ? (
            <div className="wb-inspector__content">
              <p className="wb-inspector__item-title">{inspectorItem.title}</p>
              {inspectorItem.value ? (
                <p className="wb-num wb-inspector__item-value">{inspectorItem.value}</p>
              ) : null}
              {inspectorItem.status ? (
                <p className="wb-caption">State: {inspectorItem.status}</p>
              ) : null}
              {inspectorItem.gate ? (
                <p className="wb-caption">Gate: {inspectorItem.gate}</p>
              ) : null}
              {inspectorItem.owner ? (
                <p className="wb-caption">Owner: {inspectorItem.owner}</p>
              ) : null}
              {inspectorItem.dueDate ? (
                <p className="wb-caption">Due: {inspectorItem.dueDate}</p>
              ) : null}
              {inspectorItem.method ? (
                <p className="wb-caption">Method: {inspectorItem.method}</p>
              ) : null}
              {inspectorItem.evidence ? (
                <p className="wb-caption">Evidence: {inspectorItem.evidence}</p>
              ) : null}
              {inspectorItem.inputs && inspectorItem.inputs.length > 0 ? (
                <div>
                  <p className="wb-inspector__label">Inputs</p>
                  <ul className="wb-list">
                    {inspectorItem.inputs.map((entry) => (
                      <li key={entry}>{entry}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {inspectorItem.assumptions && inspectorItem.assumptions.length > 0 ? (
                <div>
                  <p className="wb-inspector__label">Assumptions</p>
                  <ul className="wb-list">
                    {inspectorItem.assumptions.map((entry) => (
                      <li key={entry}>{entry}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {inspectorItem.provenance && inspectorItem.provenance.length > 0 ? (
                <div>
                  <p className="wb-inspector__label">Provenance</p>
                  <ul className="wb-list">
                    {inspectorItem.provenance.map((entry) => (
                      <li key={entry}>{entry}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {inspectorItem.actionToClose ? (
                <div>
                  <p className="wb-inspector__label">Action To Close</p>
                  <p className="wb-caption">{inspectorItem.actionToClose}</p>
                </div>
              ) : null}
            </div>
          ) : (
            <p className="wb-caption">
              Select an evidence row to inspect method, assumptions, and action-to-close detail.
            </p>
          )}
        </aside>
      </div>
    </div>
  );
}
