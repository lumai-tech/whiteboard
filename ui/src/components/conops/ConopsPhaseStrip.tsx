import type { ConopsPhaseRow } from "../../api/contracts";

type ConopsPhaseStripProps = {
  phases: ConopsPhaseRow[];
  selectedPhaseId: string;
  onSelect: (phaseId: string) => void;
};

export function ConopsPhaseStrip({
  phases,
  selectedPhaseId,
  onSelect,
}: ConopsPhaseStripProps): JSX.Element {
  return (
    <div className="wb-segmented" role="tablist" aria-label="ConOps phases">
      <button
        type="button"
        className={`wb-segmented__btn ${selectedPhaseId === "all" ? "wb-segmented__btn--active" : ""}`}
        onClick={() => onSelect("all")}
      >
        All
      </button>
      {phases.map((phase) => (
        <button
          key={phase.phase_id}
          type="button"
          className={`wb-segmented__btn ${selectedPhaseId === phase.phase_id ? "wb-segmented__btn--active" : ""}`}
          onClick={() => onSelect(phase.phase_id)}
        >
          {phase.label}
        </button>
      ))}
    </div>
  );
}
