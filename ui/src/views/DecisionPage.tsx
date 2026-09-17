import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type {
  AnalysisStatus,
  ArchitectureClosureSummary,
  ArchitectureCompatibilityV2Response,
  ClosureBlockerDetail,
  ClosureDriverDetail,
  ClosureResponse,
  ControlledReturnDecisionEvidence,
  DomainClosureInsight,
  GateConclusion,
} from "../api/contracts";
import { platformApiClient } from "../api/client";
import type { AnswerStripItem } from "../components/AnswerStrip";
import { AnswerStrip } from "../components/AnswerStrip";
import { EvidenceCard } from "../components/EvidenceCard";
import { InspectButton } from "../components/InspectButton";
import type { OpenItem } from "../components/OpenItemsList";
import { OpenItemsList } from "../components/OpenItemsList";
import { StatusChip } from "../components/StatusChip";
import type { UqMode } from "../components/UqModeFilter";
import { UqModeFilter } from "../components/UqModeFilter";
import { ConopsPhaseMatrix } from "../components/conops/ConopsPhaseMatrix";
import { ConopsPhaseAuthority } from "../components/conops/ConopsPhaseAuthority";
import { ConopsPhaseStrip } from "../components/conops/ConopsPhaseStrip";
import { ConopsTimeline } from "../components/conops/ConopsTimeline";
import {
  ClosureActionsPanel,
  DecisionHeader,
  DriverStrip,
  LinkedEvidenceBoard,
  PrimaryEvidenceRegion,
} from "../components/workflow/WorkflowPrimitives";
import { ApiErrorCard, ApiLoadingCard } from "../components/StateCards";
import { useApiResource } from "../hooks/useApiResource";
import { useWorkspaceContext } from "../shell/workspaceContext";
import { isConopsCockpitEnabled } from "../config/featureFlags";

type DecisionPageView = "architecture" | "gate-readiness";
type DecisionDomain = "mission" | "system" | "safety_reg" | "programme";
type TriadState = "CLOSED" | "OPEN" | "INFEASIBLE" | "NA";

type DecisionDriverDetail = {
  domain: DecisionDomain;
  resultId: string;
  moduleId: string;
  status: AnalysisStatus;
  driver: string;
  actionHint: string;
  evidencePath: string;
};

type DecisionBlockerDetail = {
  domain: DecisionDomain;
  resultId: string;
  moduleId: string;
  status: AnalysisStatus;
  blocker: string;
  actionHint: string;
  evidencePath: string;
};

type DecisionWorkflowPayload = {
  gateName: string;
  gateDefinition: string;
  gateConclusion: GateConclusion;
  controlledReturn: ControlledReturnDecisionEvidence | null;
  blockers: string[];
  blockerDetails: DecisionBlockerDetail[];
  architectureSummaries: ArchitectureClosureSummary[];
  domainStatus: Record<DecisionDomain, AnalysisStatus>;
  domainWarnings: Record<DecisionDomain, number>;
  domainTotals: Record<DecisionDomain, number>;
  domainTopDrivers: Record<DecisionDomain, string>;
  domainTopDriverResultId: Record<DecisionDomain, string | null>;
};

type GateReadinessRow = {
  key: DecisionDomain;
  label: string;
  status: AnalysisStatus;
  warningCount: number;
  totalCount: number;
  evidenceMaturity: string;
  primaryDriver: string;
  primaryDriverResultId: string | null;
  owner: string;
  action: string;
};

function decisionDomainFromRaw(raw: string): DecisionDomain | null {
  if (raw === "mission") return "mission";
  if (raw === "system") return "system";
  if (raw === "programme") return "programme";
  if (raw === "safety" || raw === "regulatory" || raw === "safety_reg") return "safety_reg";
  return null;
}

function statusFromRaw(value: string): AnalysisStatus {
  const normalized = value.trim().toLowerCase();
  if (
    normalized === "valid" ||
    normalized === "warning" ||
    normalized === "failed" ||
    normalized === "not_applicable" ||
    normalized === "not_run" ||
    normalized === "blocked" ||
    normalized === "unsupported"
  ) {
    return normalized;
  }
  return "not_run";
}

function statusFromTriad(value: TriadState): AnalysisStatus {
  if (value === "CLOSED") return "valid";
  if (value === "OPEN") return "warning";
  if (value === "INFEASIBLE") return "failed";
  return "not_run";
}

function mapBlockerDetails(details: ClosureBlockerDetail[] | undefined): DecisionBlockerDetail[] {
  if (!Array.isArray(details)) return [];
  return details
    .map((item) => {
      const domain = decisionDomainFromRaw(item.domain);
      if (!domain) return null;
      return {
        domain,
        resultId: item.result_id,
        moduleId: item.module_id,
        status: statusFromRaw(item.status),
        blocker: item.blocker,
        actionHint: item.action_hint,
        evidencePath: item.evidence_path,
      } satisfies DecisionBlockerDetail;
    })
    .filter((item): item is DecisionBlockerDetail => item !== null);
}

function mapDriverDetails(details: ClosureDriverDetail[] | undefined): DecisionDriverDetail[] {
  if (!Array.isArray(details)) return [];
  return details
    .map((item) => {
      const domain = decisionDomainFromRaw(item.domain);
      if (!domain) return null;
      return {
        domain,
        resultId: item.result_id,
        moduleId: item.module_id,
        status: statusFromRaw(item.status),
        driver: item.driver,
        actionHint: item.action_hint,
        evidencePath: item.evidence_path,
      } satisfies DecisionDriverDetail;
    })
    .filter((item): item is DecisionDriverDetail => item !== null);
}

function deriveDomainInsights(
  rawInsights: DomainClosureInsight[] | undefined,
  driverDetails: DecisionDriverDetail[],
): {
  topDrivers: Record<DecisionDomain, string>;
  topResultIds: Record<DecisionDomain, string | null>;
} {
  const topDrivers: Record<DecisionDomain, string> = {
    mission: "No open drivers.",
    system: "No open drivers.",
    safety_reg: "No open drivers.",
    programme: "No open drivers.",
  };
  const topResultIds: Record<DecisionDomain, string | null> = {
    mission: null,
    system: null,
    safety_reg: null,
    programme: null,
  };
  if (Array.isArray(rawInsights)) {
    for (const insight of rawInsights) {
      const key = decisionDomainFromRaw(insight.domain);
      if (!key) continue;
      if (insight.top_driver) topDrivers[key] = insight.top_driver;
      topResultIds[key] = insight.top_result_id;
    }
  }
  for (const detail of driverDetails) {
    if (!topResultIds[detail.domain]) {
      topDrivers[detail.domain] = detail.driver;
      topResultIds[detail.domain] = detail.resultId;
    }
  }
  return { topDrivers, topResultIds };
}

function buildGatePayload(closure: ClosureResponse): DecisionWorkflowPayload {
  const byDomain = new Map(closure.domains.map((row) => [row.domain, row]));
  const safety = byDomain.get("safety");
  const regulatory = byDomain.get("regulatory");
  const mission = byDomain.get("mission");
  const system = byDomain.get("system");
  const programme = byDomain.get("programme");
  const driverDetails = mapDriverDetails(closure.driver_details);
  const domainInsights = deriveDomainInsights(closure.domain_insights, driverDetails);
  const controllingDomain = closure.gate_conclusion.controlling_domain;
  if (controllingDomain && closure.gate_conclusion.controlling_result_id) {
    domainInsights.topDrivers[controllingDomain] =
      closure.gate_conclusion.controlling_driver;
    domainInsights.topResultIds[controllingDomain] =
      closure.gate_conclusion.controlling_result_id;
  }
  return {
    gateName: closure.gate_name || "SRR Concept Carry-Forward",
    gateDefinition:
      closure.gate_definition ||
      "System Requirements Review carry-forward gate across mission, system, safety/regulatory, and programme evidence.",
    gateConclusion: closure.gate_conclusion,
    controlledReturn: closure.controlled_return,
    blockers: closure.blockers,
    blockerDetails: mapBlockerDetails(closure.blocker_details),
    architectureSummaries: closure.architecture_summaries ?? [],
    domainStatus: closure.gate_conclusion.domain_statuses,
    domainWarnings: {
      mission: mission?.warning ?? 0,
      system: system?.warning ?? 0,
      safety_reg: (safety?.warning ?? 0) + (regulatory?.warning ?? 0),
      programme: programme?.warning ?? 0,
    },
    domainTotals: {
      mission: mission?.total ?? 0,
      system: system?.total ?? 0,
      safety_reg: (safety?.total ?? 0) + (regulatory?.total ?? 0),
      programme: programme?.total ?? 0,
    },
    domainTopDrivers: domainInsights.topDrivers,
    domainTopDriverResultId: domainInsights.topResultIds,
  };
}

async function loadDecisionWorkflow(): Promise<DecisionWorkflowPayload> {
  const closure = await platformApiClient.getClosure();
  return buildGatePayload(closure);
}

function gateEvidenceMaturity(status: AnalysisStatus, warningCount: number, totalCount: number): string {
  if (totalCount <= 0) return "Not evaluated";
  if (status === "valid" && warningCount === 0) return "Gate-ready evidence";
  if (status === "warning" && warningCount <= 1) return "Partial evidence";
  if (status === "warning") return "Needs closure";
  if (status === "failed" || status === "blocked") return "Not gate-ready";
  if (status === "unsupported") return "Unsupported";
  if (status === "not_applicable") return "Not applicable";
  return "Not evaluated";
}

function gateAction(status: AnalysisStatus): string {
  if (status === "valid") return "Carry to gate pack";
  if (status === "warning") return "Close warning drivers";
  if (status === "blocked") return "Resolve blocker and rerun";
  if (status === "failed") return "Recover failed requirement";
  if (status === "unsupported") return "Add supported analysis path";
  if (status === "not_applicable") return "Record N/A rationale";
  return "Run missing analyses";
}

function gateReadinessRows(payload: DecisionWorkflowPayload): GateReadinessRow[] {
  const orderedDomains: Array<{ key: DecisionDomain; label: string; owner: string }> = [
    { key: "mission", label: "Mission", owner: "Mission lead" },
    { key: "system", label: "System", owner: "System lead" },
    { key: "safety_reg", label: "Safety/Regulatory", owner: "Safety & Regulatory lead" },
    { key: "programme", label: "Programme", owner: "Programme lead" },
  ];
  return orderedDomains.map((domain) => {
    const status = payload.domainStatus[domain.key];
    const warningCount = payload.domainWarnings[domain.key];
    const totalCount = payload.domainTotals[domain.key];
    return {
      key: domain.key,
      label: domain.label,
      status,
      warningCount,
      totalCount,
      evidenceMaturity: gateEvidenceMaturity(status, warningCount, totalCount),
      primaryDriver: payload.domainTopDrivers[domain.key],
      primaryDriverResultId: payload.domainTopDriverResultId[domain.key],
      owner: domain.owner,
      action: gateAction(status),
    };
  });
}

function gateAnswerStripItems(payload: DecisionWorkflowPayload): AnswerStripItem[] {
  const conclusion = payload.gateConclusion;
  return [
    {
      key: "decision",
      label: "Decision",
      value: conclusion.verdict,
      detail: conclusion.controlling_result_id ?? "No controlling result",
      status: conclusion.status,
    },
    {
      key: "open-domains",
      label: "Open Domains",
      value: `${conclusion.open_domain_count}`,
      detail: "non-valid gate domains",
      status: conclusion.open_domain_count > 0 ? "warning" : "valid",
    },
    {
      key: "blockers",
      label: "Critical Blockers",
      value: `${conclusion.blocker_count}`,
      detail: "gate-level blockers in closure payload",
      status: conclusion.blocker_count > 0 ? "blocked" : "valid",
    },
  ];
}

function gateOpenItems(payload: DecisionWorkflowPayload): OpenItem[] {
  const items: OpenItem[] = [];
  for (const blocker of payload.blockerDetails) {
    items.push({
      key: `blocker-${blocker.resultId}`,
      text: blocker.blocker,
      owner: "Chief Engineer",
      dueDate: "Before gate rerun",
      gate: "SRR",
      evidence: blocker.resultId,
      status: blocker.status,
    });
  }
  return items;
}

function uqModeToApiMode(
  mode: UqMode,
): "nominal" | "range" | "distribution" | "sensitivity" {
  if (mode === "Nominal") return "nominal";
  if (mode === "Range") return "range";
  if (mode === "Sensitivity") return "sensitivity";
  return "distribution";
}

function compatibilityDecisionLabel(decision: string): string {
  if (decision === "compatible") return "COMPATIBLE";
  if (decision === "conditional") return "CONDITIONAL";
  if (decision === "incompatible") return "INCOMPATIBLE";
  return "INCOMPLETE";
}

function compatibilityStatusToAnalysisStatus(status: string): AnalysisStatus {
  if (
    status === "valid" ||
    status === "warning" ||
    status === "failed" ||
    status === "not_applicable" ||
    status === "not_run" ||
    status === "blocked" ||
    status === "unsupported"
  ) {
    return status;
  }
  return "not_run";
}

function triadGlyph(state: TriadState): string {
  if (state === "CLOSED") return "●";
  if (state === "OPEN") return "▲";
  if (state === "INFEASIBLE") return "✕";
  return "○";
}

function triadStatusClass(state: TriadState): string {
  if (state === "CLOSED") return "wb-status wb-status--valid";
  if (state === "OPEN") return "wb-status wb-status--warning";
  if (state === "INFEASIBLE") return "wb-status wb-status--failed";
  return "wb-status wb-status--not_run";
}

function triadValue(state: TriadState, deferred: boolean): JSX.Element {
  if (deferred) {
    return <span className="wb-caption">○ select to evaluate</span>;
  }
  return (
    <span className={triadStatusClass(state)}>
      {triadGlyph(state)} {state}
    </span>
  );
}

function evidenceLevelChip(evidenceLevel: "full" | "screening"): JSX.Element {
  const statusClass =
    evidenceLevel === "full" ? "wb-status wb-status--valid" : "wb-status wb-status--warning";
  return <span className={statusClass}>{evidenceLevel === "full" ? "FULL" : "SCREENING"}</span>;
}

function compatibilityAnswerStripItems(payload: ArchitectureCompatibilityV2Response): AnswerStripItem[] {
  const blockers = payload.compatibility_rows.filter((row) => row.state === "failed").length;
  const open = payload.compatibility_rows.filter(
    (row) => row.state === "warning" || row.state === "blocked" || row.state === "not_run",
  ).length;
  const workarounds = payload.compatibility_rows.filter((row) => row.has_workaround).length;
  return [
    {
      key: "decision",
      label: "Decision",
      value: compatibilityDecisionLabel(payload.decision),
      detail: "criticality-aware compatibility rollup",
      status:
        payload.decision === "compatible"
          ? "valid"
          : payload.decision === "conditional"
            ? "warning"
            : payload.decision === "incompatible"
              ? "failed"
              : "blocked",
    },
    {
      key: "open",
      label: "Open Interfaces",
      value: `${open}`,
      detail: "warning/blocked/not-run rows",
      status: open > 0 ? "warning" : "valid",
    },
    {
      key: "blockers",
      label: "Hard Blockers",
      value: `${blockers}`,
      detail: "failed compatibility rows",
      status: blockers > 0 ? "failed" : "valid",
    },
    {
      key: "workarounds",
      label: "Workarounds",
      value: `${workarounds}`,
      detail: "rows operating with workaround assumptions",
      status: workarounds > 0 ? "warning" : "valid",
    },
  ];
}

function compatibilityOpenItems(payload: ArchitectureCompatibilityV2Response): OpenItem[] {
  return payload.open_interface_challenges.map((challenge, index) => ({
    key: challenge.key || `compat-open-${index}`,
    text: challenge.challenge,
    owner: challenge.owner || "systems",
    dueDate: "Before architecture freeze",
    gate: "Architecture compatibility",
    evidence: challenge.evidence_result_id || challenge.area,
    status: compatibilityStatusToAnalysisStatus(challenge.severity === "high" ? "blocked" : "warning"),
  }));
}

export default function DecisionPage({
  view = "architecture",
}: {
  view?: DecisionPageView;
}): JSX.Element {
  const workspace = useWorkspaceContext();
  const conopsCockpitEnabled = isConopsCockpitEnabled();
  const architectureViewDisabledByFlag = view === "architecture" && !conopsCockpitEnabled;
  const isGateReadinessView = view === "gate-readiness" || architectureViewDisabledByFlag;
  const inspect = workspace.setInspectorItem;
  const [architectureUqMode, setArchitectureUqMode] = useState<UqMode>(workspace.uqMode);
  const [selectingArchitecture, setSelectingArchitecture] = useState<string | null>(null);

  const gateWorkflow = useApiResource(loadDecisionWorkflow, [workspace.refreshToken], {
    keepPreviousData: true,
    cacheKey: `decision-gate:${workspace.scenario}|${workspace.refreshToken}`,
  });
  const architectureUqApiMode = uqModeToApiMode(architectureUqMode);
  const compatibility = useApiResource(
    () =>
      platformApiClient.getArchitectureCompatibility(
        workspace.scenario || undefined,
        workspace.launchVehicle || undefined,
        workspace.hostPlatformKey || undefined,
        architectureUqApiMode,
      ),
    [
      workspace.scenario,
      workspace.launchVehicle,
      workspace.hostPlatformKey,
      workspace.refreshToken,
      architectureUqApiMode,
    ],
    {
      keepPreviousData: true,
      cacheKey: `decision-compatibility:${workspace.scenario}|${workspace.refreshToken}|${architectureUqApiMode}`,
    },
  );
  const conops = useApiResource(
    () =>
      platformApiClient.getConops(
        workspace.scenario || undefined,
        workspace.launchVehicle || undefined,
        workspace.hostPlatformKey || undefined,
        architectureUqApiMode,
      ),
    [
      workspace.scenario,
      workspace.launchVehicle,
      workspace.hostPlatformKey,
      workspace.refreshToken,
      architectureUqApiMode,
    ],
    {
      keepPreviousData: true,
      cacheKey: `decision-conops:${workspace.scenario}|${workspace.launchVehicle}|${workspace.hostPlatformKey}|${architectureUqApiMode}|${workspace.refreshToken}`,
    },
  );
  const [selectedConopsPhaseId, setSelectedConopsPhaseId] = useState<string>("all");
  const architectureRows = gateWorkflow.data?.architectureSummaries ?? [];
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

  async function handleArchitectureSelect(architecture: string): Promise<void> {
    if (selectingArchitecture !== null) return;
    if (!architecture || architecture === workspace.scenario) return;
    setSelectingArchitecture(architecture);
    try {
      await workspace.applyScenarioSelection(
        architecture,
        workspace.launchVehicle || undefined,
        workspace.hostPlatformKey || undefined,
      );
    } finally {
      setSelectingArchitecture(null);
    }
  }

  if (isGateReadinessView) {
    const payload = gateWorkflow.data;
    return (
      <section className="wb-page">
        {gateWorkflow.isLoading ? <ApiLoadingCard label="decision workflow" /> : null}
        {gateWorkflow.error ? <ApiErrorCard message={gateWorkflow.error} /> : null}
        {payload ? (
          <>
            {architectureViewDisabledByFlag ? (
              <p className="wb-caption">
                Architecture ConOps cockpit is disabled by feature flag (`VITE_ENABLE_CONOPS_COCKPIT`).
              </p>
            ) : null}
            <DecisionHeader
              section="Decision"
              title="Gate Readiness"
              question={`${payload.gateName}: ${payload.gateDefinition}`}
              verdict={payload.gateConclusion.verdict}
              confidence={payload.gateConclusion.confidence}
              criticalBlocker={
                payload.gateConclusion.controlling_result_id
                  ? `${payload.gateConclusion.controlling_driver} (${payload.gateConclusion.controlling_result_id})`
                  : payload.gateConclusion.controlling_driver
              }
            />
            <DriverStrip title="Driver Strip" subtitle="Top-level closure pressure by domain">
              <AnswerStrip items={gateAnswerStripItems(payload)} />
            </DriverStrip>
            <PrimaryEvidenceRegion
              title={`${payload.gateName} Evidence Readiness`}
              subtitle={payload.gateDefinition}
            >
              {payload.controlledReturn ? (
                <>
                  <p className="wb-chart__title">Controlled-return evidence citation</p>
                  <div className="wb-table-wrap">
                    <table className="wb-table wb-table--dense">
                      <thead>
                        <tr>
                          <th>ACTIVE RUN / BODY</th>
                          <th>POPULATIONS</th>
                          <th>RECOVERY / CONTAINMENT</th>
                          <th>EVIDENCE GROUP</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td className="wb-code wb-code--wrap">
                            {payload.controlledReturn.run_context.run_id} / {payload.controlledReturn.body_id}
                          </td>
                          <td>
                            {payload.controlledReturn.populations.entry_descent_lineage_count} parent lineages / {" "}
                            {payload.controlledReturn.populations.coupled_sample_count} P6 samples
                          </td>
                          <td>
                            {payload.gateConclusion.controlled_return_status ? (
                              <StatusChip status={payload.gateConclusion.controlled_return_status} />
                            ) : null}{" "}
                            {payload.controlledReturn.recovery.geometry_status} / {" "}
                            {payload.controlledReturn.recovery.containment_status}
                            {payload.gateConclusion.controlled_return_driver ? (
                              <p className="wb-caption">
                                {payload.gateConclusion.controlled_return_driver}
                              </p>
                            ) : null}
                          </td>
                          <td className="wb-code wb-code--wrap">
                            {payload.controlledReturn.group_digest}
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                  <p className="wb-caption">
                    Gate Readiness cites the descriptor-bound P2–P6 group used by Mission Closure and Re-entry Safety; exploratory child runs are excluded.
                  </p>
                </>
              ) : null}
              <div className="wb-table-wrap">
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>DOMAIN</th>
                      <th>STATUS</th>
                      <th>EVIDENCE MATURITY</th>
                      <th>WARNINGS / TOTAL</th>
                      <th>PRIMARY DRIVER</th>
                      <th>OWNER</th>
                      <th>NEXT ACTION</th>
                    </tr>
                  </thead>
                  <tbody>
                    {gateReadinessRows(payload).map((row) => (
                      <tr key={row.key}>
                        <td>{row.label}</td>
                        <td><StatusChip status={row.status} /></td>
                        <td>{row.evidenceMaturity}</td>
                        <td className="wb-num">{row.warningCount} / {row.totalCount}</td>
                        <td className="wb-code wb-code--wrap">{row.primaryDriver}</td>
                        <td>{row.owner}</td>
                        <td>{row.action}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </PrimaryEvidenceRegion>
            <LinkedEvidenceBoard
              title={`${payload.gateName} Blocker Register`}
              subtitle="Explicit blocker causes with owning result records and closure actions"
            >
              <div className="wb-table-wrap">
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>DOMAIN</th>
                      <th>BLOCKER</th>
                      <th>RESULT</th>
                      <th>STATE</th>
                      <th>ACTION</th>
                    </tr>
                  </thead>
                  <tbody>
                    {payload.blockerDetails.length === 0 ? (
                      <tr>
                        <td colSpan={5}>No gate blockers detected.</td>
                      </tr>
                    ) : (
                      payload.blockerDetails.map((blocker) => (
                        <tr key={blocker.resultId}>
                          <td>{blocker.domain}</td>
                          <td className="wb-code wb-code--wrap">{blocker.blocker}</td>
                          <td className="wb-code wb-code--wrap">{blocker.resultId}</td>
                          <td><StatusChip status={blocker.status} /></td>
                          <td>{blocker.actionHint}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </LinkedEvidenceBoard>
            <ClosureActionsPanel
              title="SRR Domain Closure Actions"
              subtitle="Domain owners and actions needed before SRR / concept carry-forward approval."
            >
              <OpenItemsList title="Current Closure Actions" items={gateOpenItems(payload)} layout="cards" />
            </ClosureActionsPanel>
          </>
        ) : null}
      </section>
    );
  }

  const payload = compatibility.data;
  const conopsPayload = conops.data;
  const selectedConopsPhase =
    conopsPayload?.phases.find((phase) => phase.phase_id === selectedConopsPhaseId) ?? null;
  return (
    <section className="wb-page">
      {gateWorkflow.isLoading ? <ApiLoadingCard label="mission scenario closure matrix" /> : null}
      {gateWorkflow.error ? <ApiErrorCard message={gateWorkflow.error} /> : null}
      {compatibility.isLoading ? <ApiLoadingCard label="mission scenario compatibility workflow" /> : null}
      {compatibility.error ? <ApiErrorCard message={compatibility.error} /> : null}
      {conops.isLoading ? <ApiLoadingCard label="ConOps workflow" /> : null}
      {conops.error ? <ApiErrorCard message={conops.error} /> : null}
      {payload ? (
        <>
          <DecisionHeader
            section="Decision"
            title="Mission Scenario Compatibility"
            question={
              `Scenario: ${payload.selected_concept} | ` +
              `Launch: ${payload.selected_launch_vehicle || "—"} | ` +
              (payload.selected_host_platform_key
                ? `External platform: ${payload.selected_host_platform_key} | `
                : `Primary external interface: Launch vehicle | `) +
              `Analysis stack: ${payload.analysis_stack.name}`
            }
            verdict={compatibilityDecisionLabel(payload.decision)}
            confidence={payload.decision === "compatible" ? "high" : payload.decision === "conditional" ? "medium" : "low"}
            criticalBlocker={payload.decision_reasons[0] || "No critical blocker in current compatibility rollup."}
          />
          <DriverStrip
            title="Compatibility Driver Strip"
            subtitle="Compatibility decision, blockers, workarounds, and linked evidence posture"
          >
            <AnswerStrip items={compatibilityAnswerStripItems(payload)} />
          </DriverStrip>
          <PrimaryEvidenceRegion
            title="ConOps Accommodation"
            subtitle="Mission phase timeline and phase-filtered accommodation evidence."
          >
            <UqModeFilter value={architectureUqMode} onChange={setArchitectureUqMode} />
            {conopsPayload ? (
              <>
                <ConopsPhaseStrip
                  phases={conopsPayload.phases}
                  selectedPhaseId={selectedConopsPhaseId}
                  onSelect={setSelectedConopsPhaseId}
                />
                {selectedConopsPhase ? (
                  <ConopsPhaseAuthority
                    phase={selectedConopsPhase}
                    evidenceAuthority={conopsPayload.evidence_authority}
                    legacyAdapterId={conopsPayload.legacy_adapter_id}
                  />
                ) : (
                  <p className="wb-caption">
                    Selected phase: all phases. Use the phase strip to focus accommodation evidence.
                  </p>
                )}
                <ConopsTimeline rows={conopsPayload.timeline} />
                <p className="wb-chart__title">Phase Accommodation Matrix</p>
                <ConopsPhaseMatrix
                  phases={conopsPayload.phases}
                  interfaceRows={conopsPayload.interface_rows}
                  selectedPhaseId={selectedConopsPhaseId}
                />
                {conopsPayload.data_quality_notes.length > 0 ? (
                  <div className="wb-open-items">
                    {conopsPayload.data_quality_notes.map((note) => (
                      <p key={note} className="wb-caption">{note}</p>
                    ))}
                  </div>
                ) : null}
              </>
            ) : (
              <p className="wb-caption">ConOps response not available for this mission scenario.</p>
            )}
          </PrimaryEvidenceRegion>
          <EvidenceCard
            title="Mission Scenario Closure Matrix"
            subtitle="The selected scenario shows full payload/science evidence; the other standalone scenarios remain screening comparisons."
          >
            {architectureRows.length === 0 ? (
              <p className="wb-caption">
                Mission scenario closure summaries are not available in this result-store payload.
              </p>
            ) : (
              <div className="wb-table-wrap">
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>MISSION SCENARIO</th>
                      <th>MISSION</th>
                      <th>SYSTEM</th>
                      <th>SAFETY/REG</th>
                      <th>PROGRAMME</th>
                      <th>PAYLOAD TRIAD (BUS → PAYLOAD → SCIENCE)</th>
                      <th>ACTION</th>
                    </tr>
                  </thead>
                  <tbody>
                    {architectureRows.map((row: ArchitectureClosureSummary) => {
                      const rowDisabled = row.selected || selectingArchitecture !== null;
                      const rowIsSelecting = selectingArchitecture === row.architecture;
                      const systemStatus = row.selected
                        ? statusFromTriad(row.payload_triad.bus)
                        : statusFromRaw(row.system_status);
                      const rowClass = row.selected
                        ? "wb-row-selected wb-architecture-row"
                        : rowDisabled
                          ? "wb-architecture-row"
                          : "wb-architecture-row wb-architecture-row--clickable";
                      return (
                        <tr
                          key={row.architecture}
                          className={rowClass}
                          onClick={() => {
                            if (rowDisabled) return;
                            void handleArchitectureSelect(row.architecture);
                          }}
                          onKeyDown={(event) => {
                            if (rowDisabled) return;
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault();
                              void handleArchitectureSelect(row.architecture);
                            }
                          }}
                          role="button"
                          tabIndex={rowDisabled ? -1 : 0}
                          aria-disabled={rowDisabled}
                        >
                          <td className="wb-code wb-code--wrap">
                            {row.architecture}
                            {row.selected ? " *" : ""}
                          </td>
                          <td>
                            <StatusChip status={statusFromRaw(row.mission_status)} />
                            <p className="wb-caption">
                              {row.mission_warning_count}/{row.mission_total_count}
                            </p>
                          </td>
                          <td>
                            <StatusChip status={systemStatus} />
                            <p className="wb-caption">
                              {row.selected
                                ? "live BUS roll-up"
                                : `${row.system_warning_count}/${row.system_total_count}`}
                            </p>
                          </td>
                          <td>
                            <StatusChip status={statusFromRaw(row.safety_reg_status)} />
                            <p className="wb-caption">
                              {row.safety_reg_warning_count}/{row.safety_reg_total_count}
                            </p>
                          </td>
                          <td>
                            <StatusChip status={statusFromRaw(row.programme_status)} />
                            <p className="wb-caption">
                              {row.programme_warning_count}/{row.programme_total_count}
                            </p>
                          </td>
                          <td>
                            <div className="wb-architecture-triad">
                              <div className="wb-architecture-triad__item">
                                <p className="wb-caption">BUS</p>
                                {triadValue(row.payload_triad.bus, false)}
                              </div>
                              <div className="wb-payload-triad__arrow">-&gt;</div>
                              <div className="wb-architecture-triad__item">
                                <p className="wb-caption">PAYLOAD</p>
                                {triadValue(
                                  row.payload_triad.payload,
                                  row.payload_triad.payload_deferred,
                                )}
                              </div>
                              <div className="wb-payload-triad__arrow">-&gt;</div>
                              <div className="wb-architecture-triad__item">
                                <p className="wb-caption">SCIENCE</p>
                                {triadValue(
                                  row.payload_triad.science,
                                  row.payload_triad.science_deferred,
                                )}
                              </div>
                            </div>
                            <p className="wb-caption">
                              {evidenceLevelChip(row.payload_triad.evidence_level)} ·{" "}
                              {row.payload_triad.note || row.note}
                            </p>
                          </td>
                          <td className="wb-code wb-code--wrap">
                            {row.selected
                              ? "selected"
                              : rowIsSelecting
                                ? "selecting..."
                                : "select to evaluate"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </EvidenceCard>
          <LinkedEvidenceBoard
            title="Payload-to-Platform Compatibility Map"
            subtitle="Demand vs accommodation compatibility with traceable evidence routing."
          >
            <div className="wb-table-wrap">
              <table className="wb-table wb-table--dense">
                <thead>
                  <tr>
                    <th>AREA</th>
                    <th>CRITICALITY</th>
                    <th>PAYLOAD DEMAND</th>
                    <th>PLATFORM / EXTERNAL-INTERFACE BASIS</th>
                    <th>STATE</th>
                    <th>IMPACT</th>
                    <th>EVIDENCE</th>
                    <th>ROUTE</th>
                    <th>INSPECT</th>
                  </tr>
                </thead>
                <tbody>
                  {payload.compatibility_rows.map((row) => (
                    <tr key={`${row.area}-${row.label}`}>
                      <td>{row.label}</td>
                      <td>{row.criticality}</td>
                      <td className="wb-code wb-code--wrap">{row.payload_demand}</td>
                      <td className="wb-code wb-code--wrap">{row.platform_basis}</td>
                      <td>
                        <StatusChip status={compatibilityStatusToAnalysisStatus(row.state)} />
                        <span className="wb-code wb-code--wrap">{row.display_state}</span>
                      </td>
                      <td>{row.performance_impact || row.limiting_factor || "—"}</td>
                      <td className="wb-code wb-code--wrap">{row.evidence_result_id || "—"}</td>
                      <td className="wb-code wb-code--wrap">
                        {row.route ? <Link to={row.route}>{row.route}</Link> : "—"}
                      </td>
                      <td>
                        <InspectButton
                          onClick={() =>
                            inspect({
                              title: row.label,
                              status: compatibilityStatusToAnalysisStatus(row.state),
                              value: row.display_state,
                              gate: "Architecture compatibility",
                              owner: "Chief Engineer",
                              dueDate: "Before architecture freeze",
                              evidence: row.evidence_result_id || row.area,
                              method: `Compatibility row (${row.criticality})`,
                              inputs: [
                                `Demand: ${row.payload_demand}`,
                                `Basis: ${row.platform_basis}`,
                              ],
                              actionToClose:
                                row.action_to_close ||
                                "Close interface assumptions and rerun compatibility evidence.",
                            })
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </LinkedEvidenceBoard>
          <ClosureActionsPanel
            title="Open Interface Challenges"
            subtitle="Actions required to close compatibility constraints and incomplete ICD interface evidence."
          >
            <OpenItemsList title="Current Compatibility Actions" items={compatibilityOpenItems(payload)} layout="cards" />
          </ClosureActionsPanel>
        </>
      ) : null}
    </section>
  );
}
