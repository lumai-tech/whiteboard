import type { AnalysisStatus } from "../api/contracts";
import { StatusChip } from "./StatusChip";

export type OpenItem = {
  key: string;
  text: string;
  owner?: string;
  dueDate?: string;
  gate?: string;
  evidence?: string;
  status?: AnalysisStatus;
};

export function OpenItemsList({
  title = "Open Items",
  items,
  layout = "auto",
}: {
  title?: string;
  items: OpenItem[];
  layout?: "auto" | "table" | "cards";
}): JSX.Element {
  const hasMetadata = items.some(
    (item) => item.evidence || item.status,
  );
  const renderAsCards = layout === "cards" || (layout === "auto" && !hasMetadata);
  const renderAsTable = layout === "table" || (layout === "auto" && hasMetadata);

  return (
    <div className="wb-open-items">
      <p className="wb-chart__title">{title}</p>
      {items.length === 0 ? (
        <p className="wb-caption">No open items detected in current workflow.</p>
      ) : renderAsTable ? (
        <table className="wb-table wb-table--dense">
          <thead>
            <tr>
              <th>ACTION</th>
              <th>EVIDENCE</th>
              <th>STATE</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.key}>
                <td>{item.text}</td>
                <td className={item.evidence ? "wb-code" : ""}>{item.evidence ?? "—"}</td>
                <td>{item.status ? <StatusChip status={item.status} /> : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : renderAsCards ? (
        <div className="wb-open-actions">
          {items.map((item) => (
            <article className="wb-open-action" key={item.key}>
              <div className="wb-open-action__head">
                <p className="wb-open-action__title">{item.text}</p>
                {item.status ? <StatusChip status={item.status} /> : null}
              </div>
              {item.evidence ? (
                <p className="wb-caption">
                  Evidence: <span className="wb-code wb-code--wrap">{item.evidence}</span>
                </p>
              ) : null}
            </article>
          ))}
        </div>
      ) : (
        <ul className="wb-list">
          {items.map((item) => (
            <li key={item.key}>{item.text}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
