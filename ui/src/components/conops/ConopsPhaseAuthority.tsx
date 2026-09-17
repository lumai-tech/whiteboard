import type { ConopsPhaseRow, ConopsResponse } from "../../api/contracts";

type ConopsPhaseAuthorityProps = {
  phase: ConopsPhaseRow;
  evidenceAuthority: ConopsResponse["evidence_authority"];
  legacyAdapterId: string | null;
};

function readable(value: string | null): string {
  return value ? value.replaceAll("_", " ") : "not declared";
}

function authorityLabel(
  evidenceAuthority: ConopsResponse["evidence_authority"],
  legacyAdapterId: string | null,
): string {
  if (evidenceAuthority === "scenario_definition") return "Scenario definition";
  return legacyAdapterId ? `Legacy adapter · ${legacyAdapterId}` : "Legacy adapter · not identified";
}

export function ConopsPhaseAuthority({
  phase,
  evidenceAuthority,
  legacyAdapterId,
}: ConopsPhaseAuthorityProps): JSX.Element {
  const roles = phase.roles;
  const roleRows = [
    ["Owner", roles?.owner ?? phase.owner],
    ["Operator", roles?.operator ?? null],
    ["Manoeuvre executor", roles?.manoeuvre_executor ?? null],
    ["Licence holder", roles?.licence_holder ?? null],
  ] as const;
  const serviceRows = phase.services
    ? [
        ["Environment", phase.services.environment],
        ["Thermal boundary", phase.services.thermal_boundary],
        ["Power", phase.services.power],
        ["Data", phase.services.data],
      ] as const
    : [];

  return (
    <div aria-label="Selected ConOps phase authority">
      <p className="wb-chart__title">Phase Identity and Authority</p>
      <p className="wb-caption">
        {authorityLabel(evidenceAuthority, legacyAdapterId)} · source <span className="wb-code">{phase.source}</span>
      </p>
      <div className="wb-table-wrap">
        <table className="wb-table wb-table--dense">
          <thead>
            <tr><th>IDENTITY</th><th>DECLARED VALUE</th></tr>
          </thead>
          <tbody>
            <tr><td>Phase ID</td><td className="wb-code">{phase.phase_id}</td></tr>
            <tr><td>Body</td><td className="wb-code">{phase.body_id ?? "not declared"}</td></tr>
            <tr><td>Phase kind</td><td>{readable(phase.phase_kind)}</td></tr>
            <tr>
              <td>Predecessors</td>
              <td className="wb-code wb-code--wrap">
                {phase.predecessor_ids.length > 0 ? phase.predecessor_ids.join(", ") : "none"}
              </td>
            </tr>
            {roleRows.map(([label, value]) => (
              <tr key={label}><td>{label}</td><td>{readable(value)}</td></tr>
            ))}
            {phase.host_role ? <tr><td>Legacy interface role</td><td>{phase.host_role}</td></tr> : null}
            {phase.payload_role ? <tr><td>Legacy payload role</td><td>{phase.payload_role}</td></tr> : null}
          </tbody>
        </table>
      </div>
      <p className="wb-chart__title">Declared Service Provision</p>
      {serviceRows.length > 0 ? (
        <div className="wb-table-wrap">
          <table className="wb-table wb-table--dense">
            <thead>
              <tr><th>SERVICE</th><th>KIND</th><th>PROVIDER</th></tr>
            </thead>
            <tbody>
              {serviceRows.map(([label, binding]) => (
                <tr key={label}>
                  <td>{label}</td>
                  <td>{readable(binding.kind)}</td>
                  <td>{binding.provider ? readable(binding.provider) : "not separately declared"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="wb-not-derived">NOT DECLARED · this projection provides no typed phase-service contract.</p>
      )}
    </div>
  );
}
