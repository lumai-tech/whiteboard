import { useEffect, useRef, useState } from "react";

import type { PlotFigureResponse } from "../../api/contracts";

type PlotlyLike = {
  react: (
    root: HTMLDivElement,
    data: unknown[],
    layout: Record<string, unknown>,
    config?: Record<string, unknown>,
  ) => Promise<unknown>;
  purge: (root: HTMLDivElement) => void;
};

type PlotlyEventRoot = HTMLDivElement & {
  on?: (event: "plotly_click", handler: (event: { points?: Array<Record<string, unknown>> }) => void) => void;
  removeListener?: (event: "plotly_click", handler: (event: { points?: Array<Record<string, unknown>> }) => void) => void;
};

declare global {
  interface Window {
    Plotly?: PlotlyLike;
  }
}

const PLOTLY_CDN = "https://cdn.plot.ly/plotly-2.35.2.min.js";
let plotlyPromise: Promise<PlotlyLike> | null = null;

function loadPlotly(): Promise<PlotlyLike> {
  if (window.Plotly) return Promise.resolve(window.Plotly);
  if (plotlyPromise) return plotlyPromise;
  plotlyPromise = new Promise<PlotlyLike>((resolve, reject) => {
    const existing = document.querySelector(`script[src="${PLOTLY_CDN}"]`);
    if (existing) {
      existing.addEventListener("load", () => {
        if (window.Plotly) resolve(window.Plotly);
        else reject(new Error("Plotly script loaded but global Plotly is undefined."));
      });
      existing.addEventListener("error", () => {
        reject(new Error("Failed to load Plotly script."));
      });
      return;
    }
    const script = document.createElement("script");
    script.src = PLOTLY_CDN;
    script.async = true;
    script.onload = () => {
      if (window.Plotly) resolve(window.Plotly);
      else reject(new Error("Plotly script loaded but global Plotly is undefined."));
    };
    script.onerror = () => reject(new Error("Failed to load Plotly script."));
    document.head.appendChild(script);
  });
  return plotlyPromise;
}

export function PlotlyFigure({
  figure,
  height = 520,
  showModeBar = false,
  onPointClick,
}: {
  figure: PlotFigureResponse["figure"] | null;
  height?: number;
  showModeBar?: boolean;
  onPointClick?: (point: Record<string, unknown>) => void;
}): JSX.Element {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [plotError, setPlotError] = useState<string | null>(null);

  useEffect(() => {
    if (!figure || !rootRef.current) return;
    let cancelled = false;
    setPlotError(null);
    void loadPlotly()
      .then((plotly) => {
        if (cancelled || !rootRef.current) return;
        return plotly.react(
          rootRef.current,
          figure.data,
          {
            ...figure.layout,
            autosize: true,
          },
          {
            displayModeBar: showModeBar,
            responsive: true,
          },
        ).then(() => {
          if (!onPointClick || cancelled || !rootRef.current) return;
          const eventRoot = rootRef.current as PlotlyEventRoot;
          eventRoot.on?.("plotly_click", handlePointClick);
        });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const message = error instanceof Error ? error.message : "Plot render failed.";
        setPlotError(message);
      });
    return () => {
      cancelled = true;
      const eventRoot = rootRef.current as PlotlyEventRoot | null;
      if (eventRoot && onPointClick) {
        eventRoot.removeListener?.("plotly_click", handlePointClick);
      }
      if (window.Plotly && rootRef.current) {
        window.Plotly.purge(rootRef.current);
      }
    };
  }, [figure, showModeBar, onPointClick]);

  function handlePointClick(event: { points?: Array<Record<string, unknown>> }): void {
    const point = event.points?.[0];
    if (point && onPointClick) onPointClick(point);
  }

  if (!figure) {
    return <p className="wb-caption">No figure payload available.</p>;
  }
  if (plotError) {
    return <p className="wb-caption">Plot rendering failed: {plotError}</p>;
  }
  return (
    <div
      ref={rootRef}
      className="wb-plotly"
      style={{ height: `${height}px`, width: "100%" }}
      aria-label="plotly-figure"
    />
  );
}
