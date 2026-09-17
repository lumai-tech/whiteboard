import type { AnalysisStatus } from "../api/contracts";

const labelByStatus: Record<AnalysisStatus, string> = {
  valid: "VALID",
  warning: "WARNING",
  failed: "FAILED",
  blocked: "BLOCKED",
  not_applicable: "N/A",
  not_run: "NOT RUN",
  unsupported: "UNSUPPORTED",
};

export function StatusChip({ status }: { status: AnalysisStatus }): JSX.Element {
  return <span className={`wb-status wb-status--${status}`}>{labelByStatus[status]}</span>;
}
