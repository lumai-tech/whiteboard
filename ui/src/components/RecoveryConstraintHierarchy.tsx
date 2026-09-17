import type { MissionGeographicDescentEvidenceResponse } from "../api/contracts";

type RecoveryHierarchyProps = Pick<
  MissionGeographicDescentEvidenceResponse,
  "recovery_area" | "recovery_linked_eip_envelope"
>;

function targetText(target: { latitude_deg: number; longitude_deg: number } | null): string {
  return target === null
    ? "ABSENT"
    : `${target.latitude_deg.toFixed(3)}, ${target.longitude_deg.toFixed(3)}`;
}

export function RecoveryConstraintHierarchy({
  recovery_area: recoveryArea,
  recovery_linked_eip_envelope: recoveryEnvelope,
}: RecoveryHierarchyProps): JSX.Element {
  const absent = recoveryArea.status === "open";
  const levels = absent
    ? [
        ["Recovery range boundary", "ABSENT"],
        ["Permitted polygon", "ABSENT"],
        ["Nominal target", "ABSENT"],
        ["Required landing ellipse", "ABSENT"],
        ["Permitted interface corridor", "BLOCKED"],
        ["Permitted post-burn envelope", "ABSENT"],
      ]
    : [
        ["Recovery range boundary", recoveryArea.status],
        [
          "Permitted polygon",
          `${recoveryArea.permitted_polygon.length} vertices · ${recoveryArea.exclusion_polygons.length} keep-out`,
        ],
        ["Nominal target", targetText(recoveryArea.target)],
        ["Required landing ellipse", "NOT DERIVED"],
        [
          "Permitted interface corridor",
          recoveryEnvelope.status === "derived" ? "DERIVED" : "BLOCKED",
        ],
        ["Permitted post-burn envelope", "NOT DERIVED"],
      ];

  return (
    <section className="wb-callout" aria-label="Recovery constraint hierarchy">
      <p className="wb-section-header">RECOVERY CONSTRAINT HIERARCHY</p>
      <table className="wb-table wb-table--dense">
        <tbody>
          {levels.map(([label, value], index) => (
            <tr key={label}>
              <td className="wb-num">{index + 1}</td>
              <td>{label}</td>
              <td className="wb-code">{value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
