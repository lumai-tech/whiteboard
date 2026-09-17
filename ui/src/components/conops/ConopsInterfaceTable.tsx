import type { ConopsInterfaceRow } from "../../api/contracts";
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

export function ConopsInterfaceTable({
  rows,
  selectedPhaseId,
}: {
  rows: ConopsInterfaceRow[];
  selectedPhaseId: string;
}): JSX.Element {
  const filteredRows =
    selectedPhaseId === "all" ? rows : rows.filter((row) => row.phase_id === selectedPhaseId);
  if (filteredRows.length === 0) {
    return <p className="wb-caption">No interface rows are linked to the selected phase.</p>;
  }

  return (
    <div className="wb-table-wrap">
      <table className="wb-table wb-table--dense">
        <thead>
          <tr>
            <th>PHASE</th>
            <th>AREA</th>
            <th>PAYLOAD DEMAND</th>
            <th>AUTHORITY</th>
            <th>STATE</th>
            <th>BASIS</th>
          </tr>
        </thead>
        <tbody>
          {filteredRows.map((row) => (
            <tr key={row.key}>
              <td>{row.phase_id}</td>
              <td>{row.interface_area}</td>
              <td className="wb-code wb-code--wrap">{row.payload_demand}</td>
              <td className="wb-code wb-code--wrap">{row.host_or_provider_authority}</td>
              <td>
                <StatusChip status={statusFromConops(row.state)} />
                <span className="wb-code wb-code--wrap">{row.display_state}</span>
              </td>
              <td>
                <span className="wb-code wb-code--wrap">{row.is_backed ? "BACKED" : "NO DATA"}</span>
                <p className="wb-caption">
                  {row.is_backed ? "Backed evidence row." : "Open interface row (host/ICD basis missing)."}
                </p>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
