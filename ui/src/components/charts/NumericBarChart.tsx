import type { NumericMetric } from "../../utils/resultMetrics";

function formatValue(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1000) return value.toFixed(0);
  if (abs >= 100) return value.toFixed(1);
  if (abs >= 1) return value.toFixed(2);
  return value.toPrecision(3);
}

export function NumericBarChart({
  title,
  points,
}: {
  title: string;
  points: NumericMetric[];
}): JSX.Element {
  if (points.length === 0) {
    return <p className="wb-caption">No numeric metrics available for charting.</p>;
  }

  const maxAbs = Math.max(...points.map((point) => Math.abs(point.value)), 1);

  return (
    <div className="wb-chart">
      <p className="wb-chart__title">{title}</p>
      <div className="wb-bars">
        {points.map((point, index) => {
          const widthPct = Math.max(6, (Math.abs(point.value) / maxAbs) * 100);
          const tone = index % 5;
          return (
            <div className="wb-bars__row" key={point.key}>
              <p className="wb-bars__label">{point.key}</p>
              <div className="wb-bars__track">
                <div
                  className={`wb-bars__fill wb-bars__fill--${tone}`}
                  style={{ width: `${widthPct}%` }}
                />
              </div>
              <p className="wb-num wb-bars__value">
                {formatValue(point.value)}
                {point.unit ? ` ${point.unit}` : ""}
              </p>
            </div>
          );
        })}
      </div>
    </div>
  );
}
