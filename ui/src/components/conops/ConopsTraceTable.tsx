import type { ConopsTraceLinkRow } from "../../api/contracts";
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

export function ConopsTraceTable({
  rows,
  selectedPhaseId,
}: {
  rows: ConopsTraceLinkRow[];
  selectedPhaseId: string;
}): JSX.Element {
  const filteredRows =
    selectedPhaseId === "all" ? rows : rows.filter((row) => row.phase_id === selectedPhaseId);
  if (filteredRows.length === 0) {
    return <p className="wb-caption">No trace rows are linked to the selected phase.</p>;
  }

  return (
    <div className="wb-table-wrap">
      <table className="wb-table wb-table--dense">
        <thead>
          <tr>
            <th>PHASE</th>
            <th>FUNCTION</th>
            <th>LOGICAL</th>
            <th>PHYSICAL</th>
            <th>REQUIREMENTS</th>
            <th>EVIDENCE</th>
            <th>STATUS</th>
          </tr>
        </thead>
        <tbody>
          {filteredRows.map((row) => (
            <tr key={row.key}>
              <td>{row.phase_id}</td>
              <td>{row.function_label}</td>
              <td>{row.logical_label}</td>
              <td>{row.physical_label}</td>
              <td className="wb-code wb-code--wrap">{row.requirement_ids.join(", ") || "—"}</td>
              <td className="wb-code wb-code--wrap">{row.evidence_result_ids.join(", ") || "—"}</td>
              <td>
                <StatusChip status={statusFromConops(row.status)} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
