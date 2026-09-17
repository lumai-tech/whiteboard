import type { ConopsInterfaceRow, ConopsPhaseRow } from "../../api/contracts";
import { StatusChip } from "../StatusChip";

function statusFromConops(state: string): "valid" | "warning" | "failed" | "blocked" | "not_run" {
  if (
    state === "valid" ||
    state === "warning" ||
    state === "failed" ||
    state === "blocked" ||
    state === "not_run"
  ) {
    return state;
  }
  return "not_run";
}

export function ConopsPhaseMatrix({
  phases,
  interfaceRows,
  selectedPhaseId,
}: {
  phases: ConopsPhaseRow[];
  interfaceRows: ConopsInterfaceRow[];
  selectedPhaseId: string;
}): JSX.Element {
  const phaseLookup = new Map(phases.map((phase) => [phase.phase_id, phase.label]));
  const rows =
    selectedPhaseId === "all"
      ? interfaceRows
      : interfaceRows.filter((row) => row.phase_id === selectedPhaseId);

  if (rows.length === 0) {
    return <p className="wb-caption">No ConOps interface rows match the current phase filter.</p>;
  }

  return (
    <div className="wb-table-wrap">
      <table className="wb-table wb-table--dense">
        <thead>
          <tr>
            <th>PHASE</th>
            <th>INTERFACE</th>
            <th>PAYLOAD DEMAND</th>
            <th>HOST / ICD AUTHORITY</th>
            <th>STATE</th>
            <th>EVIDENCE</th>
            <th>ACTION</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <td>{phaseLookup.get(row.phase_id) ?? row.phase_id}</td>
              <td>{row.interface_area}</td>
              <td className="wb-code wb-code--wrap">{row.payload_demand}</td>
              <td className="wb-code wb-code--wrap">{row.host_or_provider_authority}</td>
              <td>
                <StatusChip status={statusFromConops(row.state)} />
                <span className="wb-code wb-code--wrap">{row.display_state}</span>
              </td>
              <td className="wb-code wb-code--wrap">{row.evidence_result_id ?? "—"}</td>
              <td>{row.action_to_close ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
