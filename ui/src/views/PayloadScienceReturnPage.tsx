import { useState } from "react";

import type {
  AnalysisStatus,
  PlotFigureResponse,
  ScienceReturnEvidenceV2Response,
  ScienceReturnStoragePoint,
} from "../api/contracts";
import { platformApiClient } from "../api/client";
import { PlotlyFigure } from "../components/charts/PlotlyFigure";
import type { AnswerStripItem } from "../components/AnswerStrip";
import { AnswerStrip } from "../components/AnswerStrip";
import { EvidenceCard } from "../components/EvidenceCard";
import type { OpenItem } from "../components/OpenItemsList";
import { OpenItemsList } from "../components/OpenItemsList";
import { RawEvidenceDrawer } from "../components/RawEvidenceDrawer";
import { UqModeFilter } from "../components/UqModeFilter";
import type { UqMode } from "../components/UqModeFilter";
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

function uqModeToApiMode(
  mode: UqMode,
): "nominal" | "range" | "distribution" | "sensitivity" {
  if (mode === "Nominal") return "nominal";
  if (mode === "Range") return "range";
  if (mode === "Sensitivity") return "sensitivity";
  return "distribution";
}

function verdictToStatus(verdict: ScienceReturnEvidenceV2Response["verdict"]): AnalysisStatus {
  if (verdict === "CLOSED") return "valid";
  if (verdict === "INFEASIBLE") return "failed";
  if (verdict === "OPEN") return "warning";
  return "not_run";
}

function formatSigned(value: number | null, digits = 2, unit = ""): string {
  if (value === null) return "—";
  const magnitude = Math.abs(value).toFixed(digits);
  return `${value >= 0 ? "+" : "-"}${magnitude}${unit}`;
}

function answerStripItems(payload: ScienceReturnEvidenceV2Response): AnswerStripItem[] {
  const cadenceKnown = payload.contact_windows_per_day !== null;
  const mvpLabel = payload.mvp_returns === null ? "OPEN" : payload.mvp_returns ? "RETURNS" : "NO RETURN";

  return [
    {
      key: "storage-peak",
      label: "Storage Peak",
      value: payload.storage_peak_pct === null ? "—" : `${payload.storage_peak_pct.toFixed(1)} %`,
      detail:
        payload.storage_capacity_gb === null
          ? "storage capacity unsourced"
          : `${payload.storage_capacity_gb.toFixed(2)} GB onboard`,
      status: payload.storage_peak_pct === null ? "warning" : payload.storage_peak_pct >= 95.0 ? "failed" : "valid",
    },
    {
      key: "net-orbit",
      label: "Net / Orbit",
      value: formatSigned(payload.net_per_orbit_mb, 2, " MB"),
      detail:
        payload.gen_per_orbit_mb === null || payload.downlink_per_orbit_mb === null
          ? "cadence indeterminate"
          : `gen ${payload.gen_per_orbit_mb.toFixed(2)} MB (megabytes); downlink ${payload.downlink_per_orbit_mb.toFixed(2)} MB (megabytes)`,
      status:
        payload.net_per_orbit_mb === null
          ? "warning"
          : payload.net_per_orbit_mb <= 0.0
            ? "valid"
            : "warning",
    },
    {
      key: "mvp",
      label: "MVP Dataset",
      value: mvpLabel,
      detail: "L0 + L1 + L2 return requirement",
      status:
        payload.mvp_returns === null
          ? "warning"
          : payload.mvp_returns
            ? "valid"
            : "failed",
    },
    {
      key: "cadence",
      label: "Cadence",
      value: cadenceKnown
        ? `${payload.contact_windows_per_day?.toFixed(2)} windows/day`
        : "UNSOURCED",
      detail:
        payload.contact_duration_min === null
          ? "duration unresolved"
          : `${payload.contact_duration_min.toFixed(1)} min/window`,
      status: cadenceKnown ? "valid" : "warning",
    },
  ];
}

function openItems(payload: ScienceReturnEvidenceV2Response): OpenItem[] {
  return payload.open_actions.map((text, index) => ({
    key: `payload-science-open-${index}`,
    text,
    owner: "Payload data lead",
    dueDate: "Before science-return review",
    gate: "Payload science return closure",
    evidence: "payload.science-return",
    status: verdictToStatus(payload.verdict),
  }));
}

function buildStorageTimelineFigure(
  series: ScienceReturnStoragePoint[],
): PlotFigureResponse["figure"] | null {
  const points = series.filter((point) => point.fill_pct !== null);
  if (points.length < 2) return null;
  const days = points.map((point) => point.day);
  const fills = points.map((point) => point.fill_pct as number);
  let peakIdx = 0;
  for (let i = 1; i < fills.length; i += 1) {
    if (fills[i] > fills[peakIdx]) peakIdx = i;
  }
  const firstDay = days[0];
  const lastDay = days[days.length - 1];
  return {
    data: [
      {
        type: "scatter",
        mode: "lines",
        name: "Onboard storage fill",
        x: days,
        y: fills,
        fill: "tozeroy",
        fillcolor: "rgba(79,70,229,0.12)",
        line: { color: "#4F46E5", width: 2 },
        hovertemplate: "day %{x:.1f}: %{y:.1f}% fill<extra></extra>",
      },
      {
        type: "scatter",
        mode: "lines",
        name: "Capacity ceiling",
        x: [firstDay, lastDay],
        y: [100, 100],
        line: { color: "#B91C1C", width: 1, dash: "dash" },
        hoverinfo: "skip",
      },
      {
        type: "scatter",
        mode: "markers+text",
        name: "Peak fill",
        x: [days[peakIdx]],
        y: [fills[peakIdx]],
        text: [`peak ${fills[peakIdx].toFixed(1)}% · day ${days[peakIdx].toFixed(0)}`],
        textposition: "top center",
        textfont: { family: "Inter, sans-serif", size: 11, color: "#B45309" },
        marker: { color: "#B45309", size: 8 },
        hoverinfo: "skip",
      },
    ],
    layout: {
      title: "Onboard storage fill (mission timeline)",
      paper_bgcolor: "#FFFFFF",
      plot_bgcolor: "#FFFFFF",
      font: { family: "Inter, sans-serif", size: 12, color: "#374151" },
      margin: { l: 56, r: 24, t: 40, b: 44 },
      xaxis: { title: "Mission day", gridcolor: "#E5E7EB", zerolinecolor: "#E5E7EB" },
      yaxis: {
        title: "Fill [% capacity]",
        range: [0, 105],
        gridcolor: "#E5E7EB",
        zerolinecolor: "#E5E7EB",
      },
      showlegend: false,
    },
  };
}

function magnitudeWidth(value: number | null, maxMagnitude: number): number {
  if (value === null || maxMagnitude <= 0) return 0;
  return Math.max(4, Math.min(100, (Math.abs(value) / maxMagnitude) * 100));
}

function tierStateGlyph(state: "returns" | "partial" | "best_effort" | "na" | undefined): string {
  if (state === "returns") return "●";
  if (state === "na") return "○";
  return "◧";
}

function tierStateLabel(state: "returns" | "partial" | "best_effort" | "na" | undefined): string {
  if (state === "returns") return "RETURNS";
  if (state === "partial") return "PARTIAL";
  if (state === "best_effort") return "BEST-EFFORT";
  return "N/A";
}

function tierStateStatusClass(state: "returns" | "partial" | "best_effort" | "na" | undefined): string {
  if (state === "returns") return "wb-status wb-status--valid";
  if (state === "na") return "wb-status wb-status--not_run";
  return "wb-status wb-status--warning";
}

export default function PayloadScienceReturnPage(): JSX.Element {
  const workspace = useWorkspaceContext();
  const [localUqMode, setLocalUqMode] = useState<UqMode>(workspace.uqMode);
  const scienceReturn = useApiResource(
    () =>
      platformApiClient.getPayloadScienceReturn(
        workspace.scenario || undefined,
        uqModeToApiMode(localUqMode),
      ),
    [workspace.scenario, workspace.refreshToken, localUqMode],
    {
      keepPreviousData: true,
      cacheKey: `payload-science-return:${workspace.scenario}:${localUqMode}:${workspace.refreshToken}`,
      cacheTtlMs: 8000,
    },
  );

  if (scienceReturn.isLoading && !scienceReturn.data) {
    return <ApiLoadingCard label="Payload science-return evidence" />;
  }
  if (scienceReturn.error) {
    return <ApiErrorCard message={scienceReturn.error} />;
  }
  if (!scienceReturn.data) {
    return <ApiErrorCard message="No payload science-return evidence available." />;
  }

  const payload = scienceReturn.data;
  const storageFigure = buildStorageTimelineFigure(payload.storage_series);
  const netPerOrbit = payload.net_per_orbit_mb;
  const mvpGlyph = payload.mvp_returns === null ? "○" : payload.mvp_returns ? "●" : "✕";
  const generationSources = payload.generation_sources ?? [];
  const waterfallMaxMagnitude = Math.max(
    Math.abs(payload.gen_per_orbit_mb ?? 0),
    Math.abs(payload.downlink_per_orbit_mb ?? 0),
    Math.abs(payload.net_per_orbit_mb ?? 0),
  );
  const l0State = payload.tiers.l0_state;
  const l1State = payload.tiers.l1_state;
  const l2State = payload.tiers.l2_state;
  const l3State = payload.tiers.l3_state;
  const storageSeriesUnavailableReason = payload.contact_windows_per_day === null
    ? "Storage timeline unavailable: contact cadence is unsourced for this scenario."
    : "Storage timeline unavailable for this scenario.";

  return (
    <div className="wb-page">
      <UqModeFilter
        value={localUqMode}
        onChange={(mode) => setLocalUqMode(mode)}
      />
      <DecisionHeader
        section="Payload"
        title="Payload · Science Return"
        question="Does the standard comms/data path return the minimum viable science dataset?"
        verdict={payload.verdict}
        confidence={payload.confidence}
        criticalBlocker={payload.critical_blocker}
      />

      <DriverStrip
        title="DRIVER STRIP"
        subtitle="Storage, per-orbit balance, MVP closure, and cadence are shown independently."
      >
        <AnswerStrip items={answerStripItems(payload)} />
      </DriverStrip>

      <PrimaryEvidenceRegion
        title="PRIMARY EVIDENCE: DATA BUDGET WATERFALL"
        subtitle="Per-orbit generation/downlink/net waterfall plus onboard storage timeline."
      >
        <div className="wb-data-waterfall">
          <p className="wb-caption">Per-orbit balance waterfall</p>
          <div className="wb-data-waterfall__row">
            <p className="wb-caption">Generation</p>
            <div className="wb-data-waterfall__bar-track">
              <div
                className="wb-data-waterfall__bar-fill wb-data-waterfall__bar-fill--generation"
                style={{ width: `${magnitudeWidth(payload.gen_per_orbit_mb, waterfallMaxMagnitude)}%` }}
              />
            </div>
            <p className="wb-num wb-num--sm">
              {payload.gen_per_orbit_mb === null ? "—" : `+${payload.gen_per_orbit_mb.toFixed(2)} MB`}
            </p>
          </div>
          <div className="wb-data-waterfall__row">
            <p className="wb-caption">Downlink</p>
            <div className="wb-data-waterfall__bar-track">
              <div
                className="wb-data-waterfall__bar-fill wb-data-waterfall__bar-fill--downlink"
                style={{ width: `${magnitudeWidth(payload.downlink_per_orbit_mb, waterfallMaxMagnitude)}%` }}
              />
            </div>
            <p className="wb-num wb-num--sm">
              {payload.downlink_per_orbit_mb === null ? "—" : `-${payload.downlink_per_orbit_mb.toFixed(2)} MB`}
            </p>
          </div>
          <div className="wb-data-waterfall__row">
            <p className="wb-caption">Net</p>
            <div className="wb-data-waterfall__bar-track">
              <div
                className={`wb-data-waterfall__bar-fill ${
                  payload.net_per_orbit_mb === null
                    ? "wb-data-waterfall__bar-fill--unknown"
                    : payload.net_per_orbit_mb <= 0
                      ? "wb-data-waterfall__bar-fill--net-ok"
                      : "wb-data-waterfall__bar-fill--net-backlog"
                }`}
                style={{ width: `${magnitudeWidth(payload.net_per_orbit_mb, waterfallMaxMagnitude)}%` }}
              />
            </div>
            <p className="wb-num wb-num--sm">
              {formatSigned(payload.net_per_orbit_mb, 2, " MB")}
            </p>
          </div>
        </div>
        {storageFigure ? (
          <PlotlyFigure figure={storageFigure} height={300} />
        ) : (
          <p className="wb-caption">{storageSeriesUnavailableReason}</p>
        )}
        <p className="wb-caption">
          Filled area = onboard storage fill over the mission timeline; dashed red line = 100 %
          capacity ceiling; the peak-fill day is annotated on the curve.
        </p>
        <p className="wb-caption">
          Per orbit: generation{" "}
          <span className="wb-num">
            {payload.gen_per_orbit_mb === null ? "—" : `${payload.gen_per_orbit_mb.toFixed(2)} MB`}
          </span>
          {" "}· downlink{" "}
          <span className="wb-num">
            {payload.downlink_per_orbit_mb === null ? "—" : `${payload.downlink_per_orbit_mb.toFixed(2)} MB`}
          </span>
          {" "}· net{" "}
          <span className="wb-num">
            {formatSigned(payload.net_per_orbit_mb, 2, " MB")}
          </span>
        </p>
        <p className="wb-caption">Units: MB = megabytes (decimal), not megabits.</p>
        {netPerOrbit !== null && netPerOrbit > 0 ? (
          <p className="wb-caption">
            Backlog builds{" "}
            <span className="wb-num">{formatSigned(netPerOrbit, 2, " MB")}</span>
            /orbit — acceptable only if the surplus is best-effort (L3 raw); confirm with science.
          </p>
        ) : null}
        <p className="wb-caption">
          Priority return (L0→L3):{" "}
          L0 {tierStateGlyph(l0State)}{payload.tiers.l0 === null ? "—" : `${payload.tiers.l0.toFixed(1)} %`} ·{" "}
          L1 {tierStateGlyph(l1State)}{payload.tiers.l1 === null ? "—" : `${payload.tiers.l1.toFixed(1)} %`} ·{" "}
          L2 {tierStateGlyph(l2State)}{payload.tiers.l2 === null ? "—" : `${payload.tiers.l2.toFixed(1)} %`} ·{" "}
          L3 {tierStateGlyph(l3State)}{payload.tiers.l3 === null ? "—" : `${payload.tiers.l3.toFixed(1)} %`}
        </p>
        <p className="wb-caption">
          MVP dataset (L0 + L1 + L2):{" "}
          <span className={`wb-status wb-status--${payload.mvp_returns === null ? "warning" : payload.mvp_returns ? "valid" : "failed"}`}>
            {mvpGlyph} {payload.mvp_returns === null ? "OPEN" : payload.mvp_returns ? "RETURNS" : "NO RETURN"}
          </span>
        </p>
      </PrimaryEvidenceRegion>

      <SupportingEvidenceGrid
        layout="stack"
        left={(
          <EvidenceCard
            title="Supporting Evidence: Priority Return Breakdown"
            subtitle="Why each L0→L3 return % is what it is: mission-total data generated, downlinked, and shed under the L0→L3 downlink / L3→L0 shedding policy."
          >
            <table className="wb-table wb-table--dense">
              <thead>
                <tr>
                  <th>TIER</th>
                  <th>CONTENT</th>
                  <th>GEN (MB)</th>
                  <th>RET (MB)</th>
                  <th>DROP (MB)</th>
                  <th>RETURN</th>
                  <th>STATE</th>
                </tr>
              </thead>
              <tbody>
                {(payload.tier_breakdown ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={7}>Priority-return breakdown is not available for this scenario.</td>
                  </tr>
                ) : (
                  (payload.tier_breakdown ?? []).map((row) => (
                    <tr key={row.tier}>
                      <td>{row.tier}</td>
                      <td>{row.content}</td>
                      <td className="wb-num">
                        {row.generated_mb === null ? "—" : row.generated_mb.toFixed(2)}
                      </td>
                      <td className="wb-num">
                        {row.returned_mb === null ? "—" : row.returned_mb.toFixed(2)}
                      </td>
                      <td className="wb-num">
                        {row.dropped_mb === null ? "—" : row.dropped_mb.toFixed(2)}
                      </td>
                      <td className="wb-num">
                        {row.return_pct === null ? "—" : `${row.return_pct.toFixed(1)} %`}
                      </td>
                      <td>
                        <span className={tierStateStatusClass(row.state)}>
                          {tierStateGlyph(row.state)} {tierStateLabel(row.state)}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            <p className="wb-caption">
              RETURN = returned ÷ generated over the mission. MVP (L0–L2) must fully return; L3 raw
              is best-effort and is shed first on overflow.
            </p>
          </EvidenceCard>
        )}
        right={(
          <EvidenceCard
            title="Supporting Evidence: Generation Sources + Downlink Assumptions"
            subtitle="Per-source generation rates and referenced link/cadence/storage inputs."
          >
            <div className="wb-basis-stack">
              <table className="wb-table wb-table--dense">
                <thead>
                  <tr>
                    <th>SOURCE</th>
                    <th>RATE</th>
                    <th>TIER</th>
                  </tr>
                </thead>
                <tbody>
                  {generationSources.length === 0 ? (
                    <tr>
                      <td colSpan={3}>Generation-source rows are not available.</td>
                    </tr>
                  ) : (
                    generationSources.map((row) => (
                      <tr key={`${row.name}:${row.tier ?? "na"}`}>
                        <td>{row.name}</td>
                        <td className="wb-num">
                          {row.rate_mb === null ? "—" : `${row.rate_mb.toFixed(2)} MB/orbit`}
                        </td>
                        <td>{row.tier ?? "—"}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
              <p className="wb-caption">
                Link margin:{" "}
                <span className="wb-num">
                  {payload.link_margin_db === null ? "—" : `${payload.link_margin_db.toFixed(2)} dB`}
                </span>
              </p>
              <p className="wb-caption">
                Downlink rate:{" "}
                <span className="wb-num">
                  {payload.downlink_rate_kbps === null ? "—" : `${payload.downlink_rate_kbps.toFixed(2)} kbps`}
                </span>
              </p>
              <p className="wb-caption">
                Tier split source:{" "}
                <span className="wb-code wb-code--wrap">{payload.tier_split_source ?? "—"}</span>
              </p>
              <p className="wb-caption">Sources:</p>
              <ul className="wb-list">
                {payload.sources.map((source) => (
                  <li key={source} className="wb-code wb-code--wrap">{source}</li>
                ))}
              </ul>
            </div>
          </EvidenceCard>
        )}
      />

      <ClosureActionsPanel
        title="OPEN ITEMS"
        subtitle="OPEN/INFEASIBLE science-return blockers remain explicit."
      >
        <OpenItemsList title="Payload Science Return Actions" items={openItems(payload)} layout="cards" />
      </ClosureActionsPanel>

      <RawEvidenceDrawer
        title="Payload science-return evidence payload"
        subtitle="Raw response backing the science-return board"
      >
        <pre className="wb-code">{JSON.stringify(payload, null, 2)}</pre>
      </RawEvidenceDrawer>
    </div>
  );
}
