import { useOutletContext } from "react-router-dom";

import type { EntryDescentSelectionOptionsResponse } from "../api/contracts";

export type ScenarioParameterControl = {
  id: string;
  label: string;
  surface: "workspace" | "programme";
  selection_field:
    | "selected_host_platform_key"
    | "selected_propulsion_system_key"
    | "scenario_configuration";
  option_source: string;
  default_value?: string;
  option_labels: Record<string, string>;
};

export type WorkspaceContext = {
  scenario: string;
  scenarioSlug: string;
  scenarioConfiguration: string;
  scenarioParameterControls: ScenarioParameterControl[];
  uqMode: "Nominal" | "Range" | "Distribution" | "Sensitivity";
  refreshToken: number;
  launchVehicle: string;
  hostPlatformKey: string;
  propulsionSystemKey: string;
  requirementEnvelope: string;
  requirementEnvelopeOptions: string[];
  thermalFidelity: "asserted_profile" | "analytic_orbital_flux";
  thermalFidelityOptions: string[];
  tpsMaterial: string;
  entryTpsFidelity:
    | "engineering_correlation"
    | "engineering_penetration_heuristic"
    | "conduction_constant_property"
    | "dec_braun_decomposing"
    | "cma_charring";
  entryDescent?: EntryDescentWorkspaceState;
  applyScenarioSelection: (
    nextScenario: string,
    nextLaunchVehicle?: string,
    nextHostPlatformKey?: string,
    nextRequirementEnvelope?: string,
    nextThermalFidelity?: string,
  ) => Promise<boolean>;
  applyPropulsionSystem: (propulsionSystemKey: string) => Promise<boolean>;
  applyScenarioConfiguration: (configuration: string) => Promise<boolean>;
  inspectorItem: InspectorItem | null;
  setInspectorItem: (item: InspectorItem | null) => void;
};

export type InspectorItem = {
  title: string;
  status?: string;
  value?: string;
  gate?: string;
  owner?: string;
  dueDate?: string;
  method?: string;
  evidence?: string;
  inputs?: string[];
  assumptions?: string[];
  provenance?: string[];
  actionToClose?: string;
};

export type EntryDescentWorkspaceSelection = {
  scenarioKey: string;
  bodyId: string;
  launchProductId: string;
  recoveryPackageId: string;
  runId: string;
};

export type EntryDescentWorkspaceState = {
  selection: EntryDescentWorkspaceSelection | null;
  options: EntryDescentSelectionOptionsResponse | null;
  isLoading: boolean;
  error: string | null;
  materialization: "restored_cached_run" | "materialized_run" | null;
  elapsedMs: number | null;
};

const defaultWorkspaceContext: WorkspaceContext = {
  scenario: "",
  scenarioSlug: "",
  scenarioConfiguration: "",
  scenarioParameterControls: [],
  uqMode: "Distribution",
  refreshToken: 0,
  launchVehicle: "",
  hostPlatformKey: "",
  propulsionSystemKey: "",
  requirementEnvelope: "",
  requirementEnvelopeOptions: [],
  thermalFidelity: "asserted_profile",
  thermalFidelityOptions: [],
  tpsMaterial: "",
  entryTpsFidelity: "engineering_correlation",
  applyScenarioSelection: async () => false,
  applyPropulsionSystem: async () => false,
  applyScenarioConfiguration: async () => false,
  inspectorItem: null,
  setInspectorItem: () => {},
};

export function useWorkspaceContext(): WorkspaceContext {
  return useOutletContext<WorkspaceContext | undefined>() ?? defaultWorkspaceContext;
}
