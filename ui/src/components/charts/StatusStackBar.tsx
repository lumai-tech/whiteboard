import type { AnalysisStatus } from "../../api/contracts";

type StatusPoint = {
  status: AnalysisStatus;
  count: number;
};

const statusOrder: AnalysisStatus[] = [
  "valid",
  "warning",
  "blocked",
  "failed",
  "not_applicable",
  "not_run",
  "unsupported",
];

export function StatusStackBar({
  title,
  counts,
}: {
  title: string;
  counts: Record<AnalysisStatus, number>;
}): JSX.Element {
  const points: StatusPoint[] = statusOrder.map((status) => ({
    status,
    count: counts[status] ?? 0,
  }));
  const total = points.reduce((sum, point) => sum + point.count, 0);

  if (total <= 0) {
    return <p className="wb-caption">No status counts available for charting.</p>;
  }

  return (
    <div className="wb-chart">
      <p className="wb-chart__title">{title}</p>
      <div className="wb-status-stack__bar" role="img" aria-label="Status mix chart">
        {points
          .filter((point) => point.count > 0)
          .map((point) => {
            const widthPct = (point.count / total) * 100;
            return (
              <div
                key={point.status}
                className={`wb-status-stack__segment wb-status-stack__segment--${point.status}`}
                style={{ width: `${widthPct}%` }}
              />
            );
          })}
      </div>
      <div className="wb-status-stack__legend">
        {points
          .filter((point) => point.count > 0)
          .map((point) => (
            <div className="wb-status-stack__legend-item" key={point.status}>
              <span
                className={`wb-status-stack__dot wb-status-stack__dot--${point.status}`}
                aria-hidden="true"
              />
              <span>{point.status}</span>
              <span className="wb-num">{point.count}</span>
            </div>
          ))}
      </div>
    </div>
  );
}
