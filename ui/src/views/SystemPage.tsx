import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type {
  AnalysisStatus,
  ConopsPhaseRow,
  ConopsV2Response,
  MissionBurnExecutionEvidenceResponse,
  PowerModeRow,
  SystemPhysicalEvidenceV2Response,
} from "../api/contracts";
import { platformApiClient } from "../api/client";
import type { AnswerStripItem } from "../components/AnswerStrip";
import { AnswerStrip } from "../components/AnswerStrip";
import { EvidenceCard } from "../components/EvidenceCard";
import { InspectButton } from "../components/InspectButton";
import type { OpenItem } from "../components/OpenItemsList";
import { OpenItemsList } from "../components/OpenItemsList";
import { RawEvidenceDrawer } from "../components/RawEvidenceDrawer";
import { ResultRecordCard } from "../components/ResultRecordCard";
import { StatusChip } from "../components/StatusChip";
import type { UqMode } from "../components/UqModeFilter";
import { UqModeFilter } from "../components/UqModeFilter";
import { ConopsPhaseStrip } from "../components/conops/ConopsPhaseStrip";
import { ConopsPhaseAuthority } from "../components/conops/ConopsPhaseAuthority";
import { ConopsTimeline } from "../components/conops/ConopsTimeline";
import {
  ClosureActionsPanel,
  DecisionHeader,
  DriverStrip,
  PrimaryEvidenceRegion,
  SupportingEvidenceGrid,
} from "../components/workflow/WorkflowPrimitives";
import { ApiErrorCard, ApiLoadingCard } from "../components/StateCards";
import { useApiResource } from "../hooks/useApiResource";
import { useWorkspaceContext } from "../shell/workspaceContext";
import { isConopsCockpitEnabled } from "../config/featureFlags";

type SystemPageView = "all" | "physical-closure" | "functional-logical";

function uqModeToApiMode(
  mode: UqMode,
): "nominal" | "range" | "distribution" | "sensitivity" {
  if (mode === "Nominal") return "nominal";
  if (mode === "Range") return "range";
  if (mode === "Sensitivity") return "sensitivity";
  return "distribution";
}

function asNumber(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return value;
}

function round(value: number | null, digits = 2): string {
  if (value === null) return "—";
  return value.toFixed(digits);
}

function formatSigned(value: number | null, digits = 2): string {
  if (value === null) return "—";
  const abs = Math.abs(value).toFixed(digits);
  return `${value >= 0 ? "+" : "-"}${abs}`;
}

function formatMass(value: number | null): string {
  if (value === null) return "—";
  return `${value.toFixed(2)} kg`;
}

function finiteBurnAllocationRows(
  evidence: MissionBurnExecutionEvidenceResponse,
): Array<{ label: string; value: string; basis: string }> {
  return [
    {
      label: "Physical execution allocation",
      value: `${evidence.commanded_delta_v_m_s.toFixed(1)} m/s`,
      basis: "Propagated finite-burn command",
    },
    {
      label: "Delta-v error cases",
      value: evidence.delta_v_error_cases_m_s
        .map((value) => `${formatSigned(value, 1)} m/s`)
        .join(" · "),
      basis: "Declared deterministic error cases",
    },
    {
      label: "Physical duration cases",
      value: evidence.burn_duration_fraction_cases
        .map((value) => `${(100 * value).toFixed(0)}%`)
        .join(" · "),
      basis: "Includes declared early-termination cases",
    },
    {
      label: "Named execution cases",
      value: evidence.execution_cases.map((item) => item.case_id).join(" · "),
      basis: "Performance, alignment, ignition, impulse and navigation-state terms",
    },
    {
      label: "Programme contingency",
      value: `${evidence.programme_contingency_delta_v_m_s.toFixed(1)} m/s`,
      basis: "Visible reserve; excluded from propagation",
    },
    {
      label: "Corridor access (executable cases)",
      value: `${evidence.reachable_opportunity_count}/${evidence.corridor_eligible_opportunity_count} reachable`,
      basis: "Excludes declared physical, numerical and early-termination outcomes",
    },
    {
      label: "Terminal cases",
      value: `${evidence.physical_terminal_opportunity_count} physical · ${evidence.numerical_failure_opportunity_count} numerical`,
      basis: `${evidence.attempted_candidate_count} total declared cases retained`,
    },
  ];
}

function pbsMassAuthority(payload: SystemPhysicalEvidenceV2Response) {
  const massValues = (payload.mass_budget?.values ?? {}) as Record<string, unknown>;
  const rootRow = payload.pbs_rows.find((row) => row.pbs_code === "1.0");
  const payloadRow = payload.pbs_rows.find((row) => row.pbs_code === "10.2");
  const rootMass = rootRow?.mass_kg ?? null;
  const payloadMass = payloadRow?.mass_kg ?? null;
  const vehicleMass = rootMass !== null && payloadMass !== null ? rootMass - payloadMass : null;
  const vehicleLimit = asNumber(massValues.vehicle_mass_limit_kg);
  const payloadLimit = asNumber(massValues.payload_mass_allocation_kg);
  const totalLimit = asNumber(massValues.total_mass_limit_kg) ?? asNumber(massValues.entry_mass_kg);

  return {
    hasHierarchicalRoot: rootRow !== undefined,
    rootMass,
    payloadMass,
    vehicleMass,
    vehicleLimit,
    payloadLimit,
    totalLimit,
    vehicleMargin:
      vehicleLimit !== null && vehicleMass !== null ? vehicleLimit - vehicleMass : null,
    payloadMargin:
      payloadLimit !== null && payloadMass !== null ? payloadLimit - payloadMass : null,
    totalMargin: totalLimit !== null && rootMass !== null ? totalLimit - rootMass : null,
  };
}

function thermalFidelityLabel(method: string | null | undefined): string {
  if (method === "analytic_orbital_flux") return "analytic orbital flux";
  return "asserted profile";
}

function thermalMarginFromValues(
  values: Record<string, unknown> | null | undefined,
  side: "hot" | "cold",
): number | null {
  if (!values) return null;
  if (side === "hot") {
    const direct = asNumber(values.science_margin_hot_K);
    if (direct !== null) return direct;
    return asNumber(values.thermal_margin_hot_K);
  }
  const direct = asNumber(values.science_margin_cold_K);
  if (direct !== null) return direct;
  return asNumber(values.thermal_margin_cold_K);
}

function closureStateToAnalysis(status: string | null | undefined): AnalysisStatus {
  if (status === "CLOSED") return "valid";
  if (status === "INFEASIBLE") return "failed";
  if (status === "OPEN") return "warning";
  return "not_run";
}

function physicalAnswerStripItems(payload: SystemPhysicalEvidenceV2Response): AnswerStripItem[] {
  const pbsMass = pbsMassAuthority(payload);
  const legacyMassMargin = asNumber(payload.mass_budget?.values?.mass_margin_kg);
  const massMargin = pbsMass.hasHierarchicalRoot ? pbsMass.totalMargin : legacyMassMargin;
  const pbsOpen = payload.pbs_rows.filter((row) => row.procurement_state === "open").length;
  const deorbitValues = (payload.deorbit_disposal?.values ?? {}) as Record<string, unknown>;
  const requiredPropellant = asNumber(deorbitValues.propellant_mass_kg);
  const availablePropellant = asNumber(deorbitValues.propulsion_max_prop_kg);
  const propellantMargin = asNumber(deorbitValues.propulsion_propellant_margin_kg);
  const selectedPropulsionKey =
    typeof deorbitValues.selected_propulsion_system_key === "string"
      ? deorbitValues.selected_propulsion_system_key
      : null;
  const firingPower = asNumber(deorbitValues.propulsion_burn_power_W);
  const firingPowerOpen = (payload.deorbit_disposal?.warnings ?? []).some((warning) =>
    warning.toLowerCase().includes("firing power"),
  );
  const deorbitItems: AnswerStripItem[] = [
    {
      key: "deorbit-propellant",
      label: "Required De-orbit Propellant",
      value: formatMass(requiredPropellant),
      detail:
        availablePropellant === null
          ? "propellant capacity is not declared"
          : `${formatMass(availablePropellant)} available · ${
              propellantMargin === null ? "margin OPEN" : `${formatSigned(propellantMargin, 2)} kg margin`
            }`,
      status:
        propellantMargin !== null
          ? statusFromMargin(propellantMargin, "warning")
          : requiredPropellant === 0
            ? "valid"
            : "warning",
    },
  ];
  if (selectedPropulsionKey !== null) {
    deorbitItems.push({
      key: "deorbit-eps",
      label: "De-orbit EPS Closure",
      value: firingPowerOpen || firingPower === null || firingPower <= 0 ? "OPEN" : `${firingPower.toFixed(0)} W`,
      detail:
        firingPowerOpen || firingPower === null || firingPower <= 0
          ? "selected propulsion firing power is not publicly sourced"
          : "selected propulsion firing load is included in the ConOps peak-power mode",
      status: firingPowerOpen || firingPower === null || firingPower <= 0 ? "warning" : "valid",
    });
  }
  return [
    {
      key: "pbs",
      label: "PBS Mapping",
      value: `${payload.pbs_rows.length} items`,
      detail: `${pbsOpen} physical source-evidence records still open`,
      status: pbsOpen > 0 ? "warning" : "valid",
    },
    {
      key: "mass",
      label: pbsMass.hasHierarchicalRoot ? "PBS Total Mass Margin" : "Mass Margin",
      value:
        pbsMass.hasHierarchicalRoot && massMargin === null
          ? "OPEN"
          : `${formatSigned(massMargin, 2)} kg`,
      detail: pbsMass.hasHierarchicalRoot
        ? pbsMass.rootMass === null || pbsMass.totalLimit === null
          ? "PBS 1.0 root or total allocation is incomplete"
          : `PBS 1.0 ${formatMass(pbsMass.rootMass)} against ${formatMass(pbsMass.totalLimit)} total allocation`
        : `closed dry vs entry envelope (UQ x${(payload.uq_margin_factor ?? 1).toFixed(2)})`,
      status: pbsMass.hasHierarchicalRoot
        ? statusFromMargin(massMargin, "warning")
        : payload.mass_budget?.status,
    },
    ...deorbitItems,
  ];
}

type ConstraintRow = {
  key: string;
  driver: string;
  current: string;
  target: string;
  margin: string;
  status: AnalysisStatus;
};

type MassClosureRow = {
  key: string;
  closureItem: string;
  derivation: string;
  derivedMass: string;
  allocation: string;
  margin: string;
  evidence: string;
  status: AnalysisStatus;
};

function statusFromMargin(value: number | null, fallback: AnalysisStatus): AnalysisStatus {
  if (value === null) return fallback;
  return value >= 0 ? "valid" : "failed";
}

function conopsPhase(
  payload: ConopsV2Response | null | undefined,
  phaseId: string,
): ConopsPhaseRow | undefined {
  return payload?.phases.find((phase) => phase.phase_id === phaseId);
}

function pbsMassClosureRows(payload: SystemPhysicalEvidenceV2Response): MassClosureRow[] {
  const {
    rootMass,
    payloadMass,
    vehicleMass,
    vehicleLimit,
    payloadLimit,
    totalLimit,
    vehicleMargin,
    payloadMargin,
    totalMargin,
  } = pbsMassAuthority(payload);

  return [
    {
      key: "vehicle-mass",
      closureItem: "Vehicle mass",
      derivation: "PBS 1.0 − PBS 10.2 payload",
      derivedMass: formatMass(vehicleMass),
      allocation: vehicleLimit === null ? "not declared" : `<= ${formatMass(vehicleLimit)}`,
      margin: vehicleMargin === null ? "—" : `${formatSigned(vehicleMargin)} kg`,
      evidence: "PBS roll-up",
      status: statusFromMargin(vehicleMargin, payload.mass_budget?.status ?? "not_run"),
    },
    {
      key: "payload-mass",
      closureItem: "Payload mass",
      derivation: "PBS 10.2 payload leaf",
      derivedMass: formatMass(payloadMass),
      allocation: payloadLimit === null ? "not declared" : `<= ${formatMass(payloadLimit)}`,
      margin: payloadMargin === null ? "—" : `${formatSigned(payloadMargin)} kg`,
      evidence: "PBS leaf allocation",
      status: statusFromMargin(payloadMargin, payload.mass_budget?.status ?? "not_run"),
    },
    {
      key: "total-mass",
      closureItem: "Total mass incl. payload",
      derivation: "PBS 1.0 root roll-up",
      derivedMass: formatMass(rootMass),
      allocation: totalLimit === null ? "not declared" : `<= ${formatMass(totalLimit)}`,
      margin: totalMargin === null ? "—" : `${formatSigned(totalMargin)} kg`,
      evidence: "PBS root roll-up",
      status: statusFromMargin(totalMargin, payload.mass_budget?.status ?? "not_run"),
    },
  ];
}

type PhasePowerRow = {
  key: string;
  subsystem: string;
  averageW: number | null;
  peakW: number | null;
  basis: string;
  isTotal?: boolean;
};

function numericSum(values: Array<number | null | undefined>): number | null {
  const numbers = values.filter((value): value is number => value !== null && value !== undefined);
  return numbers.length > 0 ? numbers.reduce((sum, value) => sum + value, 0) : null;
}

function resolvePhasePowerMode(
  phase: ConopsPhaseRow,
  modes: PowerModeRow[],
): PowerModeRow | undefined {
  const declared = modes.find((row) => row.mode_id === phase.power_mode_id);
  if (declared) return declared;
  const candidates =
    phase.phase_id === "deorbit"
      ? ["deorbit_propulsion", "safe"]
      : phase.phase_id === "downlink_maintenance"
        ? ["comms_pass", "nominal_science"]
        : ["orbit", "payload_commissioning", "host_commissioning"].includes(phase.phase_id) ||
            ["commissioning", "operations"].includes(phase.phase_type ?? "")
          ? ["nominal_science", "commissioning"]
          : ["safe"];
  return candidates.map((candidate) => modes.find((row) => row.mode_id === candidate)).find(Boolean);
}

function phasePowerRows(
  phase: ConopsPhaseRow,
  mode: PowerModeRow | undefined,
): PhasePowerRow[] {
  const averageComponents: Array<[string, string, number | null | undefined]> = [
    ["bus", "Bus / avionics", mode?.bus_w],
    ["comms", "Communications", mode?.comms_w],
    ["adcs", "ADCS / GNC", mode?.adcs_w],
    ["thermal", "Thermal control", mode?.heater_w],
    ["payload", "Payload", mode?.payload_w],
    ["propulsion", "Propulsion", mode?.propulsion_w],
  ];
  const peakComponents = mode?.peak_components_w ?? {};
  const averageComponentTotal = numericSum(averageComponents.map(([, , value]) => value));
  const declaredAverageTotal =
    mode?.average_w ?? mode?.total_w ?? phase.power_average_w ?? averageComponentTotal;
  const declaredPeakTotal = mode?.peak_w ?? phase.power_peak_w ?? mode?.total_w ?? null;
  const peakScale =
    declaredAverageTotal !== null && declaredAverageTotal > 0 && declaredPeakTotal !== null
      ? declaredPeakTotal / declaredAverageTotal
      : null;
  const componentRows: PhasePowerRow[] = averageComponents
    .map(([key, label, averageW]) => {
      const explicitPeak = asNumber(peakComponents[key]);
      const derivedPeak =
        explicitPeak ??
        (averageW !== null && averageW !== undefined && peakScale !== null
          ? averageW * peakScale
          : null);
      return {
        key,
        subsystem: label,
        averageW: averageW ?? null,
        peakW: derivedPeak,
        basis:
          explicitPeak !== null
            ? "Declared mode average and peak allocations"
            : derivedPeak !== null
              ? `Average allocation × ${peakScale?.toFixed(3)} mode peak factor`
              : "Mode subsystem allocation",
      };
    })
    .filter((row) => row.averageW !== null || row.peakW !== null);
  const hasUnsourcedPropulsionLoad = Boolean(
    mode?.concern?.toLowerCase().includes("propulsion") &&
      mode.concern.toLowerCase().includes("unsourced"),
  );
  if (hasUnsourcedPropulsionLoad && !componentRows.some((row) => row.key === "propulsion")) {
    componentRows.push({
      key: "propulsion",
      subsystem: "Propulsion",
      averageW: null,
      peakW: null,
      basis: mode?.concern ?? "Propulsion firing load is unsourced",
    });
  }
  const componentAverage = numericSum(componentRows.map((row) => row.averageW));
  const componentPeak = numericSum(componentRows.map((row) => row.peakW));
  const totalAverage = hasUnsourcedPropulsionLoad
    ? null
    : declaredAverageTotal ?? componentAverage;
  const totalPeak = hasUnsourcedPropulsionLoad
    ? null
    : declaredPeakTotal ?? componentPeak;

  return [
    ...componentRows,
    {
      key: "total",
      subsystem: "Mode total",
      averageW: totalAverage,
      peakW: totalPeak,
      basis: `${mode?.basis ?? "Power-mode total"} · ${mode?.source ?? phase.source}`,
      isTotal: true,
    },
  ];
}

function formatPhaseDuration(phase: ConopsPhaseRow): string {
  if (phase.duration_lower_days !== null && phase.duration_upper_days !== null) {
    const lowerYears = phase.duration_lower_days / 365.25;
    const upperYears = phase.duration_upper_days / 365.25;
    return `${lowerYears.toFixed(2)}–${upperYears.toFixed(2)} yr`;
  }
  if (phase.duration_days === null) return "OPEN";
  if (phase.duration_days >= 1) return `${phase.duration_days.toFixed(1)} d`;
  const hours = phase.duration_days * 24;
  if (hours >= 1) return `${hours.toFixed(1)} h`;
  return `${(hours * 60).toFixed(0)} min`;
}

function isExternalLaunchPhase(phaseId: string): boolean {
  return new Set(["integration", "payload_hold", "launch_campaign", "launch", "separation"]).has(
    phaseId,
  );
}

type LinkDerivationRow = {
  key: string;
  result: string;
  value: string;
  derivation: string;
  inputs: string;
  evidence: string;
  status: AnalysisStatus;
};

function linkDerivationRows(
  payload: SystemPhysicalEvidenceV2Response,
  conops: ConopsV2Response | null | undefined,
): LinkDerivationRow[] {
  const link = (payload.comms_link_margin?.values ?? {}) as Record<string, unknown>;
  const science = (payload.science_return_result?.values ?? {}) as Record<string, unknown>;
  const downlinkPhase = conops?.phases.find((phase) => phase.recurring_activity)
    ?? conopsPhase(conops, "orbit");
  const txPower = asNumber(link.tx_power_W);
  const txGain = asNumber(link.tx_gain_dBi);
  const eirp = asNumber(link.eirp_dBW);
  const frequency = asNumber(link.frequency_MHz);
  const range = asNumber(link.range_km);
  const fspl = asNumber(link.free_space_path_loss_dB);
  const gt = asNumber(link.gt_dB_K);
  const rate = asNumber(link.data_rate_kbps);
  const achievedEbN0 = asNumber(link.achieved_eb_n0_dB);
  const requiredEbN0 = asNumber(link.required_eb_n0_dB);
  const implementationMargin = asNumber(link.implementation_margin_dB);
  const linkMargin = asNumber(link.margin_dB);
  const contacts = asNumber(science.contact_windows_per_day);
  const contactDuration = asNumber(science.contact_duration_min);
  const missionDays = asNumber(science.mission_duration_days);
  const dataMargin = downlinkPhase?.data_margin_mb ?? null;
  return [
    {
      key: "eirp",
      result: "Spacecraft EIRP",
      value: eirp === null ? "—" : `${eirp.toFixed(2)} dBW`,
      derivation: "10·log10(transmitter power) + antenna gain",
      inputs: `${round(txPower, 2)} W; ${round(txGain, 2)} dBi`,
      evidence: "system.comms_link_margin",
      status: eirp === null ? "not_run" : "valid",
    },
    {
      key: "fspl",
      result: "Free-space path loss",
      value: fspl === null ? "—" : `${fspl.toFixed(2)} dB`,
      derivation: "20·log10(4π·range·frequency / c)",
      inputs: `${round(range, 1)} km; ${round(frequency, 1)} MHz`,
      evidence: "analyses.comms.comms.link_margin",
      status: fspl === null ? "not_run" : "valid",
    },
    {
      key: "link-margin",
      result: "RF link margin",
      value: linkMargin === null ? "—" : `${formatSigned(linkMargin, 2)} dB`,
      derivation: "achieved Eb/N0 − required Eb/N0 − implementation margin",
      inputs: `${round(achievedEbN0, 2)} dB; required ${round(requiredEbN0, 1)} dB; implementation ${round(implementationMargin, 1)} dB; G/T ${round(gt, 2)} dB/K; ${round(rate, 0)} kbps`,
      evidence: "system.comms_link_margin",
      status: statusFromMargin(linkMargin, payload.comms_link_margin?.status ?? "not_run"),
    },
    {
      key: "contact-capacity",
      result: "Mission downlink capacity",
      value: downlinkPhase?.downlink_capacity_mb === null || downlinkPhase?.downlink_capacity_mb === undefined
        ? "—"
        : `${downlinkPhase.downlink_capacity_mb.toFixed(1)} MB`,
      derivation: "rate(kbps) × contacts/day × duration(s) × mission days ÷ 8000",
      inputs: `${round(rate, 0)} kbps; ${round(contacts, 1)} contacts/day; ${round(contactDuration, 1)} min; ${round(missionDays, 0)} days`,
      evidence: "system.science_return + mission.visibility_contact_windows",
      status: downlinkPhase?.downlink_capacity_mb === null || downlinkPhase?.downlink_capacity_mb === undefined ? "not_run" : "valid",
    },
    {
      key: "data-margin",
      result: "Mission data margin",
      value: dataMargin === null ? "—" : `${formatSigned(dataMargin, 1)} MB`,
      derivation: "mission downlink capacity − generated mission data",
      inputs: `generated ${downlinkPhase?.data_generated_mb?.toFixed(1) ?? "—"} MB`,
      evidence: "system.science_return",
      status: statusFromMargin(dataMargin, payload.science_return_result?.status ?? "not_run"),
    },
  ];
}

function constraintRows(payload: SystemPhysicalEvidenceV2Response): ConstraintRow[] {
  const pbsMass = pbsMassAuthority(payload);
  const rows: ConstraintRow[] = [
    pbsMass.hasHierarchicalRoot
      ? {
          key: "mass",
          driver: "PBS Total Mass Envelope",
          current: formatMass(pbsMass.rootMass),
          target: pbsMass.totalLimit === null ? "not declared" : `<= ${formatMass(pbsMass.totalLimit)}`,
          margin: pbsMass.totalMargin === null ? "OPEN" : `${formatSigned(pbsMass.totalMargin, 2)} kg`,
          status: statusFromMargin(pbsMass.totalMargin, "warning"),
        }
      : {
          key: "mass",
          driver: "Mass Envelope",
          current: `${round(asNumber(payload.mass_budget?.values?.closed_dry_mass_kg), 2)} kg`,
          target: `<= ${round(asNumber(payload.mass_budget?.values?.entry_mass_kg), 2)} kg`,
          margin: `${formatSigned(asNumber(payload.mass_budget?.values?.mass_margin_kg), 2)} kg`,
          status: payload.mass_budget?.status ?? "not_run",
        },
    {
      key: "power",
      driver: "Power Closure",
      current: `${round(asNumber(payload.power_budget?.values?.average_power_W), 1)} W`,
      target: "margin >= 0%",
      margin: `${round((asNumber(payload.power_budget?.values?.power_margin_fraction) ?? 0) * 100, 1)}%`,
      status: payload.power_budget?.status ?? "not_run",
    },
    {
      key: "pointing",
      driver: "Pointing Budget",
      current: `${round(asNumber(payload.pointing_budget?.values?.pointing_accuracy_deg), 3)} deg`,
      target: `<= ${round(asNumber(payload.pointing_budget?.values?.pointing_requirement_deg), 2)} deg`,
      margin: `${round(asNumber(payload.pointing_budget?.values?.margin_deg), 3)} deg`,
      status: payload.pointing_budget?.status ?? "not_run",
    },
    {
      key: "comms",
      driver: "Comms Link",
      current: `${round(asNumber(payload.comms_link_margin?.values?.margin_dB), 2)} dB`,
      target: ">= 0 dB",
      margin: `${round(asNumber(payload.comms_link_margin?.values?.margin_dB), 2)} dB`,
      status: payload.comms_link_margin?.status ?? "not_run",
    },
  ];
  const thermalValues = (payload.payload_thermal_control?.values ??
    null) as Record<string, unknown> | null;
  const thermalHotMarginK = thermalMarginFromValues(thermalValues, "hot");
  const thermalColdMarginK = thermalMarginFromValues(thermalValues, "cold");
  if (thermalHotMarginK !== null) {
    rows.push({
      key: "thermal-hot",
      driver: "Thermal Hot Margin",
      current: `${round(thermalHotMarginK, 2)} K`,
      target: ">= 0 K",
      margin: `${formatSigned(thermalHotMarginK, 2)} K`,
      status: thermalHotMarginK >= 0 ? "valid" : "failed",
    });
  }
  if (thermalColdMarginK !== null) {
    rows.push({
      key: "thermal-cold",
      driver: "Thermal Cold Margin",
      current: `${round(thermalColdMarginK, 2)} K`,
      target: ">= 0 K",
      margin: `${formatSigned(thermalColdMarginK, 2)} K`,
      status: thermalColdMarginK >= 0 ? "valid" : "failed",
    });
  }
  return rows;
}

function openItems(payload: SystemPhysicalEvidenceV2Response): OpenItem[] {
  if (payload.open_actions.length === 0) {
    return [];
  }
  return payload.open_actions.map((text, index) => ({
    key: `system-open-${index}`,
    text,
    owner: "System lead",
    dueDate: "Before system closure review",
    gate: "System closure",
    evidence: "system physical board",
    status: "warning",
  }));
}

function isUnresolvedStatus(status: AnalysisStatus | null | undefined): boolean {
  if (!status) return false;
  return (
    status === "warning" ||
    status === "failed" ||
    status === "blocked" ||
    status === "not_run" ||
    status === "unsupported"
  );
}

function functionalDriverStripItems(conops: ConopsV2Response | null): AnswerStripItem[] {
  const phases = conops?.phases ?? [];
  const starts = phases.map((phase) => phase.start_day).filter((value): value is number => value !== null);
  const ends = phases.map((phase) => phase.end_day).filter((value): value is number => value !== null);
  const missionSpan = starts.length > 0 && ends.length > 0 ? Math.max(...ends) - Math.min(...starts) : null;
  const interfaces = conops?.interface_rows ?? [];
  const openInterfaces = interfaces.filter((row) => isUnresolvedStatus(row.state)).length;
  return [
    {
      key: "mission-span",
      label: "Mission Span",
      value: missionSpan === null ? "OPEN" : `${missionSpan.toFixed(1)} d`,
      detail: "elapsed ConOps timeline from declared phase bounds",
      status: missionSpan === null ? "warning" : "valid",
    },
    {
      key: "phase-count",
      label: "Mission Phases",
      value: `${phases.length}`,
      detail: "select a phase below for its engineering derivation",
      status: phases.length > 0 ? "valid" : "blocked",
    },
    {
      key: "interface-closure",
      label: "Open Interfaces",
      value: `${openInterfaces}`,
      detail: `${interfaces.length} phase-linked interface checks`,
      status: openInterfaces > 0 ? "warning" : interfaces.length > 0 ? "valid" : "not_run",
    },
  ];
}

function heading(view: SystemPageView): { section: string; title: string } {
  if (view === "physical-closure") return { section: "System", title: "Physical Closure" };
  if (view === "functional-logical") return { section: "System", title: "Functional / Logical" };
  return { section: "System", title: "Physical System Closure" };
}

export default function SystemPage({
  view = "all",
}: {
  view?: SystemPageView;
}): JSX.Element {
  const conopsCockpitEnabled = isConopsCockpitEnabled();
  const workspace = useWorkspaceContext();
  const inspect = workspace.setInspectorItem;
  const showPhysical = view === "all" || view === "physical-closure";
  const showFunctional = view === "all" || view === "functional-logical";
  const [systemUqMode, setSystemUqMode] = useState<UqMode>(workspace.uqMode);
  const uqApiMode = uqModeToApiMode(systemUqMode);
  const cacheScope = `${workspace.scenario}|${systemUqMode}|${workspace.refreshToken}`;
  const workflow = useApiResource(
    () =>
      platformApiClient.getSystemPhysicalEvidence(
        workspace.scenario || undefined,
        uqApiMode,
      ),
    [workspace.scenario, uqApiMode, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `system-physical-evidence:${cacheScope}`,
    },
  );
  const conops = useApiResource(
    () =>
      platformApiClient.getConops(
        workspace.scenario || undefined,
        workspace.launchVehicle || undefined,
        workspace.hostPlatformKey || undefined,
        uqApiMode,
      ),
    [
      workspace.scenario,
      workspace.launchVehicle,
      workspace.hostPlatformKey,
      uqApiMode,
      workspace.refreshToken,
    ],
    {
      keepPreviousData: true,
      cacheKey: `system-conops:${workspace.scenario}|${workspace.launchVehicle}|${workspace.hostPlatformKey}|${uqApiMode}|${workspace.refreshToken}`,
    },
  );
  const burnExecution = useApiResource(
    async () => {
      if (!showPhysical) return null;
      try {
        return await platformApiClient.getMissionBurnExecution();
      } catch {
        return null;
      }
    },
    [showPhysical, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `system-burn-execution:${cacheScope}`,
    },
  );
  const burnExecutionRecord = useApiResource(
    () =>
      showPhysical && burnExecution.data
        ? platformApiClient.getResultById(burnExecution.data.result_id)
        : Promise.resolve(null),
    [showPhysical, burnExecution.data?.result_id, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `system-burn-execution-record:${cacheScope}`,
    },
  );
  const [selectedConopsPhaseId, setSelectedConopsPhaseId] = useState<string>("all");
  const label = heading(view);
  const constraints = workflow.data ? constraintRows(workflow.data) : [];
  const massClosureRows = workflow.data ? pbsMassClosureRows(workflow.data) : [];
  const returnMassFractionValues = (workflow.data?.return_vehicle_mass_fraction?.values ?? {}) as Record<string, unknown>;
  const returnSubsystemValues = (workflow.data?.return_vehicle_subsystem_survivability?.values ?? {}) as Record<string, unknown>;
  const requiredReturnSubsystems = Array.isArray(returnSubsystemValues.required_subsystems)
    ? returnSubsystemValues.required_subsystems.filter(
        (row): row is Record<string, unknown> => typeof row === "object" && row !== null,
      )
    : [];
  const powerModes = workflow.data?.power_modes ?? [];
  const systemOpenItems = workflow.data ? openItems(workflow.data) : [];
  const [selectedPbsId, setSelectedPbsId] = useState<string>("");
  useEffect(() => {
    if (!workflow.data) {
      setSelectedPbsId("");
      return;
    }
    if (
      workflow.data.pbs_rows.length > 0 &&
      !workflow.data.pbs_rows.some((row) => row.item_id === selectedPbsId)
    ) {
      setSelectedPbsId(workflow.data.pbs_rows[0].item_id);
    }
  }, [selectedPbsId, workflow.data]);
  useEffect(() => {
    if (!conops.data) {
      setSelectedConopsPhaseId("all");
      return;
    }
    if (
      selectedConopsPhaseId !== "all" &&
      !conops.data.phases.some((phase) => phase.phase_id === selectedConopsPhaseId)
    ) {
      setSelectedConopsPhaseId("all");
    }
  }, [conops.data, selectedConopsPhaseId]);
  const selectedPbs =
    workflow.data?.pbs_rows.find((row) => row.item_id === selectedPbsId) ??
    workflow.data?.pbs_rows[0] ??
    null;
  const selectedConopsPhase =
    conops.data?.phases.find((phase) => phase.phase_id === selectedConopsPhaseId) ?? null;
  const selectedPhaseTraces = selectedConopsPhase
    ? (conops.data?.trace_links ?? []).filter((row) => row.phase_id === selectedConopsPhase.phase_id)
    : [];
  const selectedPhaseInterfaces = selectedConopsPhase
    ? (conops.data?.interface_rows ?? []).filter((row) => row.phase_id === selectedConopsPhase.phase_id)
    : [];
  const selectedPowerMode = selectedConopsPhase
    ? resolvePhasePowerMode(selectedConopsPhase, powerModes)
    : undefined;
  const selectedPowerRows = selectedConopsPhase
    ? phasePowerRows(selectedConopsPhase, selectedPowerMode)
    : [];
  const selectedPhaseHasLink = Boolean(
    selectedConopsPhase &&
      (selectedConopsPhase.interface_focus.some((area) => ["link", "data", "comms"].includes(area)) ||
        ["orbit", "downlink_maintenance"].includes(selectedConopsPhase.phase_id)),
  );
  const isIntegratedVehicle = Boolean(
    workflow.data?.selected_scenario?.slug === "integrated_return_vehicle" ||
      (workflow.data?.deorbit_disposal?.values as Record<string, unknown> | undefined)
        ?.selected_propulsion_system_key,
  );
  const linkRows = workflow.data ? linkDerivationRows(workflow.data, conops.data) : [];
  const unresolvedConstraints = constraints.filter((row) => isUnresolvedStatus(row.status)).length;
  const unresolvedFunctionalRows = [
    ...(conops.data?.trace_links ?? []).map((row) => ({ status: row.status, label: row.function_label })),
    ...(conops.data?.interface_rows ?? []).map((row) => ({
      status: row.state,
      label: row.action_to_close ?? row.interface_area,
    })),
  ].filter((row) => isUnresolvedStatus(row.status));
  const physicalVerdict =
    unresolvedConstraints > 0 || systemOpenItems.length > 0 ? "OPEN" : "CLOSED";
  const functionalVerdict = unresolvedFunctionalRows.length > 0 ? "OPEN" : "CLOSED";
  const physicalConfidence =
    unresolvedConstraints > 1 || systemOpenItems.length > 2 ? "low" : unresolvedConstraints > 0 ? "medium" : "high";
  const functionalConfidence =
    !conops.data ? "low" : unresolvedFunctionalRows.length > 0 ? "medium" : "high";
  const physicalCriticalBlocker =
    systemOpenItems[0]?.text ?? constraints.find((row) => isUnresolvedStatus(row.status))?.driver ?? "No active blocker.";
  const functionalCriticalBlocker =
    unresolvedFunctionalRows[0]?.label ?? "No active phase resource or interface blocker.";
  const payloadThermalValues = (workflow.data?.payload_thermal_control?.values ?? null) as
    | Record<string, unknown>
    | null;
  const thermalClosure = workflow.data?.thermal_closure ?? null;

  return (
    <section className="wb-page">
      <header className="wb-page__header">
        <p className="wb-section-header">{label.section}</p>
      </header>

      {workflow.isLoading ? <ApiLoadingCard label="system physical closure workflow" /> : null}
      {workflow.error ? <ApiErrorCard message={workflow.error} /> : null}
      {conops.isLoading ? <ApiLoadingCard label="ConOps workflow" /> : null}
      {conops.error ? <ApiErrorCard message={conops.error} /> : null}
      {workflow.data ? (
        <>
          <UqModeFilter value={systemUqMode} onChange={setSystemUqMode} />
          {showPhysical ? (
            <>
              <DecisionHeader
                section="System"
                title="Physical Closure"
                question="Does the hierarchical product breakdown close against the vehicle, payload, and total mass allocations?"
                verdict={physicalVerdict}
                confidence={physicalConfidence}
                criticalBlocker={physicalCriticalBlocker}
              />

              <DriverStrip
                title="Driver Strip"
                subtitle={`Scenario: ${
                  workflow.data.selected_scenario
                    ? `${workflow.data.selected_scenario.slug} / ${workflow.data.selected_scenario.configuration}`
                    : workflow.data.selected_concept
                } | UQ: ${systemUqMode}`}
              >
                <AnswerStrip items={physicalAnswerStripItems(workflow.data)} />
              </DriverStrip>

              <PrimaryEvidenceRegion
                title="PRIMARY EVIDENCE: PBS + PHYSICAL CLOSURE BOARD"
                subtitle="Hierarchical product breakdown with mass roll-up derived from its leaf allocations"
              >
                <div className="wb-physical-closure-board">
                  <div>
                    <p className="wb-chart__title">Product Breakdown Structure — Flight-System Hierarchy</p>
                    <p className="wb-caption">
                      Roll-up rows are derived from their children. Leaf rows carry the selected propulsion,
                      payload, and Phase-A allocation bases.
                    </p>
                    <div className="wb-table-wrap">
                    <table className="wb-table wb-table--dense wb-pbs-table">
                      <colgroup>
                        <col className="wb-pbs-table__item" />
                        <col className="wb-pbs-table__mass" />
                        <col className="wb-pbs-table__basis" />
                        <col className="wb-pbs-table__source" />
                        <col className="wb-pbs-table__inspect" />
                      </colgroup>
                      <thead>
                        <tr>
                          <th>PBS / ITEM</th>
                          <th>MASS</th>
                          <th>ALLOCATION BASIS</th>
                          <th>SOURCE / STATE</th>
                          <th>INSPECT</th>
                        </tr>
                      </thead>
                      <tbody>
                        {workflow.data.pbs_rows.map((row) => (
                          <tr
                            key={row.item_id}
                            className={[
                              row.item_id === selectedPbs?.item_id ? "wb-row-selected" : "",
                              row.is_rollup ? "wb-pbs-row--rollup" : "",
                            ].filter(Boolean).join(" ") || undefined}
                            onClick={() => setSelectedPbsId(row.item_id)}
                          >
                            <td>
                              <div className={`wb-pbs-item wb-pbs-item--level-${Math.min(row.level ?? 0, 3)}`}>
                                <span className="wb-pbs-code">{row.pbs_code ?? "—"}</span>
                                <span>{row.item_name}</span>
                              </div>
                            </td>
                            <td className="wb-num">{formatMass(row.mass_kg)}</td>
                            <td className="wb-pbs-basis">{row.allocation_basis}</td>
                            <td>
                              <div className="wb-pbs-source">
                                <span>{row.source}</span>
                                <StatusChip status={row.procurement_state === "open" ? "warning" : "valid"} />
                              </div>
                            </td>
                            <td>
                              <InspectButton
                                onClick={() =>
                                  inspect({
                                    title: `PBS: ${row.item_name}`,
                                    status: row.procurement_state,
                                    value: formatMass(row.mass_kg),
                                    method: row.allocation_basis,
                                    inputs: [
                                      `Source: ${row.source}`,
                                      `Thermal role: ${row.thermal_role}`,
                                      `Comms role: ${row.comms_role}`,
                                    ],
                                    actionToClose:
                                      row.procurement_state === "open"
                                        ? "Close the physical-parameter basis and source evidence for this PBS item."
                                        : "Maintain the physical source evidence as the design changes.",
                                  })
                                }
                              />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    </div>
                  </div>

                  <div>
                    <p className="wb-chart__title">PBS Mass Closure</p>
                    <p className="wb-caption">
                      Current values are calculated directly from the rendered PBS hierarchy, not copied from
                      the declared allocation limits.
                    </p>
                    <div className="wb-table-wrap">
                    <table className="wb-table wb-table--dense wb-mass-closure-table">
                      <thead>
                        <tr>
                          <th>CLOSURE ITEM</th>
                          <th>PBS DERIVATION</th>
                          <th>DERIVED MASS</th>
                          <th>ALLOCATION</th>
                          <th>MARGIN</th>
                          <th>EVIDENCE</th>
                          <th>STATE</th>
                        </tr>
                      </thead>
                      <tbody>
                        {massClosureRows.map((row) => (
                          <tr key={row.key}>
                            <td>{row.closureItem}</td>
                            <td>{row.derivation}</td>
                            <td className="wb-num">{row.derivedMass}</td>
                            <td className="wb-num">{row.allocation}</td>
                            <td className="wb-num">{row.margin}</td>
                            <td className="wb-code">{row.evidence}</td>
                            <td><StatusChip status={row.status} /></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    </div>
                  </div>
                  {workflow.data.return_vehicle_mass_fraction || workflow.data.return_vehicle_subsystem_survivability ? (
                    <div>
                      <p className="wb-chart__title">Return-System Screening</p>
                      <p className="wb-caption">
                        Screening evidence only: a mass pass and listed subsystem allocations do not qualify entry, descent, or guidance performance.
                      </p>
                      <div className="wb-table-wrap">
                        <table className="wb-table wb-table--dense">
                          <thead>
                            <tr>
                              <th>SCREENING FACT</th>
                              <th>DERIVED VALUE</th>
                              <th>BOUNDARY</th>
                              <th>EVIDENCE</th>
                              <th>STATE</th>
                            </tr>
                          </thead>
                          <tbody>
                            {workflow.data.return_vehicle_mass_fraction ? (
                              <tr>
                                <td>Payload mass fraction</td>
                                <td className="wb-num">
                                  {asNumber(returnMassFractionValues.payload_mass_fraction) === null
                                    ? "—"
                                    : `${(100 * (asNumber(returnMassFractionValues.payload_mass_fraction) ?? 0)).toFixed(1)}%`}
                                </td>
                                <td>screening mass closure, not subsystem/GNC qualification</td>
                                <td className="wb-code">system.return_vehicle_mass_fraction</td>
                                <td><StatusChip status={workflow.data.return_vehicle_mass_fraction.status} /></td>
                              </tr>
                            ) : null}
                            {workflow.data.return_vehicle_subsystem_survivability ? (
                              <tr>
                                <td>Required return subsystems</td>
                                <td className="wb-num">{requiredReturnSubsystems.length}</td>
                                <td>
                                  {requiredReturnSubsystems.length > 0
                                    ? "allocation-backed; individual entry/descent/recovery qualification remains open"
                                    : "required-return PBS set is not declared"}
                                </td>
                                <td className="wb-code">system.return_vehicle_subsystem_survivability</td>
                                <td><StatusChip status={workflow.data.return_vehicle_subsystem_survivability.status} /></td>
                              </tr>
                            ) : null}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ) : null}
                  {burnExecution.data ? (
                    <div>
                      <p className="wb-chart__title">Controlled-Return Allocation Audit</p>
                      <p className="wb-caption">
                        The P3 finite-burn envelope is linked to the controlled return body. Physical execution and programme reserve remain deliberately distinct.
                      </p>
                      <div className="wb-table-wrap">
                        <table className="wb-table wb-table--dense">
                          <thead>
                            <tr>
                              <th>ALLOCATION</th>
                              <th>VALUE</th>
                              <th>BASIS</th>
                            </tr>
                          </thead>
                          <tbody>
                            {finiteBurnAllocationRows(burnExecution.data).map((row) => (
                              <tr key={row.label}>
                                <td>{row.label}</td>
                                <td className="wb-num">{row.value}</td>
                                <td>{row.basis}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <div className="wb-inline-action">
                        <InspectButton
                          label="Inspect P3 Allocation Basis"
                          onClick={() =>
                            inspect({
                              title: "P3 Controlled-Return Allocation",
                              status: burnExecution.data!.status,
                              method: burnExecution.data!.mode,
                              provenance: [
                                `result id: ${burnExecution.data!.result_id}`,
                                `model: ${burnExecution.data!.model_version}`,
                              ],
                              assumptions: burnExecution.data!.limitations,
                              actionToClose:
                                "Replace declared injection and execution cases with sourced distributions before promoted-fidelity use.",
                            })
                          }
                        />
                      </div>
                      <p className="wb-caption">{burnExecution.data.programme_contingency_rationale}</p>
                    </div>
                  ) : null}
                </div>
              </PrimaryEvidenceRegion>

              <SupportingEvidenceGrid
                layout="stack"
                left={null}
                right={(
                  <EvidenceCard
                    title="Supporting Evidence: Thermal Control Closure"
                    subtitle="Binding response, provider sensitivity, and payload→platform ICD ledger"
                  >
                    {thermalClosure ? (
                      <div className="wb-basis-stack">
                        <p className="wb-caption">
                          Thermal fidelity:{" "}
                          <span className="wb-code">
                            {thermalFidelityLabel(thermalClosure.fidelity_method)} (
                            {thermalClosure.fidelity_rung ?? "rung 0"})
                          </span>
                          {" · "}provider <span className="wb-code">{thermalClosure.provider_kind ?? "not declared"}</span>
                          {" · "}maturity <span className="wb-code">{thermalClosure.catalogue_maturity ?? "unspecified"}</span>
                        </p>
                        <p className="wb-caption">
                          Control assumption:{" "}
                          <span className="wb-code">
                            {payloadThermalValues && typeof payloadThermalValues.assumption_class === "string"
                              ? payloadThermalValues.assumption_class
                              : "not declared"}
                          </span>
                          {" · "}UQ band{" "}
                          <span className="wb-code">{thermalClosure.band_status ?? "PENDING"}</span>
                        </p>
                        <p className="wb-caption">
                          Constraint-matrix cited result: hot {formatSigned(thermalClosure.hot_margin_k, 2)} K · cold{" "}
                          {formatSigned(thermalClosure.cold_margin_k, 2)} K · summary{" "}
                          {formatSigned(thermalClosure.summary_margin_k, 2)} K
                        </p>
                        <p className="wb-caption">
                          Integrator credibility: stiffness{" "}
                          <span className="wb-code">
                            {thermalClosure.stiffness_ratio === null ? "—" : thermalClosure.stiffness_ratio.toFixed(2)}
                          </span>
                          {" · "}Radau{" "}
                          <span className="wb-code">
                            {thermalClosure.force_radau_used === null
                              ? "—"
                              : thermalClosure.force_radau_used
                                ? "forced"
                                : "not forced"}
                          </span>
                        </p>
                        <div className="wb-payload-kit-tiles__tile">
                          <p className="wb-basis-stack__title">Binding Response</p>
                          <p className="wb-caption">{thermalClosure.binding_response ?? "Binding response unavailable."}</p>
                        </div>
                        <div className="wb-basis-stack__section">
                          <p className="wb-basis-stack__title">
                            Sensitivity ({thermalClosure.sensitivity_kind ?? "not available"})
                          </p>
                          {thermalClosure.sensitivity_kind === "conductance" ? (
                            <table className="wb-table wb-table--dense">
                              <thead>
                                <tr>
                                  <th>VARIANT</th>
                                  <th>HOT MARGIN</th>
                                  <th>COLD MARGIN</th>
                                  <th>BINDS</th>
                                  <th>INSPECT</th>
                                </tr>
                              </thead>
                              <tbody>
                                {thermalClosure.conductance_sensitivity.map((row) => (
                                  <tr key={`conductance-${row.variant}`}>
                                    <td>{row.variant}</td>
                                    <td className="wb-num">{formatSigned(row.hot_margin_k, 2)} K</td>
                                    <td className="wb-num">{formatSigned(row.cold_margin_k, 2)} K</td>
                                    <td>{row.binds ?? "—"}</td>
                                    <td>
                                      <InspectButton
                                        onClick={() =>
                                          inspect({
                                            title: `Thermal sensitivity (${row.variant})`,
                                            status: closureStateToAnalysis(
                                              row.hot_margin_k !== null &&
                                                row.cold_margin_k !== null &&
                                                row.hot_margin_k >= 0 &&
                                                row.cold_margin_k >= 0
                                                ? "CLOSED"
                                                : "INFEASIBLE",
                                            ),
                                            value: `hot ${formatSigned(row.hot_margin_k, 2)} K · cold ${formatSigned(row.cold_margin_k, 2)} K`,
                                            method:
                                              "Conductance variant sweep (low/nominal/high) on the canonical thermal model.",
                                            inputs: [
                                              `Binding side: ${row.binds ?? "not stated"}`,
                                              row.note ?? "No note provided.",
                                              `Provider: ${thermalClosure.provider_kind ?? "not declared"}`,
                                            ],
                                            actionToClose:
                                              "Use mount conductance and thermal-boundary authority to recover two-sided thermal closure.",
                                          })
                                        }
                                      />
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          ) : null}
                          {thermalClosure.sensitivity_kind === "radiator" &&
                          thermalClosure.radiator_sensitivity ? (
                            <table className="wb-table wb-table--dense">
                              <thead>
                                <tr>
                                  <th>ATTITUDE</th>
                                  <th>RADIATOR</th>
                                  <th>HOT MARGIN</th>
                                  <th>COLD MARGIN</th>
                                  <th>INSPECT</th>
                                </tr>
                              </thead>
                              <tbody>
                                {thermalClosure.radiator_sensitivity.rows.map((row) => (
                                  <tr key={`radiator-${row.attitude}-${row.radiator_area_m2.toFixed(4)}`}>
                                    <td>{row.attitude}</td>
                                    <td className="wb-num">{row.radiator_area_m2.toFixed(3)} m2</td>
                                    <td className="wb-num">{formatSigned(row.hot_margin_k, 2)} K</td>
                                    <td className="wb-num">{formatSigned(row.cold_margin_k, 2)} K</td>
                                    <td>
                                      <InspectButton
                                        onClick={() =>
                                          inspect({
                                            title: `Radiator sensitivity (${row.attitude})`,
                                            status: closureStateToAnalysis(
                                              row.hot_margin_k !== null &&
                                                row.cold_margin_k !== null &&
                                                row.hot_margin_k >= 0 &&
                                                row.cold_margin_k >= 0
                                                ? "CLOSED"
                                                : "INFEASIBLE",
                                            ),
                                            value: `boundary mean ${row.host_mean_c === null ? "—" : `${row.host_mean_c.toFixed(1)} C`}`,
                                            method:
                                              "Free-surface flux sensitivity sweep over radiator area and attitude.",
                                            inputs: [
                                              `Hot margin: ${formatSigned(row.hot_margin_k, 2)} K`,
                                              `Cold margin: ${formatSigned(row.cold_margin_k, 2)} K`,
                                              thermalClosure.radiator_sensitivity?.note ?? "No note provided.",
                                            ],
                                            actionToClose:
                                              "Tune radiator area and attitude envelope to close two-sided thermal constraints.",
                                          })
                                        }
                                      />
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          ) : null}
                        </div>
                        <div className="wb-basis-stack__section">
                          <p className="wb-basis-stack__title">Interface ICD Ledger</p>
                          <table className="wb-table wb-table--dense">
                            <thead>
                              <tr>
                                <th>ICD ITEM</th>
                                <th>PAYLOAD DEMAND</th>
                                <th>PLATFORM BASIS</th>
                                <th>STATE</th>
                                <th>INSPECT</th>
                              </tr>
                            </thead>
                            <tbody>
                              {thermalClosure.interface_demand.map((row) => (
                                <tr key={row.icd_item}>
                                  <td>{row.icd_item}</td>
                                  <td>{row.payload_demand}</td>
                                  <td>{row.platform_basis}</td>
                                  <td>
                                    <StatusChip status={closureStateToAnalysis(row.state)} />
                                  </td>
                                  <td>
                                    <InspectButton
                                      onClick={() =>
                                        inspect({
                                          title: `ICD: ${row.icd_item}`,
                                          status: closureStateToAnalysis(row.state),
                                          value: row.platform_basis,
                                          method:
                                            "Thermal interface ledger row sourced from payload thermal closure evidence.",
                                          inputs: [
                                            `Demand: ${row.payload_demand}`,
                                            row.rationale ? `Rationale: ${row.rationale}` : "Rationale: not stated",
                                            row.coupling_from_node !== null && row.coupling_to_node !== null
                                              ? `Coupling path: ${row.coupling_from_node}→${row.coupling_to_node}`
                                              : "Coupling path: n/a",
                                          ],
                                          actionToClose:
                                            row.action_to_close ??
                                            "Close this interface authority path with sourced evidence.",
                                        })
                                      }
                                    />
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        {(thermalClosure.physics_claims ?? []).length > 0 ? (
                          <div className="wb-basis-stack__section">
                            <p className="wb-basis-stack__title">Model Claims (claims / does not claim)</p>
                            {(thermalClosure.physics_claims ?? []).map((item, index) => (
                              <p className="wb-caption" key={`claim-${index}`}>
                                {item}
                              </p>
                            ))}
                          </div>
                        ) : null}
                        {(thermalClosure.limitations ?? []).length > 0 ? (
                          <div className="wb-basis-stack__section">
                            <p className="wb-basis-stack__title">Known Limitations</p>
                            {(thermalClosure.limitations ?? []).map((item, index) => (
                              <p className="wb-caption" key={`limit-${index}`}>
                                {item}
                              </p>
                            ))}
                          </div>
                        ) : null}
                        <p className="wb-caption">
                          <Link className="wb-link" to="/payload/survival-envelope">
                            Open Payload · Survival Envelope for gauge, ladder, and case-level transient evidence
                          </Link>
                        </p>
                      </div>
                    ) : (
                      <p className="wb-caption">
                        Thermal closure evidence is unavailable for this scenario.
                      </p>
                    )}
                  </EvidenceCard>
                )}
              />

              <ClosureActionsPanel
                title="System Open Items"
                subtitle="Action-owned tasks to close physical-system constraints"
              >
                <OpenItemsList title="System Open Items" items={systemOpenItems} />
              </ClosureActionsPanel>
            </>
          ) : null}

          {showFunctional ? (
            <>
              <DecisionHeader
                section="System"
                title="Functional / Logical"
                question="Can each mission phase perform its functions within its resource and controlled-interface constraints?"
                verdict={functionalVerdict}
                confidence={functionalConfidence}
                criticalBlocker={functionalCriticalBlocker}
              />

              <DriverStrip
                title="ConOps Summary"
                subtitle="Mission span, phase coverage, and phase-linked interface posture"
              >
                <AnswerStrip items={functionalDriverStripItems(conops.data ?? null)} />
              </DriverStrip>

              <PrimaryEvidenceRegion
                title="PRIMARY EVIDENCE: FULL CONOPS OVERVIEW"
                subtitle="Mission-day timeline first; select a phase to inspect its engineering derivation"
              >
                {conopsCockpitEnabled ? (
                  conops.data ? (
                    <div className="wb-functional-overview">
                      <div>
                        <p className="wb-chart__title">Mission Timeline</p>
                        <ConopsTimeline rows={conops.data.timeline} />
                      </div>
                      <div>
                        <p className="wb-chart__title">Select Mission Phase</p>
                        <p className="wb-caption">
                          All shows the complete timeline. Select one phase to reveal only its function,
                          resource and interface evidence.
                        </p>
                      <ConopsPhaseStrip
                        phases={conops.data.phases}
                        selectedPhaseId={selectedConopsPhaseId}
                        onSelect={setSelectedConopsPhaseId}
                      />
                      </div>
                    </div>
                  ) : (
                    <p className="wb-caption">ConOps response not available for this architecture context.</p>
                  )
                ) : (
                  <p className="wb-caption">
                    ConOps phase cockpit is disabled by feature flag (`VITE_ENABLE_CONOPS_COCKPIT`).
                  </p>
                )}
              </PrimaryEvidenceRegion>

              {selectedConopsPhase && conops.data ? (
                <PrimaryEvidenceRegion
                  title={`SELECTED PHASE: ${selectedConopsPhase.label.toUpperCase()}`}
                  subtitle="Phase definition, functional implementation, resource derivation and controlled interfaces"
                >
                  <div className="wb-selected-phase">
                    <div className="wb-phase-summary">
                      <article className="wb-phase-summary__item">
                        <p className="wb-phase-summary__label">Duration</p>
                        <p className="wb-num">{formatPhaseDuration(selectedConopsPhase)}</p>
                        <p className="wb-caption">{selectedConopsPhase.duration_basis}</p>
                      </article>
                      <article className="wb-phase-summary__item">
                        <p className="wb-phase-summary__label">Mission Window</p>
                        <p className="wb-num">
                          {selectedConopsPhase.start_day === null || selectedConopsPhase.end_day === null
                            ? "OPEN"
                            : `Day ${selectedConopsPhase.start_day.toFixed(2)} → ${selectedConopsPhase.end_day.toFixed(2)}`}
                        </p>
                        <p className="wb-caption">{selectedConopsPhase.timing_basis}</p>
                      </article>
                    </div>

                    <ConopsPhaseAuthority
                      phase={selectedConopsPhase}
                      evidenceAuthority={conops.data.evidence_authority}
                      legacyAdapterId={conops.data.legacy_adapter_id}
                    />

                    <p className="wb-phase-flow">
                      <span>Entry:</span> {selectedConopsPhase.entry_condition ?? "not declared"}
                      <span>Exit:</span> {selectedConopsPhase.exit_condition ?? "not declared"}
                    </p>

                    <div>
                      <p className="wb-chart__title">Functional Chain</p>
                      <div className="wb-table-wrap">
                        <table className="wb-table wb-table--dense wb-phase-trace-table">
                          <thead>
                            <tr>
                              <th>FUNCTION</th>
                              <th>LOGICAL → PHYSICAL IMPLEMENTATION</th>
                              <th>STATE</th>
                              <th>DETAIL</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedPhaseTraces.map((row) => (
                              <tr key={row.key}>
                                <td>{row.function_label}</td>
                                <td>
                                  {row.logical_label}
                                  <span className="wb-resource-trace__secondary">{row.physical_label}</span>
                                </td>
                                <td><StatusChip status={row.status} /></td>
                                <td>
                                  <InspectButton
                                    onClick={() =>
                                      inspect({
                                        title: `Trace: ${row.function_label}`,
                                        status: row.status,
                                        method: `${row.logical_label} → ${row.physical_label}`,
                                        inputs: [
                                          `Phase: ${selectedConopsPhase.label}`,
                                          `Requirements: ${row.requirement_ids.join(", ") || "none linked"}`,
                                        ],
                                        evidence: row.evidence_result_ids.join(", ") || "No evidence result linked",
                                        actionToClose: row.action_to_close ?? "Maintain the phase trace as the design changes.",
                                      })
                                    }
                                  />
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {selectedPhaseTraces.length === 0 ? (
                        <p className="wb-caption">No functional traces are linked to this phase.</p>
                      ) : null}
                    </div>

                    <div>
                      <p className="wb-chart__title">Power Derivation</p>
                      <p className="wb-caption">
                        Mode <span className="wb-code">{selectedPowerMode?.mode_id ?? "not mapped"}</span>
                        {selectedPowerMode ? ` · duty ${(selectedPowerMode.duty_cycle_frac * 100).toFixed(1)}%` : ""}.
                        Average and peak totals are calculated from the displayed subsystem allocations.
                      </p>
                      <div className="wb-table-wrap">
                        <table className="wb-table wb-table--dense wb-phase-power-table">
                          <thead>
                            <tr>
                              <th>SUBSYSTEM</th>
                              <th>AVERAGE LOAD</th>
                              <th>PEAK LOAD</th>
                              <th>BASIS</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedPowerRows.map((row) => {
                              const peakMargin =
                                row.isTotal && row.peakW !== null && selectedConopsPhase.power_available_w !== null
                                  ? selectedConopsPhase.power_available_w - row.peakW
                                  : null;
                              return (
                                <tr key={`phase-power-${row.key}`} className={row.isTotal ? "wb-row-total" : undefined}>
                                  <td>
                                    {row.subsystem}
                                    {row.isTotal ? (
                                      <span className="wb-resource-trace__secondary">
                                        <StatusChip status={statusFromMargin(peakMargin, selectedPowerMode?.status === "open" ? "warning" : "not_run")} />
                                      </span>
                                    ) : null}
                                  </td>
                                  <td className="wb-num">{row.averageW === null ? "OPEN" : `${row.averageW.toFixed(1)} W`}</td>
                                  <td className="wb-num">{row.peakW === null ? "OPEN" : `${row.peakW.toFixed(1)} W`}</td>
                                  <td>{row.basis}</td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    {selectedPhaseHasLink ? (
                      <div>
                        <p className="wb-chart__title">RF Link and Data Return</p>
                        <div className="wb-table-wrap">
                          <table className="wb-table wb-table--dense wb-phase-link-table">
                            <thead>
                              <tr>
                                <th>METRIC</th>
                                <th>VALUE</th>
                                <th>DERIVATION / INPUTS</th>
                                <th>STATE</th>
                              </tr>
                            </thead>
                            <tbody>
                              {linkRows.map((row) => (
                                <tr key={`phase-link-${row.key}`}>
                                  <td>{row.result}</td>
                                  <td className="wb-num">{row.value}</td>
                                  <td>
                                    {row.derivation}
                                    <span className="wb-resource-trace__secondary">{row.inputs}</span>
                                  </td>
                                  <td><StatusChip status={row.status} /></td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ) : null}

                    <div>
                      <p className="wb-chart__title">
                        {isIntegratedVehicle ? "IRV Interface Authority" : "Phase Interface Authority"}
                      </p>
                      <p className="wb-caption">
                        {isIntegratedVehicle
                          ? "Launch-provider authority is external only through separation; subsequent platform services are onboard IRV design responsibilities."
                          : "Payload demand is shown against the selected external platform or provider authority."}
                      </p>
                      <div className="wb-table-wrap">
                        <table className="wb-table wb-table--dense wb-phase-interface-table">
                          <thead>
                            <tr>
                              <th>INTERFACE</th>
                              <th>CONTROLLED BY</th>
                              <th>{isIntegratedVehicle ? "IRV RESPONSIBILITY" : "PAYLOAD RESPONSIBILITY"}</th>
                              <th>STATE</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedPhaseInterfaces.map((row) => {
                              const externalLaunchInterface =
                                isIntegratedVehicle && isExternalLaunchPhase(selectedConopsPhase.phase_id);
                              const controlledBy = isIntegratedVehicle
                                ? externalLaunchInterface
                                  ? selectedConopsPhase.host_role ?? "Launch provider / launch vehicle"
                                  : "Integrated vehicle · onboard systems"
                                : row.host_or_provider_authority;
                              const responsibility = isIntegratedVehicle
                                ? externalLaunchInterface
                                  ? selectedConopsPhase.payload_role ?? row.payload_demand
                                  : [selectedConopsPhase.host_role, selectedConopsPhase.payload_role]
                                      .filter(Boolean)
                                      .join(" · ")
                                : row.payload_demand;
                              return (
                                <tr key={`phase-interface-${row.key}`}>
                                  <td>{row.interface_area}</td>
                                  <td>{controlledBy}</td>
                                  <td>{responsibility || "not declared"}</td>
                                  <td><StatusChip status={row.state} /></td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                      {selectedPhaseInterfaces.length === 0 ? (
                        <p className="wb-caption">No controlled interface rows are linked to this phase.</p>
                      ) : null}
                    </div>
                  </div>
                </PrimaryEvidenceRegion>
              ) : conopsCockpitEnabled && conops.data ? (
                <EvidenceCard
                  title="Select a mission phase"
                  subtitle="The full timeline remains visible above; phase-specific engineering detail is intentionally hidden until a phase is selected."
                >
                  <p className="wb-caption">Choose a phase from the selector to inspect functions, power, link/data and interface authority.</p>
                </EvidenceCard>
              ) : null}
            </>
          ) : null}

          {(showPhysical || showFunctional) ? (
            <RawEvidenceDrawer
              title="Raw System Evidence"
              subtitle="Detailed result-store records (on demand)"
            >
              {showPhysical && workflow.data.mass_budget ? (
                <ResultRecordCard
                  title="Mass Budget"
                  subtitle="result id: system.mass_budget"
                  record={workflow.data.mass_budget}
                />
              ) : showPhysical ? (
                <ApiErrorCard message="system.mass_budget record not found." />
              ) : null}

              {showPhysical && burnExecutionRecord.data ? (
                <ResultRecordCard
                  title="P3 Finite-Burn Allocation — Detailed Evidence"
                  subtitle={`result id: ${burnExecutionRecord.data.id}`}
                  record={burnExecutionRecord.data}
                />
              ) : showPhysical && burnExecutionRecord.error ? (
                <ApiErrorCard message={burnExecutionRecord.error} />
              ) : null}

              {showFunctional && workflow.data.power_budget ? (
                <ResultRecordCard
                  title="Power Budget"
                  subtitle="result id: system.power_budget"
                  record={workflow.data.power_budget}
                />
              ) : showFunctional ? (
                <ApiErrorCard message="system.power_budget record not found." />
              ) : null}

              {showFunctional && workflow.data.comms_link_margin ? (
                <ResultRecordCard
                  title="Comms Link Margin"
                  subtitle="result id: system.comms_link_margin"
                  record={workflow.data.comms_link_margin}
                />
              ) : showFunctional ? (
                <ApiErrorCard message="system.comms_link_margin record not found." />
              ) : null}
            </RawEvidenceDrawer>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
