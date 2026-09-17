import type { AnalysisResultRecord } from "../api/contracts";

export type NumericMetric = {
  key: string;
  value: number;
  unit: string;
};

export function extractNumericMetrics(
  record: AnalysisResultRecord,
  maxCount = 8,
): NumericMetric[] {
  const points: NumericMetric[] = [];
  const entries = Object.entries(record.values ?? {});
  for (const [key, raw] of entries) {
    if (typeof raw !== "number" || !Number.isFinite(raw)) continue;
    points.push({
      key,
      value: raw,
      unit: record.units?.[key] ?? "",
    });
    if (points.length >= maxCount) break;
  }
  return points;
}

export function firstNumericMetric(record: AnalysisResultRecord): NumericMetric | null {
  const [metric] = extractNumericMetrics(record, 1);
  return metric ?? null;
}
