import type { AnalysisStatus } from "../api/contracts";
import { StatusChip } from "./StatusChip";

export type AnswerStripItem = {
  key: string;
  label: string;
  value: string;
  detail?: string;
  status?: AnalysisStatus;
};

export function AnswerStrip({ items }: { items: AnswerStripItem[] }): JSX.Element {
  if (items.length === 0) {
    return <p className="wb-caption">No answer-strip items available.</p>;
  }

  return (
    <div className="wb-answer-strip">
      {items.map((item) => (
        <article className="wb-answer-tile" key={item.key}>
          <div className="wb-answer-tile__head">
            <p className="wb-answer-tile__label">{item.label}</p>
            {item.status ? <StatusChip status={item.status} /> : null}
          </div>
          <p className="wb-answer-tile__value">{item.value}</p>
          {item.detail ? <p className="wb-answer-tile__detail">{item.detail}</p> : null}
        </article>
      ))}
    </div>
  );
}
