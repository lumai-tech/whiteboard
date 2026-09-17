import type { AnalysisResultRecord } from "../api/contracts";
import { abbreviateHash, isHashLike } from "../utils/provenance";
import { EvidenceCard } from "./EvidenceCard";

/**
 * Raw result-store record presentation.
 *
 * Structured values are rendered as structure, never as stringified JSON. A single
 * `JSON.stringify` of a 128-object `samples` array produced one unbroken line in a
 * table cell, which pushed the card past the page width and was unreadable — worst
 * on the P5 and P6 records, whose values mix scalars, nested contracts and sample
 * populations.
 *
 * Scalars stay in the compact metric table. Everything structured gets its own
 * labelled block below it, so the shape of the evidence is legible instead of being
 * flattened into one column.
 *
 * Content hashes are demoted out of the metric table into a PROVENANCE block and
 * abbreviated. A 64-character digest sitting among the metrics took the visual
 * weight of a headline result while stating nothing a reader could act on; it is
 * for comparing two runs, and it says so there.
 */

// Above this, a collection is described rather than enumerated. The detail is
// already summarised in the phase regions above the drawer and remains in the
// result store; re-dumping it here is what made these cards unusable.
const MAX_ENUMERATED_ROWS = 12;
const LONG_TEXT_CHARS = 60;

type Scalar = string | number | boolean;

function isScalar(value: unknown): value is Scalar {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean";
}

function scalarText(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return Number.isFinite(value) ? `${value}` : "—";
  if (typeof value === "boolean") return value ? "true" : "false";
  return String(value);
}

function isRecordLike(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function labelFor(key: string): string {
  return key.replaceAll("_", " ").toUpperCase();
}

/** Union of keys across rows, preserving first-seen order. */
function columnsFor(rows: Record<string, unknown>[]): string[] {
  const seen: string[] = [];
  for (const row of rows) {
    for (const key of Object.keys(row)) {
      if (!seen.includes(key)) seen.push(key);
    }
  }
  return seen;
}

function KeyValueTable({ entries }: { entries: [string, unknown][] }): JSX.Element {
  return (
    <div className="wb-table-wrap">
      <table className="wb-table wb-table--dense">
        <tbody>
          {entries.map(([key, value]) => (
            <tr key={key}>
              <td className="wb-record__key">{key}</td>
              <td className={isScalar(value) && typeof value === "number" ? "wb-num" : undefined}>
                {isScalar(value) || value === null || value === undefined
                  ? scalarText(value)
                  : describeCollection(value)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ObjectRowsTable({ rows }: { rows: Record<string, unknown>[] }): JSX.Element {
  const columns = columnsFor(rows);
  return (
    <div className="wb-table-wrap">
      <table className="wb-table wb-table--dense">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column}>{labelFor(column)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              {columns.map((column) => {
                const cell = row[column];
                return (
                  <td key={column} className={typeof cell === "number" ? "wb-num" : undefined}>
                    {isScalar(cell) || cell === null || cell === undefined
                      ? scalarText(cell)
                      : describeCollection(cell)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One-line descriptor for a collection too large to enumerate here. */
function describeCollection(value: unknown): string {
  if (Array.isArray(value)) {
    if (value.length === 0) return "none";
    const first = value[0];
    if (isRecordLike(first)) {
      return `${value.length} items · fields: ${Object.keys(first).join(", ")}`;
    }
    if (Array.isArray(first)) {
      return `${value.length}×${first.length} matrix`;
    }
    return `${value.length} values`;
  }
  if (isRecordLike(value)) {
    return `${Object.keys(value).length} fields: ${Object.keys(value).join(", ")}`;
  }
  return scalarText(value);
}

function StructuredBlock({ name, value }: { name: string; value: unknown }): JSX.Element {
  const label = labelFor(name);

  if (Array.isArray(value)) {
    if (value.length === 0) {
      return (
        <div className="wb-record__block">
          <p className="wb-section-header">{label}</p>
          <p className="wb-caption">none</p>
        </div>
      );
    }
    const objectRows = value.filter(isRecordLike);
    if (objectRows.length === value.length) {
      return (
        <div className="wb-record__block">
          <p className="wb-section-header">
            {label} · {value.length} {value.length === 1 ? "row" : "rows"}
          </p>
          {value.length <= MAX_ENUMERATED_ROWS ? (
            <ObjectRowsTable rows={objectRows} />
          ) : (
            <p className="wb-caption">
              {describeCollection(value)}. Summarised above; full detail stays in the result store.
            </p>
          )}
        </div>
      );
    }
    // Array of scalars: bullet long prose, inline short values.
    const hasLongText = value.some(
      (item) => typeof item === "string" && item.length > LONG_TEXT_CHARS,
    );
    return (
      <div className="wb-record__block">
        <p className="wb-section-header">
          {label} · {value.length}
        </p>
        {hasLongText ? (
          <ul className="wb-list">
            {value.map((item, index) => (
              <li key={index}>{scalarText(item)}</li>
            ))}
          </ul>
        ) : (
          <p className="wb-record__inline">{value.map(scalarText).join(" · ")}</p>
        )}
      </div>
    );
  }

  const entries = Object.entries(value as Record<string, unknown>);
  return (
    <div className="wb-record__block">
      <p className="wb-section-header">
        {label} · {entries.length} {entries.length === 1 ? "field" : "fields"}
      </p>
      {entries.length <= MAX_ENUMERATED_ROWS ? (
        <KeyValueTable entries={entries} />
      ) : (
        <p className="wb-caption">{describeCollection(value)}</p>
      )}
    </div>
  );
}

export function ResultRecordCard({
  title,
  subtitle,
  record,
}: {
  title: string;
  subtitle?: string;
  record: AnalysisResultRecord;
}): JSX.Element {
  const allValues = Object.entries(record.values ?? {});
  const isProvenance = ([, value]: [string, unknown]): boolean =>
    typeof value === "string" && isHashLike(value);
  const scalarRows = allValues.filter(
    ([, value]) => isScalar(value) || value === null || value === undefined,
  );
  const metricRows = scalarRows.filter((entry) => !isProvenance(entry));
  const provenanceRows = scalarRows.filter(isProvenance);
  const structuredRows = allValues.filter(
    ([, value]) => !(isScalar(value) || value === null || value === undefined),
  );
  const assumptionRows = record.assumptions ?? [];
  const dependencyRows = record.dependencies ?? [];

  return (
    <EvidenceCard title={title} subtitle={subtitle} status={record.status}>
      {allValues.length === 0 ? (
        <p className="wb-caption">No value payload for this record.</p>
      ) : null}
      {metricRows.length > 0 ? (
        <div className="wb-table-wrap">
          <table className="wb-table">
            <thead>
              <tr>
                <th>METRIC</th>
                <th>VALUE</th>
                <th>UNIT</th>
              </tr>
            </thead>
            <tbody>
              {metricRows.map(([key, value]) => (
                <tr key={key}>
                  <td className="wb-record__key">{key}</td>
                  <td className={typeof value === "number" ? "wb-num" : undefined}>
                    {scalarText(value)}
                  </td>
                  <td>{record.units?.[key] ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {structuredRows.map(([key, value]) => (
        <StructuredBlock key={key} name={key} value={value} />
      ))}
      {provenanceRows.length > 0 ? (
        <div className="wb-record__block">
          <p className="wb-section-header">PROVENANCE</p>
          <p className="wb-caption">
            Content hashes over this record&rsquo;s inputs and samples. Compare two runs with
            them; they carry no engineering result.
          </p>
          <div className="wb-table-wrap">
            <table className="wb-table wb-table--dense">
              <tbody>
                {provenanceRows.map(([key, value]) => (
                  <tr key={key}>
                    <td className="wb-record__key">{key}</td>
                    <td className="wb-code" title={String(value)}>
                      {abbreviateHash(String(value))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
      {dependencyRows.length > 0 ? (
        <p className="wb-caption">
          Dependencies: <span className="wb-code">{dependencyRows.join(", ")}</span>
        </p>
      ) : null}
      {assumptionRows.length > 0 ? (
        <ul className="wb-list">
          {assumptionRows.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : null}
    </EvidenceCard>
  );
}
