import { useMemo, useState } from "react";

import type { ExcursionBarRow, RequirementTierRow } from "../../api/contracts";

type RequirementLadderProps = {
  envelopeDisplayName: string;
  envelopeProvenance: "catalogue_preset" | "mission_declared" | "mission_derived";
  tiers: RequirementTierRow[];
  excursion?: ExcursionBarRow[];
  onInspectTier?: (tier: RequirementTierRow) => void;
};

function tierLabel(tier: string): string {
  const normalized = tier.trim().toLowerCase();
  if (normalized === "science") return "SCIENCE";
  if (normalized === "survival") return "SURVIVAL";
  if (normalized === "storage") return "STORAGE";
  return tier.toUpperCase();
}

function tierSortOrder(tier: string): number {
  const normalized = tier.trim().toLowerCase();
  if (normalized === "storage") return 0;
  if (normalized === "survival") return 1;
  if (normalized === "science") return 2;
  return 3;
}

function formatTemp(value: number | null): string {
  if (value === null) return "—";
  return `${value.toFixed(1)} C`;
}

function formatDuration(maxDurationH: number | null): string {
  if (maxDurationH === null) return "steady";
  return `<= ${maxDurationH.toFixed(0)} h`;
}

export function RequirementLadder({
  envelopeDisplayName,
  envelopeProvenance,
  tiers,
  excursion = [],
  onInspectTier,
}: RequirementLadderProps): JSX.Element {
  if (tiers.length === 0) {
    return <p className="wb-caption">No requirement ladder rows are available.</p>;
  }

  const sorted = [...tiers].sort((left, right) => tierSortOrder(left.tier) - tierSortOrder(right.tier));
  const defaultTierName =
    sorted.find((row) => row.tier.trim().toLowerCase() === "survival")?.tier ?? sorted[0]?.tier ?? "";
  const [selectedTierName, setSelectedTierName] = useState<string>(defaultTierName);
  const mins = sorted.map((row) => row.min_c).filter((value): value is number => value !== null);
  const maxs = sorted.map((row) => row.max_c).filter((value): value is number => value !== null);
  const domainMin = mins.length > 0 ? Math.min(...mins) : 0;
  const domainMax = maxs.length > 0 ? Math.max(...maxs) : 1;
  const domainSpan = Math.max(domainMax - domainMin, 1e-6);
  const selectedTier = sorted.find((tier) => tier.tier === selectedTierName) ?? sorted[0] ?? null;
  const selectedExcursion = useMemo(
    () => excursion.filter((row) => row.tier === (selectedTier?.tier ?? "")),
    [excursion, selectedTier?.tier],
  );
  const maxDwellH = Math.max(
    ...selectedExcursion
      .map((row) => row.max_dwell_h)
      .filter((value) => Number.isFinite(value) && value > 0),
    1,
  );
  const provenanceLabel = envelopeProvenance === "catalogue_preset" ? "preset" : "mission spec";

  return (
    <div className="wb-requirement-ladder" data-testid="requirement-ladder">
      <div className="wb-requirement-ladder__header">
        <p className="wb-chart__title">Requirement Ladder</p>
        <p className="wb-caption">
          envelope: <span className="wb-code">{envelopeDisplayName || "Mission spec"}</span>{" "}
          <span className="wb-status wb-status--valid">{provenanceLabel}</span>
        </p>
      </div>
      <p className="wb-caption">Select a tier to inspect excursion budget and closure evidence.</p>
      <div className="wb-requirement-ladder__axis">
        <span className="wb-num">{domainMin.toFixed(1)} C</span>
        <span className="wb-num">{domainMax.toFixed(1)} C</span>
      </div>
      <div className="wb-requirement-ladder__rows">
        {sorted.map((tier) => {
          const min = tier.min_c ?? domainMin;
          const max = tier.max_c ?? domainMax;
          const leftPct = ((Math.min(min, max) - domainMin) / domainSpan) * 100;
          const widthPct = (Math.abs(max - min) / domainSpan) * 100;
          const sourceLabel = tier.is_sourced ? tier.source : "{placeholder}";
          const chipClass = tier.is_sourced ? "wb-status wb-status--valid" : "wb-status wb-status--warning";
          return (
            <button
              key={tier.tier}
              type="button"
              className={`wb-requirement-ladder__row${selectedTier?.tier === tier.tier ? " wb-requirement-ladder__row--selected" : ""}`}
              onClick={() => {
                setSelectedTierName(tier.tier);
                onInspectTier?.(tier);
              }}
            >
              <p className="wb-requirement-ladder__tier">{tierLabel(tier.tier)}</p>
              <div className="wb-requirement-ladder__track">
                <div
                  className={
                    tier.kind === "preference"
                      ? "wb-requirement-ladder__band wb-requirement-ladder__band--preference"
                      : "wb-requirement-ladder__band wb-requirement-ladder__band--hard-stop"
                  }
                  style={{ left: `${leftPct.toFixed(2)}%`, width: `${Math.max(widthPct, 1.5).toFixed(2)}%` }}
                />
              </div>
              <p className="wb-num wb-requirement-ladder__range">
                {formatTemp(tier.min_c)} - {formatTemp(tier.max_c)}
              </p>
              <p className="wb-caption">{formatDuration(tier.max_duration_h)}</p>
              <p className="wb-caption">{tier.recoverable === null ? "recoverable: —" : `recoverable: ${tier.recoverable ? "yes" : "no"}`}</p>
              <span className={chipClass}>{tier.is_sourced ? "SOURCED" : "OPEN"}</span>
              <p className="wb-code wb-code--wrap">{sourceLabel}</p>
            </button>
          );
        })}
      </div>
      <div className="wb-requirement-ladder__excursion" data-testid="requirement-excursion">
        <p className="wb-chart__title">Excursion Strip (Discrete)</p>
        <p className="wb-caption">
          selected tier: <span className="wb-code">{tierLabel(selectedTier?.tier ?? "science")}</span>
        </p>
        {selectedExcursion.length === 0 ? (
          <p className="wb-caption">No excursion rows are available for this tier.</p>
        ) : (
          <div className="wb-requirement-ladder__excursion-rows">
            {selectedExcursion.map((row, index) => {
              const hasTolerance = row.max_dwell_h > 0;
              const widthPct = (Math.max(row.max_dwell_h, 0) / maxDwellH) * 100;
              return (
                <div
                  className="wb-requirement-ladder__excursion-row"
                  key={`${row.tier}:${row.delta_c}:${index}`}
                >
                  <p className="wb-num">
                    {row.delta_c >= 0 ? "+" : ""}{row.delta_c.toFixed(1)} C
                  </p>
                  <div className="wb-requirement-ladder__excursion-track">
                    {hasTolerance ? (
                      <div
                        className="wb-requirement-ladder__excursion-bar"
                        style={{ width: `${Math.max(8, widthPct).toFixed(1)}%` }}
                      />
                    ) : (
                      <span className="wb-requirement-ladder__excursion-zero" aria-label="Zero excursion tolerance">
                        0 h hard band
                      </span>
                    )}
                  </div>
                  <p className="wb-num">{hasTolerance ? `${row.max_dwell_h.toFixed(1)} h` : "0.0 h"}</p>
                  <p className="wb-caption">
                    {row.observed_case_id ? `observed ${row.observed_case_id}` : "no observed marker"}
                    {row.observed_time_to_limit_h === null
                      ? ""
                      : ` · ttl ${row.observed_time_to_limit_h.toFixed(1)} h`}
                  </p>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
