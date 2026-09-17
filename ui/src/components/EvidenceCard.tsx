import type { ReactNode } from "react";

import type { AnalysisStatus } from "../api/contracts";
import { StatusChip } from "./StatusChip";

type EvidenceCardProps = {
  title: string;
  subtitle?: string;
  status?: AnalysisStatus;
  className?: string;
  children: ReactNode;
};

export function EvidenceCard({
  title,
  subtitle,
  status,
  className,
  children,
}: EvidenceCardProps): JSX.Element {
  return (
    <section className={`wb-card${className ? ` ${className}` : ""}`}>
      <header className="wb-card__header">
        <div>
          <p className="wb-card__title">{title}</p>
          {subtitle ? <p className="wb-caption">{subtitle}</p> : null}
        </div>
        {status ? <StatusChip status={status} /> : null}
      </header>
      <div>{children}</div>
    </section>
  );
}
