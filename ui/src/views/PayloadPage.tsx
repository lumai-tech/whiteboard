import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import type {
  AnalysisStatus,
  PowerModeRow,
  PayloadSurvivalEvidenceV2Response,
  RequirementTierRow,
  ThermalCaseRow,
  ThermalCaseTransientResponse,
} from "../api/contracts";
import { platformApiClient } from "../api/client";
import type { AnswerStripItem } from "../components/AnswerStrip";
import { AnswerStrip } from "../components/AnswerStrip";
import { EvidenceCard } from "../components/EvidenceCard";
import type { OpenItem } from "../components/OpenItemsList";
import { OpenItemsList } from "../components/OpenItemsList";
import { RawEvidenceDrawer } from "../components/RawEvidenceDrawer";
import { UqModeFilter } from "../components/UqModeFilter";
import type { UqMode } from "../components/UqModeFilter";
import { RequirementLadder } from "../components/payload/RequirementLadder";
import { WorstCaseGauge } from "../components/payload/WorstCaseGauge";
import { ApiErrorCard, ApiLoadingCard } from "../components/StateCards";
import {
  ClosureActionsPanel,
  DecisionHeader,
  DriverStrip,
  PrimaryEvidenceRegion,
  SupportingEvidenceGrid,
} from "../components/workflow/WorkflowPrimitives";
import { useApiResource } from "../hooks/useApiResource";
import { useWorkspaceContext } from "../shell/workspaceContext";

type PayloadPageView = "all" | "survival-envelope";

type VerdictState = "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";
const MISSION_ENVELOPE_SENTINEL = "mission-spec";
const ASSERTED_THERMAL_FIDELITY = "asserted_profile";

function uqModeToApiMode(
  mode: UqMode,
): "nominal" | "range" | "distribution" | "sensitivity" {
  if (mode === "Nominal") return "nominal";
  if (mode === "Range") return "range";
  if (mode === "Sensitivity") return "sensitivity";
  return "distribution";
}

function verdictGlyph(state: VerdictState): string {
  if (state === "CLOSED") return "●";
  if (state === "OPEN") return "▲";
  if (state === "INFEASIBLE") return "✕";
  return "○";
}

function verdictStatusClass(state: VerdictState): string {
  if (state === "CLOSED") return "wb-status wb-status--valid";
  if (state === "OPEN") return "wb-status wb-status--warning";
  if (state === "INFEASIBLE") return "wb-status wb-status--failed";
  return "wb-status wb-status--not_run";
}

function formatSigned(value: number | null, digits = 1, unit = ""): string {
  if (value === null) return "—";
  const magnitude = Math.abs(value).toFixed(digits);
  return `${value >= 0 ? "+" : "-"}${magnitude}${unit}`;
}

function marginStatus(value: number | null): AnalysisStatus {
  if (value === null) return "not_run";
  return value >= 0 ? "valid" : "failed";
}

function verdictToStatus(verdict: VerdictState): AnalysisStatus {
  if (verdict === "CLOSED") return "valid";
  if (verdict === "OPEN") return "warning";
  if (verdict === "INFEASIBLE") return "failed";
  return "not_run";
}

function envelopeProvenanceLabel(provenance: string): string {
  return provenance === "catalogue_preset" ? "Preset" : "Mission spec";
}

function thermalFidelityLabel(method: string | null | undefined): string {
  if (method === "analytic_orbital_flux") return "analytic orbital flux";
  return "asserted profile";
}

function requiredSurvivalHoldH(payload: PayloadSurvivalEvidenceV2Response): number | null {
  const row = payload.ladder.find((tier) => tier.tier === "survival");
  return row?.max_duration_h ?? null;
}

function selectSurvivalDriverCase(payload: PayloadSurvivalEvidenceV2Response): ThermalCaseRow | null {
  const unpowered = payload.cases.filter((row) => !row.powered);
  if (unpowered.length === 0) return null;
  const withCrossing = unpowered.filter((row) => row.time_to_limit_h !== null);
  if (withCrossing.length === 0) return unpowered[0] ?? null;
  return withCrossing.reduce((worst, row) => {
    if (worst.time_to_limit_h === null) return row;
    if (row.time_to_limit_h === null) return worst;
    return row.time_to_limit_h < worst.time_to_limit_h ? row : worst;
  }, withCrossing[0]);
}

type ThermalMarginSide = "hot" | "cold";

type ThermalMarginPresentation = {
  label: string;
  value: string | null;
  comparisonValue: string | null;
  detail: string;
};

function thermalMarginPresentation(
  payload: PayloadSurvivalEvidenceV2Response,
  side: ThermalMarginSide,
): ThermalMarginPresentation {
  const isHot = side === "hot";
  const margin = isHot ? payload.hot_margin_k : payload.cold_margin_k;
  const limitC = isHot ? payload.hot_limit_c : payload.cold_limit_c;
  const caseId = isHot ? payload.hot_worst_case_id : payload.cold_worst_case_id;
  const caseRow = payload.cases.find((row) => row.case_id === caseId);
  const observedC = isHot ? caseRow?.sample_max_c : caseRow?.sample_min_c;
  const failed = margin !== null && margin < 0;
  const direction = isHot ? "over" : "below";
  const bandLabel =
    payload.band_status && payload.band_status.trim().toUpperCase() !== "PENDING"
      ? payload.band_status
      : "PENDING";
  const detailParts = ["science quality", `worst case ${caseId ?? "—"}`];

  if (observedC !== null && observedC !== undefined && limitC !== null) {
    detailParts.push(
      `${observedC.toFixed(1)} °C observed vs ${limitC.toFixed(1)} °C ${isHot ? "maximum" : "minimum"}`,
    );
  } else if (limitC !== null) {
    detailParts.push(`${limitC.toFixed(1)} °C ${isHot ? "maximum" : "minimum"}`);
  }
  detailParts.push(`band ${bandLabel}`);

  if (margin === null) {
    return {
      label: `Science ${isHot ? "Hot" : "Cold"} Margin`,
      value: null,
      comparisonValue: null,
      detail: detailParts.join(" · "),
    };
  }

  const magnitude = `${Math.abs(margin).toFixed(1)} K`;
  return {
    label: failed
      ? `Science ${isHot ? "Hot Limit Exceeded" : "Cold Limit Missed"}`
      : `Science ${isHot ? "Hot" : "Cold"} Margin Remaining`,
    value: failed ? `${isHot ? "+" : "-"}${magnitude}` : formatSigned(margin, 1, " K"),
    comparisonValue: failed ? `${magnitude} ${direction}` : `${magnitude} remaining`,
    detail: detailParts.join(" · "),
  };
}

function answerStripItems(
  payload: PayloadSurvivalEvidenceV2Response,
  baseline: PayloadSurvivalEvidenceV2Response | null,
): AnswerStripItem[] {
  function surviveLossValue(p: PayloadSurvivalEvidenceV2Response): string {
    const survivalCase = selectSurvivalDriverCase(p);
    if (
      p.survival_energy_required_wh !== null &&
      p.survival_energy_available_wh !== null
    ) {
      return `${p.survival_energy_available_wh.toFixed(0)} / ${p.survival_energy_required_wh.toFixed(0)} Wh`;
    }
    if (survivalCase?.time_to_limit_h === null) {
      if (survivalCase?.simulated_duration_h === null) return "OPEN";
      return `>${survivalCase.simulated_duration_h.toFixed(1)} h`;
    }
    if (survivalCase?.time_to_limit_h !== undefined) {
      return `${survivalCase.time_to_limit_h.toFixed(1)} h`;
    }
    return "—";
  }

  const survivalCase = selectSurvivalDriverCase(payload);
  const requiredHoldH = requiredSurvivalHoldH(payload);
  const heaterInstalled = payload.heater.installed_w;
  const heaterRequired = payload.heater.required_w;
  const survivalEnergyRequired = payload.survival_energy_required_wh;
  const survivalEnergyAvailable = payload.survival_energy_available_wh;
  const survivalEnergyMargin = payload.survival_energy_margin_wh;
  const hotMargin = thermalMarginPresentation(payload, "hot");
  const coldMargin = thermalMarginPresentation(payload, "cold");
  const previousHotMargin = baseline ? thermalMarginPresentation(baseline, "hot") : null;
  const previousColdMargin = baseline ? thermalMarginPresentation(baseline, "cold") : null;
  const heaterValue =
    heaterRequired === null || heaterInstalled === null
      ? null
      : `${heaterRequired.toFixed(1)} / ${heaterInstalled.toFixed(1)} W`;
  const previousHeaterValue =
    baseline?.heater.required_w === null ||
    baseline?.heater.required_w === undefined ||
    baseline?.heater.installed_w === null ||
    baseline?.heater.installed_w === undefined
      ? null
      : `${baseline.heater.required_w.toFixed(1)} / ${baseline.heater.installed_w.toFixed(1)} W`;
  const previousSurviveLossValue = baseline ? surviveLossValue(baseline) : null;
  const gradientPending =
    payload.gradient_k == null || payload.gradient_tolerance_k == null;
  const gradientValue =
    payload.gradient_k == null || payload.gradient_tolerance_k == null
      ? null
      : `±${Math.abs(payload.gradient_k).toFixed(2)} K`;
  const previousGradientValue =
    baseline?.gradient_k === null || baseline?.gradient_k === undefined
      ? null
      : `±${Math.abs(baseline.gradient_k).toFixed(2)} K`;
  const gradientTolerance =
    payload.gradient_tolerance_k == null ? null : `±${payload.gradient_tolerance_k.toFixed(2)} K`;

  return [
    {
      key: "hot-margin",
      label: hotMargin.label,
      value: hotMargin.value ?? "—",
      detail: withWasDelta(
        hotMargin.detail,
        hotMargin.comparisonValue,
        previousHotMargin?.comparisonValue ?? null,
      ),
      status: marginStatus(payload.hot_margin_k),
    },
    {
      key: "cold-margin",
      label: coldMargin.label,
      value: coldMargin.value ?? "—",
      detail: withWasDelta(
        coldMargin.detail,
        coldMargin.comparisonValue,
        previousColdMargin?.comparisonValue ?? null,
      ),
      status: marginStatus(payload.cold_margin_k),
    },
    {
      key: "heater",
      label: "Heater (Req vs Inst)",
      value: heaterValue ?? "—",
      detail: withWasDelta(
        payload.heater.reference_case_id
          ? `${payload.heater.source ?? "source n/a"}; ${payload.heater.basis}; ref ${payload.heater.reference_case_id}`
          : `${payload.heater.source ?? "source n/a"}; ${payload.heater.basis}`,
        heaterValue,
        previousHeaterValue,
      ),
      status: payload.heater.sufficient === false ? "failed" : payload.heater.sufficient === true ? "valid" : "warning",
    },
    {
      key: "survive-loss",
      label: "Survive Loss-of-Control",
      value: surviveLossValue(payload),
      detail:
        withWasDelta(
          survivalEnergyRequired !== null && survivalEnergyAvailable !== null
            ? `energy margin ${formatSigned(survivalEnergyMargin, 1, " Wh")}${requiredHoldH === null ? "" : ` · required hold ${requiredHoldH.toFixed(1)} h`}`
            : requiredHoldH === null
            ? "required hold not declared"
            : survivalCase?.time_to_limit_h === null && survivalCase?.simulated_duration_h !== null
              ? `required ${requiredHoldH.toFixed(1)} h; cannot affirm within simulated ${survivalCase.simulated_duration_h.toFixed(1)} h`
              : `required ${requiredHoldH.toFixed(1)} h`,
          surviveLossValue(payload),
          previousSurviveLossValue,
        ),
      status: verdictToStatus(payload.payload_subverdicts.survival),
    },
    {
      key: "gradient",
      label: "Gradient",
      value: gradientValue ?? "PENDING",
      detail: withWasDelta(
        gradientTolerance === null
          ? "2-node sample gradient not emitted at active fidelity."
          : `tol ${gradientTolerance}`,
        gradientValue,
        previousGradientValue,
      ),
      status: gradientPending
        ? "warning"
        : payload.gradient_k != null &&
            payload.gradient_tolerance_k != null &&
            Math.abs(payload.gradient_k) <= Math.abs(payload.gradient_tolerance_k)
          ? "valid"
          : "failed",
    },
  ];
}

function openItems(payload: PayloadSurvivalEvidenceV2Response): OpenItem[] {
  return payload.open_actions.map((text, index) => ({
    key: `payload-survival-open-${index}`,
    text,
    owner: "Payload systems lead",
    dueDate: "Before payload survival review",
    gate: "Payload survival closure",
    evidence: "payload.survival-envelope",
    status: "warning",
  }));
}

function isBatteryLimitedMode(row: PowerModeRow): boolean {
  const regime = row.regime.trim().toLowerCase();
  const modeId = row.mode_id.trim().toLowerCase();
  return (
    regime.includes("batt") ||
    regime.includes("battery") ||
    regime.includes("eclipse") ||
    regime.includes("safe") ||
    modeId.includes("eclipse") ||
    modeId.includes("safe")
  );
}

function modeMarginLabel(row: PowerModeRow, payload: PayloadSurvivalEvidenceV2Response): string {
  if (!isBatteryLimitedMode(row)) {
    return row.margin_w === null ? "{solar} —" : `{solar} ${formatSigned(row.margin_w, 2, " W")}`;
  }
  const totalW = row.total_w;
  const availableWh = payload.survival_energy_available_wh;
  const requiredWh = payload.survival_energy_required_wh;
  if (totalW !== null && totalW > 0 && availableWh !== null) {
    const runtimeH = availableWh / totalW;
    return `{batt} ${runtimeH.toFixed(1)} h`;
  }
  if (requiredWh !== null && availableWh !== null) {
    return `{batt} ${availableWh.toFixed(1)} / ${requiredWh.toFixed(1)} Wh`;
  }
  return "{batt} —";
}

function modeConcern(row: PowerModeRow): string {
  if (row.concern) return row.concern;
  if (isBatteryLimitedMode(row)) return "Battery-limited regime; close survival-hours evidence.";
  return "Solar-regime margin; maintain non-negative operating margin.";
}

function withWasDelta(
  baseDetail: string,
  currentValue: string | null,
  previousValue: string | null,
): string {
  if (
    currentValue === null ||
    previousValue === null ||
    currentValue === previousValue
  ) {
    return baseDetail;
  }
  return `${baseDetail} · was ${previousValue}`;
}

export default function PayloadPage({ view = "all" }: { view?: PayloadPageView }): JSX.Element {
  const workspace = useWorkspaceContext();
  const [localUqMode, setLocalUqMode] = useState<UqMode>(workspace.uqMode);
  const [selectedTier, setSelectedTier] = useState<RequirementTierRow | null>(null);
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [switchingEnvelope, setSwitchingEnvelope] = useState(false);
  const [switchingThermalFidelity, setSwitchingThermalFidelity] = useState(false);
  const [deltaBaseline, setDeltaBaseline] = useState<PayloadSurvivalEvidenceV2Response | null>(null);
  const envelopeDeltaTrackerRef = useRef<{
    contextKey: string;
    envelope: string;
    lastPayload: PayloadSurvivalEvidenceV2Response | null;
  }>({
    contextKey: "",
    envelope: "",
    lastPayload: null,
  });
  const selectedRequirementEnvelope =
    workspace.requirementEnvelope || MISSION_ENVELOPE_SENTINEL;
  const selectableRequirementEnvelopeOptions = workspace.requirementEnvelopeOptions.filter(
    (option) => option !== MISSION_ENVELOPE_SENTINEL,
  );
  const selectedThermalFidelity =
    workspace.thermalFidelity || ASSERTED_THERMAL_FIDELITY;

  const survivalEvidence = useApiResource(
    () =>
      platformApiClient.getPayloadSurvivalEvidence(
        workspace.scenario || undefined,
        uqModeToApiMode(localUqMode),
      ),
    [workspace.scenario, workspace.refreshToken, localUqMode],
    {
      keepPreviousData: true,
      cacheKey: `payload-survival:${workspace.scenario}:${localUqMode}:${workspace.refreshToken}`,
      cacheTtlMs: 8000,
    },
  );

  const caseTransient = useApiResource<ThermalCaseTransientResponse | null>(
    () => {
      if (!selectedCaseId) return Promise.resolve(null);
      return platformApiClient.getPayloadThermalCase(
        selectedCaseId,
        workspace.scenario || undefined,
        uqModeToApiMode(localUqMode),
      );
    },
    [workspace.scenario, workspace.refreshToken, localUqMode, selectedCaseId],
    {
      keepPreviousData: true,
      cacheKey: selectedCaseId
        ? `payload-thermal-case:${selectedCaseId}:${workspace.scenario}:${localUqMode}:${workspace.refreshToken}`
        : undefined,
      cacheTtlMs: 8000,
    },
  );

  const payloadData = survivalEvidence.data;
  const scenarioHostKey = `${workspace.scenario ?? ""}|${workspace.launchVehicle ?? ""}|${workspace.hostPlatformKey ?? ""}`;

  useEffect(() => {
    if (!payloadData) return;
    const tracker = envelopeDeltaTrackerRef.current;
    if (tracker.contextKey !== scenarioHostKey) {
      setDeltaBaseline(null);
      tracker.contextKey = scenarioHostKey;
      tracker.envelope = selectedRequirementEnvelope;
      tracker.lastPayload = payloadData;
      return;
    }
    if (tracker.envelope !== selectedRequirementEnvelope) {
      setDeltaBaseline(tracker.lastPayload);
      tracker.envelope = selectedRequirementEnvelope;
    }
    tracker.lastPayload = payloadData;
  }, [payloadData, scenarioHostKey, selectedRequirementEnvelope]);
  const selectableThermalFidelityOptions = (
    payloadData?.available_thermal_fidelities.length
      ? payloadData.available_thermal_fidelities
      : workspace.thermalFidelityOptions
  ).length
    ? (
        payloadData?.available_thermal_fidelities.length
          ? payloadData.available_thermal_fidelities
          : workspace.thermalFidelityOptions
      )
    : [ASSERTED_THERMAL_FIDELITY];
  useEffect(() => {
    if (!payloadData || payloadData.cases.length === 0) {
      setSelectedCaseId(null);
      return;
    }
    setSelectedCaseId((current) => {
      if (current && payloadData.cases.some((row) => row.case_id === current)) return current;
      return null;
    });
  }, [payloadData]);

  async function handleRequirementEnvelopeChange(nextEnvelope: string): Promise<void> {
    setSwitchingEnvelope(true);
    try {
      await workspace.applyScenarioSelection(
        workspace.scenario,
        undefined,
        undefined,
        nextEnvelope,
        selectedThermalFidelity,
      );
    } finally {
      setSwitchingEnvelope(false);
    }
  }

  async function handleThermalFidelityChange(nextThermalFidelity: string): Promise<void> {
    setSwitchingThermalFidelity(true);
    try {
      await workspace.applyScenarioSelection(
        workspace.scenario,
        undefined,
        undefined,
        selectedRequirementEnvelope,
        nextThermalFidelity,
      );
    } finally {
      setSwitchingThermalFidelity(false);
    }
  }

  if (survivalEvidence.isLoading && !survivalEvidence.data) {
    return <ApiLoadingCard label="Payload survival evidence" />;
  }
  if (survivalEvidence.error) {
    return <ApiErrorCard message={survivalEvidence.error} />;
  }
  if (!survivalEvidence.data) {
    return <ApiErrorCard message="No payload survival evidence available." />;
  }

  const payload = survivalEvidence.data;
  const selected =
    selectedTier ??
    payload.ladder.find((row) => row.tier.trim().toLowerCase() === "survival") ??
    payload.ladder[0] ??
    null;
  const selectedCase =
    selectedCaseId === null
      ? null
      : payload.cases.find((row) => row.case_id === selectedCaseId) ?? null;
  const selectedAppliedCaseIds = selected && Array.isArray(selected.applied_case_ids)
    ? selected.applied_case_ids
    : [];
  const selectedTransient = caseTransient.data;
  const triadText = `BUS ${verdictGlyph(payload.verdict.bus)} ${payload.verdict.bus} -> PAYLOAD ${verdictGlyph(payload.verdict.payload)} ${payload.verdict.payload} -> SCIENCE ${verdictGlyph(payload.verdict.science)} ${payload.verdict.science}`;

  return (
    <div className="wb-page">
      <UqModeFilter
        value={localUqMode}
        onChange={(mode) => setLocalUqMode(mode)}
      />
      <DecisionHeader
        section="Payload"
        title="Payload · Survival Envelope"
        question="Will the biology survive and hold science quality within the active requirement envelope?"
        verdict={payload.verdict.payload}
        confidence={payload.verdict.confidence}
        criticalBlocker={payload.verdict.critical_blocker}
      >
        <div className="wb-payload-triad" aria-label="three-tier-verdict">
          <div className="wb-payload-triad__item">
            <p className="wb-caption">BUS</p>
            <span className={verdictStatusClass(payload.verdict.bus)}>
              {verdictGlyph(payload.verdict.bus)} {payload.verdict.bus}
            </span>
            <p className="wb-caption">
              <Link className="wb-link" to="/system/physical-closure">Open System Physical Closure</Link>
            </p>
          </div>
          <div className="wb-payload-triad__arrow">-&gt;</div>
          <div className="wb-payload-triad__item">
            <p className="wb-caption">PAYLOAD</p>
            <span className={verdictStatusClass(payload.verdict.payload)}>
              {verdictGlyph(payload.verdict.payload)} {payload.verdict.payload}
            </span>
            <p className="wb-caption">
              science {verdictGlyph(payload.payload_subverdicts.science_quality)} {payload.payload_subverdicts.science_quality} · survival {verdictGlyph(payload.payload_subverdicts.survival)} {payload.payload_subverdicts.survival}
            </p>
          </div>
          <div className="wb-payload-triad__arrow">-&gt;</div>
          <div className="wb-payload-triad__item">
            <p className="wb-caption">SCIENCE</p>
            <span className={verdictStatusClass(payload.verdict.science)}>
              {verdictGlyph(payload.verdict.science)} {payload.verdict.science}
            </span>
            <p className="wb-caption">
              <Link className="wb-link" to="/payload/science-return">Open Science Return</Link>
            </p>
          </div>
        </div>
        <p className="wb-caption">{triadText}</p>
        <div className="wb-payload-fidelity-header">
          <label className="wb-filter-field">
            <span className="wb-filter-label">Thermal fidelity</span>
            <select
              aria-label="Thermal Fidelity"
              className="wb-filter-select"
              value={selectedThermalFidelity}
              onChange={(event) => {
                void handleThermalFidelityChange(event.target.value);
              }}
              disabled={switchingThermalFidelity}
            >
              {selectableThermalFidelityOptions.map((option) => (
                <option key={option} value={option}>
                  {thermalFidelityLabel(option)}
                </option>
              ))}
            </select>
          </label>
          <div className="wb-payload-fidelity-header__badge">
            <p className="wb-caption">
              {payload.thermal_fidelity_rung ?? "rung 0"} ·{" "}
              {thermalFidelityLabel(payload.thermal_fidelity_method)}
            </p>
            {payload.thermal_physics_claims.length > 0 ? (
              <p className="wb-caption">
                claims: {payload.thermal_physics_claims.join(" | ")}
              </p>
            ) : null}
            {payload.thermal_limitations.length > 0 ? (
              <p className="wb-caption">
                limits: {payload.thermal_limitations.join(" | ")}
              </p>
            ) : null}
            {payload.free_surface_flux_sensitivity ? (
              <p className="wb-caption">
                free-flyer optics:{" "}
                {payload.free_surface_flux_sensitivity.optics_source ?? "source not declared"} ·
                radiator {payload.free_surface_flux_sensitivity.nominal_radiator_area_m2?.toFixed(3) ?? "—"} m2
                {" "}nominal; larger radiator or nadir hold lowers host mean.
              </p>
            ) : null}
          </div>
        </div>
      </DecisionHeader>

      {(view === "all" || view === "survival-envelope") ? (
        <>
          <DriverStrip
            title="DRIVER STRIP"
            subtitle="Powered-science and unpowered-survival metrics remain explicit."
          >
            <AnswerStrip items={answerStripItems(payload, deltaBaseline)} />
          </DriverStrip>

          <PrimaryEvidenceRegion
            title="PRIMARY EVIDENCE: WORST-CASE GAUGE + LADDER"
            subtitle="Temperature-vs-case overview, click-to-focus transient, and tier excursion closure."
          >
            <div className="wb-filter-row">
              <label className="wb-filter-field">
                <span className="wb-filter-label">Requirement Envelope</span>
                <select
                  aria-label="Requirement Envelope"
                  className="wb-filter-select"
                  value={selectedRequirementEnvelope}
                  onChange={(event) => {
                    void handleRequirementEnvelopeChange(event.target.value);
                  }}
                  disabled={switchingEnvelope}
                >
                  <option value={MISSION_ENVELOPE_SENTINEL}>Mission spec</option>
                  {selectableRequirementEnvelopeOptions.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </label>
              <div className="wb-filter-field">
                <span className="wb-filter-label">Envelope Source</span>
                <p className="wb-caption">
                  <span className="wb-code">
                    {envelopeProvenanceLabel(payload.envelope_provenance)}
                  </span>
                </p>
                <p className="wb-caption">
                  {payload.biology_limits_source ?? "Biology limits source not provided."}
                </p>
              </div>
            </div>
            <WorstCaseGauge
              cases={payload.cases}
              tiers={payload.ladder}
              selectedCaseId={selectedCaseId}
              transient={selectedTransient}
              transientLoading={caseTransient.isLoading}
              transientError={caseTransient.error ?? null}
              freeSurfaceFluxSensitivity={payload.free_surface_flux_sensitivity}
              onSelectCase={(row) => {
                setSelectedCaseId(row.case_id);
                workspace.setInspectorItem({
                  title: `${row.case_id} thermal case`,
                  status: row.powered ? "POWERED" : "UNPOWERED",
                  value: `${row.sample_min_c?.toFixed(1) ?? "—"} to ${row.sample_max_c?.toFixed(1) ?? "—"} C`,
                  method: "Tier-3 thermal case summary with transient drill-down",
                  evidence: "payload.survival-envelope",
                  inputs: [
                    `Tier applied: ${row.tier_applied}`,
                    `Operating mode: ${row.operating_mode ?? "—"}`,
                    `Heater enabled: ${row.heater_enabled === null ? "—" : row.heater_enabled ? "yes" : "no"}`,
                    `Fidelity: ${row.fidelity_method ?? payload.thermal_fidelity_method ?? "asserted_profile"} (${row.fidelity_rung ?? payload.thermal_fidelity_rung ?? "rung 0"})`,
                    `Host mean: ${row.host_env_c === null ? "—" : `${row.host_env_c.toFixed(1)} C`}`,
                    `Host swing: ${
                      row.host_env_amplitude_k === null || row.host_env_period_min === null
                        ? "—"
                        : `±${Math.abs(row.host_env_amplitude_k).toFixed(1)} K @ ${row.host_env_period_min.toFixed(1)} min`
                    }`,
                    `Orbit drivers: beta ${row.beta_deg === null ? "—" : `${row.beta_deg.toFixed(1)} deg`} · attitude ${row.attitude ?? "—"} · eclipse ${row.eclipse_fraction === null ? "—" : row.eclipse_fraction.toFixed(2)}`,
                    `Boundary provider: ${row.provider_kind ?? "not_declared"} · source ${row.boundary_source ?? "not_declared"} · authority ${row.host_authority_state ?? "n/a"}`,
                    `Case source: ${row.source ?? row.host_profile_source ?? "not_declared"}`,
                    `Assumption class: ${row.assumption_class ?? "not_declared"}`,
                    `Time-to-limit: ${
                      row.time_to_limit_h === null ? "no crossing in simulated window" : `${row.time_to_limit_h.toFixed(2)} h`
                    }`,
                    `Crossing side: ${row.binds ?? "none"}`,
                  ],
                  provenance: [row.situation ?? "situation pending", row.binds ? `binds ${row.binds}` : "no active bind"],
                  actionToClose:
                    row.time_to_limit_h === null
                      ? "No crossing observed inside simulated duration; extend simulation window to affirm closure."
                      : `Close ${row.binds ?? "active"}-side margin for ${row.case_id} against ${row.tier_applied}.`,
                });
              }}
              onClearSelection={() => {
                setSelectedCaseId(null);
                workspace.setInspectorItem(null);
              }}
            />
            <RequirementLadder
              envelopeDisplayName={payload.envelope_display_name}
              envelopeProvenance={payload.envelope_provenance}
              tiers={payload.ladder}
              excursion={payload.excursion}
              onInspectTier={(tier) => {
                setSelectedTier(tier);
                const appliedCaseIds = Array.isArray(tier.applied_case_ids) ? tier.applied_case_ids : [];
                workspace.setInspectorItem({
                  title: `${tier.tier.toUpperCase()} tier`,
                  status: tier.is_sourced ? "SOURCED" : "OPEN",
                  value: `${tier.min_c?.toFixed(1) ?? "—"} to ${tier.max_c?.toFixed(1) ?? "—"} C`,
                  method: "Payload requirement envelope ladder tier",
                  evidence: "payload.survival-envelope",
                  inputs: [
                    `Applied to cases: ${appliedCaseIds.length > 0 ? appliedCaseIds.join(", ") : "none"}`,
                    `Recoverable: ${tier.recoverable === null ? "n/a" : tier.recoverable ? "yes" : "no"}`,
                    `Max duration: ${tier.max_duration_h === null ? "n/a" : `${tier.max_duration_h.toFixed(1)} h`}`,
                  ],
                  provenance: [tier.source || "{placeholder}"],
                  actionToClose: tier.is_sourced
                    ? "No source action required."
                    : "Obtain sourced requirement for this tier before closure.",
                });
              }}
            />
          </PrimaryEvidenceRegion>

          <SupportingEvidenceGrid
            layout="stack"
            left={(
              <EvidenceCard
                title="Supporting Evidence: Mode-Based Power Ledger"
                subtitle="Canonical per-mode payload/heater/bus/comms totals with regime-aware margins"
              >
                {payload.power_modes.length === 0 ? (
                  <p className="wb-caption">No mode power rows are available for this architecture.</p>
                ) : (
                  <table className="wb-table wb-table--dense">
                    <thead>
                      <tr>
                        <th>MODE</th>
                        <th>PAYLOAD</th>
                        <th>HEATER</th>
                        <th>BUS</th>
                        <th>COMMS</th>
                        <th>TOTAL</th>
                        <th>MARGIN</th>
                        <th>CONCERN</th>
                      </tr>
                    </thead>
                    <tbody>
                      {payload.power_modes.map((row) => (
                        <tr
                          key={row.mode_id}
                          onClick={() => {
                            workspace.setInspectorItem({
                              title: `Mode heater derivation: ${row.mode_id}`,
                              status: row.status,
                              value: row.heater_w === null ? "—" : `${row.heater_w.toFixed(2)} W`,
                              method: "power_modes heater coupling: installed × duty(case)",
                              evidence: "system.power_budget.power_modes",
                              inputs: [
                                `Regime: ${row.regime}`,
                                `Thermal case: ${row.thermal_case_id ?? "—"}`,
                                `Duty: ${row.heater_duty_fraction === null ? "—" : row.heater_duty_fraction.toFixed(3)}`,
                                `Installed heater: ${payload.heater.installed_w === null ? "—" : `${payload.heater.installed_w.toFixed(2)} W`}`,
                              ],
                              provenance: [row.thermal_case_source ?? "source unavailable"],
                              actionToClose: modeConcern(row),
                            });
                          }}
                        >
                          <td>
                            <span className="wb-code">{row.mode_id}</span>
                            <p className="wb-caption">
                              {row.regime} · case {row.thermal_case_id ?? "—"}
                            </p>
                          </td>
                          <td className="wb-num">{row.payload_w === null ? "—" : `${row.payload_w.toFixed(2)} W`}</td>
                          <td className="wb-num">{row.heater_w === null ? "—" : `${row.heater_w.toFixed(2)} W`}</td>
                          <td className="wb-num">{row.bus_w === null ? "—" : `${row.bus_w.toFixed(2)} W`}</td>
                          <td className="wb-num">{row.comms_w === null ? "—" : `${row.comms_w.toFixed(2)} W`}</td>
                          <td className="wb-num">{row.total_w === null ? "—" : `${row.total_w.toFixed(2)} W`}</td>
                          <td className="wb-num">{modeMarginLabel(row, payload)}</td>
                          <td>{modeConcern(row)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <div className="wb-payload-kit-tiles" data-testid="payload-kit-verdict-tiles">
                  <div className="wb-payload-kit-tiles__tile">
                    <p className="wb-caption">PEAK POWER</p>
                    <span className={verdictStatusClass(payload.kit_verdict.peak_status)}>
                      {verdictGlyph(payload.kit_verdict.peak_status)} {payload.kit_verdict.peak_status}
                    </span>
                    <p className="wb-caption">
                      {withWasDelta(
                        payload.kit_verdict.peak_margin_w === null
                          ? "Peak margin unavailable."
                          : `${formatSigned(payload.kit_verdict.peak_margin_w, 1, " W")} vs kit budget`,
                        payload.kit_verdict.peak_margin_w === null
                          ? null
                          : formatSigned(payload.kit_verdict.peak_margin_w, 1, " W"),
                        deltaBaseline?.kit_verdict.peak_margin_w === null ||
                        deltaBaseline?.kit_verdict.peak_margin_w === undefined
                          ? null
                          : formatSigned(deltaBaseline.kit_verdict.peak_margin_w, 1, " W"),
                      )}
                    </p>
                  </div>
                  <div className="wb-payload-kit-tiles__tile">
                    <p className="wb-caption">SURVIVAL ENERGY</p>
                    <span className={verdictStatusClass(payload.kit_verdict.survival_status)}>
                      {verdictGlyph(payload.kit_verdict.survival_status)} {payload.kit_verdict.survival_status}
                    </span>
                    <p className="wb-caption">
                      {withWasDelta(
                        payload.kit_verdict.available_survival_energy_wh === null ||
                        payload.kit_verdict.required_survival_energy_wh === null
                          ? "Survival energy budget unavailable."
                          : `${payload.kit_verdict.available_survival_energy_wh.toFixed(1)} / ${payload.kit_verdict.required_survival_energy_wh.toFixed(1)} Wh`,
                        payload.kit_verdict.available_survival_energy_wh === null ||
                        payload.kit_verdict.required_survival_energy_wh === null
                          ? null
                          : `${payload.kit_verdict.available_survival_energy_wh.toFixed(1)} / ${payload.kit_verdict.required_survival_energy_wh.toFixed(1)} Wh`,
                        deltaBaseline?.kit_verdict.available_survival_energy_wh === null ||
                        deltaBaseline?.kit_verdict.available_survival_energy_wh === undefined ||
                        deltaBaseline?.kit_verdict.required_survival_energy_wh === null ||
                        deltaBaseline?.kit_verdict.required_survival_energy_wh === undefined
                          ? null
                          : `${deltaBaseline.kit_verdict.available_survival_energy_wh.toFixed(1)} / ${deltaBaseline.kit_verdict.required_survival_energy_wh.toFixed(1)} Wh`,
                      )}
                    </p>
                  </div>
                </div>
              </EvidenceCard>
            )}
            right={(
              <EvidenceCard
                title="Supporting Evidence: Thermal↔Power Coupling"
                subtitle="Installed × duty heater coupling, required-vs-installed bound, and case drill-down"
              >
                <p className="wb-caption">
                  Heater derivation:{" "}
                  <span className="wb-code wb-code--wrap">{payload.heater.basis}</span>
                </p>
                <p className="wb-caption">
                  Installed / required:{" "}
                  <span className="wb-num">
                    {payload.heater.installed_w?.toFixed(2) ?? "—"} / {payload.heater.required_w?.toFixed(2) ?? "—"} W
                  </span>
                </p>
                <p className="wb-caption">
                  Heater source:{" "}
                  <span className="wb-code wb-code--wrap">{payload.heater.source ?? "—"}</span>
                </p>
                <p className="wb-caption">
                  Heater sufficient:{" "}
                  <span className="wb-code">
                    {payload.heater.sufficient === null ? "PENDING" : payload.heater.sufficient ? "YES" : "NO"}
                  </span>
                </p>
                <p className="wb-caption">
                  Sun-pointing basis:{" "}
                  <span className="wb-code wb-code--wrap">{payload.sun_pointing_whatif.basis}</span>
                </p>
                <p className="wb-caption">
                  Host delta:{" "}
                  <span className="wb-num">
                    {payload.sun_pointing_whatif.host_boundary_delta_c === null
                      ? "—"
                      : `${payload.sun_pointing_whatif.host_boundary_delta_c.toFixed(1)} C`}
                  </span>
                </p>
                <p className="wb-caption">
                  Survival energy:{" "}
                  <span className="wb-num">
                    {payload.survival_energy_available_wh === null || payload.survival_energy_required_wh === null
                      ? "—"
                      : `${payload.survival_energy_available_wh.toFixed(1)} / ${payload.survival_energy_required_wh.toFixed(1)} Wh`}
                  </span>
                </p>
                <p className="wb-caption">
                  Nadir TTL:{" "}
                  <span className="wb-num">
                    {payload.sun_pointing_whatif.nadir?.time_to_limit_h === null ||
                    payload.sun_pointing_whatif.nadir?.time_to_limit_h === undefined
                      ? "—"
                      : `${payload.sun_pointing_whatif.nadir.time_to_limit_h.toFixed(1)} h`}
                  </span>
                </p>
                <p className="wb-caption">
                  Sun-pointing TTL:{" "}
                  <span className="wb-num">
                    {payload.sun_pointing_whatif.sun_pointing?.time_to_limit_h === null ||
                    payload.sun_pointing_whatif.sun_pointing?.time_to_limit_h === undefined
                      ? "—"
                      : `${payload.sun_pointing_whatif.sun_pointing.time_to_limit_h.toFixed(1)} h`}
                  </span>
                </p>
                {selectedCase ? (
                  <div className="wb-basis-stack">
                    <p className="wb-caption">
                      Focus case: <span className="wb-code">{selectedCase.case_id}</span> ·{" "}
                      {selectedCase.situation ?? "situation pending"}
                    </p>
                    <p className="wb-caption">
                      Applicable tier: <span className="wb-code">{selectedCase.tier_applied}</span>
                    </p>
                    <p className="wb-caption">
                      Time-to-limit:{" "}
                      <span className="wb-num">
                        {selectedCase.time_to_limit_h === null
                          ? "no crossing in simulated window"
                          : `${selectedCase.time_to_limit_h.toFixed(2)} h`}
                      </span>
                    </p>
                    <p className="wb-caption">
                      Crossing:{" "}
                      <span className="wb-code">
                        {selectedTransient?.crossing_side
                          ? `${selectedTransient.crossing_side} @ ${selectedTransient.crossing_temp_c?.toFixed(1) ?? "—"} C`
                          : "none"}
                      </span>
                    </p>
                    <p className="wb-caption">
                      Margin contribution:{" "}
                      <span className="wb-num">
                        hot {formatSigned(selectedCase.hot_margin_k, 1, " K")} · cold{" "}
                        {formatSigned(selectedCase.cold_margin_k, 1, " K")}
                      </span>
                    </p>
                    <p className="wb-caption">
                      Source:{" "}
                      <span className="wb-code wb-code--wrap">
                        {selectedCase.source ?? selectedCase.host_profile_source ?? "—"}
                      </span>
                    </p>
                    <p className="wb-caption">
                      Assumption class:{" "}
                      <span className="wb-code">{selectedCase.assumption_class ?? "—"}</span>
                    </p>
                  </div>
                ) : (
                  <p className="wb-caption">Select a case to inspect transient crossing and margin contribution.</p>
                )}
                {selected ? (
                  <div className="wb-basis-stack">
                    <p className="wb-caption">
                      Selected tier: <span className="wb-code">{selected.tier.toUpperCase()}</span>
                    </p>
                    <p className="wb-caption">
                      Kind: <span className="wb-code">{selected.kind}</span>
                    </p>
                    <p className="wb-caption">
                      Source: <span className="wb-code wb-code--wrap">{selected.source || "{placeholder}"}</span>
                    </p>
                    <p className="wb-caption">
                      Applied to cases:{" "}
                      <span className="wb-code wb-code--wrap">
                        {selectedAppliedCaseIds.length > 0 ? selectedAppliedCaseIds.join(", ") : "none"}
                      </span>
                    </p>
                  </div>
                ) : null}
              </EvidenceCard>
            )}
          />

          <ClosureActionsPanel
            title="OPEN ITEMS"
            subtitle="Unsourced tiers and negative/unknown margins remain explicit closure actions."
          >
            <OpenItemsList title="Payload Survival Actions" items={openItems(payload)} layout="cards" />
          </ClosureActionsPanel>
        </>
      ) : null}

      <RawEvidenceDrawer
        title="Payload survival evidence payload"
        subtitle="Raw response backing the payload survival envelope board"
      >
        <pre className="wb-code">{JSON.stringify(payload, null, 2)}</pre>
      </RawEvidenceDrawer>
    </div>
  );
}
