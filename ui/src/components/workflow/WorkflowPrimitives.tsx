import { useMemo, useState } from "react";
import type { ReactNode } from "react";

type DecisionHeaderProps = {
  section: string;
  title: string;
  question?: string;
  verdict?: string;
  confidence?: string;
  criticalBlocker?: string;
  children?: ReactNode;
};

type ZoneProps = {
  title: string;
  subtitle?: string;
  children: ReactNode;
  testId: string;
  className?: string;
};

type SupportingEvidenceGridProps = {
  left?: ReactNode;
  right?: ReactNode;
  layout?: "grid" | "stack";
};

type EvidenceTab = {
  id: string;
  label: string;
  content: ReactNode;
};

type EvidenceTabsProps = {
  title: string;
  subtitle?: string;
  tabs: EvidenceTab[];
  initialTabId?: string;
  testId?: string;
};

function zoneClassName(base: string, extra?: string): string {
  return extra ? `${base} ${extra}` : base;
}

function Zone({ title, subtitle, children, testId, className }: ZoneProps): JSX.Element {
  return (
    <section className={zoneClassName("wb-card wb-zone", className)} data-testid={testId}>
      <header className="wb-card__header">
        <div>
          <p className="wb-card__title">{title}</p>
          {subtitle ? <p className="wb-caption">{subtitle}</p> : null}
        </div>
      </header>
      <div>{children}</div>
    </section>
  );
}

export function DecisionHeader({
  section,
  title,
  question,
  verdict,
  confidence,
  criticalBlocker,
  children,
}: DecisionHeaderProps): JSX.Element {
  const hasMeta = verdict || confidence || criticalBlocker;

  return (
    <section className="wb-card wb-zone wb-zone--decision-header" data-testid="zone-decision-header">
      <p className="wb-section-header">{section}</p>
      <div className="wb-zone__heading">
        <p className="wb-zone__title">{title}</p>
      </div>
      {question ? <p className="wb-zone__question">{question}</p> : null}
      {hasMeta ? (
        <div className="wb-zone__meta">
          {verdict ? (
            <p className="wb-caption">
              Verdict: <span className="wb-zone__meta-value">{verdict}</span>
            </p>
          ) : null}
          {confidence ? (
            <p className="wb-caption">
              Confidence: <span className="wb-zone__meta-value">{confidence}</span>
            </p>
          ) : null}
          {criticalBlocker ? (
            <p className="wb-caption">
              Critical blocker: <span className="wb-zone__meta-value">{criticalBlocker}</span>
            </p>
          ) : null}
        </div>
      ) : null}
      {children ? <div className="wb-zone__content">{children}</div> : null}
    </section>
  );
}

export function DriverStrip({
  title = "Driver Strip",
  subtitle,
  children,
}: {
  title?: string;
  subtitle?: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <Zone
      title={title}
      subtitle={subtitle}
      testId="zone-driver-strip"
      className="wb-zone--driver-strip"
    >
      {children}
    </Zone>
  );
}

export function PrimaryEvidenceRegion({
  title = "Primary Evidence",
  subtitle,
  children,
}: {
  title?: string;
  subtitle?: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <Zone
      title={title}
      subtitle={subtitle}
      testId="zone-primary-evidence"
      className="wb-zone--primary-evidence"
    >
      {children}
    </Zone>
  );
}

export function SupportingEvidenceGrid({
  left,
  right,
  layout = "stack",
}: SupportingEvidenceGridProps): JSX.Element {
  return (
    <section
      className={`wb-zone-supporting-grid${layout === "stack" ? " wb-zone-supporting-grid--stack" : ""}`}
      data-testid="zone-supporting-evidence"
    >
      {left !== null && left !== undefined ? (
        <div className="wb-zone-supporting-grid__panel">{left}</div>
      ) : null}
      {right !== null && right !== undefined ? (
        <div className="wb-zone-supporting-grid__panel">{right}</div>
      ) : null}
    </section>
  );
}

export function ClosureActionsPanel({
  title = "Actions / Open Items",
  subtitle,
  children,
}: {
  title?: string;
  subtitle?: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <Zone
      title={title}
      subtitle={subtitle}
      testId="zone-actions-open-items"
      className="wb-zone--actions"
    >
      {children}
    </Zone>
  );
}

export function LinkedEvidenceBoard({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <Zone
      title={title}
      subtitle={subtitle}
      testId="zone-supporting-evidence"
      className="wb-zone--linked-evidence"
    >
      {children}
    </Zone>
  );
}

export function EvidenceTabs({
  title,
  subtitle,
  tabs,
  initialTabId,
  testId = "zone-evidence-tabs",
}: EvidenceTabsProps): JSX.Element {
  const firstTab = tabs[0]?.id ?? "";
  const initialId = useMemo(() => {
    if (!initialTabId) return firstTab;
    return tabs.some((tab) => tab.id === initialTabId) ? initialTabId : firstTab;
  }, [firstTab, initialTabId, tabs]);
  const [activeTab, setActiveTab] = useState(initialId);
  const currentTab = tabs.find((tab) => tab.id === activeTab) ?? tabs[0];

  return (
    <Zone title={title} subtitle={subtitle} testId={testId} className="wb-zone--evidence-tabs">
      {tabs.length === 0 ? (
        <p className="wb-caption">No tabbed evidence is available.</p>
      ) : (
        <>
          <div className="wb-segmented wb-evidence-tabs">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                className={`wb-segmented__btn${tab.id === currentTab.id ? " wb-segmented__btn--active" : ""}`}
                onClick={() => setActiveTab(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <div className="wb-zone__content">{currentTab.content}</div>
        </>
      )}
    </Zone>
  );
}
