import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CaveatList } from "./CaveatList";
// Read as text so the guard below can inspect the component's own source. `?raw`
// is Vite's built-in raw loader, so this needs no node typings.
import caveatListSource from "./CaveatList.tsx?raw";
import type { EvidenceCaveatResponse } from "../api/contracts";

const CAVEATS: EvidenceCaveatResponse[] = [
  {
    severity: "caution",
    statement: "The declared physical inputs explain 7.7% of footprint variance.",
    basis_fields: ["error_budget[].standard_deviation", "error_budget[].variance_fraction"],
  },
  {
    severity: "info",
    statement: "Wind is calm: all 55 lineages recorded exactly zero drift.",
    basis_fields: ["samples[].wind_drift_north_m"],
  },
];

describe("CaveatList", () => {
  it("renders every statement from the data it is given", () => {
    render(<CaveatList caveats={CAVEATS} />);

    expect(
      screen.getByText("The declared physical inputs explain 7.7% of footprint variance."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Wind is calm: all 55 lineages recorded exactly zero drift."),
    ).toBeInTheDocument();
    expect(screen.getByText("CAVEATS · 2")).toBeInTheDocument();
  });

  it("names the record fields each statement was derived from", () => {
    render(<CaveatList caveats={CAVEATS} />);

    expect(
      screen.getByText(
        "error_budget[].standard_deviation · error_budget[].variance_fraction",
      ),
    ).toBeInTheDocument();
  });

  it("maps severity onto the status vocabulary rather than inventing a colour", () => {
    const { container } = render(<CaveatList caveats={CAVEATS} />);

    expect(container.querySelectorAll(".wb-caveats__dot--caution")).toHaveLength(1);
    expect(container.querySelectorAll(".wb-caveats__dot--info")).toHaveLength(1);
  });

  it("degrades an unrecognised severity to the neutral dot", () => {
    // A new server-side severity must not emit a class name built from an
    // arbitrary string, and must not drop the statement.
    const { container } = render(
      <CaveatList
        caveats={[{ severity: "escalated", statement: "Derived statement.", basis_fields: ["x"] }]}
      />,
    );

    expect(screen.getByText("Derived statement.")).toBeInTheDocument();
    expect(container.querySelectorAll(".wb-caveats__dot--escalated")).toHaveLength(0);
    expect(container.querySelectorAll(".wb-caveats__dot--info")).toHaveLength(1);
  });

  it("renders nothing when no caveat fired", () => {
    // Absence is absence: an empty rule set must not leave an empty heading.
    const { container } = render(<CaveatList caveats={[]} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("keeps no more than two cautions inline and collapses informational caveats", () => {
    render(
      <CaveatList
        caveats={[
          ...CAVEATS,
          { severity: "caution", statement: "Second derived caution.", basis_fields: ["y"] },
          { severity: "caution", statement: "Third derived caution.", basis_fields: ["z"] },
        ]}
        maxInlineCautions={2}
        collapseInfo
      />,
    );

    expect(screen.getByText("The declared physical inputs explain 7.7% of footprint variance.")).toBeInTheDocument();
    expect(screen.getByText("Second derived caution.")).toBeInTheDocument();
    expect(screen.getByText("Third derived caution.")).not.toBeVisible();
    expect(screen.getByText("Wind is calm: all 55 lineages recorded exactly zero drift.")).not.toBeVisible();
    expect(screen.getByText("2 more")).toBeInTheDocument();
  });

  it("contains no caveat prose of its own", () => {
    // The acceptance criterion for U2: interpretation is derived data, so the
    // component must hold no sentence that could go stale. Any string literal
    // long enough to be a statement, or containing a digit, is a regression.
    const code = caveatListSource
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/^\s*\/\/.*$/gm, "")
      .replace(/^\s*import .*$/gm, "");
    const literals = [...code.matchAll(/"([^"]*)"|'([^']*)'/g)].map((m) => m[1] ?? m[2] ?? "");
    // JSX text nodes are not quoted, and they are the most natural place to
    // author a sentence, so they must be scanned too. Verified by adding a
    // prose <p> to the component and watching this test fail.
    const jsxText = [...code.matchAll(/>([^<>{}]+)</g)]
      .map((m) => m[1] ?? "")
      // `>` in a TypeScript arrow function can resemble a JSX closing token to
      // this deliberately lightweight source guard. Exclude clear code first.
      .filter((text) => !/[(){}\[\];=]/.test(text));

    // Class names and severity keys are permitted; a sentence is not. Prose is
    // anything carrying a number, sentence punctuation, or several words that
    // are not CSS-class tokens.
    const isClassToken = (token: string): boolean => /^[a-z][a-z0-9_-]*$/.test(token);
    const prose = [...literals, ...jsxText].filter((text) => {
      if (!/[A-Za-z]/.test(text)) return false;
      const tokens = text.trim().split(/\s+/).filter(Boolean);
      return (
        /\d/.test(text) ||
        /[.,;:!?]/.test(text) ||
        (tokens.length > 1 && !tokens.every(isClassToken))
      );
    });

    expect(prose).toEqual([]);
  });
});
