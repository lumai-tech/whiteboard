export function ThresholdTrack({
  title,
  currentLabel,
  currentValue,
  thresholdLabel,
  thresholdValue,
  unit,
  direction,
}: {
  title: string;
  currentLabel: string;
  currentValue: number | null;
  thresholdLabel: string;
  thresholdValue: number | null;
  unit: string;
  direction: "lte" | "gte";
}): JSX.Element {
  if (currentValue === null || thresholdValue === null) {
    return (
      <div className="wb-threshold">
        <p className="wb-chart__title">{title}</p>
        <p className="wb-caption">No threshold data available.</p>
      </div>
    );
  }

  const domainMax = Math.max(Math.abs(currentValue), Math.abs(thresholdValue), 1);
  const currentPct = Math.max(4, (Math.abs(currentValue) / domainMax) * 100);
  const thresholdPct = Math.max(4, (Math.abs(thresholdValue) / domainMax) * 100);
  const closed =
    direction === "lte"
      ? currentValue <= thresholdValue
      : currentValue >= thresholdValue;

  return (
    <div className="wb-threshold">
      <div className="wb-threshold__header">
        <p className="wb-chart__title">{title}</p>
        <p className="wb-num">
          {currentValue.toFixed(2)} {unit}
        </p>
      </div>
      <div className="wb-threshold__track-wrap">
        <div
          className={`wb-threshold__current ${
            closed ? "wb-threshold__current--closed" : "wb-threshold__current--open"
          }`}
          style={{ width: `${currentPct}%` }}
        />
        <div className="wb-threshold__marker" style={{ left: `${thresholdPct}%` }} />
      </div>
      <div className="wb-threshold__legend">
        <p className="wb-caption">
          {currentLabel}:{" "}
          <span className="wb-num">
            {currentValue.toFixed(2)} {unit}
          </span>
        </p>
        <p className="wb-caption">
          {thresholdLabel}:{" "}
          <span className="wb-num">
            {thresholdValue.toFixed(2)} {unit}
          </span>
        </p>
        <p className="wb-caption">
          Gate: {direction === "lte" ? "<=" : ">="} threshold
        </p>
      </div>
    </div>
  );
}
