import type { RecoveryFunnelResponse } from "../api/contracts";

function countText(value: number | null): string {
  return value === null ? "—" : value.toLocaleString();
}

/**
 * Displays the server-projected P3→P5 closure funnel without deriving totals
 * or attrition in the client.
 */
export function RecoveryClosureFunnel({
  funnel,
}: {
  funnel: RecoveryFunnelResponse;
}): JSX.Element {
  const rows = [
    [funnel.attempted_candidate_count, "candidate burn opportunities"],
    [funnel.reachable_opportunity_count, "reach the entry corridor"],
    [funnel.surface_intercept_count, "reach the surface"],
    [funnel.touchdown_count, "touch down under parachute"],
    [funnel.touchdown_inside_permitted_area_count, "land inside the permitted area"],
  ] as const;
  const attrition = [
    funnel.corridor_attrition_count,
    funnel.surface_attrition_count,
    funnel.touchdown_attrition_count,
    funnel.containment_attrition_count,
  ];

  return (
    <section className="wb-card wb-recovery-funnel" aria-label="Does the recovery chain close">
      <p className="wb-section-header">DOES THE CHAIN CLOSE?</p>
      <ol className="wb-recovery-funnel__rows">
        {rows.map(([count, label], index) => (
          <li key={label}>
            {index > 0 ? (
              <p className="wb-recovery-funnel__attrition">
                ↓ −{countText(attrition[index - 1])}
              </p>
            ) : null}
            <p className="wb-recovery-funnel__row">
              <span className="wb-num">{countText(count)}</span>
              <span>{label}</span>
            </p>
          </li>
        ))}
      </ol>
    </section>
  );
}
