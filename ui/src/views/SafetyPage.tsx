import { useEffect, useState } from "react";

import type {
  AnalysisResultRecord,
  AnalysisStatus,
  MissionClosureEvidenceV2Response,
  RecoveryTargetingEvidence,
  SafetyReentryEvidenceV2Response,
} from "../api/contracts";
import { platformApiClient } from "../api/client";
import type { AnswerStripItem } from "../components/AnswerStrip";
import { AnswerStrip } from "../components/AnswerStrip";
import { InspectButton } from "../components/InspectButton";
import { RawEvidenceDrawer } from "../components/RawEvidenceDrawer";
import { ResultRecordCard } from "../components/ResultRecordCard";
import { StatusChip } from "../components/StatusChip";
import type { UqMode } from "../components/UqModeFilter";
import { UqModeFilter } from "../components/UqModeFilter";
import { PlotlyFigure } from "../components/charts/PlotlyFigure";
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

type SafetyPageView = "all" | "reentry-safety" | "orbital-spectrum";

type SafetyWorkflowPayload = {
  blockers: string[];
  statusCounts: Record<AnalysisStatus, number>;
  expectedCasualty: AnalysisResultRecord | null;
  debrisLifetime: AnalysisResultRecord | null;
  spectrumPosture: AnalysisResultRecord | null;
};

type SafetyMatrixRow = {
  key: string;
  driver: string;
  current: string;
  gate: string;
  evidence: string;
  status: AnalysisStatus;
};

const REENTRY_STAGE_KEYS = new Set(["eip", "targeting", "footprint", "ec"]);
const ORBITAL_STAGE_KEYS = new Set(["debris", "spectrum"]);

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

function formatEc(value: number | null): string {
  if (value === null) return "—";
  return value.toExponential(2);
}

function formatCoord(value: number | null): string {
  if (value === null) return "—";
  return `${value.toFixed(3)}°`;
}

function answerStripItems(
  payload: SafetyWorkflowPayload,
  view: SafetyPageView,
  recoveryTargeting: RecoveryTargetingEvidence | null,
): AnswerStripItem[] {
  const ec = asNumber(payload.expectedCasualty?.values?.expected_casualty_ec);
  const debrisMargin = asNumber(payload.debrisLifetime?.values?.margin_yr);
  const debrisThreshold = asNumber(payload.debrisLifetime?.values?.threshold_yr);
  const openDependencies = asNumber(payload.spectrumPosture?.values?.open_dependency_count);
  const rfPhases = asNumber(payload.spectrumPosture?.values?.rf_phase_count);
  const items: AnswerStripItem[] = [
    ...(recoveryTargeting
      ? [
          {
            key: "targeting",
            label: "Recovery Targeting",
            value:
              recoveryTargeting.containment_probability === null
                ? "OPEN"
                : `${(recoveryTargeting.containment_probability * 100).toFixed(1)}% inside`,
            detail: `${(recoveryTargeting.containment_threshold * 100).toFixed(0)}% Azores zone gate`,
            status: recoveryTargeting.status,
          } satisfies AnswerStripItem,
        ]
      : []),
    {
      key: "ec",
      label: "Ec Headline",
      value: formatEc(ec),
      detail: "FAA gate: <= 1.0e-4",
      status: payload.expectedCasualty?.status,
    },
    {
      key: "debris",
      label: "Debris Margin",
      value: `${formatSigned(debrisMargin, 1)} yr`,
      detail:
        debrisThreshold !== null
          ? `vs ${debrisThreshold.toFixed(0)} yr threshold`
          : "lifetime compliance threshold",
      status: payload.debrisLifetime?.status,
    },
    {
      key: "spectrum",
      label: "Spectrum Dependencies",
      value: openDependencies !== null ? `${openDependencies.toFixed(0)} open` : "—",
      detail: rfPhases !== null ? `${rfPhases.toFixed(0)} RF phases` : "dependency posture",
      status: payload.spectrumPosture?.status,
    },
  ];
  if (view === "reentry-safety") {
    return items.filter((item) => item.key === "targeting" || item.key === "ec");
  }
  if (view === "orbital-spectrum") return items.filter((item) => item.key !== "ec");
  return items;
}

function safetyMatrixRows(
  payload: SafetyWorkflowPayload,
  view: SafetyPageView = "all",
): SafetyMatrixRow[] {
  return [
    {
      key: "ec",
      driver: "Ec <= FAA 1e-4",
      current: formatEc(asNumber(payload.expectedCasualty?.values?.expected_casualty_ec)),
      gate: "<= 1.0e-4",
      evidence: "safety.expected_casualty_ec",
      status: payload.expectedCasualty?.status ?? "not_run",
    },
    {
      key: "debris",
      driver: "Lifetime <= 25 years",
      current: `${round(asNumber(payload.debrisLifetime?.values?.lifetime_solar_min_yr), 1)} yr`,
      gate: "<= 25 yr",
      evidence: "regulatory.debris_lifetime",
      status: payload.debrisLifetime?.status ?? "not_run",
    },
    {
      key: "spectrum",
      driver: "Spectrum Dependencies Closed",
      current: `${round(asNumber(payload.spectrumPosture?.values?.open_dependency_count), 0)} open`,
      gate: "0 open dependencies",
      evidence: "regulatory.spectrum_posture",
      status: payload.spectrumPosture?.status ?? "not_run",
    },
  ].filter((row) =>
    view === "reentry-safety"
      ? row.key === "ec"
      : view === "orbital-spectrum"
        ? ORBITAL_STAGE_KEYS.has(row.key)
        : true,
  );
}

function isUnresolvedStatus(status: AnalysisStatus): boolean {
  return (
    status === "warning" ||
    status === "failed" ||
    status === "blocked" ||
    status === "not_run" ||
    status === "unsupported"
  );
}

type ArgumentStage = {
  key: string;
  stage: string;
  question: string;
  claim: string;
  evidence: string;
  status: AnalysisStatus;
  action: string;
  owner: string;
  dueDate: string;
  gate: string;
};

function argumentChainRows(
  payload: SafetyWorkflowPayload,
  recoveryTargeting: RecoveryTargetingEvidence | null,
): ArgumentStage[] {
  return [
    {
      key: "eip",
      stage: "EIP basis from mission trajectory",
      question: "Is the inherited EIP basis traceable to a mission result id and assumptions?",
      claim: "Mission trajectory evidence is inherited with run context and uncertainty assumptions.",
      evidence: "mission.orbital_lifetime + mission.entry_trajectory",
      status: payload.debrisLifetime?.status ?? "not_run",
      action: "Publish inherited mission EIP result id, assumptions, and uncertainty envelope in the safety pack.",
      owner: "Mission analysis lead",
      dueDate: "Before safety package freeze",
      gate: "Mission -> Safety handover",
    },
    ...(recoveryTargeting
      ? [
          {
            key: "targeting",
            stage: "Azores recovery targeting",
            question:
              "Does the selected launch orbit and de-orbit solution contain the landing footprint inside the maritime recovery zone?",
            claim:
              "Plane access, burn geometry, EIP and landing dispersion form one traceable targeting chain.",
            evidence: "mission.recovery_targeting + safety.reentry_dispersion",
            status: recoveryTargeting.status,
            action:
              "Supply the provider state vector and close guidance-qualified cross-track/descent dispersion to the declared containment threshold.",
            owner: "Mission targeting and GNC",
            dueDate: "Before targeting qualification",
            gate: "Controlled recovery containment",
          } satisfies ArgumentStage,
        ]
      : []),
    {
      key: "footprint",
      stage: "Landing footprint / dispersion",
      question: "Does the landing ellipse remain credible under propagated dispersion assumptions?",
      claim: "Ground-track and dispersion evidence provide a regulator-facing landing footprint basis.",
      evidence: "plot:safety.reentry_dispersion + mission.groundtrack",
      status: payload.expectedCasualty?.status ?? "not_run",
      action: "Attach the active landing ellipse figure with method notes and population/recovery coupling.",
      owner: "Re-entry safety lead",
      dueDate: "Before FAA pre-application",
      gate: "Re-entry evidence",
    },
    {
      key: "ec",
      stage: "Ec / ground risk posture",
      question: "Is Ec applicability and threshold posture explicit for this architecture?",
      claim: "Ec result is either compliant or explicitly marked not applicable with rationale.",
      evidence: "safety.expected_casualty_ec",
      status: payload.expectedCasualty?.status ?? "not_run",
      action: "Document Ec applicability, threshold basis, and assumptions in the regulator-facing narrative.",
      owner: "Safety case lead",
      dueDate: "Before regulator review gate",
      gate: "Ground risk argument",
    },
    {
      key: "debris",
      stage: "Debris lifetime closure",
      question: "Is debris lifetime closure backed by disposal ownership and threshold provenance?",
      claim: "Lifetime evidence is presented against the 25-year threshold with ownership traceability.",
      evidence: "regulatory.debris_lifetime",
      status: payload.debrisLifetime?.status ?? "not_run",
      action: "Resolve disposal ownership for 25-year closure argument.",
      owner: "Orbital sustainability lead",
      dueDate: "Before safety package freeze",
      gate: "Orbital sustainability",
    },
    {
      key: "spectrum",
      stage: "Spectrum dependencies",
      question: "Are spectrum dependencies and filing owners fully allocated?",
      claim: "Spectrum dependency chain has accountable owners and closure dates.",
      evidence: "regulatory.spectrum_posture",
      status: payload.spectrumPosture?.status ?? "not_run",
      action: "Close host/operator dependency chain and filing owner.",
      owner: "Spectrum lead",
      dueDate: "Before filings package submission",
      gate: "Spectrum filings",
    },
  ];
}

type RegulatoryCasePosition = {
  verdict: "CLOSED" | "OPEN" | "HOLD";
  confidence: "high" | "medium" | "low";
  unresolvedStages: ArgumentStage[];
  criticalBlocker: string;
};

function buildRegulatoryCasePosition(
  stages: ArgumentStage[],
  blockers: string[],
): RegulatoryCasePosition {
  const unresolvedStages = stages.filter((stage) => isUnresolvedStatus(stage.status));
  const hasHardStop = unresolvedStages.some(
    (stage) => stage.status === "failed" || stage.status === "blocked",
  );

  const verdict: "CLOSED" | "OPEN" | "HOLD" = hasHardStop
    ? "HOLD"
    : unresolvedStages.length > 0
      ? "OPEN"
      : "CLOSED";

  const confidence: "high" | "medium" | "low" =
    verdict === "CLOSED" ? "high" : unresolvedStages.length <= 2 ? "medium" : "low";

  return {
    verdict,
    confidence,
    unresolvedStages,
    criticalBlocker:
      blockers[0] ?? unresolvedStages[0]?.stage ?? "No active blocker.",
  };
}

function stageEvidenceFacts(
  payload: SafetyWorkflowPayload,
  stageKey: string,
  reentryEvidence: SafetyReentryEvidenceV2Response | null,
): string[] {
  if (stageKey === "eip") {
    const sigmaText =
      reentryEvidence?.eip_sigma_level === null
        ? "sigma=not specified"
        : `sigma=${round(reentryEvidence?.eip_sigma_level ?? null, 1)}`;
    return [
      `Solar-min lifetime: ${round(asNumber(payload.debrisLifetime?.values?.lifetime_solar_min_yr), 1)} yr`,
      `Threshold: ${round(asNumber(payload.debrisLifetime?.values?.threshold_yr), 0)} yr`,
      `EIP definition: ${reentryEvidence?.eip_definition ?? "Not published"}`,
      `Confidence basis: ${reentryEvidence?.eip_confidence_basis ?? "Not published"} (${sigmaText})`,
      `Entry interface altitude: ${
        reentryEvidence?.entry_interface_altitude_km === null
          ? "—"
          : `${round(reentryEvidence?.entry_interface_altitude_km ?? null, 1)} km`
      }`,
      `EIP coordinates: ${formatCoord(reentryEvidence?.eip_lat_deg ?? null)}, ${formatCoord(reentryEvidence?.eip_lon_deg ?? null)}`,
      "Inherited from mission trajectory basis.",
    ];
  }
  if (stageKey === "footprint") {
    return [
      `Recovery distance from EIP: ${round(reentryEvidence?.recovery_distance_km ?? null, 1)} km`,
      `2σ landing ellipse area: ${round(reentryEvidence?.ellipse_area_km2 ?? null, 2)} km²`,
      `Nominal FPA/velocity: ${
        reentryEvidence?.nominal_fpa_deg === null ||
        reentryEvidence?.nominal_velocity_ms === null
          ? "—"
          : `${round(reentryEvidence?.nominal_fpa_deg ?? null, 2)} deg @ ${round(reentryEvidence?.nominal_velocity_ms ?? null, 1)} m/s`
      }`,
      `Ballistic coefficient: ${
        reentryEvidence?.ballistic_coefficient_kg_m2 === null
          ? "—"
          : `${round(reentryEvidence?.ballistic_coefficient_kg_m2 ?? null, 2)} kg/m²`
      }`,
      `Population basis: ${reentryEvidence?.population_zone ?? "Not mapped"}`,
    ];
  }
  if (stageKey === "ec") {
    return [
      `Expected casualty Ec: ${formatEc(asNumber(payload.expectedCasualty?.values?.expected_casualty_ec))}`,
      "FAA gate: <= 1.0e-4 where applicable.",
      `Ec margin to threshold: ${formatEc(reentryEvidence?.expected_casualty_margin ?? null)}`,
    ];
  }
  if (stageKey === "debris") {
    return [
      `Lifetime margin: ${formatSigned(asNumber(payload.debrisLifetime?.values?.margin_yr), 1)} yr`,
      "25-year regulator threshold evidence required.",
      "Disposal owner and authority must be named.",
    ];
  }
  if (stageKey === "spectrum") {
    return [
      `Open dependencies: ${round(asNumber(payload.spectrumPosture?.values?.open_dependency_count), 0)}`,
      `RF phases in scope: ${round(asNumber(payload.spectrumPosture?.values?.rf_phase_count), 0)}`,
      "Host/operator filing ownership must be explicit.",
    ];
  }
  return ["No stage evidence available."];
}

function uqModeToApiMode(
  mode: UqMode,
): "nominal" | "range" | "distribution" | "sensitivity" {
  if (mode === "Nominal") return "nominal";
  if (mode === "Range") return "range";
  if (mode === "Sensitivity") return "sensitivity";
  return "distribution";
}

async function loadSafetyWorkflow(): Promise<SafetyWorkflowPayload> {
  const closure = await platformApiClient.getClosure();
  const [expectedCasualty, debrisLifetime, spectrumPosture] =
    await Promise.allSettled([
      platformApiClient.getResultById("safety.expected_casualty_ec"),
      platformApiClient.getResultById("regulatory.debris_lifetime"),
      platformApiClient.getResultById("regulatory.spectrum_posture"),
    ]);

  return {
    blockers: closure.blockers,
    statusCounts: closure.status_counts,
    expectedCasualty:
      expectedCasualty.status === "fulfilled" ? expectedCasualty.value : null,
    debrisLifetime: debrisLifetime.status === "fulfilled" ? debrisLifetime.value : null,
    spectrumPosture:
      spectrumPosture.status === "fulfilled" ? spectrumPosture.value : null,
  };
}

function heading(view: SafetyPageView): { section: string; title: string } {
  if (view === "reentry-safety") return { section: "Safety / Regulatory", title: "Re-entry Safety" };
  if (view === "orbital-spectrum") return { section: "Safety / Regulatory", title: "Orbital / Spectrum" };
  return { section: "Safety / Regulatory", title: "Orbital Sustainability & Safety" };
}

function uqModeToPlotMode(
  mode: UqMode,
): "nom" | "range" | "distribution" | "sensitivity" {
  if (mode === "Nominal") return "nom";
  if (mode === "Range") return "range";
  if (mode === "Sensitivity") return "sensitivity";
  return "distribution";
}

function isReentryNotApplicableError(message: string): boolean {
  return message.includes("Re-entry Safety is not applicable to the selected scenario");
}

function filterStagesForView(
  stages: ArgumentStage[],
  view: SafetyPageView,
): ArgumentStage[] {
  if (view === "orbital-spectrum") {
    return stages.filter((stage) => ORBITAL_STAGE_KEYS.has(stage.key));
  }
  if (view === "reentry-safety") {
    return stages.filter((stage) => REENTRY_STAGE_KEYS.has(stage.key));
  }
  return stages;
}

type OrbitalComplianceRow = {
  key: string;
  stage: string;
  current: string;
  gate: string;
  evidence: string;
  status: AnalysisStatus;
  owner: string;
  dueDate: string;
  action: string;
};

function orbitalComplianceRows(
  payload: SafetyWorkflowPayload,
  stages: ArgumentStage[],
): OrbitalComplianceRow[] {
  const matrixByKey = new Map(
    safetyMatrixRows(payload, "orbital-spectrum").map((row) => [row.key, row] as const),
  );
  return stages
    .filter((stage) => ORBITAL_STAGE_KEYS.has(stage.key))
    .map((stage) => {
      const matrixRow = matrixByKey.get(stage.key);
      return {
        key: stage.key,
        stage: stage.stage,
        current: matrixRow?.current ?? "—",
        gate: matrixRow?.gate ?? "—",
        evidence: stage.evidence,
        status: stage.status,
        owner: stage.owner,
        dueDate: stage.dueDate,
        action: stage.action,
      };
    });
}

export default function SafetyPage({
  view = "all",
}: {
  view?: SafetyPageView;
}): JSX.Element {
  const workspace = useWorkspaceContext();
  const inspect = workspace.setInspectorItem;
  const [safetyUqMode, setSafetyUqMode] = useState<UqMode>(workspace.uqMode);
  const uqPlotMode = uqModeToPlotMode(safetyUqMode);
  const uqApiMode = uqModeToApiMode(safetyUqMode);
  const cacheScope = `${workspace.scenario}|${safetyUqMode}|${workspace.refreshToken}`;
  const workflow = useApiResource(loadSafetyWorkflow, [workspace.refreshToken], {
    keepPreviousData: true,
    cacheKey: `safety-workflow:${cacheScope}`,
  });
  const missionClosure = useApiResource(
    () =>
      platformApiClient.getMissionClosureEvidence(
        workspace.scenario || undefined,
        uqApiMode,
      ),
    [workspace.scenario, uqApiMode, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `safety-mission-closure:${cacheScope}`,
    },
  );
  const dispersionPlot = useApiResource(
    () =>
      platformApiClient.getSafetyReentryDispersionPlot(
        uqPlotMode,
        workspace.scenario || undefined,
      ),
    [uqPlotMode, workspace.scenario, workspace.refreshToken],
    {
      cacheKey: `safety-dispersion-plot:${cacheScope}|${uqPlotMode}`,
    },
  );
  const reentryEvidence = useApiResource(
    () => platformApiClient.getSafetyReentryEvidence(workspace.scenario || undefined),
    [workspace.scenario, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `safety-reentry-evidence:${cacheScope}`,
    },
  );
  const label = heading(view);
  const showReentry = view === "all" || view === "reentry-safety";
  const showOrbitalSpectrum = view === "all" || view === "orbital-spectrum";
  const recoveryTargeting = reentryEvidence.data?.recovery_targeting ?? null;
  const argumentRows = workflow.data
    ? argumentChainRows(workflow.data, recoveryTargeting)
    : [];
  const scopedArgumentRows = filterStagesForView(argumentRows, view);
  const orbitalRows = workflow.data
    ? orbitalComplianceRows(workflow.data, scopedArgumentRows)
    : [];
  const casePosition = workflow.data
    ? buildRegulatoryCasePosition(scopedArgumentRows, workflow.data.blockers)
    : null;
  const [activeStageKey, setActiveStageKey] = useState<string>("");
  useEffect(() => {
    if (scopedArgumentRows.length === 0) {
      setActiveStageKey("");
      return;
    }
    if (scopedArgumentRows.some((stage) => stage.key === activeStageKey)) {
      return;
    }
    const preferred = scopedArgumentRows.find((stage) => isUnresolvedStatus(stage.status));
    setActiveStageKey(preferred?.key ?? scopedArgumentRows[0].key);
  }, [activeStageKey, scopedArgumentRows]);
  const activeStage =
    scopedArgumentRows.find((row) => row.key === activeStageKey) ?? scopedArgumentRows[0] ?? null;
  const pageTitle =
    view === "all" ? label.title : showReentry ? "Re-entry Safety" : "Orbital / Spectrum";
  const nativeSafetyEvidence =
    reentryEvidence.data?.evidence_authority === "native"
      ? reentryEvidence.data
      : null;
  const nativeControlledReturn = nativeSafetyEvidence?.controlled_return ?? null;
  const pageQuestion = showReentry
    ? nativeSafetyEvidence
      ? "Does the active body-scoped return chain provide regulator-credible trajectory, recovery-authority, containment, and casualty evidence?"
      : "Is the re-entry safety argument regulator-ready from inherited EIP through landing ellipse and Ec posture?"
    : "Are orbital sustainability and spectrum dependencies physically and technically closed?";
  const pageCriticalBlocker = casePosition?.criticalBlocker ?? "No active blocker.";
  const primaryEvidenceTitle = showReentry
    ? nativeSafetyEvidence
      ? "PRIMARY EVIDENCE: ACTIVE BODY-SCOPED RETURN CHAIN"
      : "PRIMARY EVIDENCE: EIP -> LANDING ELLIPSE REGULATORY CHAIN"
    : "PRIMARY EVIDENCE: ORBITAL + SPECTRUM COMPLIANCE ARGUMENT";
  const activeStageFacts =
    workflow.data && activeStage
      ? stageEvidenceFacts(workflow.data, activeStage.key, reentryEvidence.data)
      : [];
  const missionClosureData: MissionClosureEvidenceV2Response | null = missionClosure.data;

  if (showReentry && reentryEvidence.error) {
    const isNotApplicable = isReentryNotApplicableError(reentryEvidence.error);
    return (
      <section className="wb-page">
        <header className="wb-page__header">
          <p className="wb-section-header">{label.section}</p>
        </header>
        <DecisionHeader
          section={label.section}
          title={pageTitle}
          question={
            isNotApplicable
              ? "Is a re-entry safety argument applicable to the active scenario?"
              : pageQuestion
          }
          verdict={isNotApplicable ? "NOT APPLICABLE" : "UNVERIFIED"}
          confidence={isNotApplicable ? "high" : "low"}
          criticalBlocker={
            isNotApplicable
              ? undefined
              : "The authoritative re-entry safety evidence could not be loaded."
          }
        />
        <PrimaryEvidenceRegion
          title={isNotApplicable ? "APPLICABILITY" : "RE-ENTRY SAFETY EVIDENCE UNAVAILABLE"}
          subtitle="Authoritative Re-entry Safety API response"
        >
          <p className="wb-caption">{reentryEvidence.error}</p>
        </PrimaryEvidenceRegion>
      </section>
    );
  }

  return (
    <section className="wb-page">
      <header className="wb-page__header">
        <p className="wb-section-header">{label.section}</p>
      </header>

      {workflow.isLoading ? <ApiLoadingCard label="safety workflow" /> : null}
      {workflow.error ? <ApiErrorCard message={workflow.error} /> : null}
      {workflow.data ? (
        <>
          <UqModeFilter value={safetyUqMode} onChange={setSafetyUqMode} />
          <DecisionHeader
            section={label.section}
            title={pageTitle}
            question={pageQuestion}
            verdict={nativeSafetyEvidence?.verdict ?? casePosition?.verdict ?? "OPEN"}
            confidence={nativeSafetyEvidence?.confidence ?? casePosition?.confidence ?? "low"}
            criticalBlocker={nativeSafetyEvidence?.critical_blocker ?? pageCriticalBlocker}
          />
          {showReentry && reentryEvidence.data?.legacy_adapter_id ? (
            <p className="wb-caption">
              Legacy controlled-return projection: <span className="wb-code">
                {reentryEvidence.data.legacy_adapter_id}
              </span>. This compatibility path is scenario-declared and does not
              represent the native body-scoped P2–P6 evidence contract.
            </p>
          ) : null}

          <DriverStrip
            title="Driver Strip"
            subtitle={
              showReentry
                ? "Physics closure across recovery targeting, landing dispersion, and Ec"
                : "Physics and engineering closure across debris lifetime and spectrum dependencies"
            }
          >
            <AnswerStrip
              items={
                nativeSafetyEvidence && showReentry
                  ? nativeSafetyEvidence.decision_drivers.slice(0, 5).map((driver) => ({
                      key: driver.key,
                      label: driver.label,
                      value: driver.value,
                      detail: driver.detail,
                      status: driver.status,
                    }))
                  : answerStripItems(workflow.data, view, recoveryTargeting)
              }
            />
          </DriverStrip>

          <PrimaryEvidenceRegion
            title={primaryEvidenceTitle}
            subtitle={`UQ mode: ${safetyUqMode}`}
          >
            {showReentry ? (
              <>
                <p className="wb-chart__title">Mission Handoff Trace</p>
                {missionClosure.isLoading ? <ApiLoadingCard label="mission closure handoff evidence" /> : null}
                {missionClosure.error ? <ApiErrorCard message={missionClosure.error} /> : null}
                {missionClosureData ? (
                  <div className="wb-safety-handoff-grid">
                    <article className="wb-safety-handoff-card">
                      <p className="wb-safety-handoff-card__label">Selected Concept</p>
                      <p className="wb-num">{missionClosureData.selected_concept}</p>
                    </article>
                    <article className="wb-safety-handoff-card">
                      <p className="wb-safety-handoff-card__label">Launch / External Platform</p>
                      <p className="wb-code wb-code--wrap">
                        {missionClosureData.orbit_access.launch_vehicle ?? "—"} |{" "}
                        {missionClosureData.orbit_access.selected_platform_vendor
                          ? `${missionClosureData.orbit_access.selected_platform_vendor} ${missionClosureData.orbit_access.selected_platform_model ?? ""}`.trim()
                          : "—"}
                      </p>
                    </article>
                    <article className="wb-safety-handoff-card">
                      <p className="wb-safety-handoff-card__label">Visibility Handoff ID</p>
                      <p className="wb-code wb-code--wrap">
                        {missionClosureData.visibility_handoff_result_id ?? "—"}
                      </p>
                    </article>
                    <article className="wb-safety-handoff-card">
                      <p className="wb-safety-handoff-card__label">Safety Handoff ID</p>
                      <p className="wb-code wb-code--wrap">
                        {missionClosureData.safety_handoff_result_id ?? "—"}
                      </p>
                    </article>
                  </div>
                ) : null}
                {dispersionPlot.isLoading ? <ApiLoadingCard label="re-entry dispersion plot" /> : null}
                {dispersionPlot.error ? <ApiErrorCard message={dispersionPlot.error} /> : null}
                {dispersionPlot.data ? (
                  <>
                    <div className="wb-inline-action">
                      <InspectButton
                        onClick={() =>
                          inspect({
                            title: "Re-entry Dispersion Plot",
                            status: dispersionPlot.data!.mode,
                            method: nativeControlledReturn
                              ? "P6 correlated footprint offsets projected from each parent P5 nominal touchdown."
                              : "Monte Carlo touchdown offsets projected around EIP/groundtrack.",
                            provenance: dispersionPlot.data!.notes,
                            actionToClose:
                              "Confirm landing ellipse basis and acceptable casualty posture.",
                          })
                        }
                      />
                    </div>
                    {nativeControlledReturn && dispersionPlot.data.notes.length > 0 ? (
                      <p className="wb-caption">
                        {dispersionPlot.data.notes[dispersionPlot.data.notes.length - 1]}
                      </p>
                    ) : null}
                    <PlotlyFigure
                      figure={dispersionPlot.data.figure}
                      height={520}
                      showModeBar
                    />
                  </>
                ) : null}
                <p className="wb-chart__title">Footprint Coupling Snapshot</p>
                {reentryEvidence.isLoading ? <ApiLoadingCard label="re-entry coupling evidence" /> : null}
                {reentryEvidence.error ? <ApiErrorCard message={reentryEvidence.error} /> : null}
                {reentryEvidence.data ? (
                  <>
                    <div className="wb-inline-action">
                      <InspectButton
                        onClick={() =>
                          inspect({
                            title: "Footprint Coupling",
                            status:
                              nativeSafetyEvidence?.verdict ??
                              workflow.data?.expectedCasualty?.status ??
                              "not_run",
                            method: nativeControlledReturn
                              ? "Descriptor-bound P2–P6 trajectory, descent, recovery-package, and correlated-dispersion evidence."
                              : "Derived from selected-scenario groundtrack (EIP/recovery), dispersion sigma, and population-zone basis.",
                            evidence:
                              reentryEvidence.data!.dispersion_result_id ??
                              "safety.reentry_dispersion",
                            inputs: nativeControlledReturn
                              ? [
                                  `Active run: ${nativeControlledReturn.run_context.run_id}`,
                                  `Body: ${nativeControlledReturn.body_id}`,
                                  `Parent lineages: ${nativeControlledReturn.populations.entry_descent_lineage_count}`,
                                  `P6 samples: ${nativeControlledReturn.populations.coupled_sample_count}`,
                                  `Recovery geometry: ${nativeControlledReturn.recovery.geometry_status}`,
                                ]
                              : [
                                  `EIP: ${formatCoord(reentryEvidence.data!.eip_lat_deg)}, ${formatCoord(reentryEvidence.data!.eip_lon_deg)}`,
                                  `Recovery distance: ${round(reentryEvidence.data!.recovery_distance_km, 1)} km`,
                                  `Ellipse area (2σ): ${round(reentryEvidence.data!.ellipse_area_km2, 2)} km²`,
                                  `Population zone: ${reentryEvidence.data!.population_zone ?? "Not mapped"}`,
                                ],
                            provenance: reentryEvidence.data!.notes,
                            actionToClose: nativeSafetyEvidence?.critical_blocker
                              ? nativeSafetyEvidence.critical_blocker
                              : "Confirm FAA assumption basis for landing ellipse and attach population/recovery coupling source.",
                          })
                        }
                      />
                    </div>
                    {nativeControlledReturn ? (
                      <table className="wb-table wb-table--dense">
                        <thead>
                          <tr>
                            <th>METRIC</th>
                            <th>VALUE</th>
                            <th>SOURCE</th>
                          </tr>
                        </thead>
                        <tbody>
                          <tr>
                            <td>Evidence authority</td>
                            <td>Native body-scoped chain</td>
                            <td className="wb-code">scenario.native_output_contract</td>
                          </tr>
                          <tr>
                            <td>Active workspace / body</td>
                            <td className="wb-code wb-code--wrap">
                              {nativeControlledReturn.run_context.run_id} / {nativeControlledReturn.body_id}
                            </td>
                            <td className="wb-code">run_context</td>
                          </tr>
                          <tr>
                            <td>Entry/descent parent lineages</td>
                            <td className="wb-num">
                              {nativeControlledReturn.populations.entry_descent_lineage_count}
                            </td>
                            <td className="wb-code">mission.entry_descent + safety.landing_containment</td>
                          </tr>
                          <tr>
                            <td>Correlated dispersion samples</td>
                            <td className="wb-num">
                              {nativeControlledReturn.populations.coupled_sample_count} samples from {nativeControlledReturn.populations.coupled_parent_lineage_count} parent lineages
                            </td>
                            <td className="wb-code">mission.coupled_dispersion</td>
                          </tr>
                          <tr>
                            <td>Recovery geometry</td>
                            <td>
                              {nativeControlledReturn.recovery.area_id} · {nativeControlledReturn.recovery.geometry_status}
                            </td>
                            <td>
                              <StatusChip
                                status={
                                  nativeSafetyEvidence?.decision_drivers.find(
                                    (driver) => driver.key === "recovery_geometry",
                                  )?.status ?? "not_run"
                                }
                              />
                            </td>
                          </tr>
                          <tr>
                            <td>Containment</td>
                            <td>{nativeControlledReturn.recovery.containment_status}</td>
                            <td className="wb-code">mission.coupled_dispersion</td>
                          </tr>
                          <tr>
                            <td>Evidence-group digest</td>
                            <td className="wb-code wb-code--wrap">
                              {nativeControlledReturn.group_digest}
                            </td>
                            <td className="wb-code">active P2–P6 group</td>
                          </tr>
                        </tbody>
                      </table>
                    ) : (
                    <table className="wb-table wb-table--dense">
                      <thead>
                        <tr>
                          <th>METRIC</th>
                          <th>VALUE</th>
                          <th>SOURCE</th>
                        </tr>
                      </thead>
                      <tbody>
                        {reentryEvidence.data.recovery_targeting ? (
                          <>
                            <tr>
                              <td>Controlled recovery target</td>
                              <td>
                                {reentryEvidence.data.recovery_targeting.zone_label} · {reentryEvidence.data.recovery_targeting.zone_maturity}
                              </td>
                              <td className="wb-code">mission.recovery_targeting</td>
                            </tr>
                            <tr>
                              <td>Selected-orbit plane access</td>
                              <td className="wb-num">
                                {reentryEvidence.data.recovery_targeting.plane_access
                                  ? `reachable (${formatSigned(reentryEvidence.data.recovery_targeting.plane_access_margin_deg, 2)} deg margin)`
                                  : `not reachable (${formatSigned(reentryEvidence.data.recovery_targeting.plane_access_margin_deg, 2)} deg)`}
                              </td>
                              <td className="wb-code">selected launch orbit</td>
                            </tr>
                            <tr>
                              <td>Landing-zone containment</td>
                              <td className="wb-num">
                                {reentryEvidence.data.recovery_targeting.containment_probability === null
                                  ? "—"
                                  : `${(100 * reentryEvidence.data.recovery_targeting.containment_probability).toFixed(1)}% vs ${(100 * reentryEvidence.data.recovery_targeting.containment_threshold).toFixed(0)}% threshold`}
                              </td>
                              <td className="wb-code">safety.reentry_dispersion → recovery polygon</td>
                            </tr>
                            <tr>
                              <td>Targeting qualification boundary</td>
                              <td>
                                {reentryEvidence.data.recovery_targeting.targeting_closed
                                  ? "Targeting chain closed"
                                  : "Screening only — provider state vector and guided cross-range/descent qualification remain open"}
                              </td>
                              <td>
                                <StatusChip status={reentryEvidence.data.recovery_targeting.status} />
                              </td>
                            </tr>
                            {reentryEvidence.data.return_vehicle_guidance_targeting ? (
                              <tr>
                                <td>Guidance-targeting boundary</td>
                                <td>
                                  {String(
                                    (reentryEvidence.data.return_vehicle_guidance_targeting.values as Record<string, unknown>).boundary ??
                                      "Guidance authority is not declared.",
                                  )}
                                </td>
                                <td>
                                  <StatusChip status={reentryEvidence.data.return_vehicle_guidance_targeting.status} />
                                </td>
                              </tr>
                            ) : null}
                          </>
                        ) : null}
                        <tr>
                          <td>EIP definition</td>
                          <td>{reentryEvidence.data.eip_definition ?? "—"}</td>
                          <td className="wb-code">
                            {reentryEvidence.data.eip_source_result_ids.length > 0
                              ? reentryEvidence.data.eip_source_result_ids.join(", ")
                              : "mission.entry_corridor + mission.deorbit_disposal"}
                          </td>
                        </tr>
                        <tr>
                          <td>EIP confidence/statistical basis</td>
                          <td>
                            {reentryEvidence.data.eip_confidence_basis ?? "—"}
                            {reentryEvidence.data.eip_sigma_level !== null
                              ? ` (sigma=${round(reentryEvidence.data.eip_sigma_level, 1)})`
                              : ""}
                          </td>
                          <td className="wb-code">safety.reentry_dispersion</td>
                        </tr>
                        <tr>
                          <td>Entry interface altitude</td>
                          <td className="wb-num">
                            {reentryEvidence.data.entry_interface_altitude_km === null
                              ? "—"
                              : `${round(reentryEvidence.data.entry_interface_altitude_km, 1)} km`}
                          </td>
                          <td className="wb-code">mission.entry_corridor</td>
                        </tr>
                        <tr>
                          <td>EIP (lat, lon)</td>
                          <td className="wb-num">
                            {formatCoord(reentryEvidence.data.eip_lat_deg)}, {formatCoord(reentryEvidence.data.eip_lon_deg)}
                          </td>
                          <td className="wb-code">mission.groundtrack (selected scenario)</td>
                        </tr>
                        <tr>
                          <td>Nominal entry FPA / velocity</td>
                          <td className="wb-num">
                            {reentryEvidence.data.nominal_fpa_deg === null ||
                            reentryEvidence.data.nominal_velocity_ms === null
                              ? "—"
                              : `${round(reentryEvidence.data.nominal_fpa_deg, 2)} deg @ ${round(reentryEvidence.data.nominal_velocity_ms, 1)} m/s`}
                          </td>
                          <td className="wb-code">mission.entry_corridor</td>
                        </tr>
                        <tr>
                          <td>Ballistic coefficient</td>
                          <td className="wb-num">
                            {reentryEvidence.data.ballistic_coefficient_kg_m2 === null
                              ? "—"
                              : `${round(reentryEvidence.data.ballistic_coefficient_kg_m2, 2)} kg/m²`}
                          </td>
                          <td className="wb-code">mission.orbital_lifetime</td>
                        </tr>
                        <tr>
                          <td>Entry mass / Cd / diameter</td>
                          <td className="wb-num">
                            {reentryEvidence.data.entry_mass_kg === null &&
                            reentryEvidence.data.drag_coefficient_cd === null &&
                            reentryEvidence.data.reference_diameter_m === null
                              ? "—"
                              : `${round(reentryEvidence.data.entry_mass_kg, 2)} kg | Cd ${round(reentryEvidence.data.drag_coefficient_cd, 3)} | D ${round(reentryEvidence.data.reference_diameter_m, 3)} m`}
                          </td>
                          <td className="wb-code">mission.entry_trajectory / mission config</td>
                        </tr>
                        <tr>
                          <td>Recovery zone center</td>
                          <td className="wb-num">
                            {formatCoord(reentryEvidence.data.recovery_lat_deg)}, {formatCoord(reentryEvidence.data.recovery_lon_deg)}
                          </td>
                          <td className="wb-code">MISSION.recovery_zone</td>
                        </tr>
                        <tr>
                          <td>EIP to recovery distance</td>
                          <td className="wb-num">{`${round(reentryEvidence.data.recovery_distance_km, 1)} km`}</td>
                          <td className="wb-code">great-circle projection</td>
                        </tr>
                        <tr>
                          <td>2σ landing ellipse (major x minor)</td>
                          <td className="wb-num">
                            {`${round(reentryEvidence.data.ellipse_major_axis_m, 0)} m x ${round(reentryEvidence.data.ellipse_minor_axis_m, 0)} m`}
                          </td>
                          <td className="wb-code">safety.reentry_dispersion.sigma_lat/lon</td>
                        </tr>
                        <tr>
                          <td>2σ ellipse area</td>
                          <td className="wb-num">{`${round(reentryEvidence.data.ellipse_area_km2, 2)} km²`}</td>
                          <td className="wb-code">pi*(2sigma_lat)*(2sigma_lon)</td>
                        </tr>
                        <tr>
                          <td>Population basis</td>
                          <td>{reentryEvidence.data.population_zone ?? "Not mapped"}</td>
                          <td className="wb-code">data/environments/population.yaml</td>
                        </tr>
                        <tr>
                          <td>Estimated population in 2σ ellipse</td>
                          <td className="wb-num">
                            {round(reentryEvidence.data.estimated_population_in_ellipse, 2)}
                          </td>
                          <td className="wb-code">density x ellipse area</td>
                        </tr>
                        <tr>
                          <td>Ec threshold margin</td>
                          <td className="wb-num">
                            {formatEc(reentryEvidence.data.expected_casualty_margin)}
                          </td>
                          <td className="wb-code">1.0e-4 - expected_casualty_ec</td>
                        </tr>
                      </tbody>
                    </table>
                    )}
                  </>
                ) : null}
                    {!nativeSafetyEvidence ? (
                    <table className="wb-table wb-table--dense">
                      <thead>
                        <tr>
                          <th>STAGE</th>
                          <th>STATUS</th>
                          <th>EVIDENCE</th>
                          <th>ACTION TO CLOSE</th>
                        </tr>
                      </thead>
                      <tbody>
                        {scopedArgumentRows.map((row) => (
                          <tr key={row.key}>
                            <td>{row.stage}</td>
                            <td>
                              <StatusChip status={row.status} />
                            </td>
                            <td className="wb-code">{row.evidence}</td>
                            <td>{row.action}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    ) : null}
              </>
            ) : (
              <>
                <p className="wb-chart__title">Orbital Compliance Chain</p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>STAGE</th>
                      <th>CURRENT</th>
                      <th>GATE</th>
                      <th>STATUS</th>
                      <th>EVIDENCE</th>
                      <th>ACTION TO CLOSE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {orbitalRows.map((row) => (
                      <tr key={`orbital-primary-${row.key}`}>
                        <td>{row.stage}</td>
                        <td className="wb-num">{row.current}</td>
                        <td>{row.gate}</td>
                        <td>
                          <StatusChip status={row.status} />
                        </td>
                        <td className="wb-code">{row.evidence}</td>
                        <td>{row.action}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="wb-chart__title">Technical Evidence Inspection</p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>STAGE</th>
                      <th>CURRENT</th>
                      <th>EVIDENCE</th>
                      <th>INSPECT</th>
                    </tr>
                  </thead>
                  <tbody>
                    {orbitalRows.map((row) => (
                      <tr key={`orbital-owner-${row.key}`}>
                        <td>{row.stage}</td>
                        <td>{row.current}</td>
                        <td className="wb-code">{row.evidence}</td>
                        <td>
                          <InspectButton
                            onClick={() =>
                              inspect({
                                title: `Orbital/Spectrum Stage: ${row.stage}`,
                                status: row.status,
                                evidence: row.evidence,
                                method:
                                  "Physics and engineering evidence supporting orbital/spectrum closure.",
                                inputs: [`Current: ${row.current}`, `Technical criterion: ${row.gate}`],
                                actionToClose: row.action,
                              })
                            }
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </PrimaryEvidenceRegion>

          {!nativeSafetyEvidence || !showReentry ? (
          <SupportingEvidenceGrid
            left={(
              <>
                <p className="wb-chart__title">Regulatory Driver Snapshot</p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>DRIVER</th>
                      <th>CURRENT</th>
                      <th>GATE</th>
                      <th>STATUS</th>
                      <th>EVIDENCE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {safetyMatrixRows(workflow.data, view).map((row) => (
                      <tr key={`support-${row.key}`}>
                        <td>{row.driver}</td>
                        <td className="wb-num">{row.current}</td>
                        <td>{row.gate}</td>
                        <td>
                          <StatusChip status={row.status} />
                        </td>
                        <td className="wb-code">{row.evidence}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
            right={(
              <>
                <p className="wb-chart__title">Regulator Threshold Snapshot</p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>METRIC</th>
                      <th>CURRENT</th>
                      <th>THRESHOLD</th>
                      <th>STATUS</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>Expected casualty Ec</td>
                      <td className="wb-num">
                        {formatEc(asNumber(workflow.data.expectedCasualty?.values?.expected_casualty_ec))}
                      </td>
                      <td className="wb-code">1.0e-4</td>
                      <td>
                        <StatusChip status={workflow.data.expectedCasualty?.status ?? "not_run"} />
                      </td>
                    </tr>
                    <tr>
                      <td>Solar-min lifetime</td>
                      <td className="wb-num">
                        {`${round(asNumber(workflow.data.debrisLifetime?.values?.lifetime_solar_min_yr), 1)} yr`}
                      </td>
                      <td className="wb-code">
                        {`${round(asNumber(workflow.data.debrisLifetime?.values?.threshold_yr), 0)} yr`}
                      </td>
                      <td>
                        <StatusChip status={workflow.data.debrisLifetime?.status ?? "not_run"} />
                      </td>
                    </tr>
                  </tbody>
                </table>
                {showReentry ? (
                  <>
                    <p className="wb-chart__title">Population Zone Basis</p>
                    {reentryEvidence.data &&
                    reentryEvidence.data.eip_lat_deg !== null &&
                    reentryEvidence.data.eip_lon_deg !== null &&
                    reentryEvidence.data.ellipse_area_km2 !== null &&
                    reentryEvidence.data.population_zones.length > 0 ? (
                      <table className="wb-table wb-table--dense">
                        <thead>
                          <tr>
                            <th>ZONE</th>
                            <th>DIST TO EIP</th>
                            <th>DENSITY</th>
                            <th>MATCH</th>
                          </tr>
                        </thead>
                        <tbody>
                          {reentryEvidence.data.population_zones.slice(0, 3).map((zone) => (
                            <tr key={zone.zone_id}>
                              <td>{zone.name}</td>
                              <td className="wb-num">{`${round(zone.distance_to_eip_km, 1)} km`}</td>
                              <td className="wb-num">{`${round(zone.population_density_per_km2, 2)} /km²`}</td>
                              <td>
                                <StatusChip status={zone.matched ? "valid" : "warning"} />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    ) : (
                      <p className="wb-caption">
                        Population-zone basis unavailable; active EIP, footprint, and regulator-facing density evidence are required.
                      </p>
                    )}
                  </>
                ) : null}
                {showOrbitalSpectrum && !showReentry ? (
                  <>
                    <p className="wb-chart__title">Orbital/Spectrum Delivery Snapshot</p>
                    <table className="wb-table wb-table--dense">
                      <thead>
                        <tr>
                          <th>METRIC</th>
                          <th>CURRENT</th>
                          <th>STATUS</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>Spectrum dependencies</td>
                          <td className="wb-num">
                            {`${round(asNumber(workflow.data.spectrumPosture?.values?.open_dependency_count), 0)} open`}
                          </td>
                          <td>
                            <StatusChip status={workflow.data.spectrumPosture?.status ?? "not_run"} />
                          </td>
                        </tr>
                        <tr>
                          <td>RF phases in scope</td>
                          <td className="wb-num">
                            {round(asNumber(workflow.data.spectrumPosture?.values?.rf_phase_count), 0)}
                          </td>
                          <td>
                            <StatusChip status={workflow.data.spectrumPosture?.status ?? "not_run"} />
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </>
                ) : null}
                {showReentry && activeStage ? (
                  <>
                    <p className="wb-chart__title">Active Regulator Stage</p>
                    <p className="wb-caption">
                      Stage: <span className="wb-code">{activeStage.stage}</span>
                    </p>
                    <p className="wb-caption">{activeStage.question}</p>
                    <table className="wb-table wb-table--dense">
                      <thead>
                        <tr>
                          <th>EVIDENCE FACTS</th>
                        </tr>
                      </thead>
                      <tbody>
                        {activeStageFacts.map((fact) => (
                          <tr key={`${activeStage.key}-${fact}`}>
                            <td>{fact}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <div className="wb-inline-action">
                      <InspectButton
                        onClick={() =>
                          inspect({
                            title: `Safety Stage: ${activeStage.stage}`,
                            status: activeStage.status,
                            evidence: activeStage.evidence,
                            method: activeStage.claim,
                            inputs: activeStageFacts,
                            actionToClose: activeStage.action,
                          })
                        }
                      />
                    </div>
                  </>
                ) : null}
                {casePosition ? (
                  <p className="wb-caption">
                    Critical blocker: <span className="wb-code">{casePosition.criticalBlocker}</span>
                  </p>
                ) : null}
              </>
            )}
          />
          ) : null}

          <ClosureActionsPanel
            title="Engineering Evidence Gaps"
            subtitle="Unresolved technical evidence and the analysis needed to close it"
          >
            <table className="wb-table wb-table--dense">
              <thead>
                <tr>
                  <th>ANALYSIS AREA</th>
                  <th>STATUS</th>
                  <th>EVIDENCE</th>
                  <th>TECHNICAL WORK TO CLOSE</th>
                </tr>
              </thead>
              <tbody>
                {nativeSafetyEvidence
                  ? nativeSafetyEvidence.decision_drivers
                      .filter((driver) => isUnresolvedStatus(driver.status))
                      .map((driver) => (
                        <tr key={`native-gap-${driver.key}`}>
                          <td>{driver.label}</td>
                          <td><StatusChip status={driver.status} /></td>
                          <td className="wb-code">{driver.evidence}</td>
                          <td>{driver.action_to_close}</td>
                        </tr>
                      ))
                  : scopedArgumentRows
                      .filter((row) => isUnresolvedStatus(row.status))
                      .map((row) => (
                        <tr key={`gap-${row.key}`}>
                          <td>{row.stage}</td>
                          <td><StatusChip status={row.status} /></td>
                          <td className="wb-code">{row.evidence}</td>
                          <td>{row.action}</td>
                        </tr>
                      ))}
              </tbody>
            </table>
          </ClosureActionsPanel>

          {(showReentry || showOrbitalSpectrum) ? (
            <RawEvidenceDrawer
              title="Raw Safety/Regulatory Evidence"
              subtitle="Detailed result-store records (on demand)"
            >
              {showReentry && nativeControlledReturn ? (
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr><th>ACTIVE EVIDENCE GROUP</th><th>VALUE</th></tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>Run</td>
                      <td className="wb-code wb-code--wrap">{nativeControlledReturn.run_context.run_id}</td>
                    </tr>
                    <tr>
                      <td>Body</td>
                      <td className="wb-code">{nativeControlledReturn.body_id}</td>
                    </tr>
                    <tr>
                      <td>Digest</td>
                      <td className="wb-code wb-code--wrap">{nativeControlledReturn.group_digest}</td>
                    </tr>
                    <tr>
                      <td>Records</td>
                      <td className="wb-code wb-code--wrap">
                        {nativeControlledReturn.evidence.flatMap((item) => item.record_ids).join(", ")}
                      </td>
                    </tr>
                  </tbody>
                </table>
              ) : showReentry && workflow.data.expectedCasualty ? (
                <ResultRecordCard
                  title="Expected Casualty (Ec)"
                  subtitle="result id: safety.expected_casualty_ec"
                  record={workflow.data.expectedCasualty}
                />
              ) : showReentry ? (
                <ApiErrorCard message="safety.expected_casualty_ec record not found." />
              ) : null}

              {(!nativeSafetyEvidence || !showReentry) &&
              (showReentry || showOrbitalSpectrum) &&
              workflow.data.debrisLifetime ? (
                <ResultRecordCard
                  title="Debris Lifetime Posture"
                  subtitle="result id: regulatory.debris_lifetime"
                  record={workflow.data.debrisLifetime}
                />
              ) : (!nativeSafetyEvidence || !showReentry) &&
                (showReentry || showOrbitalSpectrum) ? (
                <ApiErrorCard message="regulatory.debris_lifetime record not found." />
              ) : null}

              {showOrbitalSpectrum && workflow.data.spectrumPosture ? (
                <ResultRecordCard
                  title="Spectrum Posture"
                  subtitle="result id: regulatory.spectrum_posture"
                  record={workflow.data.spectrumPosture}
                />
              ) : showOrbitalSpectrum ? (
                <ApiErrorCard message="regulatory.spectrum_posture record not found." />
              ) : null}
            </RawEvidenceDrawer>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
