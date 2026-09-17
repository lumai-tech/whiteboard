import type { EvidenceCaveatResponse } from "../api/contracts";

/**
 * Renders derived reading caveats emitted by the API projection.
 *
 * Deliberately generic: no domain knowledge, no record-type branching, and no
 * caveat text. Every statement is computed server-side against the record (see
 * `schema.oed.EvidenceCaveat`), because an interpretive claim authored here would
 * be a conclusion about live numbers that goes false when the numbers move and
 * keeps rendering anyway.
 *
 * `severity` is contract vocabulary, not domain knowledge, and it maps onto the
 * design system's status semantics rather than a decorative colour. `caution` is
 * the OPEN amber and means a real caveat. `info` is deliberately the muted
 * neutral, not the CLOSED green: an informational caveat is still a caveat, and
 * green would assert a closure that none of these statements claims.
 */

// Whitelisted so an unrecognised severity degrades to the neutral dot instead of
// emitting an unstyled class name built from a server string.
const SEVERITY_MODIFIERS = new Set(["caution", "info"]);

function modifierFor(severity: string): string {
  return SEVERITY_MODIFIERS.has(severity) ? severity : "info";
}

function isCaution(caveat: EvidenceCaveatResponse): boolean {
  return caveat.severity === "caution";
}

function isNotCaution(caveat: EvidenceCaveatResponse): boolean {
  return !isCaution(caveat);
}

function isHidden(
  visible: EvidenceCaveatResponse[],
  caveat: EvidenceCaveatResponse,
): boolean {
  return !visible.includes(caveat);
}

function CaveatItems({ rows }: { rows: EvidenceCaveatResponse[] }): JSX.Element {
  return (
    <ul className="wb-caveats__list">
      {rows.map((caveat, index) => (
        <li key={`${caveat.statement}:${index}`} className="wb-caveats__item">
          <span
            className={`wb-caveats__dot wb-caveats__dot--${modifierFor(caveat.severity)}`}
            aria-hidden="true"
          />
          <div className="wb-caveats__body">
            <p className="wb-caveats__statement">
              <span className="wb-caveats__severity">{caveat.severity}</span>
              {caveat.statement}
            </p>
            <p className="wb-caveats__basis wb-code wb-code--wrap">
              {caveat.basis_fields.join(" · ")}
            </p>
          </div>
        </li>
      ))}
    </ul>
  );
}

export function CaveatList({
  caveats,
  title = "CAVEATS",
  maxInlineCautions,
  collapseInfo = false,
}: {
  caveats: EvidenceCaveatResponse[];
  title?: string;
  maxInlineCautions?: number;
  collapseInfo?: boolean;
}): JSX.Element | null {
  if (caveats.length === 0) return null;

  const cautions = caveats.filter(isCaution);
  const otherCaveats = caveats.filter(isNotCaution);
  const visibleCautions = maxInlineCautions === undefined
    ? cautions
    : cautions.slice(0, maxInlineCautions);
  const visible = collapseInfo ? visibleCautions : [...visibleCautions, ...otherCaveats];
  const hidden = caveats.filter((caveat) => isHidden(visible, caveat));

  return (
    <div className="wb-caveats">
      <p className="wb-section-header">
        {title} · {caveats.length}
      </p>
      <CaveatItems rows={visible} />
      {hidden.length > 0 ? (
        <details className="wb-caveats__more">
          <summary>{hidden.length} more</summary>
          <CaveatItems rows={hidden} />
        </details>
      ) : null}
    </div>
  );
}
