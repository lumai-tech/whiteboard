import { useMemo, useState } from "react";

import type {
  AnalysisResultRecord,
  AnalysisStatus,
  ConopsV2Response,
  EntryTPSEvidenceV2Response,
  MissionBurnExecutionEvidenceResponse,
  MissionClosureEvidenceV2Response,
  MissionControlAllocationEvidenceResponse,
  MissionCoupledDispersionEvidenceResponse,
  MissionGeographicEntryEvidenceResponse,
  MissionGeographicDescentEvidenceResponse,
  MissionSyntheticTargetingCampaignResponse,
  MissionSyntheticTargetingCampaignRawResponse,
  MissionOrbitAccessEvidenceResponse,
  MissionStateVectorTargetingEvidenceResponse,
  MissionOrbitAccessSummary,
  PlotFigureResponse,
  RecoveryTargetingEvidence,
  SystemPhysicalEvidenceV2Response,
} from "../api/contracts";
import { platformApiClient } from "../api/client";
import type { AnswerStripItem } from "../components/AnswerStrip";
import { AnswerStrip } from "../components/AnswerStrip";
import { CaveatList } from "../components/CaveatList";
import { EvidenceCard } from "../components/EvidenceCard";
import { InspectButton } from "../components/InspectButton";
import type { OpenItem } from "../components/OpenItemsList";
import { OpenItemsList } from "../components/OpenItemsList";
import { RawEvidenceDrawer } from "../components/RawEvidenceDrawer";
import { ResultRecordCard } from "../components/ResultRecordCard";
import { RecoveryConstraintHierarchy } from "../components/RecoveryConstraintHierarchy";
import { RecoveryClosureFunnel } from "../components/RecoveryClosureFunnel";
import { StatusChip } from "../components/StatusChip";
import { TrackCharacterisation } from "../components/TrackCharacterisation";
import type { UqMode } from "../components/UqModeFilter";
import { UqModeFilter } from "../components/UqModeFilter";
import { PlotlyFigure } from "../components/charts/PlotlyFigure";
import {
  ClosureActionsPanel,
  DecisionHeader,
  DriverStrip,
  EvidenceTabs,
  PrimaryEvidenceRegion,
  SupportingEvidenceGrid,
} from "../components/workflow/WorkflowPrimitives";
import { ApiErrorCard, ApiLoadingCard } from "../components/StateCards";
import { useApiResource } from "../hooks/useApiResource";
import { abbreviateHash } from "../utils/provenance";
import { useWorkspaceContext } from "../shell/workspaceContext";
import { recoverySiteForConfiguration } from "../recoveryZones";

type MissionWorkflowPayload = {
  resultCount: number;
  statusCounts: Record<AnalysisStatus, number>;
  deorbitRecord: AnalysisResultRecord | null;
  entryTrajectoryRecord: AnalysisResultRecord | null;
  entryCorridorRecord: AnalysisResultRecord | null;
  visibilityRecord: AnalysisResultRecord | null;
  orbitalLifetimeRecord: AnalysisResultRecord | null;
  debrisRecord: AnalysisResultRecord | null;
};

type MissionPageView = "all" | "mission-closure" | "entry-descent" | "visibility";

type EntryTabDefinition = {
  id: string;
  label: string;
  hint: string;
};

function asNumber(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return value;
}

function formatSigned(value: number, digits = 2): string {
  const abs = Math.abs(value).toFixed(digits);
  return `${value >= 0 ? "+" : "-"}${abs}`;
}

function round(value: number | null, digits = 2): string {
  if (value === null) return "—";
  return value.toFixed(digits);
}

// Bounded so a large declared population cannot mount thousands of DOM rows.
// The full population remains in the result store and the raw evidence drawer.
const MAX_REACHABLE_OPPORTUNITY_ROWS = 60;

function orbitAccessEipText(
  opportunity: MissionOrbitAccessEvidenceResponse["opportunities"][number],
): string {
  if (
    opportunity.eip_latitude_deg === null ||
    opportunity.eip_longitude_deg === null
  ) {
    return "—";
  }
  return `${opportunity.eip_latitude_deg.toFixed(2)}°, ${opportunity.eip_longitude_deg.toFixed(2)}°`;
}

function finiteBurnEipText(
  opportunity: MissionBurnExecutionEvidenceResponse["reachable_opportunities"][number],
): string {
  if (
    opportunity.eip_latitude_deg === null ||
    opportunity.eip_longitude_deg === null
  ) {
    return "—";
  }
  return `${opportunity.eip_latitude_deg.toFixed(2)}°, ${opportunity.eip_longitude_deg.toFixed(2)}°`;
}

function recoveryCaveatsWithoutRenderedFacts(
  caveats: MissionGeographicDescentEvidenceResponse["caveats"],
): MissionGeographicDescentEvidenceResponse["caveats"] {
  return caveats.filter((caveat) => {
    const basisFields = new Set(caveat.basis_fields);
    return !(
      basisFields.has("touchdown_inside_permitted_area_count") ||
      basisFields.has("recovery_linked_eip_envelope.vertices") ||
      basisFields.has("eip_corridor_intercept_comparison.eip_corridor") ||
      (basisFields.has("recovery_area.status") &&
        basisFields.has("recovery_linked_eip_envelope.status"))
    );
  });
}

const RECOVERY_SITE_LABEL_BY_ID: Readonly<Record<string, string>> = {
  "synthetic:azores_region_demo_v0": "Azores (synthetic)",
  "synthetic:koonibba_region_demo_v0": "Koonibba (synthetic)",
};

export { recoverySiteForConfiguration } from "../recoveryZones";

function recoverySiteLabel(recoverySiteId: string): string {
  return RECOVERY_SITE_LABEL_BY_ID[recoverySiteId] ?? recoverySiteId;
}

function terminalDecayDurationText(
  body: { decay_envelope: { duration_lower_yr: number | null; duration_upper_yr: number | null; model_scope: string } | null },
): string {
  const envelope = body.decay_envelope;
  if (!envelope) return "—";
  if (envelope.duration_lower_yr !== null && envelope.duration_upper_yr !== null) {
    return `${envelope.duration_lower_yr.toFixed(2)}–${envelope.duration_upper_yr.toFixed(2)} yr`;
  }
  return envelope.model_scope === "per_body_decay_inputs_pending"
    ? "Per-body inputs pending"
    : "Burn geometry pending";
}

function terminalEnvelopeText(
  body: { disposition_kind: string; decay_envelope: { latitude_band_limit_deg: number | null } | null },
): string {
  const envelope = body.decay_envelope;
  if (!envelope) return body.disposition_kind === "controlled_recovery" ? "Targeted recovery" : "—";
  const latitude = envelope.latitude_band_limit_deg;
  return latitude === null
    ? "Non-localised; inclination pending"
    : `±${latitude.toFixed(1)}°; all longitudes`;
}

function formatTpsFidelityLabel(method: string | null | undefined): string {
  if (method === "engineering_correlation") return "Engineering Correlation";
  if (method === "engineering_penetration_heuristic") return "Engineering Penetration Heuristic";
  if (method === "conduction_constant_property") return "Conduction Constant Property";
  if (method === "dec_braun_decomposing") return "Dec/Braun Decomposing";
  if (method === "cma_charring") return "CMA Charring (External)";
  if (!method) return "—";
  return method;
}

function formatSizingConvergenceSummary(
  sizingConvergence: Record<string, unknown> | undefined,
): string {
  if (!sizingConvergence) return "—";
  const status =
    typeof sizingConvergence.status === "string" ? sizingConvergence.status : "unknown";
  const converged =
    typeof sizingConvergence.converged === "boolean"
      ? sizingConvergence.converged
      : null;
  const iterations =
    typeof sizingConvergence.iterations === "number"
      ? sizingConvergence.iterations
      : null;
  const residual =
    typeof sizingConvergence.residual_k === "number"
      ? sizingConvergence.residual_k
      : null;
  const lead = converged === null ? status : `${status} (${converged ? "converged" : "not converged"})`;
  const iterText = iterations === null ? "n/a" : iterations.toFixed(0);
  const residualText = residual === null ? "n/a" : residual.toFixed(2);
  return `${lead} | iterations=${iterText} | residual=${residualText} K`;
}

function statusFromRaw(value: string): AnalysisStatus {
  const valid: AnalysisStatus[] = [
    "valid",
    "warning",
    "failed",
    "not_applicable",
    "not_run",
    "blocked",
    "unsupported",
  ];
  return valid.includes(value as AnalysisStatus) ? (value as AnalysisStatus) : "warning";
}

function visibilityAnswerStripItems(
  payload: MissionWorkflowPayload,
  readiness: ConopsV2Response["visibility_readiness"] | null,
): AnswerStripItem[] {
  const lifetime = payload.orbitalLifetimeRecord;
  const debris = payload.debrisRecord;

  const lifetimeSolarMin = asNumber(lifetime?.values?.lifetime_solar_min_yr);
  const lifetimeSolarMax = asNumber(lifetime?.values?.lifetime_solar_max_yr);

  const debrisMargin = asNumber(debris?.values?.margin_yr);
  const debrisThreshold = asNumber(debris?.values?.threshold_yr);

  return [
    {
      key: "contact",
      label: "Best Geometry-Sample Contact",
      value:
        readiness?.best_sample_contact_minutes === null || !readiness
          ? "NOT DERIVED"
          : `${readiness.best_sample_contact_minutes.toFixed(1)} min/sample`,
      detail:
        readiness?.stations_with_contact_count !== null && readiness
          ? `${readiness.stations_with_contact_count} stations with contact · analysis sample`
          : "geometry sample basis is unavailable",
      status: readiness?.geometry_status ?? "warning",
    },
    {
      key: "cadence",
      label:
        readiness?.time_basis === "explicit_daily" &&
        readiness.contact_windows_per_day !== null
          ? "Passes / Day"
          : "Contact Cadence",
      value:
        readiness?.time_basis !== "explicit_daily" ||
        readiness.contact_windows_per_day === null
          ? "NOT DERIVED"
          : `${readiness.contact_windows_per_day.toFixed(1)} windows/day`,
      detail:
        readiness?.time_basis === "explicit_daily" &&
        readiness.contact_minutes_per_day !== null &&
        readiness.contact_minutes_per_window !== null
          ? `${readiness.contact_minutes_per_day.toFixed(1)} min/day · ${readiness.contact_minutes_per_window.toFixed(1)} min/window`
          : readiness?.cadence_source ?? "system.science_return cadence is unavailable",
      status:
        readiness?.time_basis === "explicit_daily" &&
        readiness.contact_windows_per_day !== null
          ? "valid"
          : "warning",
    },
    {
      key: "lifetime",
      label: "Orbital Lifetime",
      value:
        lifetimeSolarMin !== null && lifetimeSolarMax !== null
          ? `${round(lifetimeSolarMax, 1)}–${round(lifetimeSolarMin, 1)} yr`
          : "—",
      detail: "solar max to solar min bracket",
      status: lifetime?.status,
    },
    {
      key: "debris",
      label: "Debris Margin",
      value: debrisMargin !== null ? `${formatSigned(debrisMargin, 1)} yr` : "—",
      detail:
        debrisThreshold !== null ? `vs ${debrisThreshold.toFixed(0)} yr threshold` : "regulatory threshold",
      status: debris?.status,
    },
  ];
}

function visibilityOpenItems(
  payload: MissionWorkflowPayload,
  readiness: ConopsV2Response["visibility_readiness"] | null,
): OpenItem[] {
  const items: OpenItem[] = (readiness?.open_actions ?? []).map((action, index) => ({
    key: `visibility-readiness-${index}`,
    text: action,
    owner: "Mission/comms lead",
    dueDate: "Before trajectory gate review",
    gate: "Mission closure",
    evidence: "api/v2/conops.visibility_readiness",
    status: "warning",
  }));
  const add = (
    record: AnalysisResultRecord | null,
    label: string,
    owner: string,
    evidence: string,
  ) => {
    if (!record) return;
    for (const warning of record.warnings ?? []) {
      items.push({
        key: `${record.id}-${warning}`,
        text: `${label}: ${warning}`,
        owner,
        dueDate: "Before trajectory gate review",
        gate: "Mission closure",
        evidence,
        status: record.status,
      });
    }
  };
  add(
    payload.visibilityRecord,
    "Visibility",
    "Comms/ground segment lead",
    "mission.visibility_contact_windows",
  );
  add(
    payload.orbitalLifetimeRecord,
    "Orbital lifetime",
    "Mission analyst",
    "mission.orbital_lifetime",
  );
  add(
    payload.debrisRecord,
    "Debris closure",
    "Safety/regulatory lead",
    "regulatory.debris_lifetime",
  );
  return items;
}

function missionDriverStripItems(payload: MissionClosureEvidenceV2Response): AnswerStripItem[] {
  return payload.driver_rows.slice(0, 5).map((row) => ({
    key: row.key,
    label: row.label,
    value: row.value,
    detail: row.detail,
    status: statusFromRaw(row.status),
  }));
}

function recoveryTargetingStripItems(
  targeting: RecoveryTargetingEvidence,
): AnswerStripItem[] {
  const containment = targeting.containment_probability;
  return [
    {
      key: "target-plane-access",
      label: "Plane Access",
      value: targeting.plane_access ? "Reachable" : "Not reachable",
      detail: `${formatSigned(targeting.plane_access_margin_deg, 2)} deg latitude margin`,
      status: targeting.plane_access ? "valid" : "failed",
    },
    {
      key: "target-deorbit-margin",
      label: "De-orbit Margin",
      value:
        targeting.delta_v_margin_ms === null
          ? "—"
          : `${formatSigned(targeting.delta_v_margin_ms, 1)} m/s`,
      detail: `${targeting.nominal_opportunities_per_day} geometric opportunities/day`,
      status: targeting.propulsion_margin_pass ? "valid" : "warning",
    },
    {
      key: "target-eip",
      label: "Targeted EIP",
      value: `${targeting.eip_lat_deg.toFixed(2)}°, ${targeting.eip_lon_deg.toFixed(2)}°`,
      detail: `${targeting.entry_downrange_km.toFixed(0)} km to splashdown`,
      status: targeting.launch_state_complete ? "valid" : "warning",
    },
    {
      key: "target-containment",
      label: "Zone Containment",
      value: containment === null ? "—" : `${(100 * containment).toFixed(1)}%`,
      detail: `threshold ${(100 * targeting.containment_threshold).toFixed(0)}%`,
      status:
        targeting.containment_pass && targeting.guidance_dispersion_qualified
          ? "valid"
          : "warning",
    },
  ];
}

function missionActionOpenItems(payload: MissionClosureEvidenceV2Response): OpenItem[] {
  return payload.open_items.map((row) => ({
    key: row.key,
    text: row.action_to_close,
    owner: row.owner,
    dueDate: row.due_date,
    gate: "Mission closure",
    evidence: row.evidence,
    status: statusFromRaw(row.status),
  }));
}

function entryActionOpenItems(
  closureEvidence: MissionClosureEvidenceV2Response | null,
  tpsEvidence: EntryTPSEvidenceV2Response | null,
): OpenItem[] {
  const items: OpenItem[] = [];
  if (closureEvidence?.critical_blocker) {
    items.push({
      key: "entry-critical-blocker",
      text: closureEvidence.critical_blocker,
      owner: "Mission analysis lead",
      dueDate: "Before entry/safety package freeze",
      gate: "Mission entry/descent",
      evidence: "mission.closure-evidence",
      status: "warning",
    });
  }
  for (const warning of tpsEvidence?.warnings ?? []) {
    items.push({
      key: `entry-tps-${warning}`,
      text: warning,
      owner: "Thermal/TPS lead",
      dueDate: "Before TPS downselect",
      gate: "Mission entry/descent",
      evidence: "entry.tps-evidence",
      status: "warning",
    });
  }
  if (items.length === 0) {
    items.push({
      key: "entry-no-open-actions",
      text: "No active entry closure action is currently flagged by the evidence chain.",
      owner: "Mission analysis lead",
      dueDate: "Maintain through next gate review",
      gate: "Mission entry/descent",
      evidence: "entry.tps-evidence",
      status: "valid",
    });
  }
  return items;
}

function formatValue(value: number | string | boolean | null, units = ""): string {
  if (value === null) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return "—";
    const decimals = Math.abs(value) >= 100 ? 0 : 2;
    return `${value.toFixed(decimals)}${units}`;
  }
  return value || "—";
}

function heading(view: MissionPageView): { section: string; title: string } {
  if (view === "mission-closure") return { section: "Mission", title: "Mission Closure" };
  if (view === "entry-descent") return { section: "Mission", title: "Entry & Descent" };
  if (view === "visibility") return { section: "Mission", title: "Visibility & Contact" };
  return { section: "Mission", title: "Mission Workspace" };
}

type MissionSummaryRow = {
  key: string;
  field: string;
  value: string;
  source: string;
};

function missionSummaryRows(
  payload: MissionClosureEvidenceV2Response,
  deorbitRecord: AnalysisResultRecord | null,
): MissionSummaryRow[] {
  const deorbitValues = deorbitRecord?.values ?? {};
  const hasExternalPlatform = Boolean(payload.orbit_access.selected_platform_vendor);
  const requiredDeltaV = asNumber(deorbitValues.delta_v_total_ms);
  const hostDeltaVCapacity =
    asNumber(deorbitValues.propulsion_delta_v_capacity_ms)
    ?? asNumber(deorbitValues.host_platform_delta_v_capacity_ms);
  const authorityRatio =
    requiredDeltaV && requiredDeltaV > 0 && hostDeltaVCapacity !== null
      ? hostDeltaVCapacity / requiredDeltaV
      : null;
  const executionModel =
    typeof deorbitValues.deorbit_execution_model === "string"
      ? deorbitValues.deorbit_execution_model
      : null;
  const propulsionType =
    typeof deorbitValues.propulsion_type === "string"
      ? deorbitValues.propulsion_type
      : "unknown";
  const maneuverCount = asNumber(deorbitValues.maneuver_count);
  const deltaVPerManeuver = asNumber(deorbitValues.delta_v_per_maneuver_ms);
  const thrustPerManeuver = asNumber(deorbitValues.thrust_per_maneuver_mN);
  const spiralDurationDays = asNumber(deorbitValues.spiral_duration_days);
  const deorbitModelSummary =
    executionModel === "continuous_low_thrust_spiral"
      ? `Continuous low-thrust spiral (${propulsionType}) | duration ${round(spiralDurationDays, 1)} d`
      : executionModel === "impulsive_burn"
        ? `Impulsive burn (${propulsionType}) | ${maneuverCount === null ? "—" : `${Math.round(maneuverCount)}`} maneuvers | DV/man ${round(deltaVPerManeuver, 2)} m/s | thrust ${round(thrustPerManeuver, 1)} mN`
        : executionModel ?? "Not stated";

  return [
    {
      key: "scenario",
      field: "Scenario",
      value: payload.selected_scenario
        ? `${payload.selected_scenario.slug} / ${payload.selected_scenario.configuration}`
        : payload.selected_concept,
      source: "run_metadata.selected_scenario",
    },
    {
      key: "concept",
      field: "Concept",
      value: payload.selected_concept,
      source: "run_metadata.selected_concept",
    },
    {
      key: "launch_vehicle",
      field: "Launch Vehicle",
      value: payload.orbit_access.launch_vehicle ?? "—",
      source: "run_metadata.selected_launch_vehicle",
    },
    {
      key: "launch_inclination",
      field: "Launch Inclination",
      value: formatValue(payload.orbit_access.selected_launch_nominal_inclination_deg, " deg"),
      source: "launch vehicle catalogue + mission shared.inclination_deg",
    },
    {
      key: "host_platform",
      field: hasExternalPlatform ? "External Platform" : "Primary External Interface",
      value:
        hasExternalPlatform
          ? `${payload.orbit_access.selected_platform_vendor} ${payload.orbit_access.selected_platform_model ?? ""}`.trim()
          : payload.orbit_access.launch_vehicle ?? "Launch vehicle",
      source: hasExternalPlatform
        ? "run_metadata.selected_host_platform_key"
        : "run_metadata.selected_launch_vehicle",
    },
    {
      key: "orbit_altitude",
      field: "Orbit Altitude",
      value: formatValue(payload.orbit_access.selected_platform_orbit_alt_km, " km"),
      source: hasExternalPlatform
        ? "selected external platform / launch nominal altitude"
        : "launch nominal altitude / mission orbit",
    },
    {
      key: "required_dv",
      field: "Required De-orbit Delta-V",
      value: requiredDeltaV !== null ? `${requiredDeltaV.toFixed(2)} m/s` : "—",
      source: "mission.deorbit_disposal.delta_v_total_ms",
    },
    {
      key: "capacity_dv",
      field: hasExternalPlatform ? "External-Platform Delta-V Capacity" : "Onboard De-orbit Authority",
      value:
        hostDeltaVCapacity !== null
          ? `${hostDeltaVCapacity.toFixed(2)} m/s`
          : "—",
      source: hasExternalPlatform
        ? "mission.deorbit_disposal.host_platform_delta_v_capacity_ms"
        : "mission.deorbit_disposal onboard propulsion model",
    },
    {
      key: "authority_ratio",
      field: "Authority Ratio (Capacity/Required)",
      value: authorityRatio !== null ? authorityRatio.toFixed(2) : "—",
      source: "derived from mission.deorbit_disposal",
    },
    {
      key: "deorbit_model_basis",
      field: "De-orbit Calculation Method",
      value: deorbitModelSummary,
      source: "mission.deorbit_disposal.deorbit_execution_model + propulsion_type",
    },
  ];
}

type OrbitAccessCompactRow = {
  key: string;
  field: string;
  value: string;
};

function orbitAccessCompactRows(orbitAccess: MissionOrbitAccessSummary): OrbitAccessCompactRow[] {
  const launchPath = [
    orbitAccess.launch_vehicle,
    orbitAccess.launch_provider,
  ].filter((entry): entry is string => Boolean(entry)).join(" / ");
  const launchInclination = formatValue(
    orbitAccess.selected_launch_nominal_inclination_deg,
    " deg",
  );
  const launchAltitude = formatValue(
    orbitAccess.selected_launch_nominal_altitude_km,
    " km",
  );
  const injectionGeometry =
    launchInclination === "—" && launchAltitude === "—"
      ? "—"
      : `${launchInclination} @ ${launchAltitude}`;
  const hostLabel = orbitAccess.selected_platform_vendor
    ? `${orbitAccess.selected_platform_vendor} ${orbitAccess.selected_platform_model ?? ""}`.trim()
    : "—";
  const hasExternalPlatform = Boolean(orbitAccess.selected_platform_vendor);

  return [
    {
      key: "launch_path",
      field: "Launch Path",
      value: launchPath || "—",
    },
    {
      key: "injection",
      field: "Injection Geometry",
      value: injectionGeometry,
    },
    {
      key: "host_platform",
      field: hasExternalPlatform ? "External Platform" : "Primary External Interface",
      value: hasExternalPlatform ? hostLabel : launchPath || "Launch vehicle",
    },
    {
      key: "host_orbit",
      field: hasExternalPlatform ? "External-Platform Orbit" : "Injection / Mission Orbit",
      value: formatValue(
        hasExternalPlatform
          ? orbitAccess.selected_platform_orbit_alt_km
          : orbitAccess.selected_platform_orbit_alt_km
            ?? orbitAccess.selected_launch_nominal_altitude_km,
        " km",
      ),
    },
    {
      key: "volume_fit",
      field: "Payload Volume Fit",
      value: `${formatValue(orbitAccess.selected_platform_available_payload_volume_u, " U")} available / ${formatValue(orbitAccess.payload_volume_required_u, " U")} required`,
    },
    {
      key: "payload_mass",
      field: "Payload/Entry Mass Requirement",
      value: formatValue(orbitAccess.payload_mass_required_kg, " kg"),
    },
    {
      key: "propulsion",
      field: hasExternalPlatform ? "External-Platform Propulsion" : "Onboard Propulsion Boundary",
      value: hasExternalPlatform ? [
        `Prop: ${formatValue(orbitAccess.selected_platform_max_prop_kg, " kg")}`,
        `Isp: ${formatValue(orbitAccess.selected_platform_isp_s, " s")}`,
        `Thrust: ${formatValue(orbitAccess.selected_platform_thrust_n, " N")}`,
      ].join(" | ") : [
        `Prop: ${formatValue(orbitAccess.selected_platform_max_prop_kg, " kg")}`,
        `Isp: ${formatValue(orbitAccess.selected_platform_isp_s, " s")}`,
        `Thrust: ${formatValue(orbitAccess.selected_platform_thrust_n, " N")}`,
      ].join(" | "),
    },
    {
      key: "power",
      field: hasExternalPlatform ? "External-Platform Power" : "Onboard Power Boundary",
      value: hasExternalPlatform ? [
        `Burn: ${formatValue(orbitAccess.selected_platform_burn_power_w, " W")}`,
        `Avg: ${formatValue(orbitAccess.selected_platform_avg_power_w, " W")}`,
      ].join(" | ") : [
        `Burn: ${formatValue(orbitAccess.selected_platform_burn_power_w, " W")}`,
        `Avg: ${formatValue(orbitAccess.selected_platform_avg_power_w, " W")}`,
      ].join(" | "),
    },
  ];
}

function uqModeToPlotMode(
  mode: UqMode,
): "nom" | "range" | "distribution" | "sensitivity" {
  if (mode === "Nominal") return "nom";
  if (mode === "Range") return "range";
  if (mode === "Sensitivity") return "sensitivity";
  return "distribution";
}

function uqModeToApiMode(
  mode: UqMode,
): "nominal" | "range" | "distribution" | "sensitivity" {
  if (mode === "Nominal") return "nominal";
  if (mode === "Range") return "range";
  if (mode === "Sensitivity") return "sensitivity";
  return "distribution";
}

function kelvinToCelsiusLabel(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${(value - 273.15).toFixed(1)} C`;
}

function secondsLabel(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${value.toFixed(digits)} s`;
}

function buildWallTemperatureFigure(
  tpsEvidence: EntryTPSEvidenceV2Response | null,
  systemEvidence: SystemPhysicalEvidenceV2Response | null,
): PlotFigureResponse["figure"] | null {
  if (!tpsEvidence) return null;
  const timeS = tpsEvidence.wall_temperature_time_s ?? [];
  const surfaceK = tpsEvidence.wall_temperature_surface_k ?? [];
  const backfaceK = tpsEvidence.wall_temperature_backface_k ?? [];
  if (
    timeS.length < 2 ||
    surfaceK.length !== timeS.length ||
    backfaceK.length !== timeS.length
  ) {
    return null;
  }

  const traces: Array<Record<string, unknown>> = [
    {
      type: "scatter",
      mode: "lines",
      name: "Surface",
      x: timeS,
      y: surfaceK,
      line: { color: "#B91C1C", width: 2.5 },
    },
    {
      type: "scatter",
      mode: "lines",
      name: "Backface",
      x: timeS,
      y: backfaceK,
      line: { color: "#2563EB", width: 2.5 },
    },
  ];

  const targetC = asNumber(systemEvidence?.payload_temp_target_c);
  const toleranceC = asNumber(systemEvidence?.payload_temp_tolerance_c);
  if (targetC !== null && toleranceC !== null) {
    const upperK = targetC + toleranceC + 273.15;
    const lowerK = targetC - toleranceC + 273.15;
    traces.push(
      {
        type: "scatter",
        mode: "lines",
        name: "Payload Upper Limit",
        x: timeS,
        y: timeS.map(() => upperK),
        line: { color: "#F59E0B", width: 1.5, dash: "dot" },
      },
      {
        type: "scatter",
        mode: "lines",
        name: "Payload Lower Limit",
        x: timeS,
        y: timeS.map(() => lowerK),
        line: { color: "#F59E0B", width: 1.5, dash: "dot" },
      },
    );
  }
  const bondlineLimitK = asNumber(tpsEvidence?.bondline_temperature_limit_k);
  if (bondlineLimitK !== null) {
    traces.push({
      type: "scatter",
      mode: "lines",
      name: "Bondline Limit",
      x: timeS,
      y: timeS.map(() => bondlineLimitK),
      line: { color: "#7C3AED", width: 1.5, dash: "dashdot" },
    });
  }

  return {
    data: traces,
    layout: {
      title: "Forebody Wall Temperature Transient",
      paper_bgcolor: "#FFFFFF",
      plot_bgcolor: "#FFFFFF",
      font: { family: "Inter, sans-serif", size: 12, color: "#374151" },
      margin: { l: 56, r: 24, t: 48, b: 48 },
      xaxis: { title: "Time [s]", gridcolor: "#E5E7EB", zerolinecolor: "#E5E7EB" },
      yaxis: { title: "Temperature [K]", gridcolor: "#E5E7EB", zerolinecolor: "#E5E7EB" },
      legend: { orientation: "h", y: 1.1 },
    },
  };
}

function buildInDepthResponseFigure(
  tpsEvidence: EntryTPSEvidenceV2Response | null,
): PlotFigureResponse["figure"] | null {
  if (!tpsEvidence) return null;
  const timeS = tpsEvidence.wall_temperature_time_s ?? [];
  const depthsM = tpsEvidence.in_depth_sensor_depths_m ?? [];
  const profilesK = tpsEvidence.in_depth_temperature_profiles_k ?? [];
  if (timeS.length < 2 || profilesK.length === 0 || depthsM.length !== profilesK.length) {
    return null;
  }
  const traces: Array<Record<string, unknown>> = [];
  for (let i = 0; i < profilesK.length; i += 1) {
    const profile = profilesK[i] ?? [];
    if (profile.length !== timeS.length) continue;
    const depthM = depthsM[i];
    traces.push({
      type: "scatter",
      mode: "lines",
      name: depthM === undefined ? `Sensor ${i + 1}` : `${(depthM * 1000).toFixed(2)} mm`,
      x: timeS,
      y: profile,
      line: { width: 2 },
    });
  }
  if (traces.length === 0) return null;

  return {
    data: traces,
    layout: {
      title: "In-depth TPS Material Response",
      paper_bgcolor: "#FFFFFF",
      plot_bgcolor: "#FFFFFF",
      font: { family: "Inter, sans-serif", size: 12, color: "#374151" },
      margin: { l: 56, r: 24, t: 48, b: 48 },
      xaxis: { title: "Time [s]", gridcolor: "#E5E7EB", zerolinecolor: "#E5E7EB" },
      yaxis: { title: "Temperature [K]", gridcolor: "#E5E7EB", zerolinecolor: "#E5E7EB" },
      legend: { orientation: "h", y: 1.1 },
    },
  };
}

function buildInDepthCharProfileFigure(
  tpsEvidence: EntryTPSEvidenceV2Response | null,
): PlotFigureResponse["figure"] | null {
  if (!tpsEvidence) return null;
  const depthsM = tpsEvidence.in_depth_sensor_depths_m ?? [];
  const finalChar = tpsEvidence.in_depth_char_final_profile ?? [];
  if (depthsM.length < 2 || depthsM.length !== finalChar.length) return null;
  return {
    data: [
      {
        type: "scatter",
        mode: "lines+markers",
        name: "Final Char Fraction",
        x: depthsM.map((depth) => depth * 1000),
        y: finalChar,
        line: { color: "#7C3AED", width: 2 },
        marker: { color: "#7C3AED", size: 6 },
      },
    ],
    layout: {
      title: "Final In-depth Char Fraction Profile",
      paper_bgcolor: "#FFFFFF",
      plot_bgcolor: "#FFFFFF",
      font: { family: "Inter, sans-serif", size: 12, color: "#374151" },
      margin: { l: 56, r: 24, t: 48, b: 48 },
      xaxis: {
        title: "Depth [mm]",
        gridcolor: "#E5E7EB",
        zerolinecolor: "#E5E7EB",
      },
      yaxis: {
        title: "Char Fraction [-]",
        range: [0, 1],
        gridcolor: "#E5E7EB",
        zerolinecolor: "#E5E7EB",
      },
      legend: { orientation: "h", y: 1.1 },
    },
  };
}

async function loadMissionWorkflow(): Promise<MissionWorkflowPayload> {
  const summary = await platformApiClient.getRunSummaryV2();
  const [deorbit, entryTrajectory, entryCorridor, visibility, orbitalLifetime, debris] = await Promise.allSettled([
    platformApiClient.getResultById("mission.deorbit_disposal"),
    platformApiClient.getResultById("mission.entry_trajectory"),
    platformApiClient.getResultById("mission.entry_corridor"),
    platformApiClient.getResultById("mission.visibility_contact_windows"),
    platformApiClient.getResultById("mission.orbital_lifetime"),
    platformApiClient.getResultById("regulatory.debris_lifetime"),
  ]);
  const deorbitRecord = deorbit.status === "fulfilled" ? deorbit.value : null;
  const visibilityRecord = visibility.status === "fulfilled" ? visibility.value : null;
  return {
    resultCount: summary.result_count,
    statusCounts: summary.status_counts,
    deorbitRecord,
    entryTrajectoryRecord:
      entryTrajectory.status === "fulfilled" ? entryTrajectory.value : null,
    entryCorridorRecord:
      entryCorridor.status === "fulfilled" ? entryCorridor.value : null,
    visibilityRecord,
    orbitalLifetimeRecord:
      orbitalLifetime.status === "fulfilled" ? orbitalLifetime.value : null,
    debrisRecord: debris.status === "fulfilled" ? debris.value : null,
  };
}

export default function MissionPage({
  view = "all",
}: {
  view?: MissionPageView;
}): JSX.Element {
  const workspace = useWorkspaceContext();
  const inspect = workspace.setInspectorItem;
  const [missionUqMode, setMissionUqMode] = useState<UqMode>(workspace.uqMode);
  const [campaignRaanDeg, setCampaignRaanDeg] = useState(0);
  const [rawCampaignOpen, setRawCampaignOpen] = useState(false);
  const recoverySiteId = recoverySiteForConfiguration(workspace.scenarioConfiguration);
  const isRecoveryTargetingScenario =
    workspace.scenario.includes("Controlled Return") ||
    workspace.scenarioConfiguration.startsWith("controlled_recovery_");
  const uqPlotMode = uqModeToPlotMode(missionUqMode);
  const uqApiMode = uqModeToApiMode(missionUqMode);
  const cacheScope = `${workspace.scenario}|${missionUqMode}|${workspace.refreshToken}`;

  const closureEvidence = useApiResource(
    () =>
      platformApiClient.getMissionClosureEvidence(
        workspace.scenario || undefined,
        uqApiMode,
      ),
    [workspace.scenario, uqApiMode, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-closure-evidence:${cacheScope}`,
    },
  );
  const workflow = useApiResource(
    () => {
      if (view === "mission-closure") {
        if (!closureEvidence.data) return Promise.resolve(null);
        if (closureEvidence.data.evidence_authority === "native") {
          return Promise.resolve(null);
        }
      }
      return loadMissionWorkflow();
    },
    [view, closureEvidence.data?.evidence_authority, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-workflow:${cacheScope}:${view}:${closureEvidence.data?.evidence_authority ?? "pending"}`,
    },
  );
  const terminalDispositions = useApiResource(
    () => platformApiClient.getTerminalDispositions(),
    [workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-terminal-dispositions:${cacheScope}`,
    },
  );
  const orbitAccessEvidence = useApiResource(
    async () => {
      try {
        return await platformApiClient.getMissionOrbitAccess();
      } catch {
        return null;
      }
    },
    [workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-orbit-access:${cacheScope}`,
    },
  );
  const orbitAccessPlot = useApiResource(
    () =>
      orbitAccessEvidence.data
        ? platformApiClient.getMissionOrbitAccessPlot()
        : Promise.resolve(null),
    [orbitAccessEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-orbit-access-plot:${cacheScope}:${orbitAccessEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const orbitAccessRecord = useApiResource(
    () =>
      orbitAccessEvidence.data
        ? platformApiClient.getResultById(orbitAccessEvidence.data.result_id)
        : Promise.resolve(null),
    [orbitAccessEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-orbit-access-record:${cacheScope}:${orbitAccessEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const burnExecutionEvidence = useApiResource(
    async () => {
      try {
        return await platformApiClient.getMissionBurnExecution();
      } catch {
        return null;
      }
    },
    [workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-burn-execution:${cacheScope}`,
    },
  );
  const burnExecutionFigure = useApiResource(
    () => burnExecutionEvidence.data ? platformApiClient.getMissionFiniteBurnAccessPlot() : Promise.resolve(null),
    [burnExecutionEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-finite-burn-access:${cacheScope}:${burnExecutionEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const stateVectorTargetingEvidence = useApiResource(
    async (): Promise<MissionStateVectorTargetingEvidenceResponse | null> => {
      if (!recoverySiteId) return null;
      try {
        return await platformApiClient.getMissionStateVectorTargeting();
      } catch {
        return null;
      }
    },
    [workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-state-vector-targeting:${cacheScope}`,
    },
  );
  const controlAllocationEvidence = useApiResource(
    async (): Promise<MissionControlAllocationEvidenceResponse | null> => {
      if (!recoverySiteId) return null;
      try {
        return await platformApiClient.getMissionControlAllocation();
      } catch {
        return null;
      }
    },
    [workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-control-allocation:${cacheScope}`,
    },
  );
  const campaignEvidence = useApiResource(
    (): Promise<MissionSyntheticTargetingCampaignResponse | null> => recoverySiteId
      ? platformApiClient.getMissionSyntheticTargetingCampaign(campaignRaanDeg, recoverySiteId)
      : Promise.resolve(null),
    [campaignRaanDeg, recoverySiteId, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-synthetic-targeting-campaign:${recoverySiteId ?? "none"}:${campaignRaanDeg}:${workspace.refreshToken}`,
    },
  );
  const campaignFigure = useApiResource(
    () => campaignEvidence.data && recoverySiteId
      ? platformApiClient.getMissionSyntheticTargetingCampaignPlot(campaignRaanDeg, recoverySiteId)
      : Promise.resolve(null),
    [campaignEvidence.data?.artifact_sha256, campaignRaanDeg, recoverySiteId, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-synthetic-targeting-campaign-plot:${recoverySiteId ?? "none"}:${campaignRaanDeg}:${campaignEvidence.data?.artifact_sha256 ?? "pending"}`,
    },
  );
  const campaignRawEvidence = useApiResource(
    (): Promise<MissionSyntheticTargetingCampaignRawResponse | null> =>
      rawCampaignOpen
        ? platformApiClient.getMissionSyntheticTargetingCampaignRaw(recoverySiteId)
        : Promise.resolve(null),
    [rawCampaignOpen, recoverySiteId, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-synthetic-targeting-campaign-raw:${recoverySiteId ?? "none"}:${workspace.refreshToken}`,
    },
  );
  // The finite-burn and geographic-entry raw records are 10.6 MB and 2.6 MB
  // respectively. They are
  // fetched only once their drawer is actually opened, rather than on mount for a
  // panel that starts collapsed.
  const [rawBurnOpen, setRawBurnOpen] = useState(false);
  const [rawEntryOpen, setRawEntryOpen] = useState(false);
  const burnExecutionRecord = useApiResource(
    () =>
      rawBurnOpen && burnExecutionEvidence.data
        ? platformApiClient.getResultById(burnExecutionEvidence.data.result_id)
        : Promise.resolve(null),
    [rawBurnOpen, burnExecutionEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-burn-execution-record:${cacheScope}:${burnExecutionEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const geographicEntryEvidence = useApiResource(
    async (): Promise<MissionGeographicEntryEvidenceResponse | null> => {
      try {
        return await platformApiClient.getMissionGeographicEntry();
      } catch {
        return null;
      }
    },
    [workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-geographic-entry:${cacheScope}`,
    },
  );
  const geographicEntryFigure = useApiResource(
    () => geographicEntryEvidence.data
      ? platformApiClient.getMissionGeographicEntryPlot()
      : Promise.resolve(null),
    [geographicEntryEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-geographic-entry-plot:${cacheScope}:${geographicEntryEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const geographicEntryRecord = useApiResource(
    () => rawEntryOpen && geographicEntryEvidence.data
      ? platformApiClient.getResultById(geographicEntryEvidence.data.result_id)
      : Promise.resolve(null),
    [rawEntryOpen, geographicEntryEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-geographic-entry-record:${cacheScope}:${geographicEntryEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const entryInterfaceRecord = useApiResource(
    () => geographicEntryEvidence.data
      ? platformApiClient.getResultById(geographicEntryEvidence.data.entry_interface_result_id)
      : Promise.resolve(null),
    [geographicEntryEvidence.data?.entry_interface_result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-entry-interface-record:${cacheScope}:${geographicEntryEvidence.data?.entry_interface_result_id ?? "pending"}`,
    },
  );
  const geographicDescentEvidence = useApiResource(
    async (): Promise<MissionGeographicDescentEvidenceResponse | null> => {
      try {
        return await platformApiClient.getMissionGeographicDescent();
      } catch {
        return null;
      }
    },
    [workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-geographic-descent:${cacheScope}`,
    },
  );
  const geographicDescentFigure = useApiResource(
    () => geographicDescentEvidence.data
      ? platformApiClient.getMissionGeographicDescentPlot()
      : Promise.resolve(null),
    [geographicDescentEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-geographic-descent-plot:${cacheScope}:${geographicDescentEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const corridorOverlapFigure = useApiResource(
    () =>
      geographicDescentEvidence.data?.recovery_linked_eip_envelope.status === "derived"
        ? platformApiClient.getMissionCorridorOverlapPlot()
        : Promise.resolve(null),
    [
      geographicDescentEvidence.data?.result_id,
      geographicDescentEvidence.data?.recovery_linked_eip_envelope.status,
      workspace.refreshToken,
    ],
    {
      keepPreviousData: true,
      cacheKey: `mission-corridor-overlap:${cacheScope}:${geographicDescentEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const geographicDescentRecord = useApiResource(
    () => geographicDescentEvidence.data
      ? platformApiClient.getResultById(geographicDescentEvidence.data.result_id)
      : Promise.resolve(null),
    [geographicDescentEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-geographic-descent-record:${cacheScope}:${geographicDescentEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const coupledDispersionEvidence = useApiResource(
    async (): Promise<MissionCoupledDispersionEvidenceResponse | null> => {
      try {
        return await platformApiClient.getMissionCoupledDispersion();
      } catch {
        return null;
      }
    },
    [workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-coupled-dispersion:${cacheScope}`,
    },
  );
  const coupledDispersionFigure = useApiResource(
    () => coupledDispersionEvidence.data
      ? platformApiClient.getMissionCoupledDispersionPlot()
      : Promise.resolve(null),
    [coupledDispersionEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-coupled-dispersion-plot:${cacheScope}:${coupledDispersionEvidence.data?.result_id ?? "pending"}`,
    },
  );
  const coupledDispersionRecord = useApiResource(
    () => coupledDispersionEvidence.data
      ? platformApiClient.getResultById(coupledDispersionEvidence.data.result_id)
      : Promise.resolve(null),
    [coupledDispersionEvidence.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-coupled-dispersion-record:${cacheScope}:${coupledDispersionEvidence.data?.result_id ?? "pending"}`,
    },
  );

  const trajectoryStoryPlot = useApiResource(
    () =>
      closureEvidence.data?.evidence_authority === "legacy_adapter"
        ? platformApiClient.getMissionTrajectoryStoryPlot(
            uqPlotMode,
            workspace.scenario || undefined,
          )
        : Promise.resolve(null),
    [
      closureEvidence.data?.evidence_authority,
      uqPlotMode,
      workspace.scenario,
      workspace.refreshToken,
    ],
    {
      keepPreviousData: true,
      cacheKey: `mission-trajectory-story:${cacheScope}|${uqPlotMode}`,
    },
  );
  const groundtrackPlot = useApiResource(
    () => {
      const legacyControlledReturn =
        closureEvidence.data?.evidence_authority === "legacy_adapter";
      const needsGroundtrack =
        legacyControlledReturn &&
        (view === "all" ||
          view === "visibility" ||
          (view === "mission-closure" && Boolean(closureEvidence.data?.recovery_targeting)));
      return needsGroundtrack
        ? platformApiClient.getMissionGroundtrackPlot(workspace.scenario || undefined)
        : Promise.resolve(null);
    },
    [
      view,
      closureEvidence.data?.evidence_authority,
      closureEvidence.data?.recovery_targeting,
      workspace.scenario,
      workspace.refreshToken,
    ],
    {
      keepPreviousData: true,
      cacheKey: `mission-groundtrack:${cacheScope}`,
    },
  );
  const entryProfilePlot = useApiResource(
    () =>
      view === "all" || view === "entry-descent"
        ? platformApiClient.getMissionEntryProfilePlot(
            uqPlotMode === "sensitivity" ? "distribution" : uqPlotMode,
            workspace.scenario || undefined,
          )
        : Promise.resolve(null),
    [view, uqPlotMode, workspace.scenario, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-entry-profile:${cacheScope}|${uqPlotMode}`,
    },
  );
  const entryCorridorInterpretationNote = useMemo(() => {
    const notes = entryProfilePlot.data?.notes ?? [];
    const note = notes.find((row) =>
      row.toLowerCase().startsWith("interpretation note:")
    );
    return note ?? null;
  }, [entryProfilePlot.data]);
  const tpsEvidence = useApiResource(
    () => platformApiClient.getEntryTPSEvidence(workspace.scenario || undefined, uqApiMode),
    [workspace.scenario, uqApiMode, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-entry-tps:${cacheScope}`,
    },
  );
  const safetyReentryEvidence = useApiResource(
    () => platformApiClient.getSafetyReentryEvidence(workspace.scenario || undefined),
    [workspace.scenario, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-safety-reentry:${cacheScope}`,
    },
  );
  const systemEvidence = useApiResource(
    () => platformApiClient.getSystemPhysicalEvidence(workspace.scenario || undefined, uqApiMode),
    [workspace.scenario, uqApiMode, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-system-physical:${cacheScope}`,
    },
  );
  const conops = useApiResource(
    () =>
      platformApiClient.getConops(
        workspace.scenario || undefined,
        undefined,
        undefined,
        uqApiMode,
      ),
    [workspace.scenario, uqApiMode, workspace.refreshToken],
    {
      cacheKey: `mission-visibility-conops:${cacheScope}`,
    },
  );

  const closureVisibilityHandoff = useApiResource(
    async () => {
      const resultId = closureEvidence.data?.visibility_handoff_result_id;
      if (!resultId) return null;
      try {
        return await platformApiClient.getResultById(resultId);
      } catch {
        return null;
      }
    },
    [closureEvidence.data?.visibility_handoff_result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-handoff-visibility:${cacheScope}:${closureEvidence.data?.visibility_handoff_result_id ?? "none"}`,
    },
  );
  const closureSafetyHandoff = useApiResource(
    async () => {
      const resultId = closureEvidence.data?.safety_handoff_result_id;
      if (!resultId) return null;
      try {
        return await platformApiClient.getResultById(resultId);
      } catch {
        return null;
      }
    },
    [closureEvidence.data?.safety_handoff_result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `mission-handoff-safety:${cacheScope}:${closureEvidence.data?.safety_handoff_result_id ?? "none"}`,
    },
  );

  const label = heading(view);
  const finiteBurnEvidence = burnExecutionEvidence.data;
  const recoveryCaveats = useMemo(
    () => recoveryCaveatsWithoutRenderedFacts(geographicDescentEvidence.data?.caveats ?? []),
    [geographicDescentEvidence.data?.caveats],
  );
  const entryCriticalBlocker = useMemo(() => {
    const descent = geographicDescentEvidence.data;
    if (!descent) {
      return "NOT DERIVED · parachute-descent evidence unavailable";
    }
    const recoveryBlocker = descent.caveats.find((caveat) =>
      caveat.basis_fields.includes("recovery_linked_eip_envelope.status"),
    );
    if (recoveryBlocker) return recoveryBlocker.statement;
    const corridorBlocker = descent.caveats.find((caveat) =>
      caveat.basis_fields.includes("recovery_linked_eip_envelope.vertices"),
    );
    if (corridorBlocker) return corridorBlocker.statement;
    const containmentBlocker = descent.caveats.find((caveat) =>
      caveat.basis_fields.includes("touchdown_inside_permitted_area_count"),
    );
    if (containmentBlocker) return containmentBlocker.statement;
    return "NOT DERIVED · F0 target-miss search pending R5";
  }, [geographicDescentEvidence.data]);
  const missionSummary = useMemo(
    () =>
      closureEvidence.data
        ? missionSummaryRows(
            closureEvidence.data,
            workflow.data?.deorbitRecord ?? null,
          )
        : [],
    [closureEvidence.data, workflow.data?.deorbitRecord],
  );
  const showClosureCards = view === "all" || view === "mission-closure";
  const showVisibilityCards = view === "all" || view === "visibility";
  const showEntryCards = view === "all" || view === "entry-descent";
  const visibilityReadiness = conops.data?.visibility_readiness ?? null;
  const visibilityConopsPhases = useMemo(() => {
    const requiredIds = new Set(visibilityReadiness?.required_conops_phase_ids ?? []);
    return (conops.data?.phases ?? []).filter((phase) => requiredIds.has(phase.phase_id));
  }, [conops.data?.phases, visibilityReadiness?.required_conops_phase_ids]);
  const entryTabs: EntryTabDefinition[] = [
    {
      id: "trajectory",
      label: "Trajectory",
      hint: "Trajectory profile and corridor geometry inherited from Mission Closure and entry-corridor evidence.",
    },
    {
      id: "wall_temperature",
      label: "Wall Temperature",
      hint: "Forebody wall-temperature evidence and compatibility with payload thermal limits.",
    },
    {
      id: "material_response",
      label: "In-depth Material Response",
      hint: "Material-response and thickness evidence from the active TPS analysis path.",
    },
  ];
  const wallTemperatureFigure = useMemo(
    () => buildWallTemperatureFigure(tpsEvidence.data ?? null, systemEvidence.data ?? null),
    [tpsEvidence.data, systemEvidence.data],
  );
  const inDepthResponseFigure = useMemo(
    () => buildInDepthResponseFigure(tpsEvidence.data ?? null),
    [tpsEvidence.data],
  );
  const inDepthCharFigure = useMemo(
    () => buildInDepthCharProfileFigure(tpsEvidence.data ?? null),
    [tpsEvidence.data],
  );

  return (
    <section className="wb-page">
      <header className="wb-page__header">
        <p className="wb-section-header">{label.section}</p>
      </header>

      <UqModeFilter value={missionUqMode} onChange={setMissionUqMode} />

      {showClosureCards ? (
        <>
          {closureEvidence.isLoading ? (
            <ApiLoadingCard label="mission closure evidence" />
          ) : null}
          {closureEvidence.error ? <ApiErrorCard message={closureEvidence.error} /> : null}
          {closureEvidence.data ? (
            <>
              <DecisionHeader
                section="Mission"
                title="Mission Closure"
                question={closureEvidence.data.principal_question}
                verdict={closureEvidence.data.verdict}
                confidence={closureEvidence.data.confidence}
                criticalBlocker={closureEvidence.data.critical_blocker}
              />
              {closureEvidence.data.legacy_adapter_id ? (
                <p className="wb-caption">
                  Legacy mission projection: <span className="wb-code">
                    {closureEvidence.data.legacy_adapter_id}
                  </span>. This compatibility path is explicit and does not claim
                  native controlled-return evidence authority.
                </p>
              ) : null}

              <DriverStrip
                title="Driver Strip"
                subtitle="Closure drivers for de-orbit authority, uncertainty, and EIP confidence"
              >
                <AnswerStrip items={missionDriverStripItems(closureEvidence.data)} />
              </DriverStrip>

              {terminalDispositions.data && terminalDispositions.data.bodies.length > 0 ? (
                <EvidenceCard
                  title="Terminal disposition"
                  subtitle="Per-body terminal path; non-recovery evidence does not imply a recovery target."
                >
                  <table className="wb-table wb-table--dense">
                    <thead>
                      <tr>
                        <th>BODY</th>
                        <th>DISPOSITION</th>
                        <th>TERMINAL PHASE</th>
                        <th>DECAY DURATION</th>
                        <th>ENTRY ENVELOPE</th>
                        <th>STATE</th>
                        <th>EVIDENCE</th>
                      </tr>
                    </thead>
                    <tbody>
                      {terminalDispositions.data.bodies.map((body) => (
                        <tr key={body.body_id}>
                          <td className="wb-code">{body.body_id}</td>
                          <td>{body.disposition_kind.replaceAll("_", " ")}</td>
                          <td className="wb-code">{body.terminal_node_id}</td>
                          <td className="wb-code">{terminalDecayDurationText(body)}</td>
                          <td>{terminalEnvelopeText(body)}</td>
                          <td><StatusChip status={body.status} /></td>
                          <td className="wb-code">mission.terminal_disposition.{body.body_id}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="wb-caption">
                    Passive-decay and burn-dictated paths use non-localised, inclination-bounded evidence that crosses land and ocean. It is not a recovery target or a location-weighted casualty result.
                  </p>
                </EvidenceCard>
              ) : null}

              <PrimaryEvidenceRegion
                title={
                  closureEvidence.data.controlled_return
                    ? "PRIMARY EVIDENCE: ACTIVE BODY-SCOPED RETURN CHAIN"
                    : closureEvidence.data.recovery_targeting
                    ? "PRIMARY EVIDENCE: AZORES RECOVERY TARGETING"
                    : "PRIMARY EVIDENCE: MISSION TRAJECTORY STORY"
                }
                subtitle={
                  closureEvidence.data.controlled_return
                    ? `Descriptor-bound P2–P6 evidence | UQ mode: ${missionUqMode}`
                    : closureEvidence.data.recovery_targeting
                    ? `Selected launch orbit -> de-orbit opportunity -> EIP -> maritime landing footprint | UQ mode: ${missionUqMode}`
                    : `UQ mode: ${missionUqMode} (de-orbit -> natural decay -> EIP dispersion)`
                }
              >
                {closureEvidence.data.controlled_return ? (
                  <>
                    <p className="wb-chart__title">Controlled-return evidence group</p>
                    <table className="wb-table wb-table--dense">
                      <thead>
                        <tr><th>METRIC</th><th>VALUE</th><th>SOURCE</th></tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>Active run / body</td>
                          <td className="wb-code wb-code--wrap">
                            {closureEvidence.data.controlled_return.run_context.run_id} / {closureEvidence.data.controlled_return.body_id}
                          </td>
                          <td className="wb-code">run_context</td>
                        </tr>
                        <tr>
                          <td>Entry/descent parent lineages</td>
                          <td className="wb-num">
                            {closureEvidence.data.controlled_return.populations.entry_descent_lineage_count}
                          </td>
                          <td className="wb-code">mission.entry_descent</td>
                        </tr>
                        <tr>
                          <td>Correlated dispersion samples</td>
                          <td className="wb-num">
                            {closureEvidence.data.controlled_return.populations.coupled_sample_count}
                          </td>
                          <td className="wb-code">mission.coupled_dispersion</td>
                        </tr>
                        <tr>
                          <td>Recovery / containment</td>
                          <td>
                            {closureEvidence.data.controlled_return.recovery.geometry_status} / {closureEvidence.data.controlled_return.recovery.containment_status}
                          </td>
                          <td className="wb-code">safety.landing_containment</td>
                        </tr>
                        <tr>
                          <td>Evidence-group digest</td>
                          <td className="wb-code wb-code--wrap">
                            {closureEvidence.data.controlled_return.group_digest}
                          </td>
                          <td className="wb-code">native_output_contract</td>
                        </tr>
                      </tbody>
                    </table>
                    {closureEvidence.data.controlled_return.limitations[0] ? (
                      <p className="wb-caption">
                        {closureEvidence.data.controlled_return.limitations[0]}
                      </p>
                    ) : null}
                    {closureEvidence.data.controlled_return.limitations.length > 1 ? (
                      <p className="wb-caption">
                        {closureEvidence.data.controlled_return.limitations.length - 1} additional method limitations are retained in the source records.
                      </p>
                    ) : null}
                  </>
                ) : closureEvidence.data.recovery_targeting ? (
                  <>
                    <AnswerStrip
                      items={recoveryTargetingStripItems(
                        closureEvidence.data.recovery_targeting,
                      )}
                    />
                    <p className="wb-chart__title">
                      {closureEvidence.data.recovery_targeting.zone_label}
                    </p>
                    <p className="wb-caption">
                      The recovery polygon is provisional screening evidence. A UTC burn
                      opportunity remains open until the launch provider supplies RAAN,
                      epoch, orbital phase and injection covariance.
                    </p>
                    {groundtrackPlot.isLoading ? (
                      <ApiLoadingCard label="Azores targeting ground track" />
                    ) : null}
                    {groundtrackPlot.error ? (
                      <ApiErrorCard message={groundtrackPlot.error} />
                    ) : null}
                    {groundtrackPlot.data ? (
                      <PlotlyFigure
                        figure={groundtrackPlot.data.figure}
                        height={620}
                        showModeBar
                      />
                    ) : null}
                    <p className="wb-chart__title">Targeting Closure Ledger</p>
                    <table className="wb-table wb-table--dense">
                      <thead>
                        <tr>
                          <th>STAGE</th>
                          <th>DERIVED RESULT</th>
                          <th>MARGIN / BASIS</th>
                          <th>STATE</th>
                          <th>EVIDENCE</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>Launch orbit</td>
                          <td className="wb-num">
                            {closureEvidence.data.recovery_targeting.selected_orbit_inclination_deg.toFixed(1)}° @ {closureEvidence.data.recovery_targeting.selected_orbit_altitude_km.toFixed(0)} km
                          </td>
                          <td className="wb-num">
                            {formatSigned(closureEvidence.data.recovery_targeting.plane_access_margin_deg, 2)}° plane-access margin
                          </td>
                          <td><StatusChip status={closureEvidence.data.recovery_targeting.plane_access ? "valid" : "failed"} /></td>
                          <td className="wb-code">selected launch vehicle + mission.recovery_targeting</td>
                        </tr>
                        <tr>
                          <td>De-orbit burn</td>
                          <td className="wb-num">
                            {closureEvidence.data.recovery_targeting.burn_lat_deg.toFixed(2)}°, {closureEvidence.data.recovery_targeting.burn_lon_deg.toFixed(2)}°
                          </td>
                          <td className="wb-num">
                            {closureEvidence.data.recovery_targeting.delta_v_margin_ms === null
                              ? "margin not available"
                              : `${formatSigned(closureEvidence.data.recovery_targeting.delta_v_margin_ms, 1)} m/s`}
                          </td>
                          <td><StatusChip status={closureEvidence.data.recovery_targeting.propulsion_margin_pass ? "valid" : "warning"} /></td>
                          <td className="wb-code">mission.deorbit_disposal</td>
                        </tr>
                        <tr>
                          <td>Entry interface</td>
                          <td className="wb-num">
                            {closureEvidence.data.recovery_targeting.eip_lat_deg.toFixed(2)}°, {closureEvidence.data.recovery_targeting.eip_lon_deg.toFixed(2)}°
                          </td>
                          <td className="wb-num">
                            {closureEvidence.data.recovery_targeting.entry_downrange_km.toFixed(0)} km atmospheric downrange
                          </td>
                          <td><StatusChip status={closureEvidence.data.recovery_targeting.launch_state_complete ? "valid" : "warning"} /></td>
                          <td className="wb-code">mission.entry_corridor</td>
                        </tr>
                        <tr>
                          <td>Maritime landing</td>
                          <td className="wb-num">
                            {closureEvidence.data.recovery_targeting.containment_probability === null
                              ? "—"
                              : `${(100 * closureEvidence.data.recovery_targeting.containment_probability).toFixed(1)}% inside zone`}
                          </td>
                          <td className="wb-num">
                            {closureEvidence.data.recovery_targeting.ellipse_major_radius_km === null
                              ? "ellipse not available"
                              : `${closureEvidence.data.recovery_targeting.confidence_sigma.toFixed(0)}σ major radius ${closureEvidence.data.recovery_targeting.ellipse_major_radius_km.toFixed(2)} km`}
                          </td>
                          <td><StatusChip status={statusFromRaw(closureEvidence.data.recovery_targeting.status)} /></td>
                          <td className="wb-code">safety.reentry_dispersion + MISSION.recovery_zone</td>
                        </tr>
                      </tbody>
                    </table>
                    {closureEvidence.data.recovery_targeting.warnings.length > 0 ? (
                      <ul className="wb-list">
                        {closureEvidence.data.recovery_targeting.warnings.map((warning) => (
                          <li key={warning}>{warning}</li>
                        ))}
                      </ul>
                    ) : null}
                  </>
                ) : (
                  <>
                <div className="wb-inline-action">
                  <InspectButton
                    label="Inspect Mission Summary Trace"
                    onClick={() =>
                      inspect({
                        title: "Mission Summary Traceability",
                        status: "valid",
                        gate: "Mission closure",
                        owner: "Mission analysis lead",
                        dueDate: "Before closure review freeze",
                        evidence: "mission.closure-evidence + mission.deorbit_disposal",
                        inputs: missionSummary.map((row) => `${row.field}: ${row.value}`),
                        provenance: missionSummary.map((row) => `${row.field} <- ${row.source}`),
                        actionToClose:
                          "Confirm scenario assumptions and authority values remain aligned with current launch/host selection.",
                      })
                    }
                  />
                </div>
                <p className="wb-chart__title">Mission Summary</p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>ASSUMPTION</th>
                      <th>VALUE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {missionSummary.map((row) => (
                      <tr key={row.key}>
                        <td>{row.field}</td>
                        <td className="wb-num">{row.value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="wb-caption">
                  This plot is the closure chain: de-orbit authority {"->"} natural-decay uncertainty {"->"} EIP confidence.
                </p>
                {trajectoryStoryPlot.isLoading ? (
                  <ApiLoadingCard label="mission trajectory story plot" />
                ) : null}
                {trajectoryStoryPlot.error ? (
                  <ApiErrorCard message={trajectoryStoryPlot.error} />
                ) : null}
                {trajectoryStoryPlot.data ? (
                  <>
                    <div className="wb-inline-action">
                      <InspectButton
                        onClick={() =>
                          inspect({
                            title: "Mission Trajectory Story",
                            status: trajectoryStoryPlot.data!.mode,
                            value: trajectoryStoryPlot.data!.concept,
                            gate: "Mission closure",
                            owner: "Mission analysis lead",
                            dueDate: "Before safety handoff",
                            evidence: "plots/mission/trajectory-story",
                            method:
                              "Composed mission chain from deorbit/lifetime/groundtrack/Monte Carlo evidence artifacts.",
                            provenance: trajectoryStoryPlot.data!.notes,
                            actionToClose:
                              "Use this chain to justify EIP confidence and quantify uncertainty drivers.",
                          })
                        }
                      />
                    </div>
                    <PlotlyFigure
                      figure={trajectoryStoryPlot.data.figure}
                      height={1320}
                      showModeBar
                    />
                  </>
                ) : null}
                  </>
                )}
              </PrimaryEvidenceRegion>

              <SupportingEvidenceGrid
                left={(
                  <EvidenceCard
                    title="Supporting Evidence: Orbit Access & Interface Constraints"
                    subtitle="Launch/external-interface fit, de-orbit capability, and mission requirement fit"
                  >
                    <div className="wb-inline-action">
                      <InspectButton
                        label="Inspect Full Constraint Set"
                        onClick={() =>
                          inspect({
                            title: "Orbit Access + Interface Constraints",
                            status: "valid",
                            gate: "Mission closure",
                            owner: "Mission analysis lead",
                            dueDate: "Before mission closure review",
                            evidence: "mission.closure-evidence.orbit_access",
                            method:
                              "Scenario-specific orbit access snapshot from launch-vehicle and any declared external-platform metadata.",
                            inputs: [
                              `Launch vehicle: ${closureEvidence.data!.orbit_access.launch_vehicle ?? "—"}`,
                              `Launch provider: ${closureEvidence.data!.orbit_access.launch_provider ?? "—"}`,
                              closureEvidence.data!.orbit_access.selected_platform_vendor
                                ? `External platform: ${closureEvidence.data!.orbit_access.selected_platform_vendor} ${closureEvidence.data!.orbit_access.selected_platform_model ?? ""}`.trim()
                                : "Primary external interface: launch vehicle",
                            ],
                            assumptions: closureEvidence.data!.selected_scenario_assumptions.map(
                              (row) => `${row.assumption}: ${row.value}`,
                            ),
                            provenance: closureEvidence.data!.selected_scenario_assumptions.map(
                              (row) => `${row.key} <- ${row.source}`,
                            ),
                            actionToClose:
                              "Resolve any mismatch between launch/external-interface constraints and mission closure assumptions.",
                          })
                        }
                      />
                    </div>
                    <table className="wb-table">
                      <thead>
                        <tr>
                          <th>FIELD</th>
                          <th>VALUE</th>
                        </tr>
                      </thead>
                      <tbody>
                        {orbitAccessCompactRows(closureEvidence.data.orbit_access).map((row) => (
                          <tr key={row.key}>
                            <td>{row.field}</td>
                            <td>{row.value}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {closureEvidence.data.orbit_access.notes.length > 0 ? (
                      <ul className="wb-list">
                        {closureEvidence.data.orbit_access.notes.map((note) => (
                          <li key={note}>{note}</li>
                        ))}
                      </ul>
                    ) : null}
                  </EvidenceCard>
                )}
                right={(
                  <EvidenceCard
                    title="Handoff References"
                    subtitle="Trace chain into Visibility and Safety/Regulatory evidence"
                  >
                    <div className="wb-inline-action">
                      <InspectButton
                        label="Inspect Handoff Chain"
                        onClick={() =>
                          inspect({
                            title: "Mission Closure Handoff Chain",
                            status: "valid",
                            gate: "Mission closure",
                            owner: "Mission analysis lead",
                            dueDate: "Before safety/regulatory package freeze",
                            evidence: "visibility/safety handoff result ids",
                            inputs: [
                              `Visibility handoff: ${closureEvidence.data!.visibility_handoff_result_id ?? "—"}`,
                              `Safety handoff: ${closureEvidence.data!.safety_handoff_result_id ?? "—"}`,
                            ],
                            provenance: [
                              closureEvidence.data!.visibility_handoff_result_id
                                ? "Visibility handoff record available."
                                : "Visibility handoff record missing.",
                              closureEvidence.data!.safety_handoff_result_id
                                ? "Safety handoff record available."
                                : "Safety handoff record missing.",
                            ],
                            actionToClose:
                              "Confirm both handoff record IDs remain consistent with current scenario selection before gate submission.",
                          })
                        }
                      />
                    </div>
                    <table className="wb-table">
                      <thead>
                        <tr>
                          <th>CHAIN</th>
                          <th>RESULT ID</th>
                          <th>STATE</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>Visibility</td>
                          <td className="wb-code wb-code--wrap">
                            {closureEvidence.data.visibility_handoff_result_id ?? "—"}
                          </td>
                          <td>
                            {closureVisibilityHandoff.data ? (
                              <StatusChip status={closureVisibilityHandoff.data.status} />
                            ) : (
                              "—"
                            )}
                          </td>
                        </tr>
                        <tr>
                          <td>Safety/Regulatory</td>
                          <td className="wb-code wb-code--wrap">
                            {closureEvidence.data.safety_handoff_result_id ?? "—"}
                          </td>
                          <td>
                            {closureSafetyHandoff.data ? (
                              <StatusChip status={closureSafetyHandoff.data.status} />
                            ) : (
                              "—"
                            )}
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </EvidenceCard>
                )}
              />

              {closureEvidence.data.separation_handover ? (
                <EvidenceCard
                  title="Supporting Evidence: Separation Handover"
                  subtitle="Native graph accounting for the carrier/capsule physical interface"
                >
                  <div className="wb-inline-action">
                    <InspectButton
                      label="Inspect Separation Handover"
                      onClick={() => {
                        const handover = closureEvidence.data!.separation_handover!;
                        inspect({
                          title: "Separation handover",
                          status: handover.status,
                          gate: "Mission closure",
                          owner: "Mission analysis lead",
                          dueDate: "Before interface-control-document freeze",
                          evidence: handover.evidence_id,
                          inputs: [
                            `Carrier mass: ${handover.carrier_mass_kg.toFixed(1)} kg`,
                            `Capsule mass: ${handover.capsule_mass_kg.toFixed(1)} kg`,
                            `Pre/post separation: ${handover.pre_separation_mass_kg.toFixed(1)} / ${handover.post_separation_mass_kg.toFixed(1)} kg`,
                          ],
                          provenance: [
                            `Conserved: ${handover.conserved_quantities.join(", ")}`,
                            `Continuous: ${handover.continuity_quantities.join(", ")}`,
                          ],
                          actionToClose: handover.warnings.join(" ") || "No open handover action.",
                        });
                      }}
                    />
                  </div>
                  <table className="wb-table">
                    <thead>
                      <tr>
                        <th>FIELD</th>
                        <th>VALUE</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr><td>Carrier mass</td><td className="wb-num">{closureEvidence.data.separation_handover.carrier_mass_kg.toFixed(1)} kg</td></tr>
                      <tr><td>Capsule mass</td><td className="wb-num">{closureEvidence.data.separation_handover.capsule_mass_kg.toFixed(1)} kg</td></tr>
                      <tr><td>Pre-separation total</td><td className="wb-num">{closureEvidence.data.separation_handover.pre_separation_mass_kg.toFixed(1)} kg</td></tr>
                      <tr><td>Post-separation total</td><td className="wb-num">{closureEvidence.data.separation_handover.post_separation_mass_kg.toFixed(1)} kg</td></tr>
                      <tr><td>Conserved quantities</td><td>{closureEvidence.data.separation_handover.conserved_quantities.join(", ")}</td></tr>
                      <tr><td>State continuity</td><td>{closureEvidence.data.separation_handover.continuity_quantities.join(", ")}</td></tr>
                      <tr><td>Interface state</td><td><StatusChip status={statusFromRaw(closureEvidence.data.separation_handover.status)} /></td></tr>
                    </tbody>
                  </table>
                  {closureEvidence.data.separation_handover.warnings.length > 0 ? (
                    <ul className="wb-list">
                      {closureEvidence.data.separation_handover.warnings.map((warning) => <li key={warning}>{warning}</li>)}
                    </ul>
                  ) : null}
                </EvidenceCard>
              ) : null}

              {closureEvidence.data.integrated_reuse_screening ? (
                <EvidenceCard
                  title="Supporting Evidence: Reuse + Refurbishment Operations Screening"
                  subtitle="Reflight and refurbishment assumptions remain contingent on entry, recovery, and TPS qualification; economics are presented in Programme"
                >
                  <table className="wb-table">
                    <thead><tr><th>FIELD</th><th>VALUE</th></tr></thead>
                    <tbody>
                      <tr><td>TPS strategy</td><td>{closureEvidence.data.integrated_reuse_screening.tps_strategy}</td></tr>
                      <tr><td>Qualified reflight cycles</td><td className="wb-num">{closureEvidence.data.integrated_reuse_screening.qualified_reflight_cycles.toFixed(0)}</td></tr>
                      <tr><td>Refurbishment calendar</td><td className="wb-num">{closureEvidence.data.integrated_reuse_screening.refurbishment_calendar_days.toFixed(1)} days</td></tr>
                      <tr><td>Qualification state</td><td><StatusChip status={statusFromRaw(closureEvidence.data.integrated_reuse_screening.status)} /></td></tr>
                    </tbody>
                  </table>
                  {closureEvidence.data.integrated_reuse_screening.warnings.length > 0 ? <ul className="wb-list">{closureEvidence.data.integrated_reuse_screening.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul> : null}
                </EvidenceCard>
              ) : null}

              <ClosureActionsPanel
                title="Mission Open Items"
                subtitle="Action-based closure tasks tied to the active mission evidence chain"
              >
                <OpenItemsList
                  title="Mission Open Actions"
                  items={missionActionOpenItems(closureEvidence.data)}
                  layout="cards"
                />
              </ClosureActionsPanel>

              <RawEvidenceDrawer
                title="Mission Closure Source Records"
                subtitle="Raw records backing mission closure, handoff, and trajectory evidence"
              >
                {closureVisibilityHandoff.data ? (
                  <ResultRecordCard
                    title="Visibility Handoff Record"
                    subtitle={`result id: ${closureVisibilityHandoff.data.id}`}
                    record={closureVisibilityHandoff.data}
                  />
                ) : null}
                {closureSafetyHandoff.data ? (
                  <ResultRecordCard
                    title="Safety/Regulatory Handoff Record"
                    subtitle={`result id: ${closureSafetyHandoff.data.id}`}
                    record={closureSafetyHandoff.data}
                  />
                ) : null}
              </RawEvidenceDrawer>
            </>
          ) : null}
        </>
      ) : null}

      {showVisibilityCards ? (
        <>
          {workflow.isLoading ? <ApiLoadingCard label="mission visibility workflow" /> : null}
          {workflow.error ? <ApiErrorCard message={workflow.error} /> : null}
          {workflow.data ? (
            <>
              <DecisionHeader
                section="Mission"
                title="Visibility & Contact"
                question="Can payload operations, comms, and commandability close across mission phases?"
                verdict={visibilityReadiness?.operational_verdict ?? "OPEN"}
                confidence={visibilityReadiness?.confidence ?? "low"}
                criticalBlocker={
                  visibilityReadiness?.critical_blocker ??
                  (conops.error
                    ? "Operational Visibility readiness is unavailable."
                    : "Operational evidence is loading.")
                }
              />

              <DriverStrip
                title="Driver Strip"
                subtitle="Contact, pass capacity, lifetime posture, and debris linkage"
              >
                <AnswerStrip
                  items={visibilityAnswerStripItems(workflow.data, visibilityReadiness)}
                />
              </DriverStrip>

              <PrimaryEvidenceRegion
                title="PRIMARY EVIDENCE: CONOPS PAYLOAD + COMMS TIMELINE"
                subtitle="Operational sequence first: phase-by-phase payload mode, link path, thermal state, and command/data closure"
              >
                {conops.isLoading ? (
                  <ApiLoadingCard label="ConOps payload/comms timeline" />
                ) : null}
                {conops.error ? (
                  <ApiErrorCard message={conops.error} />
                ) : null}
                {!conops.isLoading && !conops.error ? (
                  visibilityConopsPhases.length === 0 ? (
                    <p className="wb-caption">
                      NOT DERIVED · no commissioning or operations ConOps phase carries link/data responsibility.
                    </p>
                  ) : (
                    <table className="wb-table wb-table--dense">
                    <thead>
                      <tr>
                        <th>PHASE</th>
                        <th>OWNER</th>
                        <th>HOST / PROVIDER ROLE</th>
                        <th>PAYLOAD ROLE</th>
                        <th>INTERFACES</th>
                        <th>EVIDENCE</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibilityConopsPhases.map((phase) => (
                        <tr key={phase.phase_id}>
                          <td>{phase.label}</td>
                          <td>{phase.owner ?? "NOT DERIVED"}</td>
                          <td>{phase.host_role ?? "NOT DERIVED"}</td>
                          <td>{phase.payload_role ?? "NOT DERIVED"}</td>
                          <td>{phase.interface_focus.join(", ")}</td>
                          <td className="wb-code wb-code--wrap">
                            {phase.source_evidence_ids.length > 0
                              ? phase.source_evidence_ids.join(", ")
                              : phase.source}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    </table>
                  )
                ) : null}
              </PrimaryEvidenceRegion>

              <SupportingEvidenceGrid
                left={(
                  <EvidenceCard
                    title="Station Geometry Snapshot"
                    subtitle="Station totals over the declared analysis sample; these are not daily operational rates"
                  >
                    {conops.isLoading ? (
                      <ApiLoadingCard label="station geometry projection" />
                    ) : null}
                    {conops.error ? <ApiErrorCard message={conops.error} /> : null}
                    {!conops.isLoading &&
                    !conops.error &&
                    (visibilityReadiness?.geometry_sample_basis !== "analysis_sample" ||
                      visibilityReadiness.geometry_station_rows.length === 0) ? (
                      <p className="wb-caption">
                        NOT DERIVED · station geometry sample basis is unavailable.
                      </p>
                    ) : null}
                    {visibilityReadiness?.geometry_sample_basis === "analysis_sample" &&
                    visibilityReadiness.geometry_station_rows.length > 0 ? (
                      <>
                        <table className="wb-table wb-table--dense">
                          <thead>
                            <tr>
                              <th>STATION</th>
                              <th>SAMPLE CONTACT</th>
                              <th>WINDOWS IN SAMPLE</th>
                              <th>MAX ELEVATION</th>
                              <th>INSPECT</th>
                            </tr>
                          </thead>
                          <tbody>
                            {visibilityReadiness.geometry_station_rows.slice(0, 6).map((row) => (
                              <tr key={row.station_id}>
                                <td>{row.station_id}</td>
                                <td className="wb-num">
                                  {row.sample_contact_minutes === null
                                    ? "NOT DERIVED"
                                    : `${row.sample_contact_minutes.toFixed(2)} min`}
                                </td>
                                <td className="wb-num">
                                  {row.sample_window_count === null
                                    ? "NOT DERIVED"
                                    : row.sample_window_count.toFixed(0)}
                                </td>
                                <td className="wb-num">
                                  {row.max_elevation_deg === null
                                    ? "NOT DERIVED"
                                    : `${row.max_elevation_deg.toFixed(1)} deg`}
                                </td>
                                <td>
                                  <InspectButton
                                    onClick={() =>
                                      inspect({
                                        title: `Visibility: ${row.station_id}`,
                                        value:
                                          row.sample_contact_minutes === null
                                            ? "NOT DERIVED"
                                            : `${row.sample_contact_minutes.toFixed(2)} min/sample`,
                                        method:
                                          "Backend-projected station geometry over the mission.visibility_contact_windows analysis sample.",
                                        inputs: [
                                          `Windows in analysis sample: ${row.sample_window_count === null ? "NOT DERIVED" : row.sample_window_count.toFixed(0)}`,
                                          `Max elevation: ${row.max_elevation_deg === null ? "NOT DERIVED" : `${row.max_elevation_deg.toFixed(1)} deg`}`,
                                        ],
                                        actionToClose:
                                          row.sample_contact_minutes !== null &&
                                          row.sample_contact_minutes > 0
                                            ? "Validate this station against the separately sourced operational cadence."
                                            : "Add station geometry or revise the link architecture.",
                                      })
                                    }
                                  />
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                        {visibilityReadiness.geometry_station_rows.length > 6 ? (
                          <p className="wb-caption">
                            Showing the first 6 backend-ranked stations (full list in raw evidence).
                          </p>
                        ) : null}
                      </>
                    ) : null}
                  </EvidenceCard>
                )}
                right={(
                  <EvidenceCard
                    title="Ground Track Dispersion"
                    subtitle="Adapted legacy mission ground-track geometry plot"
                  >
                    {closureEvidence.data?.evidence_authority === "native" ? (
                      <p className="wb-caption">
                        NOT APPLICABLE · the legacy ground-track plot is excluded from
                        the native body-scoped controlled-return projection.
                      </p>
                    ) : null}
                    {closureEvidence.data?.evidence_authority !== "native" && groundtrackPlot.isLoading ? (
                      <ApiLoadingCard label="ground-track plot" />
                    ) : null}
                    {closureEvidence.data?.evidence_authority !== "native" && groundtrackPlot.error ? (
                      <ApiErrorCard message={groundtrackPlot.error} />
                    ) : null}
                    {closureEvidence.data?.evidence_authority !== "native" && groundtrackPlot.data ? (
                      <>
                        <div className="wb-inline-action">
                          <InspectButton
                            onClick={() =>
                              inspect({
                                title: "Mission Ground Track",
                                status: groundtrackPlot.data!.mode,
                                method: "Groundtrack arc and event markers from outputs/groundtrack.json.",
                                provenance: groundtrackPlot.data!.notes,
                                actionToClose:
                                  "Use EIP and arc geometry to confirm safety-case landing-ellipse assumptions.",
                              })
                            }
                          />
                        </div>
                        <PlotlyFigure
                          figure={groundtrackPlot.data.figure}
                          height={520}
                          showModeBar
                        />
                      </>
                    ) : null}
                  </EvidenceCard>
                )}
              />

              <ClosureActionsPanel
                title="Visibility Open Items"
                subtitle="Action-linked closure tasks for comms and operations chain"
              >
                <OpenItemsList
                  title="Visibility Open Items"
                  items={visibilityOpenItems(workflow.data, visibilityReadiness)}
                  layout="cards"
                />
              </ClosureActionsPanel>

              <RawEvidenceDrawer
                title="Raw Visibility Evidence"
                subtitle="Detailed result-store records (on demand)"
              >
                {workflow.data.visibilityRecord ? (
                  <ResultRecordCard
                    title="Visibility Contact Windows - Detailed Evidence"
                    subtitle="result id: mission.visibility_contact_windows"
                    record={workflow.data.visibilityRecord}
                  />
                ) : (
                  <ApiErrorCard message="mission.visibility_contact_windows record not found." />
                )}
              </RawEvidenceDrawer>
            </>
          ) : null}
        </>
      ) : null}

      {showEntryCards && (burnExecutionEvidence.data || orbitAccessEvidence.data) ? (
        <>
          <DecisionHeader
            section="Mission"
            title={
              geographicEntryEvidence.data
                ? "Recovery feasibility"
                : burnExecutionEvidence.data
                  ? "Injection-Envelope Finite-Burn Opportunities"
                  : "Fixed-Orbit De-orbit Opportunities"
            }
            question={
              geographicEntryEvidence.data
                ? "Screening evidence for the selected recovery package. Supporting finite-burn records are available below."
                : burnExecutionEvidence.data
                ? "Which declared injection, physical execution-error, and burn-epoch cases place the return body inside the coarse EIP corridor?"
                : "Which declared burn epochs from this one insertion orbit place the return body inside the coarse EIP corridor?"
            }
            verdict="SCREENING"
            confidence="architecture envelope"
            criticalBlocker={
              geographicEntryEvidence.data
                ? (isRecoveryTargetingScenario ? undefined : entryCriticalBlocker)
                : burnExecutionEvidence.data
                  ? "This is a deterministic finite-burn envelope screen—not a launch distribution, landing result, or range authorisation."
                  : "This is a fixed-orbit, sparse-grid screen—not an injection-envelope map, landing result, or range authorisation."
            }
          />

          {!isRecoveryTargetingScenario ? <DriverStrip
            title="Driver Strip"
            subtitle={
              burnExecutionEvidence.data
                ? "Stored finite-burn handoff, declared injection/execution cases, coarse EIP acceptance, and retained rejected attempts"
                : "Stored two-body handoff, coarse EIP acceptance, and explicitly retained rejected attempts"
            }
          >
            <AnswerStrip
              items={burnExecutionEvidence.data ? [
                {
                  key: "oed-body",
                  label: "Controlled Body",
                  value: burnExecutionEvidence.data.body_id,
                  detail: "separate from the service-module disposal path",
                  status: burnExecutionEvidence.data.status,
                },
                {
                  key: "oed-attempted",
                  label: "Envelope Cases",
                  value: String(burnExecutionEvidence.data.attempted_candidate_count),
                  detail: "injection × execution × error × epoch",
                  status: burnExecutionEvidence.data.status,
                },
                {
                  key: "oed-reachable",
                  label: "Reachable",
                  value: String(burnExecutionEvidence.data.reachable_opportunity_count),
                  detail: "inside the coarse entry corridor",
                  status: burnExecutionEvidence.data.status,
                },
                {
                  key: "oed-rejected",
                  label: "Rejected",
                  value: String(burnExecutionEvidence.data.rejected_opportunity_count),
                  detail: "retained with an explicit reason",
                  status: burnExecutionEvidence.data.status,
                },
                {
                  key: "oed-entry-outcomes",
                  label: "Atmospheric Cases",
                  value: geographicEntryEvidence.data
                    ? String(geographicEntryEvidence.data.attempted_sample_count)
                    : "NOT RUN",
                  detail: geographicEntryEvidence.data
                    ? `${geographicEntryEvidence.data.surface_intercept_count} intercept · ${geographicEntryEvidence.data.skip_out_count} skip · ${geographicEntryEvidence.data.duration_limit_exceeded_count} duration limit · ${geographicEntryEvidence.data.solver_failure_count} failed`
                    : "geographic entry pending",
                  status: geographicEntryEvidence.data?.status ?? "not_run",
                },
                {
                  key: "oed-eip-corridor-intercepts",
                  label: "Surface in entry-interface corridor",
                  value: geographicEntryEvidence.data?.eip_corridor_intercept_comparison
                    ? `${geographicEntryEvidence.data.eip_corridor_intercept_comparison.surface_intercept_inside_eip_corridor_count} / ${geographicEntryEvidence.data.eip_corridor_intercept_comparison.surface_intercept_count}`
                    : "—",
                  detail: geographicEntryEvidence.data?.eip_corridor_intercept_comparison?.surface_intercept_downrange_min_m !== null
                    && geographicEntryEvidence.data?.eip_corridor_intercept_comparison?.surface_intercept_downrange_max_m !== null
                    && geographicEntryEvidence.data?.eip_corridor_intercept_comparison?.surface_intercept_downrange_min_m !== undefined
                    && geographicEntryEvidence.data?.eip_corridor_intercept_comparison?.surface_intercept_downrange_max_m !== undefined
                    ? `${(geographicEntryEvidence.data.eip_corridor_intercept_comparison.surface_intercept_downrange_min_m / 1000).toFixed(0)}–${(geographicEntryEvidence.data.eip_corridor_intercept_comparison.surface_intercept_downrange_max_m / 1000).toFixed(0)} km from EIP; not containment`
                    : "landing-linked comparison pending",
                  status: geographicEntryEvidence.data?.status ?? "not_run",
                },
              ] : [
                {
                  key: "oed-body",
                  label: "Controlled Body",
                  value: orbitAccessEvidence.data?.body_id ?? "reentry_cubesat",
                  detail: "separate from the service-module disposal path",
                  status: orbitAccessEvidence.data?.status ?? "warning",
                },
                {
                  key: "oed-attempted",
                  label: "Candidates",
                  value: orbitAccessEvidence.data
                    ? String(orbitAccessEvidence.data.attempted_candidate_count)
                    : "—",
                  detail: "declared bounded screening population",
                  status: orbitAccessEvidence.data?.status ?? "warning",
                },
                {
                  key: "oed-reachable",
                  label: "Entry committed",
                  value: orbitAccessEvidence.data
                    ? String(orbitAccessEvidence.data.reachable_opportunity_count)
                    : "—",
                  detail: orbitAccessEvidence.data
                    ? `${orbitAccessEvidence.data.geometrically_reachable_opportunity_count} geometric corridor intersections`
                    : "geometric screen pending",
                  status: orbitAccessEvidence.data?.status ?? "warning",
                },
                {
                  key: "oed-rejected",
                  label: "Rejected",
                  value: orbitAccessEvidence.data
                    ? String(orbitAccessEvidence.data.rejected_opportunity_count)
                    : "—",
                  detail: "retained with an explicit reason",
                  status: orbitAccessEvidence.data?.status ?? "warning",
                },
              ]}
            />
          </DriverStrip> : null}

          {!isRecoveryTargetingScenario && geographicDescentEvidence.data ? (
            <RecoveryClosureFunnel funnel={geographicDescentEvidence.data.funnel} />
          ) : !isRecoveryTargetingScenario ? (
            <EvidenceCard title="Does the recovery chain close?" status="blocked">
              <p className="wb-caption">NOT DERIVED · parachute-descent evidence unavailable</p>
            </EvidenceCard>
          ) : null}

          <RawEvidenceDrawer
            title={
              burnExecutionEvidence.data
                ? "Supporting · finite-burn opportunity evidence"
                : "Supporting · fixed-orbit opportunity evidence"
            }
            subtitle={
              burnExecutionEvidence.data
                ? "Map first; the compact ledger preserves every injection, execution, error and epoch outcome. Locations are WGS-84 geodetic."
                : "Map first; the compact ledger preserves every declared candidate and its recorded outcome. Locations are WGS-84 geodetic."
            }
          >
            {burnExecutionEvidence.data ? null : orbitAccessEvidence.isLoading || orbitAccessPlot.isLoading ? (
              <ApiLoadingCard label="fixed-orbit access evidence" />
            ) : null}
            {burnExecutionEvidence.error && !orbitAccessEvidence.data ? <ApiErrorCard message={burnExecutionEvidence.error} /> : null}
            {finiteBurnEvidence ? (
              <>
                <div className="wb-inline-action">
                  <InspectButton
                    label="Inspect Screen Basis"
                    onClick={() =>
                      inspect({
                        title: "Finite-burn envelope screen",
                        status: finiteBurnEvidence.status,
                        method: finiteBurnEvidence.mode,
                        provenance: [
                          `result id: ${finiteBurnEvidence.result_id}`,
                          `model: ${finiteBurnEvidence.model_version}`,
                        ],
                        assumptions: finiteBurnEvidence.limitations,
                        actionToClose:
                          "Replace declared cases with sourced injection, propulsion, and navigation distributions before promoted-fidelity use.",
                      })
                    }
                  />
                </div>
                {burnExecutionFigure.data ? <PlotlyFigure figure={burnExecutionFigure.data.figure} height={520} showModeBar /> : <ApiLoadingCard label="finite-burn map" />}
              </>
            ) : null}
            {!burnExecutionEvidence.data && orbitAccessEvidence.error ? <ApiErrorCard message={orbitAccessEvidence.error} /> : null}
            {!burnExecutionEvidence.data && orbitAccessPlot.error ? <ApiErrorCard message={orbitAccessPlot.error} /> : null}
            {!burnExecutionEvidence.data && orbitAccessPlot.data ? (
              <>
                <div className="wb-inline-action">
                  <InspectButton
                    label="Inspect Screen Basis"
                    onClick={() =>
                      inspect({
                        title: "Fixed-orbit access screen",
                        status: orbitAccessEvidence.data?.status ?? "warning",
                        method: orbitAccessEvidence.data?.mode ?? "architecture_envelope_screening",
                        provenance: orbitAccessPlot.data!.notes,
                        assumptions: orbitAccessEvidence.data?.limitations ?? [],
                        actionToClose:
                          "Expand to an injection-envelope sweep and independently compare before promoting this screening result.",
                      })
                    }
                  />
                </div>
                <PlotlyFigure figure={orbitAccessPlot.data.figure} height={520} showModeBar />
              </>
            ) : null}
            {burnExecutionEvidence.data && !burnExecutionEvidence.data.opportunity_summary ? (
              <ApiErrorCard
                message={
                  "Finite-burn evidence is missing its outcome summary. This shape is served by an older " +
                  "platform API than this client expects — restart the API (Ctrl-C, then `make dev`). " +
                  "No opportunity counts are shown rather than showing a misleading empty population."
                }
              />
            ) : burnExecutionEvidence.data ? (
              <>
                <p className="wb-caption">
                  Why candidates fail — every one of the{" "}
                  {burnExecutionEvidence.data.attempted_candidate_count.toLocaleString()} attempted
                  candidates is counted once, grouped by declared case and terminal outcome.
                </p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>INJECTION</th>
                      <th>EXECUTION CASE</th>
                      <th>OUTCOME</th>
                      <th>REJECTION BASIS</th>
                      <th>COUNT</th>
                      <th>SHARE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {burnExecutionEvidence.data.opportunity_summary.map((row) => (
                      <tr
                        key={`${row.injection_case_id}:${row.execution_case_id}:${row.status}:${row.rejection_reason ?? "none"}`}
                      >
                        <td className="wb-code">{row.injection_case_id}</td>
                        <td className="wb-code">{row.execution_case_id}</td>
                        <td>{row.status.replaceAll("_", " ")}</td>
                        <td>{row.rejection_reason?.replaceAll("_", " ") ?? "—"}</td>
                        <td className="wb-num">{row.count.toLocaleString()}</td>
                        <td className="wb-num">{(100 * row.share_of_attempted).toFixed(1)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="wb-caption">
                  Reachable opportunities ({burnExecutionEvidence.data.reachable_opportunity_count})
                  — the candidates that clear the coarse EIP corridor. Full per-candidate detail for
                  the whole population stays in the result store and the raw evidence drawer below.
                </p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>INJECTION</th>
                      <th>EXECUTION CASE</th>
                      <th>IGNITION UTC</th>
                      <th>IDEAL ΔV</th>
                      <th>EFFECTIVE RETROGRADE ΔV</th>
                      <th>LOSS</th>
                      <th>EIP (WGS-84 LAT, LON)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(burnExecutionEvidence.data.reachable_opportunities ?? [])
                      .slice(0, MAX_REACHABLE_OPPORTUNITY_ROWS)
                      .map((opportunity) => (
                        <tr key={opportunity.lineage_id}>
                          <td className="wb-code">{opportunity.injection_case_id}</td>
                          <td className="wb-code">{opportunity.execution_case_id}</td>
                          <td className="wb-code">{opportunity.ignition_epoch_utc ?? "—"}</td>
                          <td className="wb-num">{round(opportunity.ideal_delta_v_m_s, 2)} m/s</td>
                          <td className="wb-num">{round(opportunity.delivered_delta_v_m_s, 2)} m/s</td>
                          <td className="wb-num">{round(opportunity.gravity_steering_loss_m_s, 2)} m/s</td>
                          <td className="wb-num">{finiteBurnEipText(opportunity)}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
                {(burnExecutionEvidence.data.reachable_opportunities ?? []).length >
                MAX_REACHABLE_OPPORTUNITY_ROWS ? (
                  <p className="wb-caption">
                    Showing the first {MAX_REACHABLE_OPPORTUNITY_ROWS} of{" "}
                    {(burnExecutionEvidence.data.reachable_opportunities ?? []).length} reachable
                    opportunities.
                  </p>
                ) : null}
              </>
            ) : orbitAccessEvidence.data ? (
              <table className="wb-table wb-table--dense">
                <thead>
                  <tr>
                    <th>ATTEMPT</th>
                    <th>BURN UTC</th>
                    <th>OUTCOME</th>
                    <th>EIP (WGS-84 LAT, LON)</th>
                    <th>REJECTION BASIS</th>
                  </tr>
                </thead>
                <tbody>
                  {orbitAccessEvidence.data.opportunities.map((opportunity) => (
                    <tr key={opportunity.candidate_index}>
                      <td className="wb-num">{opportunity.candidate_index}</td>
                      <td className="wb-code">{opportunity.burn_epoch_utc}</td>
                      <td>{opportunity.status.replaceAll("_", " ")}</td>
                      <td className="wb-num">{orbitAccessEipText(opportunity)}</td>
                      <td>{opportunity.rejection_reason?.replaceAll("_", " ") ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
          </RawEvidenceDrawer>

          {campaignEvidence.data ? (
            <EvidenceCard
              title="Insertion geometry feasibility"
              subtitle={`Recovery site: ${campaignEvidence.data.site_summaries[0] ? recoverySiteLabel(campaignEvidence.data.site_summaries[0].recovery_site_id) : "—"} · synthetic screening only · not a launch opportunity`}
              status="warning"
            >
              <p className="wb-lead">
                {campaignEvidence.data.nominal_hits.length} nominal landing solutions (no dispersion modelled — not a containment rate).
              </p>
              <p className="wb-caption">
                {campaignEvidence.data.total_cell_count} screened insertion geometries · four catalogue products · selected reviewed recovery site.
              </p>
              <p className="wb-caption">
                Select a reviewed recovery-site package in the workspace bar. Other locations require a reviewed package; free-form targets are not supported.
              </p>
              <label className="wb-caption">
                Campaign phasing slice{" "}
                <select
                  value={campaignRaanDeg}
                  onChange={(event) => setCampaignRaanDeg(Number(event.target.value))}
                >
                  {campaignEvidence.data.available_raan_deg.map((raanDeg) => (
                    <option key={raanDeg} value={raanDeg}>{raanDeg.toFixed(0)}°</option>
                  ))}
                </select>
              </label>
              <table className="wb-table wb-table--dense">
                <thead><tr><th>SITE</th><th>NOMINAL HITS</th><th>≤200 KM</th><th>TARGET MISS</th><th>NO ENTRY OPPORTUNITY</th></tr></thead>
                <tbody>
                  {campaignEvidence.data.site_summaries.map((summary) => (
                    <tr key={summary.recovery_site_id}>
                      <td>{recoverySiteLabel(summary.recovery_site_id)}</td>
                      <td className="wb-num">{summary.inside_preliminary_polygon_count}</td>
                      <td className="wb-num">{summary.within_200_km_screening_gate_count}</td>
                      <td className="wb-num">{summary.target_miss_count}</td>
                      <td className="wb-num">{summary.no_p3_opportunity_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="wb-section-header">ACCEPTANCE GRID · SELECTED PHASING</p>
              {campaignFigure.isLoading ? <ApiLoadingCard label="synthetic acceptance grid" /> : null}
              {campaignFigure.error ? <ApiErrorCard message={campaignFigure.error} /> : null}
              {campaignFigure.data ? (
                <>
                  <PlotlyFigure figure={campaignFigure.data.figure} height={660} showModeBar />
                  {campaignFigure.data.notes.map((note) => (
                    <p key={note} className="wb-caption">{note}</p>
                  ))}
                </>
              ) : null}
              <p className="wb-section-header">NOMINAL LANDING SOLUTIONS</p>
              <table className="wb-table wb-table--dense">
                <thead><tr><th>SITE</th><th>PRODUCT</th><th>ALT / INC</th><th>RAAN</th><th>MISS</th><th>COMMAND</th></tr></thead>
                <tbody>
                  {campaignEvidence.data.nominal_hits.map((cell) => (
                    <tr key={`${cell.recovery_site_id}:${cell.vehicle_tag}:${cell.altitude_axis}:${cell.inclination_axis}:${cell.synthetic_raan_deg}`}>
                      <td>{recoverySiteLabel(cell.recovery_site_id)}</td><td>{cell.vehicle_name}</td>
                      <td className="wb-num">{cell.altitude_km.toFixed(0)} km / {cell.inclination_deg.toFixed(1)}°</td><td className="wb-num">{cell.synthetic_raan_deg.toFixed(0)}°</td>
                      <td className="wb-num">{cell.touchdown_target_miss_m === null ? "—" : `${(cell.touchdown_target_miss_m / 1000).toFixed(1)} km`}</td>
                      <td className="wb-num">{cell.commanded_delta_v_m_s?.toFixed(0)} m/s · {cell.in_plane_pointing_offset_deg?.toFixed(0)}°</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <RawEvidenceDrawer
                title="Raw campaign evidence"
                subtitle="Selected recovery site · 360 cells; fetched only when opened"
                onOpenChange={setRawCampaignOpen}
              >
                {campaignRawEvidence.isLoading ? <ApiLoadingCard label="synthetic campaign raw evidence" /> : null}
                {campaignRawEvidence.error ? <ApiErrorCard message={campaignRawEvidence.error} /> : null}
                {campaignRawEvidence.data ? (
                  <pre className="wb-code">{JSON.stringify(campaignRawEvidence.data.campaign, null, 2)}</pre>
                ) : null}
              </RawEvidenceDrawer>
            </EvidenceCard>
          ) : campaignEvidence.isLoading && recoverySiteId ? (
            <EvidenceCard title="Insertion geometry feasibility" status="warning">
              <ApiLoadingCard label="insertion geometry campaign evidence" />
            </EvidenceCard>
          ) : campaignEvidence.error && recoverySiteId ? (
            <EvidenceCard title="Insertion geometry feasibility" status="blocked">
              <p className="wb-lead">Campaign evidence is unavailable.</p>
              <p className="wb-caption">
                NOT DERIVED · the selected recovery zone is valid, but its bundled recovery-targeting evidence could not be loaded.
              </p>
              <ApiErrorCard message={campaignEvidence.error} />
            </EvidenceCard>
          ) : (
            <EvidenceCard title="Insertion geometry feasibility" status="blocked">
              <p className="wb-caption">NOT DERIVED · select a reviewed target recovery zone to inspect its campaign evidence</p>
            </EvidenceCard>
          )}

          {burnExecutionEvidence.data ? (
            <RawEvidenceDrawer
              title="Supporting evidence"
              subtitle="Selected scenario · finite-burn corridor screen · one site, one product, one orbit, one-day window; not comparable with the insertion campaign."
            >
              <EvidenceCard
                title="Selected scenario · finite-burn corridor screen"
                status={burnExecutionEvidence.data.status}
              >
              <div className="wb-inline-action">
                <InspectButton
                  label="Inspect Allocation Basis"
                  onClick={() =>
                    inspect({
                      title: "Finite-burn allocation",
                      status: burnExecutionEvidence.data?.status ?? "warning",
                      method: burnExecutionEvidence.data?.mode ?? "architecture_envelope_screening",
                      provenance: [
                        `result id: ${burnExecutionEvidence.data?.result_id ?? "—"}`,
                        `model: ${burnExecutionEvidence.data?.model_version ?? "—"}`,
                      ],
                      assumptions: burnExecutionEvidence.data?.limitations ?? [],
                      actionToClose:
                        "Replace declared screening cases with sourced propulsion, navigation and injection distributions before promoted-fidelity use.",
                    })
                  }
                />
              </div>
              <table className="wb-table wb-table--dense">
                <thead>
                  <tr>
                    <th>PHYSICAL COMMAND</th>
                    <th>EXECUTION ΔV CASES</th>
                    <th>EXECUTION DURATION CASES</th>
                    <th>NAMED EXECUTION CASES</th>
                    <th>PROGRAMME CONTINGENCY</th>
                    <th>ACCOUNTED CASES</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td className="wb-num">
                      {burnExecutionEvidence.data.commanded_delta_v_m_s.toFixed(1)} m/s
                    </td>
                    <td className="wb-num">
                      {burnExecutionEvidence.data.delta_v_error_cases_m_s
                        .map((value) => `${formatSigned(value, 1)} m/s`)
                        .join(" · ")}
                    </td>
                    <td className="wb-num">
                      {burnExecutionEvidence.data.burn_duration_fraction_cases
                        .map((value) => `${(100 * value).toFixed(0)}%`)
                        .join(" · ")}
                    </td>
                    <td className="wb-code">
                      {burnExecutionEvidence.data.execution_cases.map((item) => item.case_id).join(" · ")}
                    </td>
                    <td className="wb-num">
                      {burnExecutionEvidence.data.programme_contingency_delta_v_m_s.toFixed(1)} m/s
                    </td>
                    <td className="wb-num">
                      {burnExecutionEvidence.data.reachable_opportunity_count}/
                      {burnExecutionEvidence.data.attempted_candidate_count} reachable
                    </td>
                  </tr>
                </tbody>
              </table>
              <p className="wb-caption">
                {burnExecutionEvidence.data.programme_contingency_rationale}
              </p>
              </EvidenceCard>
            </RawEvidenceDrawer>
          ) : null}

          {geographicDescentEvidence.data ? (
            <EvidenceCard
              title="Entry-corridor requirement"
              subtitle={`Recovery geometry · ${geographicDescentEvidence.data.recovery_area_id}`}
              className="wb-entry-question wb-entry-question--dominant"
            >
              <p className="wb-lead">
                {geographicDescentEvidence.data.attempted_sample_count} entry lineages were
                propagated through parachute descent to one explicit terminal outcome each.{" "}
                {geographicDescentEvidence.data.touchdown_inside_permitted_area_count
                  + geographicDescentEvidence.data.touchdown_outside_permitted_area_count
                  + geographicDescentEvidence.data.recovery_geometry_open_count} reached the
                surface; {geographicDescentEvidence.data.deployment_envelope_missed_count
                  + geographicDescentEvidence.data.entry_terminal_non_surface_count
                  + geographicDescentEvidence.data.solver_failure_count} did not.
              </p>
              <p className="wb-caption wb-code--wrap">
                Recovery geometry: {geographicDescentEvidence.data.recovery_area_status.replaceAll("_", " ")} · Recovery-linked EIP envelope: {geographicDescentEvidence.data.recovery_linked_eip_envelope_status.replaceAll("_", " ")}
              </p>
              <p className="wb-section-header">WHERE THEY LANDED</p>
              {geographicDescentFigure.isLoading ? <ApiLoadingCard label="touchdown footprint" /> : null}
              {geographicDescentFigure.error ? <ApiErrorCard message={geographicDescentFigure.error} /> : null}
              {geographicDescentFigure.data ? (
                <>
                  <PlotlyFigure figure={geographicDescentFigure.data.figure} height={480} showModeBar />
                  {geographicDescentFigure.data.notes.map((note) => (
                    <p key={note} className="wb-caption">{note}</p>
                  ))}
                </>
              ) : null}
              <table className="wb-table wb-table--dense">
                <thead><tr><th>POPULATION</th><th>COUNT</th><th>STATUS</th></tr></thead>
                <tbody>
                  <tr><td>Touchdown inside permitted area</td><td className="wb-num">{geographicDescentEvidence.data.touchdown_inside_permitted_area_count}</td><td><StatusChip status={geographicDescentEvidence.data.status} /></td></tr>
                  <tr><td>Touchdown outside / keep-out</td><td className="wb-num">{geographicDescentEvidence.data.touchdown_outside_permitted_area_count}</td><td><StatusChip status={geographicDescentEvidence.data.status} /></td></tr>
                  <tr><td>Recovery geometry open</td><td className="wb-num">{geographicDescentEvidence.data.recovery_geometry_open_count}</td><td><StatusChip status="blocked" /></td></tr>
                  <tr><td>Deployment missed / entry non-surface / failed</td><td className="wb-num">{geographicDescentEvidence.data.deployment_envelope_missed_count + geographicDescentEvidence.data.entry_terminal_non_surface_count + geographicDescentEvidence.data.solver_failure_count}</td><td><StatusChip status={geographicDescentEvidence.data.status} /></td></tr>
                </tbody>
              </table>
              <TrackCharacterisation
                bearingMedianDeg={geographicDescentEvidence.data.track_bearing_median_deg}
                downrangeMinM={geographicDescentEvidence.data.downrange_min_m}
                downrangeMaxM={geographicDescentEvidence.data.downrange_max_m}
              />
              <RecoveryConstraintHierarchy
                recovery_area={geographicDescentEvidence.data.recovery_area}
                recovery_linked_eip_envelope={geographicDescentEvidence.data.recovery_linked_eip_envelope}
              />
              {corridorOverlapFigure.isLoading ? <ApiLoadingCard label="Required corridor comparison" /> : null}
              {corridorOverlapFigure.error ? <ApiErrorCard message={corridorOverlapFigure.error} /> : null}
              {corridorOverlapFigure.data ? (
                <>
                  <PlotlyFigure figure={corridorOverlapFigure.data.figure} height={300} showModeBar />
                  {corridorOverlapFigure.data.notes.map((note) => (
                    <p key={note} className="wb-caption">{note}</p>
                  ))}
                </>
              ) : null}
              <CaveatList caveats={recoveryCaveats} maxInlineCautions={2} collapseInfo />
              <p className="wb-caption">The entry-interface corridor is not used as a landing screen.</p>
              {geographicDescentRecord.data ? <ResultRecordCard title="Descent & containment — detailed evidence" subtitle={`result id: ${geographicDescentEvidence.data.result_id}`} record={geographicDescentRecord.data} /> : null}
            </EvidenceCard>
          ) : (
            <EvidenceCard title="Entry-corridor requirement" status="blocked">
              <p className="wb-caption">NOT DERIVED · recovery-geometry evidence unavailable</p>
            </EvidenceCard>
          )}

          {controlAllocationEvidence.data ? (
            <EvidenceCard
              title="De-orbit control assessment"
              subtitle={`${controlAllocationEvidence.data.fidelity_rung} ${controlAllocationEvidence.data.mode} | body: ${controlAllocationEvidence.data.body_id}`}
              status={controlAllocationEvidence.data.status}
            >
              {controlAllocationEvidence.data.terms.length > 0 ? (
                <>
                  <p className="wb-lead">
                    {controlAllocationEvidence.data.verifier_status === "screened_envelope_violated"
                      ? `Targeting fails: ${controlAllocationEvidence.data.verifier_inside_permitted_area_count}/${controlAllocationEvidence.data.verifier_attempted_case_count} stated screening cases are inside; the closest touchdown misses the target by ${controlAllocationEvidence.data.verifier_touchdown_target_miss_min_m === null ? "an undetermined distance" : `${(controlAllocationEvidence.data.verifier_touchdown_target_miss_min_m / 1_000).toFixed(1)} km`}.`
                      : "Targeting screen retains its stated deterministic margin."} {controlAllocationEvidence.data.capability_status === "margin_retained" ? "Δv allocation closes:" : "Δv allocation does not close:"} {controlAllocationEvidence.data.required_capability_delta_v_m_s?.toFixed(1)} m/s required, {controlAllocationEvidence.data.usable_capability_delta_v_m_s?.toFixed(1)} m/s usable, {controlAllocationEvidence.data.capability_margin_delta_v_m_s?.toFixed(1)} m/s margin.
                  </p>
                  <table className="wb-table wb-table--dense">
                    <thead><tr><th>F1-R CONTROL ALLOCATION</th><th>ΔV</th><th>BASIS</th></tr></thead>
                    <tbody>
                      {controlAllocationEvidence.data.terms.map((term) => (
                        <tr key={term.term}>
                          <td>Δv_{term.term}</td>
                          <td className="wb-num">{term.delta_v_m_s.toFixed(2)} m/s</td>
                          <td>{term.method} · {term.maturity}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="wb-caption">
                    Deterministic touchdown screen: {controlAllocationEvidence.data.verifier_status} · {controlAllocationEvidence.data.verifier_inside_permitted_area_count}/{controlAllocationEvidence.data.verifier_attempted_case_count} listed cases inside · minimum touchdown miss {controlAllocationEvidence.data.verifier_touchdown_target_miss_min_m === null ? "not derived" : `${(controlAllocationEvidence.data.verifier_touchdown_target_miss_min_m / 1_000).toFixed(1)} km`} · governing boundary margin {controlAllocationEvidence.data.verifier_touchdown_boundary_margin_min_m === null ? "not derived" : `${(controlAllocationEvidence.data.verifier_touchdown_boundary_margin_min_m / 1_000).toFixed(1)} km`} ({controlAllocationEvidence.data.verifier_governing_case_id ?? "case unavailable"}).
                  </p>
                  <p className="wb-caption">
                    {controlAllocationEvidence.data.state_source_kind === "synthetic_test" ? "SYNTHETIC TEST · " : "F1-R SCREENING INPUT · "}
                    {controlAllocationEvidence.data.confidence_sigma.toFixed(1)}σ source screen with {controlAllocationEvidence.data.covariance_partition_mode} insertion/state partition. Screened margin is not a containment probability, provider commitment, recovery authorisation, or guidance claim.
                  </p>
                </>
              ) : (
                <p className="wb-caption">NOT DERIVED · {controlAllocationEvidence.data.allocation_status.replaceAll("_", " ")}</p>
              )}
            </EvidenceCard>
          ) : (
            <EvidenceCard title="De-orbit control assessment" status="blocked">
              <p className="wb-caption">NOT DERIVED · F1-R state, covariance-partition, propulsion, or recovery-geometry evidence is unavailable for this scenario.</p>
            </EvidenceCard>
          )}

          <EvidenceCard title="What would close this" status="blocked">
            <p className="wb-lead">{entryCriticalBlocker}</p>
          </EvidenceCard>

          {stateVectorTargetingEvidence.data ? (
            <EvidenceCard
              title="Supporting · Synthetic state-vector prototype"
              subtitle={`${stateVectorTargetingEvidence.data.fidelity_rung} ${stateVectorTargetingEvidence.data.mode} | body: ${stateVectorTargetingEvidence.data.body_id}`}
              status={stateVectorTargetingEvidence.data.status}
            >
              {stateVectorTargetingEvidence.data.selected_candidate ? (
                <>
                  <p className="wb-lead">
                    {stateVectorTargetingEvidence.data.selected_candidate.touchdown_target_miss_m === null || stateVectorTargetingEvidence.data.selected_candidate.touchdown_target_miss_m === undefined
                      ? `Best sampled EIP miss: ${(stateVectorTargetingEvidence.data.selected_candidate.target_miss_m / 1_000).toFixed(1)} km`
                      : `Best sampled touchdown miss: ${(stateVectorTargetingEvidence.data.selected_candidate.touchdown_target_miss_m / 1_000).toFixed(1)} km`}
                    {` against ${stateVectorTargetingEvidence.data.attempted_candidate_count.toLocaleString()} declared candidates.`}
                  </p>
                  <table className="wb-table wb-table--dense">
                    <thead><tr><th>F1 TARGETING EVIDENCE</th><th>VALUE</th><th>STATUS</th></tr></thead>
                    <tbody>
                      <tr><td>State source</td><td>{stateVectorTargetingEvidence.data.state_source_kind}</td><td><StatusChip status={stateVectorTargetingEvidence.data.status} /></td></tr>
                      <tr><td>Selected burn</td><td className="wb-num">{stateVectorTargetingEvidence.data.selected_candidate.commanded_delta_v_m_s.toFixed(1)} m/s · {stateVectorTargetingEvidence.data.selected_candidate.in_plane_pointing_offset_deg.toFixed(1)}° in-plane</td><td><StatusChip status={stateVectorTargetingEvidence.data.status} /></td></tr>
                      <tr><td>EIP target / selected EIP</td><td className="wb-num">{stateVectorTargetingEvidence.data.target_eip_latitude_deg.toFixed(2)}°, {stateVectorTargetingEvidence.data.target_eip_longitude_deg.toFixed(2)}° / {stateVectorTargetingEvidence.data.selected_candidate.eip_latitude_deg.toFixed(2)}°, {stateVectorTargetingEvidence.data.selected_candidate.eip_longitude_deg.toFixed(2)}°</td><td><StatusChip status={stateVectorTargetingEvidence.data.status} /></td></tr>
                    </tbody>
                  </table>
                  <p className="wb-caption">
                    {stateVectorTargetingEvidence.data.state_source_kind === "synthetic_test"
                      ? "SYNTHETIC TEST · "
                      : "F1 SCREENING INPUT · "}
                    {stateVectorTargetingEvidence.data.state_source} This proves the F1 targeter and API/UI contract only; it does not establish landing containment, provider feasibility or recovery authorisation.
                  </p>
                </>
              ) : (
                <p className="wb-caption">NOT DERIVED · no feasible candidate in the declared synthetic F1 search bounds</p>
              )}
            </EvidenceCard>
          ) : (
            null
          )}

          {coupledDispersionEvidence.data ? (
            <EvidenceCard
              title="Supporting · coupled dispersion & error budget"
              subtitle={`${coupledDispersionEvidence.data.mode} | body: ${coupledDispersionEvidence.data.body_id} | seed: ${coupledDispersionEvidence.data.sample_seed}`}
            >
              <p className="wb-lead">
                {coupledDispersionEvidence.data.attempted_sample_count} correlated draws from{" "}
                {coupledDispersionEvidence.data.parent_population_count} declared reachable entry-interface
                parents, of which {coupledDispersionEvidence.data.opportunity_count} completed
                the full chain.{" "}
                {coupledDispersionEvidence.data.caveats.length > 0
                  ? `${coupledDispersionEvidence.data.caveats.length} ${coupledDispersionEvidence.data.caveats.length === 1 ? "result" : "results"} below need reading with care.`
                  : null}
              </p>
              <p className="wb-caption">
                {coupledDispersionEvidence.data.convergence_met ? "Wilson interval target met" : "Wilson interval target not met"} · seed {coupledDispersionEvidence.data.sample_seed}
              </p>
              <p className="wb-section-header">FOOTPRINT DISPERSION</p>
              {coupledDispersionFigure.isLoading ? <ApiLoadingCard label="footprint dispersion" /> : null}
              {coupledDispersionFigure.error ? <ApiErrorCard message={coupledDispersionFigure.error} /> : null}
              {coupledDispersionFigure.data ? (
                <>
                  <PlotlyFigure figure={coupledDispersionFigure.data.figure} height={480} showModeBar />
                  {coupledDispersionFigure.data.notes.map((note) => (
                    <p key={note} className="wb-caption">{note}</p>
                  ))}
                </>
              ) : null}
              <table className="wb-table wb-table--dense">
                <thead><tr><th>ESTIMATOR</th><th>RESULT</th><th>DENOMINATOR</th><th>STATUS</th></tr></thead>
                <tbody>
                  <tr>
                    <td>Conditional downstream-chain completion</td>
                    <td className="wb-num">{(100 * coupledDispersionEvidence.data.opportunity_interval.lower).toFixed(1)}–{(100 * coupledDispersionEvidence.data.opportunity_interval.upper).toFixed(1)}%</td>
                    <td className="wb-num">{coupledDispersionEvidence.data.opportunity_interval.successes}/{coupledDispersionEvidence.data.opportunity_interval.denominator}</td>
                    <td><StatusChip status={coupledDispersionEvidence.data.status} /></td>
                  </tr>
                  <tr>
                    <td>Landing containment</td>
                    <td className="wb-num">{coupledDispersionEvidence.data.containment_interval ? `${(100 * coupledDispersionEvidence.data.containment_interval.lower).toFixed(1)}–${(100 * coupledDispersionEvidence.data.containment_interval.upper).toFixed(1)}%` : "Unavailable"}</td>
                    <td className="wb-num">{coupledDispersionEvidence.data.containment_interval ? `${coupledDispersionEvidence.data.containment_interval.successes}/${coupledDispersionEvidence.data.containment_interval.denominator}` : "Recovery geometry OPEN"}</td>
                    <td><StatusChip status={coupledDispersionEvidence.data.containment_interval ? coupledDispersionEvidence.data.status : "blocked"} /></td>
                  </tr>
                </tbody>
              </table>
              <SupportingEvidenceGrid
                layout="grid"
                left={<EvidenceCard title="Terminal-outcome ledger" subtitle="Every attempted dispersion sample remains in the denominator.">
                  <table className="wb-table wb-table--dense"><thead><tr><th>OUTCOME</th><th>COUNT</th></tr></thead><tbody>{Object.entries(coupledDispersionEvidence.data.terminal_outcome_counts).map(([outcome, count]) => <tr key={outcome}><td>{outcome.replaceAll("_", " ")}</td><td className="wb-num">{count}</td></tr>)}</tbody></table>
                </EvidenceCard>}
                right={<EvidenceCard title="Footprint-variance accounting" subtitle="Parent selection and residual variance are explicit; declared inputs use the frozen sequential correlation order.">
                  <table className="wb-table wb-table--dense"><thead><tr><th>GROUP</th><th>DECLARED σ</th><th>VARIANCE SHARE</th></tr></thead><tbody>{coupledDispersionEvidence.data.error_budget.map((item) => <tr key={item.group}><td>{item.group}</td><td className="wb-num">{item.standard_deviation === null ? "—" : item.standard_deviation.toFixed(3)}</td><td className="wb-num">{(100 * item.variance_fraction).toFixed(1)}%</td></tr>)}</tbody></table>
                </EvidenceCard>}
              />
              <CaveatList caveats={coupledDispersionEvidence.data.caveats} maxInlineCautions={2} collapseInfo />
              <p className="wb-caption wb-code--wrap">
                Sample set <span className="wb-code">{abbreviateHash(coupledDispersionEvidence.data.detailed_sample_sha256)}</span> — content hash over the {coupledDispersionEvidence.data.attempted_sample_count} samples; compare two runs with it. Correlation variables: {coupledDispersionEvidence.data.correlation_variable_order.join(" · ")}
              </p>
              {coupledDispersionRecord.data ? <ResultRecordCard title="Coupled dispersion — detailed evidence" subtitle={`result id: ${coupledDispersionEvidence.data.result_id}`} record={coupledDispersionRecord.data} /> : null}
            </EvidenceCard>
          ) : (
            <EvidenceCard title="Supporting · coupled dispersion" status="blocked">
              <p className="wb-caption">NOT DERIVED · coupled-dispersion evidence unavailable</p>
            </EvidenceCard>
          )}

          {geographicEntryEvidence.data ? (
            <EvidenceCard
              title="Supporting · geographic entry"
              subtitle={`Body: ${geographicEntryEvidence.data.body_id} | ${geographicEntryEvidence.data.reference_frame} | ${geographicEntryEvidence.data.atmosphere_model} atmosphere | ${geographicEntryEvidence.data.mode}`}
            >
              <div className="wb-inline-action">
                <InspectButton
                  label="Inspect Entry Basis"
                  onClick={() =>
                    inspect({
                      title: "Geographic entry basis",
                      status: geographicEntryEvidence.data?.status ?? "warning",
                      method: geographicEntryEvidence.data?.model_version,
                      evidence: geographicEntryEvidence.data?.result_id,
                      inputs: [
                        geographicEntryEvidence.data?.frame_transform ?? "Frame transform unavailable",
                        `Vehicle: ${geographicEntryEvidence.data?.vehicle_maturity ?? "—"} — ${geographicEntryEvidence.data?.vehicle_source ?? "—"}`,
                        `Environment: ${geographicEntryEvidence.data?.environment_maturity ?? "—"} — ${geographicEntryEvidence.data?.environment_source ?? "—"}`,
                      ],
                      provenance: [
                        `entry interface: ${geographicEntryEvidence.data?.entry_interface_result_id ?? "—"}`,
                        `input sha256: ${geographicEntryEvidence.data?.input_sha256 ?? "—"}`,
                        geographicEntryEvidence.data?.longitudinal_comparison ?? "Longitudinal comparison unavailable",
                      ],
                      assumptions: geographicEntryEvidence.data?.limitations ?? [],
                      actionToClose:
                        "Add sourced aerodynamics, atmosphere, parachute, wind, terrain and recovery-area evidence before promoting this screening.",
                    })
                  }
                />
              </div>
              <p className="wb-caption wb-code--wrap">
                {geographicEntryEvidence.data.frame_transform ?? "Frame transform unavailable"}
                {" · "}
                {geographicEntryEvidence.data.longitudinal_comparison ?? "Longitudinal comparison unavailable"}
              </p>
              {geographicEntryEvidence.data.eip_corridor_intercept_comparison ? (
                <p className="wb-caption">
                  Selected entry-interface locations are not a landing polygon: {
                    geographicEntryEvidence.data.eip_corridor_intercept_comparison.surface_intercept_inside_eip_corridor_count
                  }/{geographicEntryEvidence.data.eip_corridor_intercept_comparison.surface_intercept_count} surface intercepts are inside the entry-interface corridor. A permitted recovery geometry must derive an upstream interface envelope.
                </p>
              ) : null}
              {geographicEntryFigure.isLoading ? <ApiLoadingCard label="geographic entry trace" /> : null}
              {geographicEntryFigure.error ? <ApiErrorCard message={geographicEntryFigure.error} /> : null}
              {geographicEntryFigure.data ? (
                <PlotlyFigure figure={geographicEntryFigure.data.figure} height={520} showModeBar />
              ) : null}
              <table className="wb-table wb-table--dense">
                <thead>
                  <tr>
                    <th>LINEAGE</th>
                    <th>OUTCOME</th>
                    <th>EIP UTC / FRAME</th>
                    <th>END WGS-84 LAT, LON</th>
                    <th>DOWN / CROSS</th>
                    <th>PEAK Q</th>
                    <th>PEAK DECEL</th>
                    <th>HEAT LOAD</th>
                    <th>TIME TO SUBSONIC</th>
                  </tr>
                </thead>
                <tbody>
                  {geographicEntryEvidence.data.samples.map((sample) => (
                    <tr key={sample.lineage_id}>
                      <td className="wb-code wb-code--wrap">{sample.lineage_id}</td>
                      <td>{sample.outcome.replaceAll("_", " ")}</td>
                      <td className="wb-code wb-code--wrap">
                        {sample.eip_epoch_utc} · {sample.eip_reference_frame}
                      </td>
                      <td className="wb-num">
                        {sample.end_latitude_deg === null || sample.end_longitude_deg === null
                          ? "—"
                          : `${sample.end_latitude_deg.toFixed(4)}, ${sample.end_longitude_deg.toFixed(4)}`}
                      </td>
                      <td className="wb-num">
                        {sample.downrange_m === null || sample.crossrange_m === null
                          ? "—"
                          : `${(sample.downrange_m / 1000).toFixed(1)} / ${(sample.crossrange_m / 1000).toFixed(1)} km`}
                      </td>
                      <td className="wb-num">
                        {sample.peak_dynamic_pressure_pa === null
                          ? "—"
                          : `${(sample.peak_dynamic_pressure_pa / 1000).toFixed(1)} kPa`}
                      </td>
                      <td className="wb-num">
                        {sample.peak_deceleration_g === null
                          ? "—"
                          : `${sample.peak_deceleration_g.toFixed(2)} g`}
                      </td>
                      <td className="wb-num">
                        {sample.heat_load_j_m2 === null
                          ? "—"
                          : `${(sample.heat_load_j_m2 / 1e6).toFixed(2)} MJ/m²`}
                      </td>
                      <td className="wb-num">
                        {sample.time_to_subsonic_s === null
                          ? "—"
                          : `${sample.time_to_subsonic_s.toFixed(1)} s`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </EvidenceCard>
          ) : (
            <EvidenceCard title="Supporting · geographic entry" status="blocked">
              <p className="wb-caption">NOT DERIVED · geographic-entry evidence unavailable</p>
            </EvidenceCard>
          )}

          <ClosureActionsPanel
            title={burnExecutionEvidence.data ? "Finite-burn screen limitations" : "Fixed-orbit screen limitations"}
            subtitle={
              burnExecutionEvidence.data
                ? "The evidence is deterministic and reviewable; it is intentionally not a launch distribution, landing analysis, or range authorisation."
                : "The evidence is deterministic and reviewable; it is intentionally not an injection-envelope or landing analysis."
            }
          >
            <p className="wb-caption">
              {(burnExecutionEvidence.data?.limitations ?? orbitAccessEvidence.data?.limitations ?? []).join(" ") ||
                "Controlled-return evidence is pending for the selected scenario."}
            </p>
          </ClosureActionsPanel>

          {orbitAccessEvidence.data ? (
            <RawEvidenceDrawer
              title="Raw fixed-orbit access evidence"
              subtitle="Supporting fixed-orbit baseline record, inputs, provenance, and all candidate outcomes"
            >
              {orbitAccessRecord.data ? (
                <ResultRecordCard
                  title="Orbit Access Screening — Detailed Evidence"
                  subtitle={`result id: ${orbitAccessEvidence.data.result_id}`}
                  record={orbitAccessRecord.data}
                />
              ) : orbitAccessRecord.error ? (
                <ApiErrorCard message={orbitAccessRecord.error} />
              ) : null}
            </RawEvidenceDrawer>
          ) : null}

          {burnExecutionEvidence.data ? (
            <RawEvidenceDrawer
              title="Raw finite-burn evidence"
              onOpenChange={setRawBurnOpen}
              subtitle="Result-store record with injection, error-case and epoch lineage"
            >
              {burnExecutionRecord.data ? (
                <ResultRecordCard
                  title="Finite-Burn Screening — Detailed Evidence"
                  subtitle={`result id: ${burnExecutionEvidence.data.result_id}`}
                  record={burnExecutionRecord.data}
                />
              ) : burnExecutionRecord.error ? (
                <ApiErrorCard message={burnExecutionRecord.error} />
              ) : null}
            </RawEvidenceDrawer>
          ) : null}

          {geographicEntryEvidence.data ? (
            <RawEvidenceDrawer
              title="Raw geographic-entry evidence"
              onOpenChange={setRawEntryOpen}
              subtitle="Body-scoped EIP handoff and atmospheric trajectory records"
            >
              {entryInterfaceRecord.data ? (
                <ResultRecordCard
                  title="Entry Interface — Detailed Evidence"
                  subtitle={`result id: ${geographicEntryEvidence.data.entry_interface_result_id}`}
                  record={entryInterfaceRecord.data}
                />
              ) : entryInterfaceRecord.error ? (
                <ApiErrorCard message={entryInterfaceRecord.error} />
              ) : null}
              {geographicEntryRecord.data ? (
                <ResultRecordCard
                  title="Geographic Entry — Detailed Evidence"
                  subtitle={`result id: ${geographicEntryEvidence.data.result_id}`}
                  record={geographicEntryRecord.data}
                />
              ) : geographicEntryRecord.error ? (
                <ApiErrorCard message={geographicEntryRecord.error} />
              ) : null}
            </RawEvidenceDrawer>
          ) : null}
        </>
      ) : null}

      {showEntryCards && !orbitAccessEvidence.data ? (
        <>
          <DecisionHeader
            section="Mission"
            title="Entry & Descent Detail"
            question="What entry environment follows from Mission Closure EIP evidence, and which limit is active?"
            verdict={tpsEvidence.data ? "WARNING" : "OPEN"}
            confidence={entryProfilePlot.data && tpsEvidence.data ? "medium" : "low"}
            criticalBlocker={
              closureEvidence.data?.critical_blocker ??
              "Entry environment and TPS evidence pending convergence."
            }
          />

          <DriverStrip
            title="Driver Strip"
            subtitle="Entry trajectory, thermal forcing, TPS response, and handoff traceability"
          >
            <AnswerStrip
              items={[
                {
                  key: "eip-source",
                  label: "EIP Source",
                  value: closureEvidence.data?.safety_handoff_result_id ?? "—",
                  detail: "Mission Closure handoff result id",
                  status: closureSafetyHandoff.data?.status,
                },
                {
                  key: "entry-mode",
                  label: "Entry Mode",
                  value: entryProfilePlot.data?.mode ?? "—",
                  detail: "active UQ-mapped profile mode",
                  status: entryProfilePlot.data ? "valid" : "warning",
                },
                {
                  key: "selected-material",
                  label: "TPS Material",
                  value: tpsEvidence.data?.selected_material ?? "—",
                  detail: "currently selected candidate",
                  status: tpsEvidence.data ? "warning" : "blocked",
                },
                {
                  key: "peak-hf",
                  label: "Peak Heat Flux",
                  value:
                    asNumber(tpsEvidence.data?.peak_heat_flux_w_m2) === null
                      ? "—"
                      : `${((tpsEvidence.data?.peak_heat_flux_w_m2 ?? 0) / 1e6).toFixed(2)} MW/m²`,
                  detail: "forcing function headline",
                  status: tpsEvidence.data ? "warning" : "blocked",
                },
                {
                  key: "heat-load",
                  label: "Total Heat Load",
                  value:
                    asNumber(tpsEvidence.data?.total_heat_load_j_m2) === null
                      ? "—"
                      : `${((tpsEvidence.data?.total_heat_load_j_m2 ?? 0) / 1e6).toFixed(2)} MJ/m²`,
                  detail: "integrated thermal demand",
                  status: tpsEvidence.data ? "warning" : "blocked",
                },
              ]}
            />
          </DriverStrip>

          <PrimaryEvidenceRegion
            title="PRIMARY EVIDENCE: ENTRY ENVIRONMENT + MATERIAL RESPONSE"
            subtitle={`UQ mode: ${missionUqMode} | TPS fidelity: ${formatTpsFidelityLabel(workspace.entryTpsFidelity)} | EIP and scenario assumptions inherited from Mission Closure`}
          >
            <p className="wb-chart__title">EIP Definition / Scenario Traceability</p>
            <div className="wb-inline-action">
              <InspectButton
                label="Inspect Inheritance Chain"
                onClick={() =>
                  inspect({
                    title: "Entry EIP / Scenario Inheritance",
                    status: "valid",
                    gate: "Mission entry/descent",
                    owner: "Mission analysis lead",
                    dueDate: "Before safety handoff",
                    evidence: "mission.closure-evidence + scenario assumptions",
                    inputs: [
                      `Concept: ${closureEvidence.data?.selected_concept ?? "—"}`,
                      `Launch vehicle: ${closureEvidence.data?.orbit_access.launch_vehicle ?? "—"}`,
                      closureEvidence.data?.orbit_access.selected_platform_vendor
                        ? `External platform: ${closureEvidence.data.orbit_access.selected_platform_vendor} ${closureEvidence.data.orbit_access.selected_platform_model ?? ""}`.trim()
                        : "Primary external interface: launch vehicle",
                      `TPS fidelity: ${formatTpsFidelityLabel(workspace.entryTpsFidelity)}`,
                    ],
                    assumptions:
                      closureEvidence.data?.selected_scenario_assumptions.map(
                        (row) => `${row.assumption}: ${row.value}`,
                      ) ?? [],
                    provenance:
                      closureEvidence.data?.selected_scenario_assumptions.map(
                        (row) => `${row.key} <- ${row.source}`,
                      ) ?? [],
                    actionToClose:
                      "Confirm this inheritance chain remains unchanged after any scenario or external-interface selection change.",
                  })
                }
              />
            </div>
            <div className="wb-entry-inheritance-grid">
              <article className="wb-entry-inheritance-card">
                <p className="wb-entry-inheritance-card__label">Mission Concept</p>
                <p className="wb-num">{closureEvidence.data?.selected_concept ?? "—"}</p>
              </article>
              <article className="wb-entry-inheritance-card">
                <p className="wb-entry-inheritance-card__label">Launch / External Platform</p>
                <p className="wb-code wb-code--wrap">
                  {closureEvidence.data?.orbit_access.launch_vehicle ?? "—"} |{" "}
                  {closureEvidence.data?.orbit_access.selected_platform_vendor
                    ? `${closureEvidence.data.orbit_access.selected_platform_vendor} ${closureEvidence.data.orbit_access.selected_platform_model ?? ""}`.trim()
                    : "—"}
                </p>
              </article>
              <article className="wb-entry-inheritance-card">
                <p className="wb-entry-inheritance-card__label">Handoff IDs</p>
                <p className="wb-code wb-code--wrap">
                  vis={closureEvidence.data?.visibility_handoff_result_id ?? "—"} | saf=
                  {closureEvidence.data?.safety_handoff_result_id ?? "—"}
                </p>
              </article>
              <article className="wb-entry-inheritance-card">
                <p className="wb-entry-inheritance-card__label">EIP Statistical Basis</p>
                <p className="wb-code wb-code--wrap">
                  {safetyReentryEvidence.data?.sigma_lat_m !== null &&
                  safetyReentryEvidence.data?.sigma_lat_m !== undefined &&
                  safetyReentryEvidence.data?.sigma_lon_m !== null &&
                  safetyReentryEvidence.data?.sigma_lon_m !== undefined
                    ? `2σ ellipse: sigma_lat=${round(safetyReentryEvidence.data.sigma_lat_m, 1)} m, sigma_lon=${round(safetyReentryEvidence.data.sigma_lon_m, 1)} m`
                    : "Range-only confidence (dispersion sigma pending)"}
                </p>
              </article>
            </div>
            <table className="wb-table wb-table--dense">
              <thead>
                <tr>
                  <th>PARAMETER</th>
                  <th>VALUE</th>
                  <th>SOURCE</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>EIP Definition</td>
                  <td>
                    {safetyReentryEvidence.data?.eip_definition ??
                      "Interface point at 120 km altitude, Earth-relative"}
                  </td>
                  <td className="wb-code">safety.reentry-evidence</td>
                </tr>
                <tr>
                  <td>EIP Confidence Basis</td>
                  <td className="wb-code wb-code--wrap">
                    {safetyReentryEvidence.data?.eip_confidence_basis ??
                      "Range-only confidence (dispersion sigma pending)"}
                    {asNumber(safetyReentryEvidence.data?.eip_sigma_level) === null
                      ? ""
                      : ` | sigma=${(safetyReentryEvidence.data?.eip_sigma_level ?? 0).toFixed(1)}`}
                  </td>
                  <td className="wb-code">safety.reentry-evidence</td>
                </tr>
                <tr>
                  <td>EIP Coordinates</td>
                  <td className="wb-num">
                    {safetyReentryEvidence.data
                      ? `${round(safetyReentryEvidence.data.eip_lat_deg, 3)} deg, ${round(safetyReentryEvidence.data.eip_lon_deg, 3)} deg`
                      : "—"}
                  </td>
                  <td className="wb-code">safety.reentry-evidence</td>
                </tr>
                <tr>
                  <td>Nominal Entry FPA / Velocity</td>
                  <td className="wb-num">
                    {safetyReentryEvidence.data
                      ? `${round(asNumber(safetyReentryEvidence.data.nominal_fpa_deg), 2)} deg @ ${round(asNumber(safetyReentryEvidence.data.nominal_velocity_ms), 1)} m/s`
                      : workflow.data?.entryCorridorRecord
                        ? `${round(asNumber(workflow.data.entryCorridorRecord.values.nominal_fpa_deg), 2)} deg @ ${round(asNumber(workflow.data.entryCorridorRecord.values.nominal_velocity_ms), 1)} m/s`
                      : "—"}
                  </td>
                  <td className="wb-code">safety.reentry-evidence | mission.entry_corridor</td>
                </tr>
                <tr>
                  <td>Corridor FPA Ordering (Steep / Nominal / Shallow)</td>
                  <td className="wb-num">
                    {workflow.data?.entryCorridorRecord
                      ? `${round(asNumber(workflow.data.entryCorridorRecord.values.fpa_steep_deg), 2)} / ${round(asNumber(workflow.data.entryCorridorRecord.values.nominal_fpa_deg), 2)} / ${round(asNumber(workflow.data.entryCorridorRecord.values.fpa_shallow_deg), 2)} deg`
                      : "—"}
                  </td>
                  <td className="wb-code">
                    {workflow.data?.entryCorridorRecord
                      ? (workflow.data.entryCorridorRecord.values.corridor_order_valid === false
                        ? "sanity check: FAILED"
                        : "sanity check: PASS")
                      : "mission.entry_corridor"}
                  </td>
                </tr>
                <tr>
                  <td>Ballistic Coefficient</td>
                  <td className="wb-num">
                    {asNumber(safetyReentryEvidence.data?.ballistic_coefficient_kg_m2) === null
                      ? (closureEvidence.data?.assumptions.find((row) => row.key === "ballistic_coeff")?.value ?? "Not published")
                      : `${(safetyReentryEvidence.data?.ballistic_coefficient_kg_m2 ?? 0).toFixed(2)} kg/m²`}
                  </td>
                  <td className="wb-code">safety.reentry-evidence | mission.orbital_lifetime</td>
                </tr>
                <tr>
                  <td>Entry Mass / Drag / Diameter</td>
                  <td className="wb-num">
                    {safetyReentryEvidence.data
                      ? `${round(asNumber(safetyReentryEvidence.data.entry_mass_kg), 2)} kg | Cd ${round(asNumber(safetyReentryEvidence.data.drag_coefficient_cd), 3)} | D ${round(asNumber(safetyReentryEvidence.data.reference_diameter_m), 3)} m`
                      : workflow.data?.entryTrajectoryRecord
                        ? `${round(asNumber(workflow.data.entryTrajectoryRecord.values.entry_mass_kg), 2)} kg | Cd ${round(asNumber(workflow.data.entryTrajectoryRecord.values.cd), 3)}`
                      : "Not published in current record"}
                  </td>
                  <td className="wb-code">safety.reentry-evidence | mission.entry_trajectory</td>
                </tr>
              </tbody>
            </table>

            <EvidenceTabs
              title="Entry Technical Evidence Views"
              subtitle="One technical evidence layer at a time"
              initialTabId="trajectory"
              tabs={entryTabs.map((tab) => {
                if (tab.id === "material_response") {
                  return {
                    id: tab.id,
                    label: tab.label,
                    content: (
                      <>
                        <p className="wb-caption">{tab.hint}</p>
                        {tpsEvidence.isLoading ? <ApiLoadingCard label="entry TPS evidence" /> : null}
                        {tpsEvidence.error ? <ApiErrorCard message={tpsEvidence.error} /> : null}
                        {tpsEvidence.data ? (
                          <>
                            {tpsEvidence.data.fidelity_rung !== "L2" ? (
                              <p className="wb-caption">
                                {tpsEvidence.data.fidelity_rung === "L3"
                                  ? "Active method is L3 external and currently blocked until a configured external solver adapter is available."
                                  : "Active method is below L2; this panel shows non-decomposing thermal penetration evidence only. Char/decomposition state is unavailable."}
                              </p>
                            ) : null}
                            <div className="wb-kpi-grid">
                              <article className="wb-kpi">
                                <p className="wb-kpi__label">Selected TPS Material</p>
                                <p className="wb-num">{tpsEvidence.data.selected_material ?? "—"}</p>
                              </article>
                              <article className="wb-kpi">
                                <p className="wb-kpi__label">Fidelity Method</p>
                                <p className="wb-num">{tpsEvidence.data.fidelity_label ?? "—"}</p>
                              </article>
                              <article className="wb-kpi">
                                <p className="wb-kpi__label">Recommended Thickness</p>
                                <p className="wb-num">
                                  {asNumber(tpsEvidence.data.recommended_thickness_m) === null
                                    ? "—"
                                    : `${((tpsEvidence.data.recommended_thickness_m ?? 0) * 1000).toFixed(2)} mm`}
                                </p>
                              </article>
                              <article className="wb-kpi">
                                <p className="wb-kpi__label">In-depth Sensors</p>
                                <p className="wb-num">
                                  {tpsEvidence.data.in_depth_sensor_count == null
                                    ? "—"
                                    : tpsEvidence.data.in_depth_sensor_count.toFixed(0)}
                                </p>
                                <p className="wb-caption">
                                  max depth{" "}
                                  {asNumber(tpsEvidence.data.in_depth_max_depth_m) === null
                                    ? "—"
                                    : `${((tpsEvidence.data.in_depth_max_depth_m ?? 0) * 1000).toFixed(2)} mm`}
                                </p>
                              </article>
                              <article className="wb-kpi">
                                <p className="wb-kpi__label">In-depth Peak</p>
                                <p className="wb-num">
                                  {kelvinToCelsiusLabel(tpsEvidence.data.in_depth_peak_temperature_k)}
                                </p>
                                <p className="wb-caption">
                                  @ {secondsLabel(tpsEvidence.data.in_depth_peak_temperature_time_s)} | depth{" "}
                                  {asNumber(tpsEvidence.data.in_depth_peak_temperature_depth_m) === null
                                    ? "—"
                                    : `${((tpsEvidence.data.in_depth_peak_temperature_depth_m ?? 0) * 1000).toFixed(2)} mm`}
                                </p>
                              </article>
                              <article className="wb-kpi">
                                <p className="wb-kpi__label">Char Profile</p>
                                <p className="wb-num">
                                  {tpsEvidence.data.in_depth_char_profile_available
                                    ? "Available"
                                    : "Not available"}
                                </p>
                                <p className="wb-caption">
                                  peak{" "}
                                  {asNumber(tpsEvidence.data.in_depth_char_peak_fraction) === null
                                    ? "—"
                                    : (tpsEvidence.data.in_depth_char_peak_fraction ?? 0).toFixed(3)}
                                </p>
                              </article>
                            </div>
                            {inDepthResponseFigure ? (
                              <PlotlyFigure
                                figure={inDepthResponseFigure}
                                height={520}
                                showModeBar
                              />
                            ) : (
                              <p className="wb-caption">
                                In-depth temperature profiles are unavailable for the selected evidence payload.
                              </p>
                            )}
                            {inDepthCharFigure ? (
                              <PlotlyFigure
                                figure={inDepthCharFigure}
                                height={360}
                                showModeBar
                              />
                            ) : null}

                            <table className="wb-table wb-table--dense">
                              <thead>
                                <tr>
                                  <th>FIELD</th>
                                  <th>VALUE</th>
                                </tr>
                              </thead>
                              <tbody>
                                <tr>
                                  <td>Estimated TPS Mass</td>
                                  <td className="wb-num">
                                    {asNumber(tpsEvidence.data.estimated_tps_mass_kg) === null
                                      ? "—"
                                      : `${(tpsEvidence.data.estimated_tps_mass_kg ?? 0).toFixed(3)} kg`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>In-depth Coverage</td>
                                  <td className="wb-code wb-code--wrap">
                                    {tpsEvidence.data.in_depth_sensor_count == null
                                      ? "No in-depth profiles available"
                                      : `${tpsEvidence.data.in_depth_sensor_count.toFixed(0)} sensors | ${
                                          tpsEvidence.data.in_depth_profile_sample_count == null
                                            ? "n/a"
                                            : `${tpsEvidence.data.in_depth_profile_sample_count.toFixed(0)} samples`
                                        }`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Fidelity Rung / Method</td>
                                  <td className="wb-code wb-code--wrap">
                                    {(tpsEvidence.data.fidelity_rung ?? "—") +
                                      " | " +
                                      (tpsEvidence.data.fidelity_method ?? "—")}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Surface Boundary Model</td>
                                  <td className="wb-code wb-code--wrap">
                                    {tpsEvidence.data.surface_boundary_model ?? "n/a"}
                                    {asNumber(tpsEvidence.data.surface_emissivity) === null
                                      ? ""
                                      : ` | emissivity=${(tpsEvidence.data.surface_emissivity ?? 0).toFixed(2)}`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Recession Model / Threshold</td>
                                  <td className="wb-code wb-code--wrap">
                                    {tpsEvidence.data.recession_model ?? "—"}
                                    {asNumber(tpsEvidence.data.recession_threshold_k) === null
                                      ? ""
                                      : ` | threshold=${(tpsEvidence.data.recession_threshold_k ?? 0).toFixed(0)} K`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Recession Active Time</td>
                                  <td className="wb-num">
                                    {asNumber(tpsEvidence.data.recession_active_time_s) === null
                                      ? "—"
                                      : `${(tpsEvidence.data.recession_active_time_s ?? 0).toFixed(2)} s`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Recession / Char Depth</td>
                                  <td className="wb-num">
                                    {asNumber(tpsEvidence.data.recession_depth_m) === null
                                      ? "—"
                                      : `${((tpsEvidence.data.recession_depth_m ?? 0) * 1000).toFixed(2)} mm / ${
                                          asNumber(tpsEvidence.data.char_depth_m) === null
                                            ? "n/a (L2 only)"
                                            : `${((tpsEvidence.data.char_depth_m ?? 0) * 1000).toFixed(2)} mm`
                                    }`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Char Peak Fraction / Depth</td>
                                  <td className="wb-num">
                                    {asNumber(tpsEvidence.data.in_depth_char_peak_fraction) === null
                                      ? "—"
                                      : `${(tpsEvidence.data.in_depth_char_peak_fraction ?? 0).toFixed(3)} @ ${
                                          asNumber(tpsEvidence.data.in_depth_char_peak_depth_m) === null
                                            ? "—"
                                            : `${((tpsEvidence.data.in_depth_char_peak_depth_m ?? 0) * 1000).toFixed(2)} mm`
                                        }`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Remaining Thickness</td>
                                  <td className="wb-num">
                                    {asNumber(tpsEvidence.data.remaining_thickness_m) === null
                                      ? "—"
                                      : `${((tpsEvidence.data.remaining_thickness_m ?? 0) * 1000).toFixed(2)} mm`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Effective Thermal Thickness</td>
                                  <td className="wb-num">
                                    {asNumber(tpsEvidence.data.effective_thermal_thickness_m) === null
                                      ? "—"
                                      : `${((tpsEvidence.data.effective_thermal_thickness_m ?? 0) * 1000).toFixed(2)} mm`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Peak Surface / Backface Temperature</td>
                                  <td className="wb-num">
                                    {asNumber(tpsEvidence.data.peak_surface_temperature_k) === null ||
                                    asNumber(tpsEvidence.data.peak_backface_temperature_k) === null
                                      ? "—"
                                      : `${kelvinToCelsiusLabel(tpsEvidence.data.peak_surface_temperature_k)} / ${kelvinToCelsiusLabel(tpsEvidence.data.peak_backface_temperature_k)}`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Pre-Recession Peak Backface</td>
                                  <td className="wb-num">
                                    {asNumber(tpsEvidence.data.pre_recession_peak_backface_temperature_k) === null
                                      ? "—"
                                      : `${kelvinToCelsiusLabel(tpsEvidence.data.pre_recession_peak_backface_temperature_k)}`}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Sizing Criterion</td>
                                  <td className="wb-code wb-code--wrap">
                                    {tpsEvidence.data.sizing_criterion ?? "—"}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Sizing Convergence</td>
                                  <td className="wb-code wb-code--wrap">
                                    {formatSizingConvergenceSummary(
                                      (tpsEvidence.data.sizing_convergence as Record<string, unknown> | undefined),
                                    )}
                                  </td>
                                </tr>
                                <tr>
                                  <td>Thermal Depth Basis</td>
                                  <td className="wb-code wb-code--wrap">
                                    {tpsEvidence.data.thermal_depth_basis ?? "—"}
                                  </td>
                                </tr>
                                <tr>
                                  <td>External Adapter Status</td>
                                  <td className="wb-code wb-code--wrap">
                                    {tpsEvidence.data.external_adapter_status ?? "in-platform"}
                                    {tpsEvidence.data.external_adapter_name
                                      ? ` | ${tpsEvidence.data.external_adapter_name}`
                                      : ""}
                                  </td>
                                </tr>
                                <tr>
                                  <td>External Required Outputs</td>
                                  <td className="wb-code wb-code--wrap">
                                    {tpsEvidence.data.external_required_outputs &&
                                    tpsEvidence.data.external_required_outputs.length > 0
                                      ? tpsEvidence.data.external_required_outputs.join(", ")
                                      : "—"}
                                  </td>
                                </tr>
                              </tbody>
                            </table>

                            <table className="wb-table">
                              <thead>
                                <tr>
                                  <th>MATERIAL</th>
                                  <th>DENSITY</th>
                                  <th>ABLATION ENERGY</th>
                                  <th>K</th>
                                  <th>MIN GAUGE</th>
                                  <th>ENG CORRELATION</th>
                                  <th>PENETRATION HEURISTIC</th>
                                  <th>CONDUCTION (L1)</th>
                                  <th>ACTIVE</th>
                                  <th>EST. MASS</th>
                                  <th>STATE</th>
                                  <th>INSPECT</th>
                                </tr>
                              </thead>
                              <tbody>
                                {tpsEvidence.data.candidates.map((row) => (
                                  <tr key={row.material}>
                                    <td>{row.material}</td>
                                    <td className="wb-num">
                                      {row.density_kg_m3 === null ? "—" : `${row.density_kg_m3.toFixed(0)} kg/m³`}
                                    </td>
                                    <td className="wb-num">
                                      {row.h_abl_j_kg === null ? "—" : `${(row.h_abl_j_kg / 1e6).toFixed(2)} MJ/kg`}
                                    </td>
                                    <td className="wb-num">
                                      {row.k_w_mk === null ? "—" : `${row.k_w_mk.toFixed(3)} W/mK`}
                                    </td>
                                    <td className="wb-num">
                                      {row.min_gauge_m === null ? "—" : `${(row.min_gauge_m * 1000).toFixed(2)} mm`}
                                    </td>
                                    <td className="wb-num">
                                      {row.engineering_correlation_thickness_mm == null
                                        ? "—"
                                        : `${row.engineering_correlation_thickness_mm.toFixed(2)} mm`}
                                    </td>
                                    <td className="wb-num">
                                      {row.penetration_heuristic_thickness_mm == null
                                        ? "—"
                                        : `${row.penetration_heuristic_thickness_mm.toFixed(2)} mm`}
                                    </td>
                                    <td className="wb-num">
                                      {row.conduction_constant_property_thickness_mm == null
                                        ? "—"
                                        : `${row.conduction_constant_property_thickness_mm.toFixed(2)} mm`}
                                    </td>
                                    <td className="wb-num">
                                      {row.recommended_thickness_mm === null
                                        ? "—"
                                        : `${row.recommended_thickness_mm.toFixed(2)} mm`}
                                    </td>
                                    <td className="wb-num">
                                      {row.estimated_mass_kg === null ? "—" : `${row.estimated_mass_kg.toFixed(3)} kg`}
                                    </td>
                                    <td>
                                      <StatusChip
                                        status={
                                          row.state === "evidence"
                                            ? "valid"
                                            : row.state === "blocked"
                                              ? "blocked"
                                              : "warning"
                                        }
                                      />
                                    </td>
                                    <td>
                                      <InspectButton
                                        onClick={() =>
                                          inspect({
                                            title: `TPS Candidate: ${row.material}`,
                                            status: row.state,
                                            value:
                                              row.recommended_thickness_mm === null
                                                ? "No recommended gauge"
                                                : `${row.recommended_thickness_mm.toFixed(2)} mm`,
                                            method:
                                              "Sizing from mission.entry_tps with selectable engineering-correlation, penetration-heuristic, or conduction-constant-property fidelity.",
                                            inputs: [
                                              `Density: ${row.density_kg_m3 ?? "n/a"} kg/m³`,
                                              `Ablation energy: ${row.h_abl_j_kg ?? "n/a"} J/kg`,
                                              `Method: ${row.fidelity_label ?? row.fidelity_method ?? tpsEvidence.data?.fidelity_method ?? "n/a"}`,
                                              `Min gauge: ${row.min_gauge_m ?? "n/a"} m`,
                                            ],
                                            actionToClose:
                                              row.state === "blocked"
                                                ? "Populate missing catalogue properties for this material."
                                                : "Carry recommended gauge into PBS mass and thermal closure.",
                                          })
                                        }
                                      />
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </>
                        ) : (
                          <ApiErrorCard message="No TPS candidate evidence available for the selected scenario." />
                        )}
                      </>
                    ),
                  };
                }

                if (tab.id === "wall_temperature") {
                  return {
                    id: tab.id,
                    label: tab.label,
                    content: (
                      <>
                        <p className="wb-caption">{tab.hint}</p>
                        {tpsEvidence.isLoading ? <ApiLoadingCard label="entry TPS evidence" /> : null}
                        {tpsEvidence.error ? <ApiErrorCard message={tpsEvidence.error} /> : null}
                        {tpsEvidence.data ? (
                          <div className="wb-kpi-grid">
                            <article className="wb-kpi">
                              <p className="wb-kpi__label">Transient Coverage</p>
                              <p className="wb-num">
                                {tpsEvidence.data.wall_temperature_sample_count == null
                                  ? "—"
                                  : `${tpsEvidence.data.wall_temperature_sample_count.toFixed(0)} samples`}
                              </p>
                              <p className="wb-caption">
                                span {secondsLabel(tpsEvidence.data.wall_temperature_time_span_s)}
                              </p>
                            </article>
                            <article className="wb-kpi">
                              <p className="wb-kpi__label">Peak Surface Event</p>
                              <p className="wb-num">
                                {kelvinToCelsiusLabel(tpsEvidence.data.peak_surface_temperature_k)}
                              </p>
                              <p className="wb-caption">
                                @ {secondsLabel(tpsEvidence.data.peak_surface_temperature_time_s)}
                              </p>
                            </article>
                            <article className="wb-kpi">
                              <p className="wb-kpi__label">Peak Backface Event</p>
                              <p className="wb-num">
                                {kelvinToCelsiusLabel(tpsEvidence.data.peak_backface_temperature_k)}
                              </p>
                              <p className="wb-caption">
                                @ {secondsLabel(tpsEvidence.data.peak_backface_temperature_time_s)}
                              </p>
                            </article>
                            <article className="wb-kpi">
                              <p className="wb-kpi__label">Surface Balance</p>
                              <p className="wb-num">
                                {tpsEvidence.data.surface_balance_converged === null
                                  ? "—"
                                  : tpsEvidence.data.surface_balance_converged
                                    ? "Converged"
                                    : "Not converged"}
                              </p>
                              <p className="wb-caption">
                                residual{" "}
                                {asNumber(tpsEvidence.data.max_surface_balance_residual_k) === null
                                  ? "—"
                                  : `${(tpsEvidence.data.max_surface_balance_residual_k ?? 0).toFixed(2)} K`}
                              </p>
                            </article>
                          </div>
                        ) : null}
                        {wallTemperatureFigure ? (
                          <PlotlyFigure
                            figure={wallTemperatureFigure}
                            height={520}
                            showModeBar
                          />
                        ) : (
                          <ApiErrorCard
                            message={
                              tpsEvidence.data?.transient_thermal_response_available === false
                                ? "Wall-temperature transient is explicitly unavailable for the active fidelity method."
                                : "Wall-temperature transient evidence is unavailable for the selected scenario."
                            }
                          />
                        )}
                        <table className="wb-table wb-table--dense">
                          <thead>
                            <tr>
                              <th>FIELD</th>
                              <th>VALUE</th>
                              <th>STATE</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr>
                              <td>Transient Thermal Response</td>
                              <td className="wb-code wb-code--wrap">
                                {tpsEvidence.data?.transient_thermal_response_available === true
                                  ? "available"
                                  : tpsEvidence.data?.transient_thermal_response_available === false
                                    ? "not available for active method"
                                    : "unknown"}
                              </td>
                              <td>
                                <StatusChip
                                  status={
                                    tpsEvidence.data?.transient_thermal_response_available === true
                                      ? "valid"
                                      : "blocked"
                                  }
                                />
                              </td>
                            </tr>
                            <tr>
                              <td>Peak Surface Temperature</td>
                              <td className="wb-num">
                                {kelvinToCelsiusLabel(tpsEvidence.data?.peak_surface_temperature_k)}
                              </td>
                              <td>
                                <StatusChip status={tpsEvidence.data ? "warning" : "blocked"} />
                              </td>
                            </tr>
                            <tr>
                              <td>Peak Backface Temperature</td>
                              <td className="wb-num">
                                {kelvinToCelsiusLabel(tpsEvidence.data?.peak_backface_temperature_k)}
                              </td>
                              <td>
                                <StatusChip
                                  status={
                                    asNumber(tpsEvidence.data?.peak_backface_temperature_k) !== null &&
                                    (tpsEvidence.data?.peak_backface_temperature_k ?? 0) <= 310.0
                                      ? "valid"
                                      : tpsEvidence.data
                                        ? "warning"
                                        : "blocked"
                                  }
                                />
                              </td>
                            </tr>
                            <tr>
                              <td>Bondline Limit</td>
                              <td className="wb-num">
                                {kelvinToCelsiusLabel(tpsEvidence.data?.bondline_temperature_limit_k)}
                              </td>
                              <td>
                                <StatusChip status={tpsEvidence.data ? "warning" : "blocked"} />
                              </td>
                            </tr>
                            <tr>
                              <td>Payload Survival Limit</td>
                              <td className="wb-num">
                                {kelvinToCelsiusLabel(tpsEvidence.data?.payload_temperature_limit_k)}
                              </td>
                              <td>
                                <StatusChip
                                  status={
                                    tpsEvidence.data?.payload_temperature_limit_pass === true
                                      ? "valid"
                                      : tpsEvidence.data?.payload_temperature_limit_pass === false
                                        ? "warning"
                                        : "blocked"
                                  }
                                />
                              </td>
                            </tr>
                            <tr>
                              <td>Payload Thermal Target</td>
                              <td className="wb-num">
                                {systemEvidence.data
                                  ? `${systemEvidence.data.payload_temp_target_c.toFixed(1)} +/- ${systemEvidence.data.payload_temp_tolerance_c.toFixed(1)} C`
                                  : "—"}
                              </td>
                              <td>
                                <StatusChip status={systemEvidence.data ? "valid" : "warning"} />
                              </td>
                            </tr>
                            <tr>
                              <td>Time to Biology Limit</td>
                              <td className="wb-num">
                                {asNumber(tpsEvidence.data?.time_to_biology_limit_s) === null
                                  ? "No crossing"
                                  : `${(tpsEvidence.data?.time_to_biology_limit_s ?? 0).toFixed(1)} s`}
                              </td>
                              <td>
                                <StatusChip
                                  status={
                                    asNumber(tpsEvidence.data?.time_to_biology_limit_s) === null
                                      ? "valid"
                                      : "warning"
                                  }
                                />
                              </td>
                            </tr>
                            <tr>
                              <td>Thermal Rise (Surface / Backface)</td>
                              <td className="wb-num">
                                {asNumber(tpsEvidence.data?.surface_temperature_rise_k) === null
                                  ? "—"
                                  : `${(tpsEvidence.data?.surface_temperature_rise_k ?? 0).toFixed(1)} K / ${
                                      asNumber(tpsEvidence.data?.backface_temperature_rise_k) === null
                                        ? "—"
                                        : `${(tpsEvidence.data?.backface_temperature_rise_k ?? 0).toFixed(1)} K`
                                    }`}
                              </td>
                              <td>
                                <StatusChip status={tpsEvidence.data ? "valid" : "blocked"} />
                              </td>
                            </tr>
                            <tr>
                              <td>Surface Balance Residual / Iterations</td>
                              <td className="wb-code wb-code--wrap">
                                {asNumber(tpsEvidence.data?.max_surface_balance_residual_k) === null
                                  ? "—"
                                  : `${(tpsEvidence.data?.max_surface_balance_residual_k ?? 0).toFixed(2)} K`}
                                {" | "}
                                {tpsEvidence.data?.max_surface_balance_iterations == null
                                  ? "n/a"
                                  : `${tpsEvidence.data.max_surface_balance_iterations.toFixed(0)} iterations`}
                              </td>
                              <td>
                                <StatusChip
                                  status={
                                    tpsEvidence.data?.surface_balance_converged === true
                                      ? "valid"
                                      : tpsEvidence.data?.surface_balance_converged === false
                                        ? "warning"
                                        : "blocked"
                                  }
                                />
                              </td>
                            </tr>
                            <tr>
                              <td>Trajectory Driver</td>
                              <td className="wb-code">
                                {tpsEvidence.data?.selected_trajectory_driver ?? "—"}
                              </td>
                              <td>
                                <StatusChip status={tpsEvidence.data ? "valid" : "blocked"} />
                              </td>
                            </tr>
                            <tr>
                              <td>Model + Inputs</td>
                              <td className="wb-code wb-code--wrap">
                                {(tpsEvidence.data?.surface_boundary_model ?? "surface model unavailable") +
                                  (tpsEvidence.data?.missing_inputs && tpsEvidence.data.missing_inputs.length > 0
                                    ? ` | missing: ${tpsEvidence.data.missing_inputs.join(", ")}`
                                    : "")}
                              </td>
                              <td>
                                <StatusChip
                                  status={
                                    tpsEvidence.data?.missing_inputs &&
                                    tpsEvidence.data.missing_inputs.length > 0
                                      ? "warning"
                                      : "valid"
                                  }
                                />
                              </td>
                            </tr>
                          </tbody>
                        </table>
                        {tpsEvidence.data?.limitations && tpsEvidence.data.limitations.length > 0 ? (
                          <p className="wb-caption">
                            Active method limitations: {tpsEvidence.data.limitations.join(" | ")}
                          </p>
                        ) : null}
                      </>
                    ),
                  };
                }

                return {
                  id: tab.id,
                  label: tab.label,
                  content: (
                    <>
                      <p className="wb-caption">{tab.hint}</p>
                      {tpsEvidence.data ? (
                        <div className="wb-kpi-grid">
                          <article className="wb-kpi">
                            <p className="wb-kpi__label">Peak Heat Flux</p>
                            <p className="wb-num">
                              {asNumber(tpsEvidence.data.peak_heat_flux_w_m2) === null
                                ? "—"
                                : `${((tpsEvidence.data.peak_heat_flux_w_m2 ?? 0) / 1e6).toFixed(2)} MW/m²`}
                            </p>
                          </article>
                          <article className="wb-kpi">
                            <p className="wb-kpi__label">Total Heat Load</p>
                            <p className="wb-num">
                              {asNumber(tpsEvidence.data.total_heat_load_j_m2) === null
                                ? "—"
                                : `${((tpsEvidence.data.total_heat_load_j_m2 ?? 0) / 1e6).toFixed(2)} MJ/m²`}
                            </p>
                          </article>
                          <article className="wb-kpi">
                            <p className="wb-kpi__label">Reference Diameter</p>
                            <p className="wb-num">
                              {asNumber(tpsEvidence.data.reference_diameter_m) === null
                                ? "—"
                                : `${(tpsEvidence.data.reference_diameter_m ?? 0).toFixed(3)} m`}
                            </p>
                          </article>
                        </div>
                      ) : (
                        <p className="wb-caption">TPS forcing evidence not available for active scenario.</p>
                      )}
                      {entryProfilePlot.isLoading ? <ApiLoadingCard label="entry profile plot" /> : null}
                      {entryProfilePlot.error ? <ApiErrorCard message={entryProfilePlot.error} /> : null}
                      {entryProfilePlot.data ? (
                        <>
                          <div className="wb-inline-action">
                            <InspectButton
                              onClick={() =>
                                inspect({
                                  title: "Entry Profile",
                                  value: entryProfilePlot.data!.mode,
                                  method: "Entry corridor sizing trajectories from outputs/entry_corridor.json.",
                                  provenance: entryProfilePlot.data!.notes,
                                  actionToClose:
                                    "Confirm entry thermal/trajectory envelope supports selected TPS candidate.",
                                })
                              }
                            />
                          </div>
                          <PlotlyFigure
                            figure={entryProfilePlot.data.figure}
                            height={440}
                            showModeBar
                          />
                          {entryCorridorInterpretationNote ? (
                            <p className="wb-caption">{entryCorridorInterpretationNote}</p>
                          ) : null}
                        </>
                      ) : (
                        <ApiErrorCard message="Entry profile evidence is unavailable for the selected scenario." />
                      )}
                    </>
                  ),
                };
              })}
            />
          </PrimaryEvidenceRegion>

          <SupportingEvidenceGrid
            left={(
              <EvidenceCard
                title="Supporting Evidence: Entry Closure Matrix"
                subtitle="Compact closure signals for inherited chain, forcing, and material response"
              >
                <table className="wb-table">
                  <thead>
                    <tr>
                      <th>CLOSURE CHECK</th>
                      <th>EVIDENCE</th>
                      <th>STATE</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>Mission Closure inheritance</td>
                      <td className="wb-code wb-code--wrap">
                        {closureEvidence.data?.selected_concept ?? "—"} |{" "}
                        {closureEvidence.data?.orbit_access.launch_vehicle ?? "—"}
                      </td>
                      <td>
                        <StatusChip status={closureEvidence.data ? "valid" : "blocked"} />
                      </td>
                    </tr>
                    <tr>
                      <td>Entry forcing profile</td>
                      <td>{entryProfilePlot.data ? `mode: ${entryProfilePlot.data.mode}` : "No profile evidence"}</td>
                      <td>
                        <StatusChip status={entryProfilePlot.data ? "warning" : "blocked"} />
                      </td>
                    </tr>
                    <tr>
                      <td>Visibility/Safety handoff</td>
                      <td className="wb-code wb-code--wrap">
                        vis={closureEvidence.data?.visibility_handoff_result_id ?? "—"} | saf=
                        {closureEvidence.data?.safety_handoff_result_id ?? "—"}
                      </td>
                      <td>
                        <StatusChip
                          status={
                            closureEvidence.data?.visibility_handoff_result_id &&
                            closureEvidence.data?.safety_handoff_result_id
                              ? "valid"
                              : "warning"
                          }
                        />
                      </td>
                    </tr>
                    <tr>
                      <td>Material shortlist readiness</td>
                      <td className="wb-num">
                        {tpsEvidence.data
                          ? `${tpsEvidence.data.candidates.filter((row) => row.state === "evidence").length}/${tpsEvidence.data.candidates.length} evidence-backed`
                          : "No TPS candidate evidence"}
                      </td>
                      <td>
                        <StatusChip
                          status={
                            !tpsEvidence.data
                              ? "blocked"
                              : tpsEvidence.data.candidates.every((row) => row.state === "evidence")
                                ? "valid"
                                : "warning"
                          }
                        />
                      </td>
                    </tr>
                  </tbody>
                </table>
              </EvidenceCard>
            )}
            right={(
              <EvidenceCard
                title="Supporting Evidence: TPS Candidate Snapshot"
                subtitle="Selected material and current shortlist posture"
              >
                {tpsEvidence.isLoading ? <ApiLoadingCard label="entry TPS evidence" /> : null}
                {tpsEvidence.error ? <ApiErrorCard message={tpsEvidence.error} /> : null}
                {tpsEvidence.data ? (
                  <table className="wb-table">
                    <thead>
                      <tr>
                        <th>MATERIAL</th>
                        <th>THICKNESS</th>
                        <th>MASS</th>
                        <th>STATE</th>
                      </tr>
                    </thead>
                    <tbody>
                      {tpsEvidence.data.candidates.map((row) => (
                        <tr key={`snapshot-${row.material}`}>
                          <td>{row.material}</td>
                          <td className="wb-num">
                            {row.recommended_thickness_mm === null
                              ? "—"
                              : `${row.recommended_thickness_mm.toFixed(2)} mm`}
                          </td>
                          <td className="wb-num">
                            {row.estimated_mass_kg === null
                              ? "—"
                              : `${row.estimated_mass_kg.toFixed(3)} kg`}
                          </td>
                          <td>
                            <StatusChip
                              status={
                                row.state === "evidence"
                                  ? "valid"
                                  : row.state === "blocked"
                                    ? "blocked"
                                    : "warning"
                              }
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : null}
              </EvidenceCard>
            )}
          />

          <ClosureActionsPanel
            title="Entry Open Items"
            subtitle="Closure actions to carry entry evidence into safety and system decisions"
          >
            <OpenItemsList
              title="Entry Open Actions"
              items={entryActionOpenItems(closureEvidence.data ?? null, tpsEvidence.data ?? null)}
            />
          </ClosureActionsPanel>
        </>
      ) : null}
    </section>
  );
}
