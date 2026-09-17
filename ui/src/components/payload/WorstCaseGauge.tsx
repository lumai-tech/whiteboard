import { useMemo } from "react";

import type {
  FreeSurfaceFluxSensitivity,
  RequirementTierRow,
  ThermalCaseRow,
  ThermalCaseTransientResponse,
} from "../../api/contracts";

type WorstCaseGaugeProps = {
  cases: ThermalCaseRow[];
  tiers?: RequirementTierRow[];
  selectedCaseId?: string | null;
  onSelectCase?: (row: ThermalCaseRow) => void;
  onClearSelection?: () => void;
  transient?: ThermalCaseTransientResponse | null;
  transientLoading?: boolean;
  transientError?: string | null;
  freeSurfaceFluxSensitivity?: FreeSurfaceFluxSensitivity | null;
};

type CaseLegendGroup = {
  regime: string;
  label: string;
  rows: ThermalCaseRow[];
};

const REGIME_ORDER = ["hot", "cold", "cyclic", "dwell", "other"];
const REGIME_LABELS: Record<string, string> = {
  hot: "Hot",
  cold: "Cold",
  cyclic: "Cyclic",
  dwell: "Dwell",
  other: "Other",
};

const CASE_ORDER = [
  "H1",
  "H2",
  "C1",
  "C2",
  "X1",
  "X2",
  "X3",
  "D1",
  "D2",
  "X2_SAFE_HOLD",
];

function caseSortOrder(caseId: string): number {
  const index = CASE_ORDER.indexOf(caseId);
  return index >= 0 ? index : CASE_ORDER.length + 1;
}

function tempBounds(cases: ThermalCaseRow[]): { min: number; max: number } {
  const values = cases
    .flatMap((row) => [row.sample_min_c, row.sample_max_c, row.tier_min_c, row.tier_max_c])
    .filter((value): value is number => value !== null);
  if (values.length === 0) return { min: 0, max: 1 };
  const min = Math.min(...values);
  const max = Math.max(...values);
  const padding = Math.max((max - min) * 0.08, 1.0);
  return { min: min - padding, max: max + padding };
}

function formatCaseDetail(row: ThermalCaseRow): string {
  const powered = row.powered ? "powered" : "unpowered";
  const crossing =
    row.time_to_limit_h === null
      ? "no crossing in simulated window"
      : `ttl ${row.time_to_limit_h.toFixed(1)} h`;
  return `${powered} · ${crossing}`;
}

function tierBandStyle(tier: string): string {
  const normalized = tier.trim().toLowerCase();
  if (normalized === "science") return "science";
  if (normalized === "survival") return "survival";
  if (normalized === "storage") return "storage";
  return "other";
}

function providerKindLabel(providerKind: string | null | undefined): string {
  const normalized = (providerKind ?? "").trim().toLowerCase();
  if (normalized === "host_regulated") return "host_regulated";
  if (normalized === "free_surface_flux") return "free_surface_flux";
  if (normalized === "provider_supplied") return "provider_supplied";
  if (normalized === "aeroheating") return "aeroheating";
  return "not_declared";
}

function boundarySourceLabel(boundarySource: string | null | undefined): string {
  const normalized = (boundarySource ?? "").trim();
  return normalized.length > 0 ? normalized : "not_declared";
}

function hostAuthorityLabel(hostAuthorityState: string | null | undefined): string {
  const normalized = (hostAuthorityState ?? "").trim().toLowerCase();
  if (normalized === "sourced") return "sourced";
  if (normalized === "open") return "open";
  if (normalized === "modeled") return "modeled";
  return "n/a";
}

function buildLinePath(
  xs: number[],
  ys: number[],
  xScale: (value: number) => number,
  yScale: (value: number) => number,
): string {
  if (xs.length === 0 || ys.length === 0) return "";
  const length = Math.min(xs.length, ys.length);
  let path = "";
  for (let index = 0; index < length; index += 1) {
    const x = xScale(xs[index]);
    const y = yScale(ys[index]);
    path = `${path}${index === 0 ? "M" : " L"}${x.toFixed(2)} ${y.toFixed(2)}`;
  }
  return path;
}

function normalizeVector(dx: number, dy: number): { x: number; y: number } {
  const magnitude = Math.hypot(dx, dy);
  if (magnitude <= 1e-6) return { x: 0, y: -1 };
  return { x: dx / magnitude, y: dy / magnitude };
}

function buildArcPath(
  cx: number,
  cy: number,
  radius: number,
  startAngleRad: number,
  endAngleRad: number,
): string {
  const startX = cx + radius * Math.cos(startAngleRad);
  const startY = cy + radius * Math.sin(startAngleRad);
  const endX = cx + radius * Math.cos(endAngleRad);
  const endY = cy + radius * Math.sin(endAngleRad);
  const delta = endAngleRad - startAngleRad;
  const largeArcFlag = Math.abs(delta) > Math.PI ? 1 : 0;
  const sweepFlag = delta >= 0 ? 1 : 0;
  return [
    "M",
    startX.toFixed(2),
    startY.toFixed(2),
    "A",
    radius.toFixed(2),
    radius.toFixed(2),
    "0",
    String(largeArcFlag),
    String(sweepFlag),
    endX.toFixed(2),
    endY.toFixed(2),
  ].join(" ");
}

function toLegendGroups(cases: ThermalCaseRow[]): CaseLegendGroup[] {
  const byRegime = new Map<string, ThermalCaseRow[]>();
  for (const row of cases) {
    const regime = (row.regime || "other").trim().toLowerCase() || "other";
    const rows = byRegime.get(regime) ?? [];
    rows.push(row);
    byRegime.set(regime, rows);
  }
  return [...byRegime.entries()]
    .sort((left, right) => REGIME_ORDER.indexOf(left[0]) - REGIME_ORDER.indexOf(right[0]))
    .map(([regime, rows]) => ({
      regime,
      label: REGIME_LABELS[regime] ?? regime.toUpperCase(),
      rows: [...rows].sort((left, right) => caseSortOrder(left.case_id) - caseSortOrder(right.case_id)),
    }));
}

export function WorstCaseGauge({
  cases,
  tiers = [],
  selectedCaseId,
  onSelectCase,
  onClearSelection,
  transient = null,
  transientLoading = false,
  transientError = null,
  freeSurfaceFluxSensitivity = null,
}: WorstCaseGaugeProps): JSX.Element {
  const orderedCases = useMemo(
    () => [...cases].sort((left, right) => caseSortOrder(left.case_id) - caseSortOrder(right.case_id)),
    [cases],
  );
  const selectedCase =
    selectedCaseId === null || selectedCaseId === undefined
      ? null
      : orderedCases.find((row) => row.case_id === selectedCaseId) ?? null;
  const overviewCases = orderedCases;
  const activeFidelityMethod =
    selectedCase?.fidelity_method ?? orderedCases[0]?.fidelity_method ?? null;
  const activeFidelityRung =
    selectedCase?.fidelity_rung ?? orderedCases[0]?.fidelity_rung ?? null;

  if (orderedCases.length === 0) {
    return <p className="wb-caption">No thermal case rows are available.</p>;
  }

  const bounds = tempBounds(overviewCases);
  const yMin = bounds.min;
  const yMax = bounds.max;
  const ySpan = Math.max(yMax - yMin, 1e-6);

  const margin = { left: 44, right: 18, top: 14, bottom: 32 };
  const width = 900;
  const height = 290;
  const innerWidth = width - margin.left - margin.right;
  const innerHeight = height - margin.top - margin.bottom;
  const yScale = (value: number): number => {
    const ratio = (value - yMin) / ySpan;
    return margin.top + innerHeight - ratio * innerHeight;
  };
  const caseStep = overviewCases.length > 1 ? innerWidth / (overviewCases.length - 1) : innerWidth / 2;
  const xForCase = (index: number): number => margin.left + (overviewCases.length > 1 ? caseStep * index : innerWidth / 2);
  const legendGroups = toLegendGroups(orderedCases);

  const worstHotCaseId = orderedCases
    .filter((row) => row.hot_margin_k !== null)
    .sort((left, right) => (left.hot_margin_k ?? 0) - (right.hot_margin_k ?? 0))[0]?.case_id;
  const worstColdCaseId = orderedCases
    .filter((row) => row.cold_margin_k !== null)
    .sort((left, right) => (left.cold_margin_k ?? 0) - (right.cold_margin_k ?? 0))[0]?.case_id;

  const tierBands = tiers
    .map((tier) => ({
      tier: tier.tier,
      min: tier.min_c,
      max: tier.max_c,
      style: tierBandStyle(tier.tier),
    }))
    .filter((tier): tier is { tier: string; min: number; max: number; style: string } => tier.min !== null && tier.max !== null);

  const transientSamples = transient
    ? Math.min(transient.t_h.length, transient.sample_c.length)
    : 0;

  const transientWidth = 900;
  const transientHeight = 260;
  const transientMargin = { left: 44, right: 20, top: 12, bottom: 34 };
  const transientInnerWidth = transientWidth - transientMargin.left - transientMargin.right;
  const transientInnerHeight = transientHeight - transientMargin.top - transientMargin.bottom;
  const transientXMax =
    transient && transient.t_h.length > 0
      ? Math.max(...transient.t_h, selectedCase?.simulated_duration_h ?? 0)
      : selectedCase?.simulated_duration_h ?? 0;
  const transientYValues = transient
    ? transient.sample_c.slice(0, transientSamples)
    : [];
  if (transient && transient.tier_min_c !== null) transientYValues.push(transient.tier_min_c);
  if (transient && transient.tier_max_c !== null) transientYValues.push(transient.tier_max_c);
  const transientYMin = transientYValues.length > 0 ? Math.min(...transientYValues) - 1.0 : 0;
  const transientYMax = transientYValues.length > 0 ? Math.max(...transientYValues) + 1.0 : 1;
  const transientYSpan = Math.max(transientYMax - transientYMin, 1e-6);
  const transientXScale = (value: number): number =>
    transientMargin.left + ((Math.max(value, 0) / Math.max(transientXMax, 1e-6)) * transientInnerWidth);
  const transientYScale = (value: number): number => {
    const ratio = (value - transientYMin) / transientYSpan;
    return transientMargin.top + transientInnerHeight - ratio * transientInnerHeight;
  };
  const transientPath =
    transient && transientSamples > 0
      ? buildLinePath(
          transient.t_h.slice(0, transientSamples),
          transient.sample_c.slice(0, transientSamples),
          transientXScale,
          transientYScale,
        )
      : "";
  const isAnalyticFocus =
    selectedCase?.fidelity_method === "analytic_orbital_flux";
  const freeSurfaceRowsForFocus =
    selectedCase?.provider_kind === "free_surface_flux" && freeSurfaceFluxSensitivity
      ? freeSurfaceFluxSensitivity.rows.filter((row) =>
          selectedCase.attitude ? row.attitude === selectedCase.attitude : true,
        )
      : [];
  const representativeGeometry = (() => {
    if (!selectedCase || !isAnalyticFocus) return null;
    const orbitCx = 132;
    const orbitCy = 88;
    const orbitRadius = 56;
    const earthRadius = 24;
    const sun = { x: 30, y: 28 };
    const satellite = { x: orbitCx, y: orbitCy - orbitRadius };
    const eclipseFraction =
      selectedCase.eclipse_fraction === null || selectedCase.eclipse_fraction === undefined
        ? null
        : Math.max(0, Math.min(0.999, selectedCase.eclipse_fraction));
    const illuminationDuty = eclipseFraction === null ? null : Math.max(0, 1 - eclipseFraction);
    const eclipseArcPath =
      eclipseFraction !== null && eclipseFraction > 0
        ? buildArcPath(
            orbitCx,
            orbitCy,
            orbitRadius,
            -Math.PI * eclipseFraction,
            Math.PI * eclipseFraction,
          )
        : null;
    const attitudeNormalized = (selectedCase.attitude ?? "").trim().toLowerCase();
    let attitudeVector = normalizeVector(0, -1);
    let attitudeLabel = selectedCase.attitude ?? "not_declared";
    if (attitudeNormalized === "sun_pointing") {
      attitudeVector = normalizeVector(sun.x - satellite.x, sun.y - satellite.y);
      attitudeLabel = "sun_pointing";
    } else if (attitudeNormalized === "nadir") {
      attitudeVector = normalizeVector(orbitCx - satellite.x, orbitCy - satellite.y);
      attitudeLabel = "nadir";
    } else if (attitudeNormalized.length > 0) {
      attitudeVector = normalizeVector(-(satellite.y - orbitCy), satellite.x - orbitCx);
      attitudeLabel = attitudeNormalized;
    }
    const attitudeTip = {
      x: satellite.x + attitudeVector.x * 28,
      y: satellite.y + attitudeVector.y * 28,
    };
    const sunVector = normalizeVector(satellite.x - sun.x, satellite.y - sun.y);
    return {
      orbitCx,
      orbitCy,
      orbitRadius,
      earthRadius,
      sun,
      satellite,
      eclipseFraction,
      illuminationDuty,
      eclipseArcPath,
      attitudeTip,
      attitudeLabel,
      sunVectorTip: {
        x: satellite.x - sunVector.x * 10,
        y: satellite.y - sunVector.y * 10,
      },
    };
  })();

  return (
    <div className="wb-worst-case-gauge" data-testid="worst-case-gauge">
      <div className="wb-worst-case-gauge__header">
        <p className="wb-chart__title">Thermal Worst-Case Gauge</p>
        <p className="wb-caption">
          {selectedCase
            ? `focus ${selectedCase.case_id} · ${activeFidelityRung ?? "rung 0"} · ${
                activeFidelityMethod ?? "asserted_profile"
              }`
            : `overview · ${activeFidelityRung ?? "rung 0"} · ${
                activeFidelityMethod ?? "asserted_profile"
              }`}
        </p>
      </div>

      {selectedCase ? (
        <div className="wb-worst-case-gauge__focus-head">
          <button type="button" className="wb-inline-link" onClick={() => onClearSelection?.()}>
            {"< all cases"}
          </button>
        </div>
      ) : null}

      {selectedCase ? (
        <div className="wb-worst-case-gauge__transient">
          <p className="wb-chart__title">Transient Focus</p>
          {transientLoading && !transient ? (
            <p className="wb-caption">Loading transient for {selectedCase.case_id}...</p>
          ) : transientError ? (
            <p className="wb-caption">Transient unavailable: {transientError}</p>
          ) : !transient || transientSamples === 0 ? (
            <p className="wb-caption">No transient samples available.</p>
          ) : (
            <>
              <svg
                className="wb-worst-case-gauge__transient-figure"
                viewBox={`0 0 ${transientWidth} ${transientHeight}`}
                role="img"
                aria-label={`Transient plot for ${selectedCase.case_id}`}
                data-testid="thermal-transient-plot"
              >
                <rect x={0} y={0} width={transientWidth} height={transientHeight} fill="#ffffff" />
                {[0, 0.25, 0.5, 0.75, 1].map((fraction) => {
                  const yValue = transientYMin + transientYSpan * fraction;
                  const y = transientYScale(yValue);
                  return (
                    <g key={`transient-grid-${fraction.toFixed(2)}`}>
                      <line
                        x1={transientMargin.left}
                        y1={y}
                        x2={transientMargin.left + transientInnerWidth}
                        y2={y}
                        className="wb-worst-case-gauge__grid"
                      />
                      <text x={10} y={y + 4} className="wb-worst-case-gauge__axis-label">
                        {yValue.toFixed(1)} C
                      </text>
                    </g>
                  );
                })}
                {[0, 0.25, 0.5, 0.75, 1].map((fraction) => {
                  const xValue = transientXMax * fraction;
                  const x = transientXScale(xValue);
                  return (
                    <g key={`transient-x-${fraction.toFixed(2)}`}>
                      <line
                        x1={x}
                        y1={transientMargin.top}
                        x2={x}
                        y2={transientMargin.top + transientInnerHeight}
                        className="wb-worst-case-gauge__grid wb-worst-case-gauge__grid--vertical"
                      />
                      <text
                        x={x}
                        y={transientHeight - 10}
                        textAnchor="middle"
                        className="wb-worst-case-gauge__axis-label"
                      >
                        {xValue.toFixed(1)} h
                      </text>
                    </g>
                  );
                })}
                {transient.tier_min_c !== null ? (
                  <line
                    x1={transientMargin.left}
                    y1={transientYScale(transient.tier_min_c)}
                    x2={transientMargin.left + transientInnerWidth}
                    y2={transientYScale(transient.tier_min_c)}
                    className="wb-worst-case-gauge__bound"
                  />
                ) : null}
                {transient.tier_max_c !== null ? (
                  <line
                    x1={transientMargin.left}
                    y1={transientYScale(transient.tier_max_c)}
                    x2={transientMargin.left + transientInnerWidth}
                    y2={transientYScale(transient.tier_max_c)}
                    className="wb-worst-case-gauge__bound"
                  />
                ) : null}
                <path d={transientPath} className="wb-worst-case-gauge__transient-path" />
                {transient.time_to_limit_h !== null && transient.crossing_temp_c !== null ? (
                  <circle
                    cx={transientXScale(transient.time_to_limit_h)}
                    cy={transientYScale(transient.crossing_temp_c)}
                    r={5}
                    className="wb-worst-case-gauge__crossing"
                  />
                ) : null}
              </svg>
              <p className="wb-caption">
                Tier: <span className="wb-code">{transient.tier_applied}</span> · crossing{" "}
                <span className="wb-code">
                  {transient.crossing_side
                    ? `${transient.crossing_side} @ ${transient.crossing_temp_c?.toFixed(1) ?? "—"} C`
                    : "none in simulated window"}
                </span>
              </p>
            </>
          )}
        </div>
      ) : (
        <>
          <div className="wb-case-legend" data-testid="worst-case-gauge-legend">
            {legendGroups.map((group) => (
              <div className="wb-case-legend__group" key={group.regime}>
                <p className="wb-case-legend__title">{group.label}</p>
                <div className="wb-case-legend__rows">
                  {group.rows.map((row) => (
                    <p className="wb-caption" key={`${group.regime}:${row.case_id}`}>
                      <span className="wb-code">{row.case_id}</span> {row.name} · {row.situation ?? "situation pending"} ·{" "}
                      <span className="wb-code">{row.powered ? "powered" : "unpowered"}</span>
                    </p>
                  ))}
                </div>
              </div>
            ))}
          </div>
          <svg
            className="wb-worst-case-gauge__figure"
            viewBox={`0 0 ${width} ${height}`}
            role="img"
            aria-label="Thermal case overview figure"
            data-testid="worst-case-gauge-figure"
          >
            <rect x={0} y={0} width={width} height={height} fill="#ffffff" />
            {tierBands.map((tier) => {
              const top = yScale(Math.max(tier.min, tier.max));
              const bottom = yScale(Math.min(tier.min, tier.max));
              return (
                <rect
                  key={tier.tier}
                  x={margin.left}
                  y={top}
                  width={innerWidth}
                  height={Math.max(1, bottom - top)}
                  className={`wb-worst-case-gauge__band wb-worst-case-gauge__band--${tier.style}`}
                />
              );
            })}
            {[0, 0.25, 0.5, 0.75, 1].map((fraction) => {
              const yValue = yMin + ySpan * fraction;
              const y = yScale(yValue);
              return (
                <g key={`grid-${fraction.toFixed(2)}`}>
                  <line x1={margin.left} y1={y} x2={margin.left + innerWidth} y2={y} className="wb-worst-case-gauge__grid" />
                  <text x={10} y={y + 4} className="wb-worst-case-gauge__axis-label">
                    {yValue.toFixed(1)} C
                  </text>
                </g>
              );
            })}
            {overviewCases.map((row, index) => {
              const min = row.sample_min_c ?? yMin;
              const max = row.sample_max_c ?? yMax;
              const finalMean = row.final_mean_c ?? (min + max) / 2;
              const x = xForCase(index);
              const isSelected = selectedCaseId === row.case_id;
              return (
                <g key={row.case_id}>
                  <line x1={x} y1={yScale(min)} x2={x} y2={yScale(max)} className={`wb-worst-case-gauge__stem${isSelected ? " wb-worst-case-gauge__stem--selected" : ""}`} />
                  <circle cx={x} cy={yScale(finalMean)} r={4.5} className={`wb-worst-case-gauge__mean${isSelected ? " wb-worst-case-gauge__mean--selected" : ""}`} />
                  <text x={x} y={height - 11} textAnchor="middle" className="wb-worst-case-gauge__case-label">
                    {row.case_id}
                  </text>
                </g>
              );
            })}
          </svg>
          <div className="wb-worst-case-gauge__rows">
            {overviewCases.map((row) => {
              const hotFlag = row.case_id === worstHotCaseId ? " · worst hot" : "";
              const coldFlag = row.case_id === worstColdCaseId ? " · worst cold" : "";
              return (
                <button
                  key={row.case_id}
                  type="button"
                  className={`wb-worst-case-gauge__row${selectedCaseId === row.case_id ? " wb-worst-case-gauge__row--selected" : ""}`}
                  onClick={() => onSelectCase?.(row)}
                >
                  <p className="wb-worst-case-gauge__label">
                    {row.case_id} {row.name}
                  </p>
                  <p className="wb-num wb-worst-case-gauge__temps">
                    {row.sample_min_c?.toFixed(1) ?? "—"} to {row.sample_max_c?.toFixed(1) ?? "—"} C
                  </p>
                  <p className="wb-caption">
                    {formatCaseDetail(row)}
                    {hotFlag}
                    {coldFlag}
                  </p>
                </button>
              );
            })}
          </div>
        </>
      )}

      {selectedCase ? (
        <div className="wb-worst-case-gauge__conditions">
          <p className="wb-chart__title">Driving Conditions</p>
          {isAnalyticFocus ? (
            <div className="wb-worst-case-gauge__conditions-grid">
              <div className="wb-worst-case-gauge__condition-card">
                <p className="wb-worst-case-gauge__condition-title">ORBIT & ATTITUDE</p>
                <p className="wb-caption">
                  orbit + attitude: beta {selectedCase.beta_deg === null ? "—" : `${selectedCase.beta_deg.toFixed(1)} deg`} ·{" "}
                  {selectedCase.attitude ?? "—"} · eclipse {selectedCase.eclipse_fraction === null ? "—" : selectedCase.eclipse_fraction.toFixed(2)}
                </p>
                <p className="wb-caption">
                  altitude/inclination: {selectedCase.orbit_altitude_km === null ? "—" : `${selectedCase.orbit_altitude_km.toFixed(0)} km`} /{" "}
                  {selectedCase.inclination_deg === null ? "—" : `${selectedCase.inclination_deg.toFixed(1)} deg`}
                </p>
              </div>
              <div className="wb-worst-case-gauge__condition-card">
                <p className="wb-worst-case-gauge__condition-title">THERMAL ENVIRONMENT (derived)</p>
                <p className="wb-caption">
                  sunlit eq: {selectedCase.host_eq_sunlit_c === null ? "—" : `${selectedCase.host_eq_sunlit_c.toFixed(1)} C`}
                </p>
                <p className="wb-caption">
                  eclipse eq: {selectedCase.host_eq_eclipse_c === null ? "—" : `${selectedCase.host_eq_eclipse_c.toFixed(1)} C`}
                </p>
                <p className="wb-caption">
                  host profile: {selectedCase.host_env_c === null ? "—" : `${selectedCase.host_env_c.toFixed(1)} C`} mean ·{" "}
                  {selectedCase.host_env_amplitude_k === null || selectedCase.host_env_period_min === null
                    ? "swing —"
                    : `±${Math.abs(selectedCase.host_env_amplitude_k).toFixed(1)} K @ ${selectedCase.host_env_period_min.toFixed(1)} min`}
                </p>
              </div>
              <div className="wb-worst-case-gauge__condition-card">
                <p className="wb-worst-case-gauge__condition-title">BOUNDARY PROVIDER</p>
                <p className="wb-caption">
                  provider: {providerKindLabel(selectedCase.provider_kind)}
                </p>
                <p className="wb-caption">
                  source: {boundarySourceLabel(selectedCase.boundary_source)}
                </p>
                <p className="wb-caption">
                  authority: {hostAuthorityLabel(selectedCase.host_authority_state)}
                </p>
                <p className="wb-caption">
                  {selectedCase.provider_kind === "host_regulated" && selectedCase.host_authority_state === "open"
                    ? "host ICD range unsourced; case falls back to asserted interface profile."
                    : selectedCase.provider_kind === "free_surface_flux"
                      ? "free-surface flux solve includes radiator rejection (A_emit > A_absorb)."
                      : selectedCase.provider_kind === "provider_supplied" || selectedCase.provider_kind === "aeroheating"
                        ? "provider stub active for this phase; scenario-specific provider wiring is pending."
                        : "provider metadata not declared for this case."}
                </p>
                {selectedCase.provider_kind === "free_surface_flux" && freeSurfaceFluxSensitivity ? (
                  <>
                    <p className="wb-caption">
                      optics source: {freeSurfaceFluxSensitivity.optics_source ?? "source not declared"}
                    </p>
                    <p className="wb-caption">
                      hot ref {freeSurfaceFluxSensitivity.hot_case_id ?? "—"} · cold ref{" "}
                      {freeSurfaceFluxSensitivity.cold_case_id ?? "—"} · nominal radiator{" "}
                      {freeSurfaceFluxSensitivity.nominal_radiator_area_m2?.toFixed(3) ?? "—"} m2
                    </p>
                    {freeSurfaceRowsForFocus.slice(0, 3).map((row) => (
                      <p className="wb-caption" key={`${row.attitude}:${row.radiator_area_m2.toFixed(4)}`}>
                        {row.attitude} · radiator {row.radiator_area_m2.toFixed(3)} m2 · host mean{" "}
                        {row.host_mean_c === null ? "—" : `${row.host_mean_c.toFixed(1)} C`} · hot margin{" "}
                        {row.hot_margin_k === null ? "—" : `${row.hot_margin_k.toFixed(1)} K`} · cold margin{" "}
                        {row.cold_margin_k === null ? "—" : `${row.cold_margin_k.toFixed(1)} K`}
                      </p>
                    ))}
                    <p className="wb-caption">
                      {freeSurfaceFluxSensitivity.note ??
                        "Larger radiator area or nadir hold lowers host mean and hot-side burden."}
                    </p>
                  </>
                ) : null}
              </div>
              <div className="wb-worst-case-gauge__condition-card">
                <p className="wb-worst-case-gauge__condition-title">OPERATING STATE</p>
                <p className="wb-caption">
                  operating state: mode {selectedCase.operating_mode ?? "—"} · heater{" "}
                  {selectedCase.heater_enabled === null ? "—" : selectedCase.heater_enabled ? "ON" : "OFF"}
                </p>
                <p className="wb-caption">
                  tier: {selectedCase.tier_applied} · meaning: {selectedCase.situation ?? "—"}
                </p>
              </div>
              <div className="wb-worst-case-gauge__condition-card wb-worst-case-gauge__condition-card--full">
                <p className="wb-worst-case-gauge__condition-title">REPRESENTATIVE GEOMETRY</p>
                {representativeGeometry ? (
                  <div className="wb-worst-case-gauge__geometry-wrap">
                    <svg
                      className="wb-worst-case-gauge__geometry-figure"
                      viewBox="0 0 264 172"
                      role="img"
                      aria-label={`Representative thermal geometry for ${selectedCase.case_id}`}
                      data-testid="representative-geometry-figure"
                    >
                      <defs>
                        <marker
                          id={`wb-geometry-arrow-${selectedCase.case_id}`}
                          markerWidth="7"
                          markerHeight="7"
                          refX="6"
                          refY="3.5"
                          orient="auto"
                        >
                          <polygon points="0 0, 7 3.5, 0 7" className="wb-worst-case-gauge__geometry-arrowhead" />
                        </marker>
                      </defs>
                      <circle
                        cx={representativeGeometry.orbitCx}
                        cy={representativeGeometry.orbitCy}
                        r={representativeGeometry.orbitRadius}
                        className="wb-worst-case-gauge__geometry-orbit"
                      />
                      {representativeGeometry.eclipseArcPath ? (
                        <path d={representativeGeometry.eclipseArcPath} className="wb-worst-case-gauge__geometry-eclipse" />
                      ) : null}
                      <circle
                        cx={representativeGeometry.orbitCx}
                        cy={representativeGeometry.orbitCy}
                        r={representativeGeometry.earthRadius}
                        className="wb-worst-case-gauge__geometry-earth"
                      />
                      <circle
                        cx={representativeGeometry.sun.x}
                        cy={representativeGeometry.sun.y}
                        r={10}
                        className="wb-worst-case-gauge__geometry-sun"
                      />
                      <line
                        x1={representativeGeometry.sun.x}
                        y1={representativeGeometry.sun.y}
                        x2={representativeGeometry.sun.x + 14}
                        y2={representativeGeometry.sun.y - 12}
                        className="wb-worst-case-gauge__geometry-ray"
                      />
                      <line
                        x1={representativeGeometry.sun.x}
                        y1={representativeGeometry.sun.y}
                        x2={representativeGeometry.sun.x + 16}
                        y2={representativeGeometry.sun.y}
                        className="wb-worst-case-gauge__geometry-ray"
                      />
                      <line
                        x1={representativeGeometry.sun.x}
                        y1={representativeGeometry.sun.y}
                        x2={representativeGeometry.sun.x + 14}
                        y2={representativeGeometry.sun.y + 12}
                        className="wb-worst-case-gauge__geometry-ray"
                      />
                      <line
                        x1={representativeGeometry.sun.x + 14}
                        y1={representativeGeometry.sun.y}
                        x2={representativeGeometry.sunVectorTip.x}
                        y2={representativeGeometry.sunVectorTip.y}
                        className="wb-worst-case-gauge__geometry-vector"
                        markerEnd={`url(#wb-geometry-arrow-${selectedCase.case_id})`}
                      />
                      <circle
                        cx={representativeGeometry.satellite.x}
                        cy={representativeGeometry.satellite.y}
                        r={4.5}
                        className="wb-worst-case-gauge__geometry-satellite"
                      />
                      <line
                        x1={representativeGeometry.satellite.x}
                        y1={representativeGeometry.satellite.y}
                        x2={representativeGeometry.attitudeTip.x}
                        y2={representativeGeometry.attitudeTip.y}
                        className="wb-worst-case-gauge__geometry-attitude"
                        markerEnd={`url(#wb-geometry-arrow-${selectedCase.case_id})`}
                      />
                      <text x={16} y={18} className="wb-worst-case-gauge__geometry-label">
                        sun
                      </text>
                      <text
                        x={representativeGeometry.orbitCx - 16}
                        y={representativeGeometry.orbitCy + 5}
                        className="wb-worst-case-gauge__geometry-label"
                      >
                        Earth
                      </text>
                      <text x={198} y={24} className="wb-worst-case-gauge__geometry-label">
                        eclipse shadow
                      </text>
                      <text x={172} y={154} className="wb-worst-case-gauge__geometry-label">
                        β {selectedCase.beta_deg === null ? "—" : `${selectedCase.beta_deg.toFixed(1)}°`}
                      </text>
                    </svg>
                    <div className="wb-worst-case-gauge__geometry-meta">
                      <p className="wb-caption">
                        eclipse fraction {representativeGeometry.eclipseFraction === null
                          ? "—"
                          : representativeGeometry.eclipseFraction.toFixed(2)} · illumination duty{" "}
                        {representativeGeometry.illuminationDuty === null
                          ? "—"
                          : representativeGeometry.illuminationDuty.toFixed(2)}
                      </p>
                      <p className="wb-caption">
                        attitude lever: <span className="wb-code">{representativeGeometry.attitudeLabel}</span> ·
                        vector shown from payload state on orbit ring.
                      </p>
                    </div>
                  </div>
                ) : null}
                <p className="wb-caption">
                  representative — not a computed orbit (not to scale).
                </p>
              </div>
            </div>
          ) : (
            <div className="wb-worst-case-gauge__conditions-grid">
              <div className="wb-worst-case-gauge__condition-card">
                <p className="wb-worst-case-gauge__condition-title">HOST ENVIRONMENT (asserted)</p>
                <p className="wb-caption">
                  host environment (asserted): {selectedCase.host_env_c === null ? "—" : `${selectedCase.host_env_c.toFixed(1)} C`}
                  {selectedCase.host_env_amplitude_k === null || selectedCase.host_env_period_min === null
                    ? ""
                    : ` · ±${Math.abs(selectedCase.host_env_amplitude_k).toFixed(1)} K @ ${selectedCase.host_env_period_min.toFixed(1)} min`}
                </p>
                <p className="wb-caption">
                  provenance: asserted first-pass scoping (not flux/attitude-derived).
                </p>
              </div>
              <div className="wb-worst-case-gauge__condition-card">
                <p className="wb-worst-case-gauge__condition-title">BOUNDARY PROVIDER</p>
                <p className="wb-caption">
                  provider: {providerKindLabel(selectedCase.provider_kind)}
                </p>
                <p className="wb-caption">
                  source: {boundarySourceLabel(selectedCase.boundary_source)}
                </p>
                <p className="wb-caption">
                  authority: {hostAuthorityLabel(selectedCase.host_authority_state)}
                </p>
              </div>
              <div className="wb-worst-case-gauge__condition-card">
                <p className="wb-worst-case-gauge__condition-title">OPERATING STATE</p>
                <p className="wb-caption">
                  operating state: mode {selectedCase.operating_mode ?? "—"} · heater{" "}
                  {selectedCase.heater_enabled === null ? "—" : selectedCase.heater_enabled ? "ON" : "OFF"}
                </p>
                <p className="wb-caption">
                  note: switch fidelity to analytic orbital flux to derive beta/attitude/eclipse drivers.
                </p>
              </div>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
