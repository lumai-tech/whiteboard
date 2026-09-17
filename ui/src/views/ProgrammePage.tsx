import { useMemo, useState } from "react";

import type {
  AnalysisResultRecord,
  AnalysisStatus,
  ProgrammeCostDriverRow,
  ProgrammeEvidenceV2Response,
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

type ProgrammePageView = "all" | "actions-schedule";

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

function formatGbpCompact(value: number | null): string {
  if (value === null) return "—";
  if (Math.abs(value) >= 1_000_000) return `£${(value / 1_000_000).toFixed(2)}M`;
  if (Math.abs(value) >= 1_000) return `£${(value / 1_000).toFixed(0)}k`;
  return `£${value.toFixed(0)}`;
}

function formatGbp(value: number | null): string {
  if (value === null) return "—";
  return `£${value.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

function formatDeltaGbp(value: number | null): string {
  if (value === null) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${formatGbp(value)}`;
}

function formatRange(low: number, high: number): string {
  return `£${(low / 1000).toFixed(0)}-${(high / 1000).toFixed(0)}k/kg`;
}

function stateToStatus(state: string): AnalysisStatus {
  if (state === "assumption") return "warning";
  if (state === "open") return "blocked";
  return "valid";
}

function normalizeAnalysisStatus(status: string): AnalysisStatus {
  if (status === "failed") return "failed";
  if (status === "blocked") return "blocked";
  if (status === "warning") return "warning";
  if (status === "not_applicable") return "not_applicable";
  if (status === "not_run") return "not_run";
  if (status === "unsupported") return "unsupported";
  return "valid";
}

function programmeP50(payload: ProgrammeEvidenceV2Response): number | null {
  return (
    asNumber(payload.cost_topdown?.values?.total_GBP) ??
    asNumber(payload.trade_study_topdown_p50_gbp)
  );
}

function criticalPathWeeks(payload: ProgrammeEvidenceV2Response): number | null {
  return asNumber(payload.schedule_critical_path?.values?.critical_path_weeks);
}

function answerStripItems(payload: ProgrammeEvidenceV2Response): AnswerStripItem[] {
  const anchorLow = payload.hosted_all_up_anchor_gbp - payload.hosted_all_up_anchor_half_range_gbp;
  const anchorHigh = payload.hosted_all_up_anchor_gbp + payload.hosted_all_up_anchor_half_range_gbp;
  const cp = criticalPathWeeks(payload);
  return [
    {
      key: "p50",
      label: "Top-Down P50",
      value: formatGbpCompact(programmeP50(payload)),
      detail: `programme.cost_topdown (UQ x${(payload.uq_cost_factor ?? 1).toFixed(2)})`,
      status: payload.cost_topdown?.status,
    },
    {
      key: "host-anchor",
      label: "Hosted Anchor",
      value: `${formatGbpCompact(payload.hosted_all_up_anchor_gbp)} +/- ${formatGbpCompact(
        payload.hosted_all_up_anchor_half_range_gbp,
      )}`,
      detail: `${formatGbpCompact(anchorLow)} to ${formatGbpCompact(anchorHigh)} all-up`,
      status: "warning",
    },
    {
      key: "launch-range",
      label: "Launch Cost Range",
      value: formatRange(
        payload.launch_cost_per_kg_low_gbp,
        payload.launch_cost_per_kg_high_gbp,
      ),
      detail: "mass-dependent assumption",
      status: "warning",
    },
    {
      key: "critical-path",
      label: "Critical Path",
      value: cp !== null ? `${cp.toFixed(0)} wk` : "—",
      detail: `programme.schedule_critical_path (UQ x${(payload.uq_schedule_factor ?? 1).toFixed(2)})`,
      status: payload.schedule_critical_path?.status,
    },
  ];
}

function openItems(payload: ProgrammeEvidenceV2Response): OpenItem[] {
  const items: OpenItem[] = [];
  const programmeGate = "Programme gate review";
  const dueProgrammeGate = "Before programme gate review";
  const dueProcurementFreeze = "Before procurement evidence freeze";
  const dueSrrGate = "Before SRR gate pack";
  const addWarnings = (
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
        dueDate: dueProgrammeGate,
        gate: programmeGate,
        evidence,
        status: record.status,
      });
    }
  };
  addWarnings(payload.cost_topdown, "Cost", "Programme controls lead", "programme.cost_topdown");
  addWarnings(
    payload.schedule_critical_path,
    "Schedule",
    "Schedule lead",
    "programme.schedule_critical_path",
  );
  addWarnings(
    payload.risk_gate_readiness,
    "Risk",
    "Risk lead",
    "programme.risk_gate_readiness",
  );
  for (const row of payload.cost_driver_rows) {
    if (row.state === "assumption") {
      items.push({
        key: `${row.row_id}-assumption`,
        text: `Assumption: ${row.pbs_item} uses contextual anchor (${row.basis}).`,
        owner: "Work-package lead",
        dueDate: dueProcurementFreeze,
        gate: programmeGate,
        evidence: row.row_id,
        status: "warning",
      });
    }
  }
  if (payload.trade_study_best_config_cost_gbp === null) {
    items.push({
      key: "no-trade-study-cost",
      text: "No trade-study best configuration cost found; run full pipeline export for richer reconciliation.",
      owner: "Trade study lead",
      dueDate: dueSrrGate,
      gate: programmeGate,
      evidence: "outputs/trade_study.json",
      status: "blocked",
    });
  }
  return items;
}

function sortedRows(rows: ProgrammeCostDriverRow[]): ProgrammeCostDriverRow[] {
  return [...rows].sort((a, b) => (b.amount_gbp ?? 0) - (a.amount_gbp ?? 0));
}

function topRowsForContribution(payload: ProgrammeEvidenceV2Response): ProgrammeCostDriverRow[] {
  return sortedRows(payload.cost_driver_rows)
    .filter((row) => (row.amount_gbp ?? 0) > 0)
    .slice(0, 6);
}

function procurementStateForRow(
  row: ProgrammeCostDriverRow,
): { label: string; status: AnalysisStatus } {
  const pbs = row.pbs_item.toLowerCase();
  if (row.state === "open") return { label: "RFQ needed", status: "blocked" };
  if (row.state === "assumption") return { label: "Budgetary estimate", status: "warning" };
  if (pbs.includes("host")) return { label: "Host-provided", status: "warning" };
  if (pbs.includes("launch")) return { label: "Launch service quote", status: "warning" };
  if (pbs.includes("manufacture") || pbs.includes("assembly") || pbs.includes("test")) {
    return { label: "MAIT supplier evidence", status: "valid" };
  }
  return { label: "Evidence captured", status: "valid" };
}

function scheduleTaskStatusToAnalysis(status: string): AnalysisStatus {
  if (status === "blocked") return "blocked";
  if (status === "warning") return "warning";
  return "valid";
}

function launchRangeStatus(payload: ProgrammeEvidenceV2Response): AnalysisStatus {
  return payload.cost_reconciliation.launch_double_count_risk ? "blocked" : "warning";
}

function scheduleGanttFigure(
  payload: ProgrammeEvidenceV2Response,
  focusedTaskIds: Set<string>,
): { data: unknown[]; layout: Record<string, unknown> } | null {
  const tasks = payload.schedule_tasks;
  if (tasks.length === 0) return null;
  const traces = tasks.map((task) => ({
    type: "scatter",
    mode: "lines+markers",
    x: [task.start_date, task.end_date],
    y: [task.task_name, task.task_name],
    line: {
      width: task.critical ? 12 : 8,
      color:
        task.status === "blocked"
          ? "#B91C1C"
          : task.status === "warning"
            ? "#B45309"
            : "#15803D",
    },
    marker: {
      size: [8, 10],
      color:
        task.status === "blocked"
          ? "#B91C1C"
          : task.status === "warning"
            ? "#B45309"
            : "#15803D",
      symbol: ["circle", "diamond"],
    },
    opacity: focusedTaskIds.size > 0 && !focusedTaskIds.has(task.task_id) ? 0.3 : 1,
    name: task.task_name,
    hovertemplate:
      `${task.task_name}<br>` +
      `Start: ${task.start_date}<br>` +
      `End: ${task.end_date}<br>` +
      `Duration: ${task.duration_weeks} wk<br>` +
      `Owner: ${task.owner}<extra></extra>`,
  }));

  return {
    data: traces,
    layout: {
      paper_bgcolor: "white",
      plot_bgcolor: "white",
      margin: { l: 46, r: 20, t: 20, b: 36 },
      xaxis: {
        type: "date",
        title: "Calendar date",
        gridcolor: "#E5E7EB",
      },
      yaxis: {
        categoryorder: "array",
        categoryarray: tasks.map((task) => task.task_name).reverse(),
      },
      showlegend: false,
      height: 300,
    },
  };
}

function linkedTaskIdsForCostRow(payload: ProgrammeEvidenceV2Response, rowId: string): Set<string> {
  const ids = new Set<string>();
  for (const task of payload.schedule_tasks) {
    if (task.linked_cost_rows.includes(rowId)) {
      ids.add(task.task_id);
    }
  }
  return ids;
}

function heading(view: ProgrammePageView): { section: string; title: string } {
  if (view === "actions-schedule") return { section: "Programme", title: "Actions & Schedule" };
  return { section: "Programme", title: "Programme Actions" };
}

export default function ProgrammePage({
  view = "all",
}: {
  view?: ProgrammePageView;
}): JSX.Element {
  const workspace = useWorkspaceContext();
  const inspect = workspace.setInspectorItem;
  const [programmeUqMode, setProgrammeUqMode] = useState<UqMode>(workspace.uqMode);
  const [changingReuseStrategy, setChangingReuseStrategy] = useState(false);
  const programmeScenarioControl = workspace.scenarioParameterControls.find(
    (control) =>
      control.surface === "programme" &&
      control.selection_field === "scenario_configuration",
  );
  const uqApiMode = uqModeToApiMode(programmeUqMode);
  const cacheScope = `${workspace.scenario}|${programmeUqMode}|${workspace.refreshToken}`;
  const workflow = useApiResource(
    () =>
      platformApiClient.getProgrammeEvidence(
        workspace.scenario || undefined,
        uqApiMode,
      ),
    [workspace.scenario, uqApiMode, workspace.refreshToken],
    {
      keepPreviousData: true,
      cacheKey: `programme-evidence:${cacheScope}`,
    },
  );
  const label = heading(view);
  const [focusedCostRowId, setFocusedCostRowId] = useState<string>("");

  const focusedTaskIds = useMemo(() => {
    if (!workflow.data || !focusedCostRowId) return new Set<string>();
    return linkedTaskIdsForCostRow(workflow.data, focusedCostRowId);
  }, [workflow.data, focusedCostRowId]);

  const sortedCostDriverRows = useMemo(
    () => (workflow.data ? sortedRows(workflow.data.cost_driver_rows) : []),
    [workflow.data],
  );
  const focusedCostRow = useMemo(
    () => workflow.data?.cost_driver_rows.find((row) => row.row_id === focusedCostRowId) ?? null,
    [workflow.data, focusedCostRowId],
  );
  const linkedScheduleRows = useMemo(() => {
    if (!workflow.data) return [];
    if (!focusedCostRowId) return workflow.data.schedule_tasks;
    return workflow.data.schedule_tasks.filter((task) => focusedTaskIds.has(task.task_id));
  }, [workflow.data, focusedCostRowId, focusedTaskIds]);

  const ganttFigure = workflow.data ? scheduleGanttFigure(workflow.data, focusedTaskIds) : null;
  const programmeOpenItems = workflow.data ? openItems(workflow.data) : [];

  const hasBlockedProgrammeItem = programmeOpenItems.some((item) => item.status === "blocked");
  const hasWarningProgrammeItem = programmeOpenItems.some((item) => item.status === "warning");
  const programmeVerdict = hasBlockedProgrammeItem
    ? "HOLD"
    : hasWarningProgrammeItem
      ? "OPEN"
      : "CLOSED";
  const programmeConfidence =
    hasBlockedProgrammeItem || programmeOpenItems.length > 3
      ? "low"
      : hasWarningProgrammeItem
        ? "medium"
        : "high";

  return (
    <section className="wb-page">
      <header className="wb-page__header">
        <p className="wb-section-header">{label.section}</p>
      </header>

      {workflow.isLoading ? <ApiLoadingCard label="programme evidence workflow" /> : null}
      {workflow.error ? <ApiErrorCard message={workflow.error} /> : null}
      {workflow.data ? (
        <>
          <UqModeFilter value={programmeUqMode} onChange={setProgrammeUqMode} />
          {programmeScenarioControl ? (
            <div className="wb-filter-row">
              <label className="wb-filter-field">
                <span className="wb-filter-label">{programmeScenarioControl.label}</span>
                <select
                  aria-label={programmeScenarioControl.label}
                  className="wb-filter-select"
                  value={workspace.scenarioConfiguration}
                  disabled={changingReuseStrategy}
                  onChange={(event) => {
                    const nextStrategy = event.target.value;
                    setChangingReuseStrategy(true);
                    void workspace
                      .applyScenarioConfiguration(nextStrategy)
                      .finally(() => setChangingReuseStrategy(false));
                  }}
                >
                  {Object.entries(programmeScenarioControl.option_labels).map(([value, label]) => (
                    <option key={value} value={value}>{label}</option>
                  ))}
                </select>
              </label>
            </div>
          ) : null}
          <DecisionHeader
            section={label.section}
            title={label.title}
            question="Can we defend a lean, decision-grade cost model with clear bottom-up and top-down reconciliation?"
            verdict={programmeVerdict}
            confidence={programmeConfidence}
            criticalBlocker={programmeOpenItems[0]?.text ?? "No active programme blocker."}
          />

          <DriverStrip
            title="Driver Strip"
            subtitle={`Scenario: ${workspace.scenario || workflow.data.cost_reconciliation.selected_concept}${programmeScenarioControl ? ` | ${programmeScenarioControl.label}: ${programmeScenarioControl.option_labels[workspace.scenarioConfiguration] ?? workspace.scenarioConfiguration}` : ""} | UQ: ${programmeUqMode}`}
          >
            <AnswerStrip items={answerStripItems(workflow.data)} />
          </DriverStrip>

          {workflow.data.integrated_reuse_screening ? (
            <EvidenceCard
              title="Programme Trade: TPS Operations Strategy"
              subtitle="Per-flight economics and turnaround are screening evidence; cycle-life and refurbishment qualification remain open until evidenced."
            >
              <table className="wb-table wb-table--dense">
                <thead>
                  <tr>
                    <th>TPS STRATEGY</th>
                    <th>QUALIFIED CYCLES</th>
                    <th>TURNAROUND</th>
                    <th>TPS COST / FLIGHT</th>
                    <th>REPLACEABLE BASELINE</th>
                    <th>PROGRAMME SCHEDULE EFFECT</th>
                    <th>STATE</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>{workflow.data.integrated_reuse_screening.tps_strategy}</td>
                    <td className="wb-num">
                      {workflow.data.integrated_reuse_screening.qualified_reflight_cycles.toFixed(0)}
                    </td>
                    <td className="wb-num">
                      {workflow.data.integrated_reuse_screening.refurbishment_calendar_days.toFixed(1)} d
                    </td>
                    <td className="wb-num">
                      {formatGbp(workflow.data.integrated_reuse_screening.amortized_tps_cost_per_flight_gbp)}
                    </td>
                    <td className="wb-num">
                      {formatGbp(workflow.data.integrated_reuse_screening.replaceable_tps_cost_per_flight_gbp)}
                    </td>
                    <td className="wb-num">
                      {asNumber(workflow.data.schedule_critical_path?.values?.tps_refurbishment_weeks) !== null
                        ? `${asNumber(workflow.data.schedule_critical_path?.values?.tps_refurbishment_weeks)?.toFixed(1)} wk`
                        : "—"}
                    </td>
                    <td>
                      <StatusChip status={normalizeAnalysisStatus(workflow.data.integrated_reuse_screening.status)} />
                    </td>
                  </tr>
                </tbody>
              </table>
              <p className="wb-caption">
                {workflow.data.integrated_reuse_screening.cost_break_even
                  ? "Screening result: reuse reduces TPS cost per flight relative to replacement."
                  : "Screening result: reuse does not reduce TPS cost per flight relative to replacement."}
              </p>
              {workflow.data.integrated_reuse_screening.warnings.length > 0 ? (
                <ul className="wb-list">
                  {workflow.data.integrated_reuse_screening.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              ) : null}
            </EvidenceCard>
          ) : null}

          <PrimaryEvidenceRegion
            title="PRIMARY EVIDENCE: COST MODEL CLOSURE BOARD"
            subtitle="Bottom-up structure and top-down reconciliation, without CRM-style management clutter"
          >
            <div className="wb-programme-cockpit">
              <div className="wb-programme-cockpit__split">
                <section className="wb-programme-cockpit__panel">
                  <p className="wb-chart__title">Bottom-Up Cost Structure</p>
                  <div className="wb-mission-primary-banner">
                    <p className="wb-mission-primary-banner__label">Focused Cost Row</p>
                    <p className="wb-caption">
                      <span className="wb-code">{focusedCostRow?.pbs_item ?? "none"}</span>
                    </p>
                    {focusedCostRowId ? (
                      <div className="wb-inline-action">
                        <button
                          type="button"
                          className="wb-inspect-btn"
                          onClick={() => {
                            setFocusedCostRowId("");
                          }}
                        >
                          Clear Focus
                        </button>
                      </div>
                    ) : null}
                  </div>
                  <table className="wb-table">
                    <thead>
                      <tr>
                        <th>PBS ITEM</th>
                        <th>COST DRIVER</th>
                        <th>BASIS</th>
                        <th>AMOUNT</th>
                        <th>PACKAGE</th>
                        <th>STATE</th>
                        <th>FOCUS</th>
                        <th>INSPECT</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sortedCostDriverRows.map((row) => (
                        <tr
                          key={row.row_id}
                          className={
                            focusedCostRowId === row.row_id
                              ? "wb-row-selected"
                              : undefined
                          }
                        >
                          <td>{row.pbs_item}</td>
                          <td>{row.cost_driver}</td>
                          <td className="wb-code">{row.basis}</td>
                          <td className="wb-num">{formatGbp(row.amount_gbp)}</td>
                          <td>{row.schedule_package}</td>
                          <td>
                            <StatusChip status={stateToStatus(row.state)} />
                          </td>
                          <td>
                            <button
                              type="button"
                              className="wb-inspect-btn"
                              onClick={() => {
                                setFocusedCostRowId(row.row_id);
                              }}
                              disabled={focusedCostRowId === row.row_id}
                            >
                              {focusedCostRowId === row.row_id ? "Focused" : "Focus"}
                            </button>
                          </td>
                          <td>
                            <InspectButton
                              onClick={() =>
                                inspect({
                                  title: `Programme Row: ${row.pbs_item}`,
                                  status: row.state,
                                  value: formatGbp(row.amount_gbp),
                                  gate: "Programme",
                                  owner: "Work-package owner",
                                  dueDate: "Before SRR closure pack",
                                  evidence: row.row_id,
                                  method:
                                    "Bottom-up cost row assembled from mission/programme/trade evidence.",
                                  inputs: [
                                    `Cost driver: ${row.cost_driver}`,
                                    `Package: ${row.schedule_package}`,
                                    `Confidence: ${row.confidence ?? "unknown"}`,
                                  ],
                                  provenance: [row.source, row.basis],
                                  actionToClose:
                                    row.state === "evidence"
                                      ? "Maintain evidence quality and update at gate."
                                      : "Replace assumption/open basis with supplier or programme evidence.",
                                })
                              }
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>

                <section className="wb-programme-cockpit__panel">
                  <p className="wb-chart__title">Top-Down Reconciliation</p>
                  <table className="wb-table">
                    <thead>
                      <tr>
                        <th>METRIC</th>
                        <th>VALUE</th>
                        <th>STATE</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr>
                        <td>Bottom-up evidence subtotal</td>
                        <td className="wb-num">
                          {formatGbp(workflow.data.cost_reconciliation.bottom_up_evidence_total_gbp)}
                        </td>
                        <td>
                          <StatusChip status="valid" />
                        </td>
                      </tr>
                      <tr>
                        <td>Best configuration direct cost</td>
                        <td className="wb-num">
                          {formatGbp(workflow.data.cost_reconciliation.direct_config_cost_gbp)}
                        </td>
                        <td>
                          <StatusChip status="warning" />
                        </td>
                      </tr>
                      <tr>
                        <td>Top-down P50</td>
                        <td className="wb-num">
                          {formatGbp(workflow.data.cost_reconciliation.topdown_p50_gbp)}
                        </td>
                        <td>
                          <StatusChip status={workflow.data.cost_topdown?.status ?? "warning"} />
                        </td>
                      </tr>
                      <tr>
                        <td>P50 vs hosted anchor</td>
                        <td className="wb-num">
                          {formatDeltaGbp(workflow.data.cost_reconciliation.hosted_anchor_delta_gbp)}
                        </td>
                        <td>
                          <StatusChip status="warning" />
                        </td>
                      </tr>
                      <tr>
                        <td>Direct vs top-down delta</td>
                        <td className="wb-num">
                          {formatDeltaGbp(workflow.data.cost_reconciliation.direct_vs_topdown_delta_gbp)}
                        </td>
                        <td>
                          <StatusChip status="warning" />
                        </td>
                      </tr>
                    </tbody>
                  </table>

                  <p className="wb-chart__title">Cost Model Confidence Profile</p>
                  <table className="wb-table">
                    <thead>
                      <tr>
                        <th>METHOD</th>
                        <th>ROWS</th>
                        <th>EXPOSURE</th>
                        <th>SHARE</th>
                        <th>STATE</th>
                      </tr>
                    </thead>
                    <tbody>
                      {workflow.data.method_exposure.map((row) => (
                        <tr key={`method-${row.method}`}>
                          <td>{row.method}</td>
                          <td className="wb-num">{row.row_count}</td>
                          <td className="wb-num">{formatGbp(row.exposure_gbp)}</td>
                          <td className="wb-num">
                            {row.share_pct !== null ? `${row.share_pct.toFixed(1)}%` : "—"}
                          </td>
                          <td>
                            <StatusChip status={normalizeAnalysisStatus(row.status)} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
              </div>
            </div>
          </PrimaryEvidenceRegion>

          <SupportingEvidenceGrid
            left={(
              <EvidenceCard
                title="Supporting Evidence: Schedule Coupling"
                subtitle="Task chain linked to selected cost row and closure state"
              >
                <p className="wb-chart__title">Schedule Impact Snapshot</p>
                {ganttFigure ? (
                  <PlotlyFigure figure={ganttFigure} height={300} showModeBar />
                ) : (
                  <p className="wb-caption">No schedule task evidence available.</p>
                )}
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>TASK</th>
                      <th>START</th>
                      <th>END</th>
                      <th>DURATION</th>
                      <th>STATE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(linkedScheduleRows.length > 0
                      ? linkedScheduleRows
                      : workflow.data.schedule_tasks
                    ).map((task) => (
                      <tr key={`snapshot-${task.task_id}`}>
                        <td>{task.task_name}</td>
                        <td className="wb-code">{task.start_date}</td>
                        <td className="wb-code">{task.end_date}</td>
                        <td className="wb-num">{task.duration_weeks} wk</td>
                        <td>
                          <StatusChip status={scheduleTaskStatusToAnalysis(task.status)} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </EvidenceCard>
            )}
            right={(
              <EvidenceCard
                title="Supporting Evidence: Launch + Procurement Integrity"
                subtitle="Assumption checks and supplier maturity context"
              >
                <p className="wb-chart__title">Launch Assumption Integrity</p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>CHECK</th>
                      <th>VALUE</th>
                      <th>STATE</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>Launch £/kg range</td>
                      <td className="wb-num">
                        {formatRange(
                          workflow.data.launch_cost_per_kg_low_gbp,
                          workflow.data.launch_cost_per_kg_high_gbp,
                        )}
                      </td>
                      <td>
                        <StatusChip status="warning" />
                      </td>
                    </tr>
                    <tr>
                      <td>Parametric launch cost (mass basis)</td>
                      <td className="wb-num">
                        {workflow.data.cost_reconciliation.launch_parametric_low_gbp !== null &&
                        workflow.data.cost_reconciliation.launch_parametric_high_gbp !== null
                          ? `${formatGbp(workflow.data.cost_reconciliation.launch_parametric_low_gbp)} to ${formatGbp(workflow.data.cost_reconciliation.launch_parametric_high_gbp)}`
                          : "—"}
                      </td>
                      <td>
                        <StatusChip status={launchRangeStatus(workflow.data)} />
                      </td>
                    </tr>
                    <tr>
                      <td>Mission launch line item</td>
                      <td className="wb-num">
                        {formatGbp(workflow.data.cost_reconciliation.mission_launch_cost_gbp)}
                      </td>
                      <td>
                        <StatusChip status={launchRangeStatus(workflow.data)} />
                      </td>
                    </tr>
                  </tbody>
                </table>

                {workflow.data.cost_reconciliation.launch_mass_basis_kg !== null ? (
                  <p className="wb-caption">
                    Mass basis:{" "}
                    <span className="wb-code">
                      {workflow.data.cost_reconciliation.selected_concept}
                    </span>{" "}
                    at{" "}
                    <span className="wb-code">
                      {workflow.data.cost_reconciliation.launch_mass_basis_kg.toFixed(1)} kg
                    </span>
                    .
                  </p>
                ) : null}
                {workflow.data.cost_reconciliation.launch_double_count_note ? (
                  <p className="wb-caption">
                    {workflow.data.cost_reconciliation.launch_double_count_note}
                  </p>
                ) : null}

                <p className="wb-chart__title">Procurement Maturity Snapshot</p>
                <table className="wb-table wb-table--dense">
                  <thead>
                    <tr>
                      <th>STAGE</th>
                      <th>ROWS</th>
                      <th>EXPOSURE</th>
                      <th>STATE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {workflow.data.procurement_maturity.map((row) => (
                      <tr key={`maturity-${row.stage}`}>
                        <td>{row.stage}</td>
                        <td className="wb-num">{row.row_count}</td>
                        <td className="wb-num">{formatGbp(row.exposure_gbp)}</td>
                        <td>
                          <StatusChip status={normalizeAnalysisStatus(row.status)} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                <p className="wb-chart__title">Largest Cost Drivers</p>
                {topRowsForContribution(workflow.data).length === 0 ? (
                  <p className="wb-caption">No cost-driver rows available.</p>
                ) : (
                  <table className="wb-table wb-table--dense">
                    <thead>
                      <tr>
                        <th>PBS ITEM</th>
                        <th>AMOUNT</th>
                        <th>BASIS</th>
                        <th>STATE</th>
                      </tr>
                    </thead>
                    <tbody>
                      {topRowsForContribution(workflow.data).map((row) => (
                        <tr key={`top-${row.row_id}`}>
                          <td>{row.pbs_item}</td>
                          <td className="wb-num">{formatGbp(row.amount_gbp)}</td>
                          <td className="wb-code">{row.basis}</td>
                          <td>
                            <StatusChip status={stateToStatus(row.state)} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {focusedCostRow ? (
                  <>
                    <p className="wb-chart__title">Focused Cost Context</p>
                    <table className="wb-table wb-table--dense">
                      <thead>
                        <tr>
                          <th>PBS ITEM</th>
                          <th>BASIS</th>
                          <th>PROCUREMENT</th>
                          <th>STATE</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>{focusedCostRow.pbs_item}</td>
                          <td className="wb-code">{focusedCostRow.basis}</td>
                          <td>{procurementStateForRow(focusedCostRow).label}</td>
                          <td>
                            <StatusChip status={stateToStatus(focusedCostRow.state)} />
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </>
                ) : null}
              </EvidenceCard>
            )}
          />

          <ClosureActionsPanel
            title="Programme Open Items"
            subtitle="Action-linked closure tasks for the next gate package"
          >
            <OpenItemsList
              title="Programme Open Items"
              items={programmeOpenItems}
              layout="cards"
            />
          </ClosureActionsPanel>

          <RawEvidenceDrawer
            title="Raw Programme Evidence"
            subtitle="Detailed result-store records (on demand)"
          >
            {workflow.data.cost_topdown ? (
              <ResultRecordCard
                title="Programme Cost Top-Down Evidence"
                subtitle="result id: programme.cost_topdown"
                record={workflow.data.cost_topdown}
              />
            ) : (
              <ApiErrorCard message="programme.cost_topdown record not found." />
            )}

            {workflow.data.schedule_critical_path ? (
              <ResultRecordCard
                title="Programme Schedule Critical Path Evidence"
                subtitle="result id: programme.schedule_critical_path"
                record={workflow.data.schedule_critical_path}
              />
            ) : (
              <ApiErrorCard message="programme.schedule_critical_path record not found." />
            )}

            {workflow.data.risk_gate_readiness ? (
              <ResultRecordCard
                title="Programme Risk Gate Readiness Evidence"
                subtitle="result id: programme.risk_gate_readiness"
                record={workflow.data.risk_gate_readiness}
              />
            ) : (
              <ApiErrorCard message="programme.risk_gate_readiness record not found." />
            )}
          </RawEvidenceDrawer>
        </>
      ) : null}
    </section>
  );
}
