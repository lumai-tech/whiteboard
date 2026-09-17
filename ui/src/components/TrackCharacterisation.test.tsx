import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { TrackCharacterisation } from "./TrackCharacterisation";

describe("TrackCharacterisation", () => {
  it("renders the measured track from projected values", () => {
    render(
      <TrackCharacterisation
        bearingMedianDeg={347.78}
        downrangeMinM={2_050_400}
        downrangeMaxM={2_934_200}
      />,
    );

    expect(screen.getByText("WHAT WE CAN SAY WITHOUT GEOMETRY")).toBeInTheDocument();
    // Metres in the contract, kilometres on the page.
    expect(screen.getByText("2050")).toBeInTheDocument();
    expect(screen.getByText("2934")).toBeInTheDocument();
    expect(screen.getByText("347.8")).toBeInTheDocument();
  });

  it.each([
    ["bearing", { bearingMedianDeg: null, downrangeMinM: 1, downrangeMaxM: 2 }],
    ["downrange minimum", { bearingMedianDeg: 1, downrangeMinM: null, downrangeMaxM: 2 }],
    ["downrange maximum", { bearingMedianDeg: 1, downrangeMinM: 2, downrangeMaxM: null }],
  ])("renders nothing when the projection omitted the %s", (_label, props) => {
    // The plan's acceptance criterion: the block is absent when the fields are
    // absent. A track cannot be half-characterised, and a zero bearing would
    // read as a measurement nobody made.
    const { container } = render(
      <TrackCharacterisation
        bearingMedianDeg={props.bearingMedianDeg}
        downrangeMinM={props.downrangeMinM}
        downrangeMaxM={props.downrangeMaxM}
      />,
    );

    expect(container).toBeEmptyDOMElement();
  });

  it("states no conclusion that depends on data it was not given", () => {
    // Regression guard for PR #34 P1. "Every intercept falls outside" rests on
    // the P4/P3 comparison, not on these three fields, so it would keep
    // rendering after becoming false if the corridor changed while the track
    // remained available.
    const { container } = render(
      <TrackCharacterisation
        bearingMedianDeg={347.78}
        downrangeMinM={2_050_400}
        downrangeMaxM={2_934_200}
      />,
    );

    const text = container.textContent ?? "";
    expect(text).not.toMatch(/every intercept/i);
    expect(text).not.toMatch(/falls outside/i);
    expect(text).not.toMatch(/P3 corridor/i);
    // What it may still say follows from the three fields alone.
    expect(text).toMatch(/reciprocal of this bearing/);
  });

  it("labels the Earth-figure convention rather than implying independence", () => {
    // PR #34 P2: the bearing is a spherical great-circle azimuth, which is a
    // convention, not a figure-independent quantity.
    render(
      <TrackCharacterisation
        bearingMedianDeg={347.78}
        downrangeMinM={2_050_400}
        downrangeMaxM={2_934_200}
      />,
    );

    expect(screen.getByText(/Spherical great-circle/)).toBeInTheDocument();
    expect(screen.getByText(/Not an ellipsoidal geodesic/)).toBeInTheDocument();
  });

  it("keeps a due-north track at 0 rather than showing 360", () => {
    render(
      <TrackCharacterisation bearingMedianDeg={0} downrangeMinM={1_000} downrangeMaxM={2_000} />,
    );

    expect(screen.getByText("0.0")).toBeInTheDocument();
    expect(screen.queryByText("360.0")).not.toBeInTheDocument();
  });
});
