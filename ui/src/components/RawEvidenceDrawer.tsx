import { useState, type ReactNode } from "react";

/**
 * Collapsible raw-evidence drawer.
 *
 * Children are mounted only while the drawer is open. A `<details>` element hides
 * collapsed content visually but still renders it into the DOM, which meant every
 * page paid for detail nobody had asked to see. On Mission the raw OED records are
 * 13.4 MB, so the drawer also reports its open state through `onOpenChange` and
 * pages gate the underlying fetches on it.
 */
export function RawEvidenceDrawer({
  title = "Raw Evidence",
  subtitle = "Open to inspect detailed result-store records",
  children,
  defaultOpen = false,
  open: controlledOpen,
  onOpenChange,
}: {
  title?: string;
  subtitle?: string;
  children: ReactNode;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}): JSX.Element {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const open = controlledOpen ?? uncontrolledOpen;

  return (
    <details
      className="wb-drawer"
      open={open}
      onToggle={(event) => {
        const next = (event.currentTarget as HTMLDetailsElement).open;
        if (controlledOpen === undefined) setUncontrolledOpen(next);
        onOpenChange?.(next);
      }}
    >
      <summary className="wb-drawer__summary">
        <span>{title}</span>
        <span className="wb-caption">{subtitle}</span>
      </summary>
      <div className="wb-drawer__body">{open ? children : null}</div>
    </details>
  );
}
