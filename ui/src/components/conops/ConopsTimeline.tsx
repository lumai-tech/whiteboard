import type { ConopsTimelineRow } from "../../api/contracts";
import { PlotlyFigure } from "../charts/PlotlyFigure";

function laneColor(lane: string): string {
  const token = lane.toLowerCase();
  if (token.includes("ground")) return "#FEF3C7";
  if (token.includes("launch")) return "#FDE8D8";
  if (token.includes("return")) return "#FCE7F3";
  if (token.includes("safe")) return "#E5E7EB";
  return "#DBEAFE";
}

const dayBasis = new Set(["actual", "estimated", "duration-derived"]);

function timelineBasis(rows: ConopsTimelineRow[]): { axis: string; caption: string; useMissionDay: boolean } {
  const bases = new Set(rows.map((row) => row.timing_basis));
  if (bases.size === 0) {
    return {
      axis: "Phase Order",
      caption: "Timeline basis unavailable.",
      useMissionDay: false,
    };
  }
  const allDayBased = rows.every((row) => dayBasis.has(row.timing_basis));
  const hasMissionDayBounds = rows.every(
    (row) =>
      row.start_day !== null &&
      row.end_day !== null &&
      Number.isFinite(row.start_day) &&
      Number.isFinite(row.end_day),
  );
  if (allDayBased && hasMissionDayBounds) {
    if (bases.size === 1) {
      const only = Array.from(bases)[0];
      if (only === "actual") {
        return {
          axis: "Mission Day",
          caption: "Timeline uses mission day bounds from mission phase evidence.",
          useMissionDay: true,
        };
      }
      if (only === "duration-derived") {
        return {
          axis: "Mission Day",
          caption: "Timeline mission-day bounds are derived from phase durations.",
          useMissionDay: true,
        };
      }
      return {
        axis: "Mission Day",
        caption: "Timeline mission-day bounds are estimated.",
        useMissionDay: true,
      };
    }
    return {
      axis: "Mission Day",
      caption: "Timeline uses mixed mission-day timing basis across phases.",
      useMissionDay: true,
    };
  }
  if (bases.size === 1) {
    const only = Array.from(bases)[0];
    if (only === "ordinal-only") {
      return {
        axis: "Phase Order",
        caption: "Timeline uses phase order only (no mission-day bounds).",
        useMissionDay: false,
      };
    }
    return {
      axis: "Phase Order",
      caption: "Timeline has no timing basis evidence.",
      useMissionDay: false,
    };
  }
  return {
    axis: "Phase Order",
    caption: "Timeline uses mixed timing basis across mission phases.",
    useMissionDay: false,
  };
}

function buildFigure(
  rows: ConopsTimelineRow[],
): { figure: { data: unknown[]; layout: Record<string, unknown> }; axis: string; caption: string } | null {
  if (rows.length === 0) return null;
  const basis = timelineBasis(rows);
  const widths = basis.useMissionDay
    ? rows.map((row) => Math.max(0.1, (row.end_day ?? 0) - (row.start_day ?? 0)))
    : rows.map((row) => Math.max(1, row.phase_index_end - row.phase_index_start));
  const bases = basis.useMissionDay
    ? rows.map((row) => row.start_day ?? 0)
    : rows.map((row) => row.phase_index_start);
  return {
    axis: basis.axis,
    caption: basis.caption,
    figure: {
      data: [
        {
          type: "bar",
          orientation: "h",
          y: rows.map((row) => row.label),
          x: widths,
          base: bases,
          text: rows.map((row) => row.mode),
          marker: { color: rows.map((row) => laneColor(row.lane)) },
          customdata: rows.map((row) => [row.state, row.related_areas.join(", ")]),
          hovertemplate:
            "<b>%{y}</b><br>Mode: %{text}<br>State: %{customdata[0]}<br>Areas: %{customdata[1]}<extra></extra>",
        },
      ],
      layout: {
        barmode: "stack",
        bargap: 0.35,
        margin: { l: 140, r: 20, t: 12, b: 42 },
        paper_bgcolor: "#ffffff",
        plot_bgcolor: "#ffffff",
        xaxis: {
          title: basis.axis,
          gridcolor: "#E5E7EB",
          zerolinecolor: "#E5E7EB",
        },
        yaxis: {
          automargin: true,
          categoryorder: "array",
          categoryarray: rows.map((row) => row.label),
        },
        showlegend: false,
      },
    },
  };
}

export function ConopsTimeline({
  rows,
}: {
  rows: ConopsTimelineRow[];
}): JSX.Element {
  const figure = buildFigure(rows);
  if (!figure) {
    return <p className="wb-caption">No ConOps timeline rows available.</p>;
  }
  return (
    <>
      <p className="wb-caption">
        Axis: {figure.axis}. {figure.caption}
      </p>
      <PlotlyFigure figure={figure.figure} height={320} />
    </>
  );
}
