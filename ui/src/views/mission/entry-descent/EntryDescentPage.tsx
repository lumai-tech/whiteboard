import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import type {
  AnalysisStatus,
  EntryDescentCaseListResponse,
  EntryDescentCaseResponse,
  EntryDescentFigureResponse,
  EntryDescentNumericIntervalResponse,
  EntryDescentPageResponse,
  EntryDescentProductState,
  EntryDescentRequirementLevelResponse,
  EntryDescentSelectionOptionsResponse,
  EntryDescentUtcWindowResponse,
} from "../../../api/contracts";
import { platformApiClient } from "../../../api/client";
import { EvidenceCard } from "../../../components/EvidenceCard";
import { RawEvidenceDrawer } from "../../../components/RawEvidenceDrawer";
import { ApiErrorCard, ApiLoadingCard } from "../../../components/StateCards";
import { StatusChip } from "../../../components/StatusChip";
import { PlotlyFigure } from "../../../components/charts/PlotlyFigure";
import {
  ClosureActionsPanel,
  DecisionHeader,
  DriverStrip,
  EvidenceTabs,
  PrimaryEvidenceRegion,
  SupportingEvidenceGrid,
} from "../../../components/workflow/WorkflowPrimitives";
import { useApiResource } from "../../../hooks/useApiResource";
import { useWorkspaceContext } from "../../../shell/workspaceContext";

type Selection = {
  scenarioKey: string;
  bodyId: string;
  launchProductId: string;
  recoveryPackageId: string;
  runId: string;
};

type FigureId = "orbit_envelope" | "recovery_map" | "entry_angle_sensitivity" | "propulsion_requirement";
type DispersedCase = EntryDescentCaseListResponse["cases"][number];
type InsertionDecisionEvidence = NonNullable<
  EntryDescentPageResponse["insertion_orbit_envelope"]["decision_evidence"]
>;
type InsertionAccessAtlasCell = InsertionDecisionEvidence["access_atlas"]["cells"][number];

function productStatus(state: EntryDescentProductState): AnalysisStatus {
  if (state === "available") return "valid";
  if (state === "blocked" || state === "no_solution") return "blocked";
  if (state === "not_derived") return "not_run";
  return "warning";
}

function requirementStatus(state: EntryDescentRequirementLevelResponse["state"]): AnalysisStatus {
  if (state === "available") return "valid";
  if (state === "blocked") return "blocked";
  return "not_run";
}

function stateLabel(state: EntryDescentProductState): string {
  if (state === "no_solution") return "NO SOLUTION";
  return state.replaceAll("_", " ").toUpperCase();
}

function readable(value: string): string {
  return value
    .replace(/^synthetic:/, "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function scalarRange(lower: number, upper: number, unit: string, digits = 1): string {
  const left = lower.toFixed(digits);
  const right = upper.toFixed(digits);
  return left === right ? `${left} ${unit}` : `${left}–${right} ${unit}`;
}

function interval(
  value: EntryDescentNumericIntervalResponse | null | undefined,
  options: { divisor?: number; unit?: string; digits?: number } = {},
): string {
  if (!value) return "NOT DERIVED";
  const divisor = options.divisor ?? 1;
  return scalarRange(
    value.lower / divisor,
    value.upper / divisor,
    options.unit ?? value.unit,
    options.digits ?? 2,
  );
}

function intervalSet(
  values: EntryDescentNumericIntervalResponse[] | undefined,
  options: { divisor?: number; unit?: string; digits?: number } = {},
): string {
  if (!values?.length) return "NOT DERIVED";
  return values.map((value) => interval(value, options)).join("; ");
}

function utcWindows(values: EntryDescentUtcWindowResponse[] | undefined): string {
  if (!values?.length) return "NOT DERIVED";
  return values
    .map((value) => `${new Date(value.start_utc).toISOString().slice(0, 16)} → ${new Date(value.end_utc).toISOString().slice(0, 16)} UTC`)
    .join("; ");
}

function days(seconds: number): string {
  return `${(seconds / 86400).toFixed(seconds % 86400 === 0 ? 0 : 1)} d`;
}

function uncertaintyById(
  evidence: InsertionDecisionEvidence | null,
  identifier: string,
): EntryDescentNumericIntervalResponse | null {
  return (
    evidence?.deployment_uncertainties.find(
      (item) => item.distribution_id === identifier,
    )?.interval ??
    evidence?.mass_uncertainties.find((item) => item.distribution_id === identifier)?.interval ??
    null
  );
}

function durationOpportunities(
  rows: InsertionDecisionEvidence["duration_opportunities"] | undefined,
): string {
  if (!rows?.length) return "NOT DERIVED";
  return rows
    .map(
      (row) =>
        `${days(row.duration_s)}: ${row.viable_opportunity_count}/${row.attempted_opportunity_count} viable`,
    )
    .join("; ");
}

function atlasCellLabel(cell: InsertionAccessAtlasCell): string {
  return `${cell.raan_deg.toFixed(1)}° RAAN · ${new Date(cell.deployment_window.start_utc).toISOString().slice(0, 16)} UTC`;
}

function figureFor(page: EntryDescentPageResponse | null, figureId: FigureId) {
  return page?.figures.find((figure) => figure.figure_id === figureId) ?? null;
}

function useFigure(page: EntryDescentPageResponse | null, figureId: FigureId) {
  const reference = figureFor(page, figureId);
  return useApiResource<EntryDescentFigureResponse | null>(
    () => (reference ? platformApiClient.getEntryDescentFigure(reference.href) : Promise.resolve(null)),
    [reference?.href],
    { keepPreviousData: true, cacheKey: reference ? `entry-descent-figure:${reference.href}` : undefined },
  );
}

function figureMeetsPurpose(figureId: FigureId, response: EntryDescentFigureResponse): boolean {
  const traces = response.figure.data as Array<Record<string, unknown>>;
  if (figureId === "orbit_envelope") {
    return traces.some((trace) => trace.type === "heatmap");
  }
  if (figureId === "recovery_map") {
    const names = traces.map((trace) => String(trace.name ?? "").toLowerCase());
    return traces.some((trace) => trace.type === "scattergeo") && names.some((name) => name.includes("boundary"));
  }
  if (figureId === "entry_angle_sensitivity") {
    return traces.some((trace) => trace.type === "scatter" && Array.isArray(trace.x) && Array.isArray(trace.y));
  }
  const names = traces.map((trace) => String(trace.name ?? "").toLowerCase());
  return traces.length >= 3 && names.some((name) => name.includes("required feasible region")) && names.some((name) => name.includes("required δv at"));
}

const incompleteFigureMessage: Record<FigureId, string> = {
  orbit_envelope: "The stored figure is a screening-count chart, not the required RAAN × deployment-epoch robustness atlas with phase retention.",
  recovery_map: "The stored figure does not yet retain the recovery boundary, permitted polygon, exclusions, target and required ellipse needed for a decision-grade recovery map.",
  entry_angle_sensitivity: "The stored figure is a single heat-flux gradient, not the required flight-path-angle versus downrange and footprint-width sensitivity.",
  propulsion_requirement: "The stored figure is only a rectangular min/max envelope; it does not identify the coupled limits, mass curves or governing cases required for the propulsion design region.",
};

function FigureCard({
  figureId,
  title,
  response,
  page,
  height = 380,
  onPointClick,
  unavailableReason,
}: {
  figureId: FigureId;
  title: string;
  response: ReturnType<typeof useFigure>;
  page: EntryDescentPageResponse;
  height?: number;
  onPointClick?: (point: Record<string, unknown>) => void;
  unavailableReason?: string | null;
}): JSX.Element {
  if (response.isRefreshing) return <ApiLoadingCard label={title} />;
  if (response.isLoading && !response.data) return <ApiLoadingCard label={title} />;
  if (response.error) return <ApiErrorCard message={response.error} />;
  if (!response.data) return <p className="wb-evidence-gap">NOT DERIVED · figure payload is absent.</p>;
  const reference = figureFor(page, figureId);
  if (
    response.data.figure_id !== figureId ||
    response.data.context.run_id !== page.context.run_id ||
    response.data.dependency_digest !== reference?.dependency_digest
  ) {
    return <ApiErrorCard message="Figure evidence does not match the active immutable run." />;
  }
  if (unavailableReason) {
    return <div className="wb-evidence-gap" role="note"><strong>NOT DERIVED</strong> · {unavailableReason}</div>;
  }
  if (!figureMeetsPurpose(figureId, response.data)) {
    return <div className="wb-evidence-gap" role="note"><strong>NOT DERIVED</strong> · {incompleteFigureMessage[figureId]}</div>;
  }
  return (
    <>
      <PlotlyFigure figure={response.data.figure} height={height} showModeBar onPointClick={onPointClick} />
      {response.data.notes.map((note) => <p className="wb-caption" key={note}>{note}</p>)}
    </>
  );
}

function SelectionControls({
  options,
  pending,
  hasSelection,
  isSelecting,
  selectionError,
  onSelect,
}: {
  options: EntryDescentSelectionOptionsResponse;
  pending: Pick<Selection, "scenarioKey" | "launchProductId" | "recoveryPackageId">;
  hasSelection: boolean;
  isSelecting: boolean;
  selectionError: string | null;
  onSelect: (field: "scenarioKey" | "launchProductId" | "recoveryPackageId", value: string) => void;
}): JSX.Element {
  const selectedScenarioOption = options.scenarios.find((item) => item.scenario_key === pending.scenarioKey);
  const applicableRecoveries = options.recovery_packages.filter(
    (item) => !selectedScenarioOption || (
      item.scenario_keys.includes(selectedScenarioOption.scenario_key) &&
      item.body_ids.includes(selectedScenarioOption.body_id)
    ),
  );
  return (
    <div className="wb-entry-descent__controls" aria-label="Entry and descent workspace selections">
      <label className="wb-field"><span>Scenario</span><select value={pending.scenarioKey} onChange={(event) => onSelect("scenarioKey", event.target.value)} disabled={isSelecting}><option value="">Select reviewed scenario</option>{options.scenarios.map((item) => <option key={`${item.scenario_key}:${item.body_id}`} value={item.scenario_key}>{readable(item.scenario_key)}</option>)}</select></label>
      <label className="wb-field"><span>Launch vehicle</span><select value={pending.launchProductId} onChange={(event) => onSelect("launchProductId", event.target.value)} disabled={isSelecting}><option value="">Select reviewed launch vehicle</option>{options.launch_products.map((item) => <option key={item.product_id} value={item.product_id}>{item.display_name}</option>)}</select></label>
      <label className="wb-field"><span>Recovery zone</span><select value={pending.recoveryPackageId} onChange={(event) => onSelect("recoveryPackageId", event.target.value)} disabled={isSelecting}><option value="">Select reviewed recovery zone</option>{applicableRecoveries.map((item) => <option key={item.package_id} value={item.package_id}>{item.display_name}</option>)}</select></label>
      <p className="wb-caption" aria-live="polite">{isSelecting ? "Updating selection… previous validated evidence remains visible." : selectionError ?? (hasSelection ? "Selections use reviewed stable identifiers; the active evidence is run-bound." : "Selections use reviewed stable identifiers.")}</p>
    </div>
  );
}

function RequirementValue({ children, derived = true }: { children: string; derived?: boolean }): JSX.Element {
  return derived ? <span className="wb-num">{children}</span> : <span className="wb-not-derived">{children}</span>;
}

function InsertionSection({ page, figure, launchName }: { page: EntryDescentPageResponse; figure: ReturnType<typeof useFigure>; launchName: string }): JSX.Element {
  const result = page.insertion_orbit_envelope;
  const delivery = result.launch_delivery;
  const accepted = result.accepted_orbit;
  const decisionEvidence = result.decision_evidence;
  const atlas = decisionEvidence?.access_atlas;
  const [selectedAtlasCellId, setSelectedAtlasCellId] = useState("");
  useEffect(() => {
    setSelectedAtlasCellId("");
  }, [atlas?.payload_sha256]);
  const selectedAtlasCell = atlas?.cells.find((cell) => cell.cell_id === selectedAtlasCellId);
  const selectAtlasCellFromPoint = (point: Record<string, unknown>): void => {
    const cellId =
      typeof point.customdata === "string"
        ? point.customdata
        : Array.isArray(point.customdata) && typeof point.customdata[0] === "string"
          ? point.customdata[0]
          : null;
    if (cellId && atlas?.cells.some((cell) => cell.cell_id === cellId)) {
      setSelectedAtlasCellId(cellId);
    }
  };
  const eccentricity = uncertaintyById(decisionEvidence, "eccentricity");
  const deploymentEpoch = uncertaintyById(decisionEvidence, "epoch");
  const tumbleRate = uncertaintyById(decisionEvidence, "attitude_tumble");
  const separationDeltaV = uncertaintyById(decisionEvidence, "separation_delta_v");
  const wetMass = uncertaintyById(decisionEvidence, "wet_mass");
  const availablePropellant = uncertaintyById(decisionEvidence, "available_propellant");
  const acceptedOutsideDelivery = Boolean(
    accepted && delivery.altitude_m && accepted.altitude_m.some(
      (item) => item.lower < delivery.altitude_m!.lower || item.upper > delivery.altitude_m!.upper,
    ),
  );
  const duration = result.acceptance_rule;
  return (
    <EvidenceCard className="wb-entry-descent__question" title="1. Insertion-orbit envelope" subtitle="What orbit family and uncertainty must the mission tolerate while preserving recovery access without plane change?" status={productStatus(result.state)}>
      <div className="wb-entry-descent__section-lead">
        <p className="wb-entry-descent__section-state">{stateLabel(result.state)}</p>
        <p><span className="wb-section-header">Selected launch delivery</span><br /><strong>{launchName}</strong> · quoted nominal <span className="wb-num">{delivery.quoted_nominal_altitude_m === null ? "NOT DERIVED" : `${(delivery.quoted_nominal_altitude_m / 1000).toFixed(1)} km`} / {delivery.quoted_nominal_inclination_deg === null ? "NOT DERIVED" : `${delivery.quoted_nominal_inclination_deg.toFixed(2)}°`}</span> · {readable(delivery.bound_basis)}</p>
        <p className="wb-caption">Accepted envelope = launch delivery ∩ mission tolerance ∩ recovery access.</p>
      </div>
      {acceptedOutsideDelivery ? <div className="wb-evidence-gap"><strong>CONTRACT CONFLICT</strong> · the stored accepted altitude envelope extends outside the selected launch-delivery bounds, so it cannot yet be presented as the required intersection.</div> : null}
      <div className="wb-table-wrap">
        <table className="wb-table wb-table--dense wb-entry-descent__decision-table">
          <thead><tr><th>Required decision</th><th>Current definition</th><th>Evidence state</th></tr></thead>
          <tbody>
            <tr><td>Orbit altitude band</td><td><RequirementValue derived={Boolean(accepted)}>{intervalSet(accepted?.altitude_m, { divisor: 1000, unit: "km", digits: 1 })}</RequirementValue></td><td>{accepted ? "Jointly screened" : "Not derived"}</td></tr>
            <tr><td>Inclination band</td><td><RequirementValue derived={Boolean(accepted)}>{intervalSet(accepted?.inclination_deg, { unit: "°", digits: 2 })}</RequirementValue></td><td>{accepted ? "Latitude + corridor screen" : "Not derived"}</td></tr>
            <tr><td>Epoch / RAAN flexibility</td><td><RequirementValue derived={Boolean(accepted)}>{accepted ? `${intervalSet(accepted.raan_deg, { unit: "°", digits: 2 })} · ${utcWindows(accepted.deployment_windows)}` : "NOT DERIVED"}</RequirementValue></td><td>{accepted ? "Joint regions retained" : "Not derived"}</td></tr>
            <tr><td>Deployment dispersion</td><td><RequirementValue derived={Boolean(decisionEvidence)}>{decisionEvidence ? `e ${interval(eccentricity, { digits: 4 })}; deployment epoch ${interval(deploymentEpoch, { unit: "s", digits: 0 })}; tumble ${interval(tumbleRate, { unit: "deg/s", digits: 1 })}; separation Δv ${interval(separationDeltaV, { unit: "m/s", digits: 1 })}.` : "NOT DERIVED · stored Q1 decision evidence is absent"}</RequirementValue></td><td>{decisionEvidence ? "Declared F0 screening inputs" : "Not derived"}</td></tr>
            <tr><td>Initial mass and propellant uncertainty</td><td><RequirementValue derived={Boolean(decisionEvidence)}>{decisionEvidence ? `Wet mass ${interval(wetMass, { unit: "kg", digits: 2 })}; available propellant ${interval(availablePropellant, { unit: "kg", digits: 2 })}.` : "NOT DERIVED · stored Q1 decision evidence is absent"}</RequirementValue></td><td>{decisionEvidence ? "Declared F0 screening inputs" : "Not derived"}</td></tr>
            <tr><td>One-week orbital duration</td><td><RequirementValue derived={Boolean(decisionEvidence)}>{decisionEvidence ? durationOpportunities(decisionEvidence.duration_opportunities) : `${days(duration.nominal_duration_s)} nominal · ${days(duration.minimum_duration_s)}–${days(duration.maximum_duration_s)} accepted · ≥${duration.minimum_viable_opportunity_count} opportunity`}</RequirementValue></td><td>{decisionEvidence ? "Opportunity accounting" : duration.minimum_duration_s === duration.maximum_duration_s ? "Point duration only" : "Duration window"}</td></tr>
          </tbody>
        </table>
      </div>
      <p className="wb-caption wb-entry-descent__geometry-rule">Reaching the recovery-site latitude is necessary but insufficient. Each accepted state must retain a burn epoch and location that reach the authorised interface corridor with an osculating perigee no higher than <span className="wb-num">{(duration.maximum_committed_perigee_altitude_m / 1000).toFixed(0)} km</span>; the ideal access burn targets <span className="wb-num">{(duration.target_perigee_altitude_m / 1000).toFixed(0)} km</span>.</p>
      <div className="wb-entry-descent__figure-block"><p className="wb-section-header">Figure 1 · Robust insertion-access atlas</p><FigureCard figureId="orbit_envelope" title="robust insertion-access atlas" response={figure} page={page} height={470} onPointClick={selectAtlasCellFromPoint} /></div>
      {atlas?.state === "available" ? <div className="wb-entry-descent__atlas-inspection" aria-label="Insertion atlas cell inspection">
        <label className="wb-field"><span>Inspect atlas cell</span><select value={selectedAtlasCellId} onChange={(event) => setSelectedAtlasCellId(event.target.value)}><option value="">Select RAAN and deployment epoch</option>{atlas.cells.map((cell) => <option key={cell.cell_id} value={cell.cell_id}>{atlasCellLabel(cell)}</option>)}</select></label>
        {selectedAtlasCell ? <div className="wb-entry-descent__atlas-detail" aria-live="polite">
          <p><strong>Selected atlas cell</strong> · {atlasCellLabel(selectedAtlasCell)} · <span className="wb-num">{selectedAtlasCell.retained_sample_count}/{selectedAtlasCell.attempted_sample_count} retained ({(selectedAtlasCell.retained_fraction_confidence_interval.lower * 100).toFixed(0)}%)</span></p>
          <dl className="wb-entry-descent__allocation"><div><dt>Accepted phase arcs</dt><dd>{selectedAtlasCell.accepted_phase_arcs_deg.length ? intervalSet(selectedAtlasCell.accepted_phase_arcs_deg, { unit: "°", digits: 1 }) : "None retained"}</dd></div><div><dt>Ideal de-orbit Δv</dt><dd>{selectedAtlasCell.required_ideal_delta_v_m_s ? interval(selectedAtlasCell.required_ideal_delta_v_m_s, { unit: "m/s", digits: 1 }) : "None retained"}</dd></div><div><dt>Duration opportunities</dt><dd>{durationOpportunities(selectedAtlasCell.duration_opportunities)}</dd></div><div><dt>Terminal accounting</dt><dd>{Object.entries(selectedAtlasCell.terminal_counts).map(([outcome, count]) => `${readable(outcome)} ${count}`).join(" · ")}</dd></div><div><dt>Governing rejection</dt><dd>{selectedAtlasCell.governing_rejection_reason ? readable(selectedAtlasCell.governing_rejection_reason) : "None"}</dd></div></dl>
        </div> : <p className="wb-caption">Select a heatmap cell or use the control to inspect its stored phase, duration and rejection evidence.</p>}
      </div> : null}
      {decisionEvidence ? <p className="wb-caption">Tumble, mass and propellant are declared F0 screening bounds. The ideal two-body access screen derives the retrograde Δv to the reviewed perigee target and treats separation Δv only as an injection perturbation; it does not model attitude dynamics, mass depletion or finite burn.</p> : null}
      <p className="wb-caption">{result.accepted_case_count} accepted / {result.attempted_case_count} attempted joint screening cases.</p>
      {result.blocked_reason ? <p className="wb-not-derived">NOT DERIVED · {result.blocked_reason}</p> : null}
    </EvidenceCard>
  );
}

function quantitySummary(level: EntryDescentRequirementLevelResponse): JSX.Element {
  if (level.state !== "available") return <p className="wb-not-derived">NOT DERIVED · {level.blocked_reason}</p>;
  return <dl className="wb-entry-descent__constraint-values">{level.quantities.map((quantity) => <div key={`${level.level}:${quantity.label}`}><dt>{readable(quantity.label)}</dt><dd className="wb-num">{interval(quantity.interval)}</dd></div>)}</dl>;
}

function ConstraintHandoff({ levels }: { levels: EntryDescentRequirementLevelResponse[] }): JSX.Element {
  const stages = [
    { number: 1, title: "Recovery geometry", kind: "Input", levels: levels.filter((item) => item.level <= 3), produces: "Usable touchdown space" },
    { number: 2, title: "Landing requirement", kind: "Derived", levels: levels.filter((item) => item.level === 4), produces: "Maximum acceptable landing dispersion" },
    { number: 3, title: "Atmospheric-interface corridor", kind: "Preliminary", levels: levels.filter((item) => item.level === 5), produces: "Allowable reconstructed interface state" },
    { number: 4, title: "Post-burn state envelope", kind: "Derived", levels: levels.filter((item) => item.level === 6), produces: "Propulsion sizing and execution allocation" },
  ];
  return (
    <div className="wb-entry-descent__constraint-handoff" aria-label="Spatial requirement constraint handoff">
      {stages.map((stage) => {
        const state: EntryDescentRequirementLevelResponse["state"] = stage.levels.some((item) => item.state === "blocked") ? "blocked" : stage.levels.some((item) => item.state === "not_derived") || stage.levels.length === 0 ? "not_derived" : "available";
        return <section className="wb-entry-descent__constraint-stage" key={stage.number}><header><span className="wb-entry-descent__constraint-number">{stage.number}</span><div><h4>{stage.title}</h4><p>{stage.kind}</p></div><StatusChip status={requirementStatus(state)} /></header>{stage.levels.map((level) => <div key={level.level}>{quantitySummary(level)}</div>)}<p className="wb-entry-descent__produces"><span>{stage.number === 4 ? "Handoff" : "Produces"}</span> {stage.produces}</p></section>;
      })}
    </div>
  );
}

function outcomeCount(population: EntryDescentPageResponse["entry_landing_response"], key: string): number {
  return population.terminal_outcome_counts[key] ?? 0;
}

function EllipseComparison({ population }: { population: EntryDescentPageResponse["entry_landing_response"] }): JSX.Element | null {
  const evidence = population.decision_evidence;
  if (!evidence) return null;
  const required = evidence.required_landing_ellipse;
  const achieved = evidence.achieved_landing_ellipse;
  return <div className="wb-table-wrap"><table className="wb-table wb-table--dense"><thead><tr><th>Ellipse</th><th>Semi-major × semi-minor</th><th>Bearing</th><th>Confidence</th></tr></thead><tbody><tr><td>Required</td><td className="wb-num">{(required.semi_major_m / 1000).toFixed(2)} × {(required.semi_minor_m / 1000).toFixed(2)} km</td><td className="wb-num">{required.bearing_deg.toFixed(1)}°</td><td className="wb-num">{(required.confidence_level * 100).toFixed(0)}%</td></tr><tr><td>Achieved</td><td className="wb-num">{(achieved.semi_major_m / 1000).toFixed(2)} × {(achieved.semi_minor_m / 1000).toFixed(2)} km</td><td className="wb-num">{achieved.bearing_deg.toFixed(1)}°</td><td className="wb-num">{(achieved.confidence_level * 100).toFixed(0)}%</td></tr></tbody></table></div>;
}

function SensitivityComparison({ population }: { population: EntryDescentPageResponse["entry_landing_response"] }): JSX.Element | null {
  const sensitivity = population.decision_evidence?.entry_angle_sensitivity;
  if (!sensitivity || sensitivity.state !== "available") return null;
  return <><p className="wb-caption">Controlled comparison from stored reference case <span className="wb-code">{sensitivity.source_case_id}</span>; density, canopy and wind terms remain fixed.</p><div className="wb-table-wrap"><table className="wb-table wb-table--dense"><thead><tr><th>γ input half-width</th><th>Cases</th><th>Downrange response</th><th>Footprint width</th><th>Outcomes</th></tr></thead><tbody>{sensitivity.populations.map((item) => { const halfWidth = Math.max(Math.abs(item.flight_path_angle_uncertainty_deg.lower), Math.abs(item.flight_path_angle_uncertainty_deg.upper)); return <tr key={item.population_id}><td className="wb-num">±{halfWidth.toFixed(3)}°</td><td className="wb-num">{item.case_count}</td><td className="wb-num">{interval(item.downrange_m, { divisor: 1000, unit: "km", digits: 1 })}</td><td className="wb-num">{(item.footprint_width_m.lower / 1000).toFixed(1)} km</td><td>{Object.entries(item.terminal_outcome_counts).map(([outcome, count]) => `${readable(outcome)} ${count}`).join(" · ")}</td></tr>; })}</tbody></table></div></>;
}

function SelectedCase({ selected }: { selected: DispersedCase | null }): JSX.Element {
  if (!selected) return <p className="wb-caption">Select a touchdown marker or a dispersed case from the accessible table to inspect its retained trajectory outputs.</p>;
  const entry = selected.entry_response;
  const interfaceState = selected.atmospheric_interface;
  const deployment = selected.parachute_deployment;
  const drift = selected.parachute_drift;
  return (
    <div className="wb-entry-descent__selected-case">
      <div className="wb-entry-descent__selected-case-heading"><p><span className="wb-section-header">Selected case</span><br /><span className="wb-code">{selected.case_id}</span></p><span>{readable(selected.terminal_outcome)}</span></div>
      <div className="wb-entry-descent__case-grid">
        <section><h4>Atmospheric interface</h4>{interfaceState ? <p className="wb-num">{interfaceState.latitude_deg.toFixed(3)}°, {interfaceState.longitude_deg.toFixed(3)}°<br />{(interfaceState.velocity_m_s / 1000).toFixed(3)} km/s · γ {interfaceState.flight_path_angle_deg.toFixed(3)}° · heading {interfaceState.heading_deg.toFixed(2)}°</p> : <p className="wb-not-derived">NOT REACHED</p>}</section>
        <section><h4>Entry response</h4>{entry ? <p className="wb-num">q̇ peak {(entry.peak_heating_proxy_w_m2 / 1e6).toFixed(3)} MW/m² · decel {(entry.peak_deceleration_m_s2 / 9.80665).toFixed(2)} g<br />heat load {(entry.integrated_heat_load_proxy_j_m2 / 1e6).toFixed(2)} MJ/m² · subsonic {entry.time_to_subsonic_s.toFixed(1)} s</p> : <p className="wb-not-derived">NOT REACHED</p>}</section>
        <section><h4>Stability & parachute</h4><p className="wb-num">Stability {selected.stability_accepted === null ? "NOT ASSESSED" : selected.stability_accepted ? "ACCEPTED" : "REJECTED"}<br />Parachute {selected.parachute_deployed === null ? "NOT REACHED" : selected.parachute_deployed ? "DEPLOYED" : "MISSED"}</p>{deployment && drift ? <p className="wb-num">Mach {deployment.mach.toFixed(3)} · q {deployment.dynamic_pressure_pa.toFixed(1)} Pa · {(deployment.altitude_m / 1000).toFixed(2)} km<br />vertical rate {deployment.vertical_rate_m_s.toFixed(1)} m/s · drift {(drift.distance_m / 1000).toFixed(2)} km @ {drift.direction_deg.toFixed(1)}°</p> : <p className="wb-not-derived">DEPLOYMENT STATE NOT REACHED</p>}</section>
        <section><h4>Landing & containment</h4>{selected.landing ? <p className="wb-num">{selected.landing.latitude_deg.toFixed(3)}°, {selected.landing.longitude_deg.toFixed(3)}° · {selected.landing.speed_m_s.toFixed(2)} m/s<br />{selected.landing.elapsed_time_s.toFixed(1)} s from interface · {readable(selected.containment ?? selected.terminal_outcome)}</p> : <p className="wb-not-derived">NOT REACHED · {selected.terminal_reason}</p>}</section>
      </div>
    </div>
  );
}

function EntryLandingSection({ page, recoveryFigure, sensitivityFigure, showCases, setShowCases }: { page: EntryDescentPageResponse; recoveryFigure: ReturnType<typeof useFigure>; sensitivityFigure: ReturnType<typeof useFigure>; showCases: boolean; setShowCases: (open: boolean) => void }): JSX.Element {
  const population = page.entry_landing_response;
  const tps = page.entry_tps;
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [selectedCaseRunId, setSelectedCaseRunId] = useState<string | null>(null);
  const [caseCursor, setCaseCursor] = useState(0);
  const [showTps, setShowTps] = useState(false);
  const [selectedTpsLineage, setSelectedTpsLineage] = useState<string | null>(tps.governing_case_ids.mass ?? null);
  useEffect(() => {
    setSelectedTpsLineage(tps.governing_case_ids.mass ?? tps.decision_evidence?.lineage_responses[0]?.lineage_id ?? null);
  }, [page.context.run_id, tps.governing_case_ids.mass, tps.decision_evidence]);
  useEffect(() => {
    setShowTps(false);
  }, [page.context.run_id]);
  const hasCases = population.attempted_case_count > 0 && population.state !== "blocked";
  const activeSelectedCaseId = selectedCaseRunId === page.context.run_id ? selectedCaseId : null;
  const selectedTpsAvailable = Boolean(
    selectedTpsLineage
      && tps.decision_evidence?.lineage_responses.some((item) => item.lineage_id === selectedTpsLineage),
  );
  useEffect(() => {
    setCaseCursor(0);
    setShowCases(false);
  }, [page.context.run_id, setShowCases]);
  const cases = useApiResource<EntryDescentCaseListResponse | null>(() => showCases && hasCases ? platformApiClient.getEntryDescentCases(page.context.body_id, page.context.run_id, 8, caseCursor) : Promise.resolve(null), [showCases, hasCases, page.context.body_id, page.context.run_id, caseCursor], { cacheKey: showCases && hasCases ? `entry-descent-cases:${page.context.run_id}:${caseCursor}` : undefined });
  const selectedCase = useApiResource<EntryDescentCaseResponse | null>(() => activeSelectedCaseId ? platformApiClient.getEntryDescentCase(page.context.body_id, page.context.run_id, activeSelectedCaseId) : Promise.resolve(null), [activeSelectedCaseId, page.context.body_id, page.context.run_id], { cacheKey: activeSelectedCaseId ? `entry-descent-case:${page.context.run_id}:${activeSelectedCaseId}` : undefined });
  const tpsCase = useApiResource(() => showTps && selectedTpsLineage && selectedTpsAvailable ? platformApiClient.getEntryDescentTPS(page.context.body_id, page.context.run_id, selectedTpsLineage) : Promise.resolve(null), [showTps, selectedTpsLineage, selectedTpsAvailable, page.context.body_id, page.context.run_id], { cacheKey: showTps && selectedTpsLineage && selectedTpsAvailable ? `entry-descent-tps:${page.context.run_id}:${selectedTpsLineage}` : undefined });
  const selectCase = (caseId: string): void => {
    setSelectedCaseId(caseId);
    setSelectedCaseRunId(page.context.run_id);
    setShowCases(true);
  };
  const selectMapCase = (point: Record<string, unknown>): void => {
    const customData = point.customdata;
    const caseId = Array.isArray(customData) && typeof customData[0] === "string" ? customData[0] : null;
    const caseIndex = Array.isArray(customData) && typeof customData[2] === "number" ? customData[2] : null;
    if (!caseId) return;
    if (caseIndex !== null) setCaseCursor(Math.floor(caseIndex / 8) * 8);
    selectCase(caseId);
  };
  const selected = selectedCase.data?.context.run_id === page.context.run_id ? selectedCase.data.case : null;
  const classified = Object.values(population.terminal_outcome_counts).reduce((total, count) => total + count, 0);
  const nonLanding = outcomeCount(population, "entry_failure") + outcomeCount(population, "stability_rejected") + outcomeCount(population, "deployment_missed") + outcomeCount(population, "solver_failure");
  return (
    <PrimaryEvidenceRegion title="2. Entry corridor & landing footprint" subtitle="What does every dispersed atmospheric-interface case produce, and is the resulting footprint contained?">
      <div className="wb-entry-descent__population-lead"><div><p className="wb-entry-descent__section-state">{stateLabel(population.state)}</p><p><strong>{classified} of {population.attempted_case_count} dispersed cases evaluated and classified.</strong> Deterministic seed <span className="wb-code">{population.sampling_seed}</span>.</p></div><StatusChip status={productStatus(population.state)} /></div>
      <div className="wb-entry-descent__outcomes" aria-label="Dispersed case containment summary"><div><span>Preferred target</span><strong className="wb-num">{outcomeCount(population, "preferred_target_zone")}</strong></div><div><span>Recovery polygon</span><strong className="wb-num">{outcomeCount(population, "recovery_polygon")}</strong></div><div><span>Outside range</span><strong className="wb-num">{outcomeCount(population, "outside_range")}</strong></div><div><span>Keep-out area</span><strong className="wb-num">{outcomeCount(population, "keep_out_area")}</strong></div><div><span>No touchdown</span><strong className="wb-num">{nonLanding}</strong></div></div>
      <SupportingEvidenceGrid layout="grid" left={<EvidenceCard title="Figure 2 · Dispersed recovery map" subtitle="Select a touchdown marker to inspect the same retained case below." status={productStatus(population.state)}><FigureCard figureId="recovery_map" title="dispersed recovery map" response={recoveryFigure} page={page} height={480} onPointClick={selectMapCase} unavailableReason={population.blocked_reason} /><EllipseComparison population={population} /></EvidenceCard>} right={<EvidenceCard title="Constraint handoff" subtitle="Required space only; achieved samples remain on the map." status={productStatus(population.state)}><ConstraintHandoff levels={page.recovery_requirements.levels} /></EvidenceCard>} />
      <EvidenceCard title="Case evidence" subtitle="Select a case to retain the interface → entry → descent → landing chain." status={productStatus(population.state)}>
        {selectedCase.isLoading ? <ApiLoadingCard label="selected dispersed case" /> : null}{selectedCase.error ? <ApiErrorCard message={selectedCase.error} /> : null}{selectedCase.data && selectedCase.data.context.run_id !== page.context.run_id ? <ApiErrorCard message="Selected case evidence does not match the active immutable run." /> : null}
        <SelectedCase selected={selected} />
        {hasCases ? <RawEvidenceDrawer title="Inspect dispersed cases" subtitle="Loads stored cases only when opened" open={showCases} onOpenChange={setShowCases}>
          {cases.isLoading ? <ApiLoadingCard label="dispersed cases" /> : null}{cases.error ? <ApiErrorCard message={cases.error} /> : null}{cases.data && cases.data.context.run_id !== page.context.run_id ? <ApiErrorCard message="Dispersed-case evidence does not match the active immutable run." /> : null}
          {cases.data && cases.data.context.run_id === page.context.run_id ? <><div className="wb-table-wrap"><table className="wb-table wb-table--dense wb-entry-descent__case-table"><thead><tr><th>Case</th><th>Outcome</th><th>Interface</th><th>Landing</th><th /></tr></thead><tbody>{cases.data.cases.map((item) => <tr key={item.case_id} aria-current={item.case_id === activeSelectedCaseId ? "true" : undefined}><td className="wb-code">{item.case_id}</td><td>{readable(item.terminal_outcome)}</td><td className="wb-num">{item.atmospheric_interface ? `${(item.atmospheric_interface.velocity_m_s / 1000).toFixed(2)} km/s · γ ${item.atmospheric_interface.flight_path_angle_deg.toFixed(2)}°` : "NOT REACHED"}</td><td className="wb-num">{item.landing ? `${item.landing.latitude_deg.toFixed(2)}°, ${item.landing.longitude_deg.toFixed(2)}°` : "NOT REACHED"}</td><td><button type="button" className="wb-text-button" onClick={() => selectCase(item.case_id)}>{item.case_id === activeSelectedCaseId ? "Selected" : "Inspect"}</button></td></tr>)}</tbody></table></div><div className="wb-entry-descent__pagination"><button type="button" className="wb-text-button" disabled={cases.data.cursor === 0} onClick={() => setCaseCursor(Math.max(0, cases.data!.cursor - 8))}>Previous</button><span className="wb-caption">Cases {cases.data.cursor + 1}–{cases.data.cursor + cases.data.cases.length} of {cases.data.total_count}</span><button type="button" className="wb-text-button" disabled={cases.data.next_cursor === null} onClick={() => setCaseCursor(cases.data!.next_cursor ?? cases.data!.cursor)}>Next</button></div></> : null}
        </RawEvidenceDrawer> : <p className="wb-not-derived">NOT DERIVED · {population.blocked_reason ?? "No stored dispersed cases are available for this run."}</p>}
      </EvidenceCard>
      <EvidenceCard title="Aerothermal & TPS response" subtitle="Decision-level response from the same dispersed entry population." status={productStatus(tps.state)}>
        <div className="wb-entry-descent__tps-ledger"><div><span>Method / material</span><strong>{tps.fidelity_rung} · {readable(tps.effective_method)} · {readable(tps.selected_material_id)}</strong></div><div><span>Population</span><strong className="wb-num">{tps.evaluated_count} evaluated / {tps.ineligible_count} ineligible / {tps.failed_count} failed</strong></div><div><span>Thermal range</span>{tps.decision_evidence ? <strong className="wb-num">q̇ {interval(tps.decision_evidence.peak_heat_flux_w_m2, { divisor: 1e6, unit: "MW/m²", digits: 3 })} · Q {interval(tps.decision_evidence.integrated_heat_load_j_m2, { divisor: 1e6, unit: "MJ/m²", digits: 2 })}</strong> : <strong className="wb-not-derived">NOT DERIVED</strong>}</div><div><span>Required TPS</span>{tps.required_tps_envelope ? <strong className="wb-num">{(tps.required_tps_envelope.thickness_m * 1000).toFixed(1)} mm · {tps.required_tps_envelope.mass_kg.toFixed(3)} kg</strong> : <strong className="wb-not-derived">NOT DERIVED</strong>}</div><div><span>Mass allocation</span>{tps.required_tps_envelope ? <strong>{readable(tps.required_tps_envelope.allocation_state)} · allocated {tps.required_tps_envelope.allocated_tps_mass_kg.toFixed(3)} kg</strong> : <strong className="wb-not-derived">{tps.blocked_reason}</strong>}</div></div>
        {Object.keys(tps.governing_case_ids).length ? <p className="wb-caption">Governing lineages · {Object.entries(tps.governing_case_ids).map(([kind, id]) => `${readable(kind)} ${id}`).join(" · ")}</p> : null}
        <RawEvidenceDrawer title="Inspect thermal response" subtitle="Loads one stored lossless lineage response when opened" onOpenChange={setShowTps}>
          {tps.decision_evidence ? <label className="wb-entry-descent__select-label">Lineage<select value={selectedTpsLineage ?? ""} onChange={(event) => setSelectedTpsLineage(event.target.value)}>{tps.decision_evidence.lineage_responses.map((item) => <option key={item.lineage_id} value={item.lineage_id}>{item.lineage_id}</option>)}</select></label> : null}
          {tpsCase.isLoading ? <ApiLoadingCard label="TPS lineage response" /> : null}{tpsCase.error ? <ApiErrorCard message={tpsCase.error} /> : null}
          {tpsCase.data && tpsCase.data.context.run_id !== page.context.run_id ? <ApiErrorCard message="TPS lineage evidence does not match the active immutable run." /> : null}
          {tpsCase.data && tpsCase.data.context.run_id === page.context.run_id ? <p className="wb-caption">{tpsCase.data.case ? <><span className="wb-code">{tpsCase.data.case.lineage_id}</span> · q̇ {(tpsCase.data.case.peak_heat_flux_w_m2! / 1e6).toFixed(3)} MW/m² · Q {(tpsCase.data.case.integrated_heat_load_j_m2! / 1e6).toFixed(2)} MJ/m² · {(tpsCase.data.case.required_total_thickness_m! * 1000).toFixed(1)} mm · {tpsCase.data.case.estimated_mass_kg!.toFixed(3)} kg</> : "NOT DERIVED"}</p> : null}
        </RawEvidenceDrawer>
      </EvidenceCard>
      <EvidenceCard title="Figure 3 · Entry-angle sensitivity" status={productStatus(population.state)}><FigureCard figureId="entry_angle_sensitivity" title="entry-angle sensitivity" response={sensitivityFigure} page={page} height={520} unavailableReason={population.decision_evidence?.entry_angle_sensitivity.state === "available" ? null : population.decision_evidence?.entry_angle_sensitivity.blocked_reason ?? population.blocked_reason} /><SensitivityComparison population={population} /></EvidenceCard>
    </PrimaryEvidenceRegion>
  );
}

function entryContribution(item: NonNullable<EntryDescentPageResponse["propulsion_requirement"]["decision_evidence"]>["entry_state_error_allocations"][number]): string {
  const contribution = item.interface_contribution;
  return `Δt ${contribution.epoch_s.toFixed(1)} s · along ${Math.round(contribution.along_track_m / 1000)} km · cross ${Math.round(contribution.cross_track_m / 1000)} km · γ ${contribution.flight_path_angle_deg.toFixed(2)}°`;
}

function PropulsionSection({ page, figure }: { page: EntryDescentPageResponse; figure: ReturnType<typeof useFigure> }): JSX.Element {
  const requirement = page.propulsion_requirement;
  const performance = requirement.required_performance;
  const deltaV = requirement.delta_v;
  const evidence = requirement.decision_evidence;
  const allocationBySource = new Map(evidence?.entry_state_error_allocations.map((item) => [item.source, item]));
  return (
    <EvidenceCard className="wb-entry-descent__question" title="3. Required propulsion capability" subtitle="What candidate-independent propulsion performance is required to place the reconstructed entry state inside the approved corridor?" status={productStatus(requirement.state)}>
      <p className="wb-entry-descent__section-state">{stateLabel(requirement.state)}</p>
      {deltaV && performance ? <>
        <div className="wb-entry-descent__propulsion-layout"><div className="wb-table-wrap"><table className="wb-table wb-table--dense"><thead><tr><th>Required capability</th><th>Derived value</th></tr></thead><tbody><tr><td>Total de-orbit Δv</td><td className="wb-num">{deltaV.total_required_m_s.toFixed(2)} m/s</td></tr><tr><td>Thrust range</td><td className="wb-num">{scalarRange(performance.thrust_min_n, performance.thrust_max_n, "N", 3)}</td></tr><tr><td>Burn duration</td><td className="wb-num">{scalarRange(performance.burn_duration_min_s, performance.burn_duration_max_s, "s", 1)}</td></tr><tr><td>Usable propellant</td><td className="wb-num">{performance.required_usable_propellant_kg.toFixed(3)} kg</td></tr><tr><td>Command termination</td><td>{allocationBySource.get("burn_magnitude")?.architecture_response ?? <span className="wb-not-derived">NOT DERIVED</span>}</td></tr><tr><td>Pointing and settling</td><td>{allocationBySource.get("burn_pointing")?.architecture_response ?? <span className="wb-not-derived">NOT DERIVED</span>}</td></tr><tr><td>Navigation and reconstruction</td><td>{evidence ? `${(evidence.reconstructed_interface_requirement.required_confidence_level * 100).toFixed(0)}% confidence · ${evidence.reconstructed_interface_requirement.reconstruction_deadline_s.toFixed(0)} s deadline` : <span className="wb-not-derived">NOT DERIVED</span>}</td></tr><tr><td>Transient / minimum impulse</td><td>{allocationBySource.get("thruster_transient")?.architecture_response ?? <span className="wb-not-derived">NOT DERIVED</span>}</td></tr></tbody></table></div><div><p className="wb-section-header">Δv control allocation</p><dl className="wb-entry-descent__allocation"><div><dt>Nominal</dt><dd>{deltaV.nominal_m_s.toFixed(2)} m/s</dd></div><div><dt>Insertion</dt><dd>{deltaV.insertion_dispersion_m_s.toFixed(2)} m/s</dd></div><div><dt>Execution</dt><dd>{deltaV.execution_m_s.toFixed(2)} m/s</dd></div><div><dt>State knowledge</dt><dd>{deltaV.state_knowledge_m_s.toFixed(2)} m/s</dd></div><div><dt>Reserve</dt><dd>{deltaV.reserve_m_s.toFixed(2)} m/s</dd></div><div className="wb-entry-descent__allocation-total"><dt>Total</dt><dd>{deltaV.total_required_m_s.toFixed(2)} m/s</dd></div></dl></div></div>
        <p className="wb-section-header">Entry-state execution-accuracy budget</p>{evidence ? <div className="wb-table-wrap"><table className="wb-table wb-table--dense wb-entry-descent__error-budget"><thead><tr><th>Error source</th><th>Allocated source bound</th><th>Atmospheric-interface contribution</th><th>Architecture response</th><th>Verification</th></tr></thead><tbody>{evidence.entry_state_error_allocations.map((item) => <tr key={item.source}><td>{readable(item.source)}</td><td className="wb-num">{interval(item.allocated_source_bound)}</td><td className="wb-num">{entryContribution(item)}</td><td>{item.architecture_response}</td><td>{item.verification_method}</td></tr>)}</tbody></table></div> : <p className="wb-not-derived">NOT DERIVED · stored Q3 entry-state allocations are unavailable.</p>}
        <blockquote className="wb-entry-descent__requirement">Given the pre-burn state covariance and commanded manoeuvre, the post-burn reconstructed state shall predict atmospheric interface inside the approved entry corridor with the required confidence, before the vehicle reaches the irrevocable entry condition.</blockquote>{evidence ? <p className="wb-caption"><strong>{(evidence.reconstructed_interface_requirement.required_confidence_level * 100).toFixed(0)}% {evidence.reconstructed_interface_requirement.confidence_method}</strong> · corridor <span className="wb-code">{evidence.reconstructed_interface_requirement.corridor_reference}</span> {evidence.reconstructed_interface_requirement.corridor_version} · reconstruction deadline {evidence.reconstructed_interface_requirement.reconstruction_deadline_s.toFixed(0)} s. {evidence.reconstructed_interface_requirement.irrevocable_entry_condition}</p> : null}
        <div className="wb-entry-descent__figure-block"><p className="wb-section-header">Figure 4 · Required propulsion design region</p><FigureCard figureId="propulsion_requirement" title="required propulsion design region" response={figure} page={page} unavailableReason={evidence?.design_region.state === "available" ? null : evidence?.design_region.blocked_reason ?? requirement.blocked_reason} />{evidence?.design_region.state === "available" ? <p className="wb-caption">Governing limits · {evidence.design_region.boundaries.map((item) => `${readable(item.kind)} (${item.governing_case_id})`).join(" · ")}</p> : null}</div>
      </> : <p className="wb-not-derived">NOT DERIVED · {requirement.blocked_reason}</p>}
    </EvidenceCard>
  );
}

export default function EntryDescentPage(): JSX.Element {
  const workspace = useWorkspaceContext();
  const workspaceEntryDescent = workspace.entryDescent;
  const options = useApiResource(() => workspaceEntryDescent ? Promise.resolve(null) : platformApiClient.getEntryDescentSelectionOptions(), [workspaceEntryDescent], { cacheKey: workspaceEntryDescent ? undefined : "entry-descent-options", cacheTtlMs: 60000 });
  const [searchParams, setSearchParams] = useSearchParams();
  const [selection, setSelection] = useState<Selection | null>(null);
  const [pending, setPending] = useState({ scenarioKey: searchParams.get("scenario") ?? "", bodyId: searchParams.get("body") ?? "", launchProductId: searchParams.get("launch") ?? "", recoveryPackageId: searchParams.get("recovery") ?? "" });
  const [selectionError, setSelectionError] = useState<string | null>(null);
  const [isSelecting, setIsSelecting] = useState(false);
  const [selectionStartedAtEpochMs, setSelectionStartedAtEpochMs] = useState<number | null>(null);
  const [selectionElapsedMs, setSelectionElapsedMs] = useState<number | null>(null);
  const [materialization, setMaterialization] = useState<"restored_cached_run" | "materialized_run" | null>(null);
  const [showCases, setShowCases] = useState(false);
  const restoredUrl = useRef<string | null>(null);

  const requestSelection = async (next: typeof pending, optionsData: EntryDescentSelectionOptionsResponse): Promise<void> => {
    const scenario = optionsData.scenarios.find((item) => item.scenario_key === next.scenarioKey);
    const recovery = optionsData.recovery_packages.find((item) => item.package_id === next.recoveryPackageId);
    if (!scenario || (next.bodyId && next.bodyId !== scenario.body_id) || !optionsData.launch_products.some((item) => item.product_id === next.launchProductId) || !recovery || !recovery.scenario_keys.includes(scenario.scenario_key) || !recovery.body_ids.includes(scenario.body_id)) { setSelectionError("Select a compatible reviewed scenario, launch vehicle and recovery zone."); return; }
    setIsSelecting(true); setSelectionError(null); setMaterialization(null); setSelectionStartedAtEpochMs(Date.now()); setSelectionElapsedMs(0);
    try { const response = await platformApiClient.selectEntryDescentRun({ ...next, bodyId: scenario.body_id }); setSelection({ ...next, bodyId: scenario.body_id, runId: response.context.run_id }); setMaterialization(response.materialization); setSelectionElapsedMs(response.elapsed_ms); setSearchParams({ scenario: next.scenarioKey, body: scenario.body_id, launch: next.launchProductId, recovery: next.recoveryPackageId }, { replace: true }); }
    catch (error: unknown) { setSelectionError(error instanceof Error ? error.message : "Entry & Descent selection failed."); }
    finally { setIsSelecting(false); setSelectionStartedAtEpochMs(null); }
  };

  useEffect(() => {
    if (!isSelecting || selectionStartedAtEpochMs === null) return;
    const updateElapsed = (): void => setSelectionElapsedMs(Math.max(0, Date.now() - selectionStartedAtEpochMs));
    updateElapsed();
    const timer = window.setInterval(updateElapsed, 250);
    return () => window.clearInterval(timer);
  }, [isSelecting, selectionStartedAtEpochMs]);

  useEffect(() => { if (workspaceEntryDescent || !options.data) return; const urlKey = `${pending.scenarioKey}|${pending.bodyId}|${pending.launchProductId}|${pending.recoveryPackageId}`; if (!pending.scenarioKey || !pending.launchProductId || !pending.recoveryPackageId || restoredUrl.current === urlKey) return; restoredUrl.current = urlKey; void requestSelection(pending, options.data); }, [options.data, pending, workspaceEntryDescent]);

  const activeSelection = workspaceEntryDescent?.selection ?? selection;
  const activeOptions = workspaceEntryDescent?.options ?? options.data;
  const materializationState = workspaceEntryDescent?.materialization ?? materialization;
  const materializationElapsedMs = workspaceEntryDescent?.elapsedMs ?? selectionElapsedMs;
  const page = useApiResource<EntryDescentPageResponse | null>(() => activeSelection ? platformApiClient.getEntryDescentPage(activeSelection.bodyId, activeSelection.runId) : Promise.resolve(null), [activeSelection?.runId], { keepPreviousData: true, cacheKey: activeSelection ? `entry-descent-page:${activeSelection.runId}` : undefined });
  const orbitFigure = useFigure(page.data, "orbit_envelope"); const recoveryFigure = useFigure(page.data, "recovery_map"); const sensitivityFigure = useFigure(page.data, "entry_angle_sensitivity"); const propulsionFigure = useFigure(page.data, "propulsion_requirement");
  const criticalBlocker = useMemo(() => page.data?.missing_evidence[0]?.statement, [page.data]);
  const launchName = activeOptions?.launch_products.find((item) => item.product_id === page.data?.context.launch_product_id)?.display_name ?? readable(page.data?.context.launch_product_id ?? "Launch product");
  const recoveryName = activeOptions?.recovery_packages.find((item) => item.package_id === page.data?.context.recovery_package_id)?.display_name ?? readable(page.data?.context.recovery_package_id ?? "Recovery package");
  const select = (field: "scenarioKey" | "launchProductId" | "recoveryPackageId", value: string) => { const next = { ...pending, [field]: value, ...(field === "scenarioKey" ? { bodyId: "" } : {}) }; setPending(next); if (options.data && next.scenarioKey && next.launchProductId && next.recoveryPackageId) { restoredUrl.current = `${next.scenarioKey}|${next.bodyId}|${next.launchProductId}|${next.recoveryPackageId}`; void requestSelection(next, options.data); } };

  return (
    <div className="wb-page wb-entry-descent">
      <DecisionHeader section="Mission" title="Entry & Descent" question="What insertion, dispersed entry and landing, and propulsion requirements define this controlled return?" verdict="ARCHITECTURE SCREENING" confidence="run-bound stored evidence" criticalBlocker={criticalBlocker}>{page.data ? <><p className="wb-entry-descent__context"><strong>{readable(page.data.context.scenario_key)}</strong> · {launchName} · {recoveryName} · {readable(page.data.context.body_id)} · run {new Date(page.data.summary.created_utc).toISOString().slice(0, 16)} UTC</p><p className="wb-caption">Exploratory child run · <span className="wb-code">{page.data.run_context.run_id}</span> · isolated from workspace Gate Readiness until explicitly promoted.</p></> : null}</DecisionHeader>
      {options.isLoading ? <ApiLoadingCard label="reviewed Entry & Descent selections" /> : null}{options.error ? <ApiErrorCard message={options.error} /> : null}{!workspaceEntryDescent && options.data ? <SelectionControls options={options.data} pending={pending} hasSelection={selection !== null} isSelecting={isSelecting} selectionError={selectionError} onSelect={select} /> : null}{workspaceEntryDescent?.error ? <ApiErrorCard message={workspaceEntryDescent.error} /> : null}
      <DriverStrip title="Return capability definition" subtitle={page.data?.purpose ?? "Defines the insertion-orbit envelope, dispersed entry and landing response, and propulsion capability required for controlled return."}>{page.data ? <div className="wb-entry-descent__section-index"><a href="#insertion">Insertion envelope <span>{stateLabel(page.data.insertion_orbit_envelope.state)}</span></a><a href="#entry-landing">Entry & landing <span>{stateLabel(page.data.entry_landing_response.state)}</span></a><a href="#propulsion">Propulsion requirement <span>{stateLabel(page.data.propulsion_requirement.state)}</span></a></div> : <p className="wb-caption">This page reports evidence states; it does not make a flight, recovery, or hardware-selection verdict.</p>}</DriverStrip>
      {!activeSelection && !page.data ? <EvidenceCard title="Selection required" status="not_run"><p className="wb-caption">Choose reviewed stable-ID selections to materialise one traceable Entry & Descent run.</p></EvidenceCard> : null}{(workspaceEntryDescent?.isLoading || isSelecting) && !page.data ? <p className="wb-refresh-banner" aria-live="polite">Materialising a coherent Entry &amp; Descent run{materializationElapsedMs !== null ? ` · ${(materializationElapsedMs / 1000).toFixed(1)} s elapsed` : ""}. Partial evidence is never displayed.</p> : null}{page.isLoading && !page.data ? <ApiLoadingCard label="coherent Entry & Descent evidence" /> : null}{page.error ? <ApiErrorCard message={page.error} /> : null}
      {page.data ? <>{page.isRefreshing || workspaceEntryDescent?.isLoading || isSelecting ? <p className="wb-refresh-banner" aria-live="polite">Materialising a coherent Entry &amp; Descent run{materializationElapsedMs !== null ? ` · ${(materializationElapsedMs / 1000).toFixed(1)} s elapsed` : ""}. Previous validated evidence remains visible; partial evidence is never displayed.</p> : materializationState && materializationElapsedMs !== null ? <p className="wb-caption" aria-live="polite">{materializationState === "restored_cached_run" ? "Cached immutable run restored" : "New immutable run materialised"} in {(materializationElapsedMs / 1000).toFixed(1)} s.</p> : null}<div id="insertion"><InsertionSection page={page.data} figure={orbitFigure} launchName={launchName} /></div><div id="entry-landing"><EntryLandingSection page={page.data} recoveryFigure={recoveryFigure} sensitivityFigure={sensitivityFigure} showCases={showCases} setShowCases={setShowCases} /></div><div id="propulsion"><PropulsionSection page={page.data} figure={propulsionFigure} /></div>
        <ClosureActionsPanel title="Evidence still required" subtitle="Server-projected missing evidence; no surrogate values are shown.">{page.data.missing_evidence.length ? <ul className="wb-list">{page.data.missing_evidence.slice(0, 5).map((item) => <li key={item.code}><strong>{readable(item.affected_section)}</strong> · {item.statement} <span className="wb-caption">Consequence: {item.consequence}</span></li>)}</ul> : <p className="wb-caption">No additional missing evidence is reported for this stored run.</p>}</ClosureActionsPanel>
        <EvidenceTabs title="Supporting evidence" subtitle="Detailed assumptions, limitations and provenance are opt-in." tabs={[{ id: "orbital", label: "Orbital access", content: <><p className="wb-caption">Joint envelope <span className="wb-code wb-code--wrap">{page.data.insertion_orbit_envelope.accepted_orbit?.joint_region_digest ?? "NOT DERIVED"}</span></p><ul className="wb-list">{page.data.insertion_orbit_envelope.limitations.map((item) => <li key={item}>{item}</li>)}</ul></> }, { id: "entry", label: "Entry, descent & TPS", content: <p className="wb-caption">TPS population {page.data.entry_tps.attempted_history_count} histories · {page.data.entry_tps.fidelity_rung} {readable(page.data.entry_tps.effective_method)} · material {readable(page.data.entry_tps.selected_material_id)}.</p> }, { id: "dispersion", label: "Dispersion & error", content: <p className="wb-caption">Sampling seed <span className="wb-code">{page.data.entry_landing_response.sampling_seed}</span> · {Object.entries(page.data.entry_landing_response.terminal_outcome_counts).map(([key, value]) => `${readable(key)} ${value}`).join(" · ")}</p> }, { id: "provenance", label: "Records & provenance", content: <RawEvidenceDrawer title="Immutable run provenance" subtitle="Identifiers and dependency digests"><p className="wb-code wb-code--wrap">{page.data.context.run_id}</p><ul className="wb-list">{page.data.context.dependency_digests.map((item) => <li className="wb-code wb-code--wrap" key={item.name}>{item.name}: {item.digest}</li>)}</ul></RawEvidenceDrawer> }]} />
      </> : null}
    </div>
  );
}
