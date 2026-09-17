"""Read-only T8 projections over atomically materialised Entry & Descent records."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Literal

from process.platform.entry_descent.materialization import record_group_prefix
from process.platform.result_store import ResultStore
from schema.analysis_contracts import AnalysisResultRecord
from schema.entry_descent import (
    EntryDescentAnalysisSummary,
    EntryDescentIdentity,
    EntryDescentPopulationResult,
    EntryTPSResult,
    InsertionOrbitEnvelopeResult,
    PropulsionRequirementResult,
    RecoveryRequirementResult,
)
from schema.scenario_context import ScenarioRunContext

_FigureKind = Literal[
    "orbit_envelope",
    "recovery_map",
    "entry_angle_sensitivity",
    "propulsion_requirement",
]


class EntryDescentProjectionNotFoundError(LookupError):
    """No staged end-state record is available for the requested body."""


class EntryDescentRunConflictError(ValueError):
    """A caller requested a different immutable run than the active stored run."""


@dataclass(frozen=True)
class StoredEntryDescentProjection:
    identity: EntryDescentIdentity
    run_context: ScenarioRunContext
    summary: EntryDescentAnalysisSummary
    summary_record: AnalysisResultRecord
    recovery_requirements: RecoveryRequirementResult
    insertion_orbit_envelope: InsertionOrbitEnvelopeResult
    entry_landing_response: EntryDescentPopulationResult
    entry_tps: EntryTPSResult
    propulsion_requirement: PropulsionRequirementResult
    missing_evidence: tuple[dict[str, str], ...]

    @property
    def dependency_digest(self) -> str:
        value = self.summary_record.provenance.get("content_digest")
        if not isinstance(value, str):
            raise ValueError("stored entry/descent summary lacks a content digest")
        return value


def load_entry_descent_projection(
    store: ResultStore,
    *,
    body_id: str | None,
    expected_run_id: str | None = None,
) -> StoredEntryDescentProjection:
    """Validate and load exactly one complete same-run record set from the store."""

    prefix = f"{record_group_prefix()}runs."
    summary_candidates = [
        record
        for record in store.records
        if record.id.startswith(prefix)
        and record.module_id == "mission.entry_descent_v2.atomic_materialization"
        and isinstance(record.values.get("summary"), dict)
    ]
    if body_id is not None:
        summary_candidates = [
            record for record in summary_candidates if _stored_identity_value(record, "body_id") == body_id
        ]
    if not summary_candidates:
        raise EntryDescentProjectionNotFoundError("Entry & Descent end-state evidence is not available")
    if expected_run_id is None:
        metadata = store.run_metadata.get("entry_descent_v2")
        selected_run_id = metadata.get("selected_exploratory_run_id") if isinstance(metadata, dict) else None
        if isinstance(selected_run_id, str):
            summary_candidates = [
                record for record in summary_candidates if _stored_identity_value(record, "run_id") == selected_run_id
            ]
    else:
        matching_run = [
            record for record in summary_candidates if _stored_identity_value(record, "run_id") == expected_run_id
        ]
        if not matching_run:
            raise EntryDescentRunConflictError("expected_run_id does not match a stored immutable Entry & Descent run")
        summary_candidates = matching_run
    if not summary_candidates:
        raise EntryDescentProjectionNotFoundError("selected Entry & Descent end-state evidence is not available")
    if len(summary_candidates) > 1:
        raise EntryDescentRunConflictError("expected_run_id is required for multiple Entry & Descent end-state runs")
    summary_record = summary_candidates[0]
    summary_payload = summary_record.values.get("summary")
    if not isinstance(summary_payload, dict):
        raise ValueError("stored Entry & Descent summary lacks its typed payload")
    summary = EntryDescentAnalysisSummary.model_validate(summary_payload)
    if expected_run_id is not None and expected_run_id != summary.identity.run_id:
        raise EntryDescentRunConflictError("expected_run_id does not match the active immutable Entry & Descent run")
    _validate_summary_record(summary_record, summary)
    results: dict[str, object] = {}
    for reference in summary.dependencies:
        record = store.get(reference.record_id)
        if record is None:
            raise ValueError(f"summary dependency is absent from the active store: {reference.record_id}")
        _validate_primary_record(record, reference.content_digest, summary.identity)
        value = record.values.get("result")
        if not isinstance(value, dict):
            raise ValueError(f"stored primary record lacks a typed result: {record.id}")
        results[reference.role] = _parse_primary_result(reference.role, value)
    return StoredEntryDescentProjection(
        identity=summary.identity,
        run_context=_validated_run_context(summary_record, summary.identity),
        summary=summary,
        summary_record=summary_record,
        recovery_requirements=_require_result(results, "recovery_requirements", RecoveryRequirementResult),
        insertion_orbit_envelope=_require_result(results, "insertion_orbit_envelope", InsertionOrbitEnvelopeResult),
        entry_landing_response=_require_result(results, "entry_descent", EntryDescentPopulationResult),
        entry_tps=_require_result(results, "entry_tps", EntryTPSResult),
        propulsion_requirement=_require_result(results, "propulsion_requirement", PropulsionRequirementResult),
        missing_evidence=_missing_evidence(summary_record),
    )


def build_entry_descent_figure(
    projection: StoredEntryDescentProjection,
    kind: _FigureKind,
) -> tuple[dict[str, Any], list[str]]:
    """Construct a visual encoding from stored values without deriving physics."""

    if kind == "orbit_envelope":
        result = projection.insertion_orbit_envelope
        atlas = result.decision_evidence.access_atlas if result.decision_evidence is not None else None
        if atlas is not None and atlas.state == "available":
            epochs = sorted({cell.deployment_window.start_utc.isoformat() for cell in atlas.cells})
            raans = sorted({cell.raan_deg for cell in atlas.cells})
            values = {
                (
                    cell.raan_deg,
                    cell.deployment_window.start_utc.isoformat(),
                ): cell
                for cell in atlas.cells
            }
            return (
                {
                    "data": [
                        {
                            "type": "heatmap",
                            "x": epochs,
                            "y": raans,
                            "z": [
                                [values[(raan, epoch)].retained_fraction_confidence_interval.lower for epoch in epochs]
                                for raan in raans
                            ],
                            "customdata": [[values[(raan, epoch)].cell_id for epoch in epochs] for raan in raans],
                            "name": "Retained screening-sample fraction",
                            "colorbar": {"title": "retained fraction"},
                        },
                    ],
                    "layout": {
                        "title": "Robust insertion-access atlas",
                        "margin": {"t": 70, "b": 80, "l": 70, "r": 40},
                        "xaxis": {"title": {"text": "Deployment epoch (UTC)", "standoff": 16}},
                        "yaxis": {"title": "RAAN (deg)"},
                    },
                },
                [
                    "Each cell retains the reviewed nominal delivery state plus four delivery/separation "
                    "corners; fraction is deterministic screening retention, not a flight probability. "
                    "Cell-specific accepted phase intervals are retained but not yet selectable in this figure."
                ],
            )
        return (
            {
                "data": [
                    {
                        "type": "bar",
                        "x": ["attempted", "accepted"],
                        "y": [result.attempted_case_count, result.accepted_case_count],
                        "name": "Stored Q1 joint cells",
                    }
                ],
                "layout": {"title": "Insertion-orbit screening population"},
            },
            ["Counts are stored joint Q1 screening cells; marginal intervals are not a Cartesian acceptance claim."],
        )
    if kind == "recovery_map":
        q2_result = projection.entry_landing_response
        q2_evidence = q2_result.decision_evidence
        if q2_evidence is None:
            return (
                {"data": [], "layout": {"title": "Dispersed recovery map unavailable"}},
                ["Stored Q2 geometry and required/achieved ellipses are not available for this run."],
            )
        case_payload = q2_result.cases
        points = [] if case_payload is None or case_payload.storage != "inline" else list(case_payload.cases)
        traces: list[dict[str, Any]] = [
            _polygon_trace(
                q2_evidence.recovery_boundary,
                name="Recovery boundary",
                line={"color": "#374151", "width": 2.2},
            ),
            _polygon_trace(
                q2_evidence.permitted_landing_polygon,
                name="Permitted landing polygon",
                line={"color": "#6B7280", "width": 1.2},
                fill="toself",
                fillcolor="rgba(107, 114, 128, 0.08)",
            ),
        ]
        traces.extend(
            _polygon_trace(
                exclusion,
                name="Keep-out area" if index == 0 else f"Keep-out area {index + 1}",
                line={"color": "#B91C1C", "width": 1.4},
                fill="toself",
                fillcolor="rgba(185, 28, 28, 0.12)",
            )
            for index, exclusion in enumerate(q2_evidence.exclusion_zones)
        )
        traces.extend(
            (
                {
                    "type": "scattergeo",
                    "mode": "markers",
                    "lat": [q2_evidence.preferred_target.latitude_deg],
                    "lon": [q2_evidence.preferred_target.longitude_deg],
                    "name": "Preferred target",
                    "marker": {"symbol": "x", "size": 10, "color": "#111827"},
                },
                _ellipse_trace(
                    q2_evidence.required_landing_ellipse,
                    name="Required landing ellipse",
                    line={"color": "#111827", "width": 2, "dash": "dash"},
                ),
                _ellipse_trace(
                    q2_evidence.achieved_landing_ellipse,
                    name="Achieved landing ellipse",
                    line={"color": "#6B7280", "width": 2},
                ),
            )
        )
        containment_styles = {
            "preferred_target_zone": ("Preferred target zone", "#15803D", "star"),
            "recovery_polygon": ("Inside recovery polygon", "#15803D", "circle"),
            "outside_range": ("Outside range", "#B45309", "triangle-up"),
            "keep_out_area": ("In keep-out area", "#B91C1C", "x"),
        }
        case_indexes = {case.case_id: index for index, case in enumerate(points)}
        for outcome, (name, color, symbol) in containment_styles.items():
            outcome_cases = [case for case in points if case.landing is not None and case.terminal_outcome == outcome]
            if not outcome_cases:
                continue
            traces.append(
                {
                    "type": "scattergeo",
                    "mode": "markers",
                    "lat": [case.landing.latitude_deg for case in outcome_cases if case.landing is not None],
                    "lon": [case.landing.longitude_deg for case in outcome_cases if case.landing is not None],
                    "text": [case.case_id for case in outcome_cases],
                    "customdata": [
                        [case.case_id, case.terminal_outcome, case_indexes[case.case_id]] for case in outcome_cases
                    ],
                    "hovertemplate": "%{customdata[0]}<br>%{customdata[1]}<extra></extra>",
                    "name": name,
                    "marker": {"size": 7, "color": color, "symbol": symbol, "opacity": 0.78},
                }
            )
        latitudes = [point.latitude_deg for point in q2_evidence.recovery_boundary.vertices]
        longitudes = [point.longitude_deg for point in q2_evidence.recovery_boundary.vertices]
        latitude_padding = max(0.12, (max(latitudes) - min(latitudes)) * 0.18)
        longitude_padding = max(0.12, (max(longitudes) - min(longitudes)) * 0.18)
        outlier_count = sum(case.terminal_outcome == "outside_range" for case in points)
        return (
            {
                "data": traces,
                "layout": {
                    "paper_bgcolor": "#FFFFFF",
                    "font": {"family": "Inter, sans-serif", "size": 12, "color": "#374151"},
                    "margin": {"l": 24, "r": 24, "t": 28, "b": 44},
                    "legend": {"orientation": "h", "y": -0.1, "font": {"size": 11}},
                    "geo": {
                        "projection": {"type": "equirectangular"},
                        "showland": True,
                        "landcolor": "#F9FAFB",
                        "showocean": True,
                        "oceancolor": "#FFFFFF",
                        "showcoastlines": True,
                        "coastlinecolor": "#D1D5DB",
                        "lataxis": {"range": [min(latitudes) - latitude_padding, max(latitudes) + latitude_padding]},
                        "lonaxis": {
                            "range": [min(longitudes) - longitude_padding, max(longitudes) + longitude_padding]
                        },
                    },
                },
            },
            [
                "Every touchdown remains in the figure payload and is classified from the stored population; "
                "the default view stays on the reviewed recovery area so remote misses do not collapse its scale.",
                f"{outlier_count} stored touchdowns are outside the range. Required and achieved ellipses are "
                "separate stored products and must not be interpreted interchangeably.",
            ],
        )
    if kind == "entry_angle_sensitivity":
        sensitivity_evidence = projection.entry_landing_response.decision_evidence
        sensitivity = sensitivity_evidence.entry_angle_sensitivity if sensitivity_evidence is not None else None
        if sensitivity is None or sensitivity.state != "available":
            return (
                {"data": [], "layout": {"title": "Entry-angle sensitivity unavailable"}},
                [
                    sensitivity.blocked_reason or "Stored Q2 entry-angle populations are not available for this run."
                    if sensitivity is not None
                    else "Stored Q2 entry-angle populations are not available for this run."
                ],
            )
        traces = []
        outcome_styles = {
            "preferred_target_zone": ("#15803D", "star"),
            "recovery_polygon": ("#15803D", "circle"),
            "outside_range": ("#B45309", "triangle-up"),
            "keep_out_area": ("#B91C1C", "x"),
        }
        for population in sensitivity.populations:
            half_width = max(
                abs(population.flight_path_angle_uncertainty_deg.lower),
                abs(population.flight_path_angle_uncertainty_deg.upper),
            )
            for outcome, (color, symbol) in outcome_styles.items():
                population_cases = [
                    case
                    for case in population.cases
                    if case.terminal_outcome == outcome and case.downrange_m is not None
                ]
                if not population_cases:
                    continue
                traces.append(
                    {
                        "type": "scatter",
                        "mode": "lines+markers",
                        "x": [case.flight_path_angle_deg for case in population_cases],
                        "y": [case.downrange_m / 1000.0 for case in population_cases if case.downrange_m is not None],
                        "text": [case.case_id for case in population_cases],
                        "customdata": [[case.case_id, outcome, half_width] for case in population_cases],
                        "hovertemplate": (
                            "%{customdata[0]}<br>γ %{x:.4f}°<br>downrange %{y:.1f} km"
                            "<br>%{customdata[1]}<extra>±%{customdata[2]}° population</extra>"
                        ),
                        "name": f"±{half_width:g}° · {outcome.replace('_', ' ')}",
                        "marker": {"color": color, "symbol": symbol, "size": 7},
                        "line": {"color": color, "width": 1},
                    }
                )
        traces.append(
            {
                "type": "scatter",
                "mode": "lines+markers",
                "x": [
                    max(
                        abs(population.flight_path_angle_uncertainty_deg.lower),
                        abs(population.flight_path_angle_uncertainty_deg.upper),
                    )
                    for population in sensitivity.populations
                ],
                "y": [population.footprint_width_m.lower / 1000.0 for population in sensitivity.populations],
                "xaxis": "x2",
                "yaxis": "y2",
                "name": "Propagated footprint width",
                "marker": {"color": "#374151", "size": 8},
                "line": {"color": "#374151", "width": 1.5},
            }
        )
        return (
            {
                "data": traces,
                "layout": {
                    "paper_bgcolor": "#FFFFFF",
                    "plot_bgcolor": "#FFFFFF",
                    "font": {"family": "Inter, sans-serif", "size": 12, "color": "#374151"},
                    "margin": {"l": 82, "r": 28, "t": 28, "b": 112},
                    "legend": {
                        "orientation": "h",
                        "x": 0.0,
                        "y": -0.28,
                        "font": {"size": 11},
                        "itemsizing": "constant",
                    },
                    "annotations": [
                        {
                            "text": "Input γ half-width (deg)",
                            "x": 0.5,
                            "y": 0.08,
                            "xref": "paper",
                            "yref": "paper",
                            "yshift": -34,
                            "showarrow": False,
                        }
                    ],
                    "xaxis": {
                        "domain": [0.0, 1.0],
                        "anchor": "y",
                        "title": {"text": "Interface flight-path angle, γ (deg)", "standoff": 10},
                        "gridcolor": "#E5E7EB",
                    },
                    "yaxis": {
                        "domain": [0.52, 1.0],
                        "title": {"text": "Downrange (km)", "standoff": 8},
                        "gridcolor": "#E5E7EB",
                    },
                    "xaxis2": {
                        "domain": [0.0, 1.0],
                        "anchor": "y2",
                        "gridcolor": "#E5E7EB",
                    },
                    "yaxis2": {
                        "domain": [0.08, 0.3],
                        "title": {"text": "Footprint width (km)", "standoff": 8},
                        "gridcolor": "#E5E7EB",
                    },
                },
            },
            [
                f"Both populations use stored reference case {sensitivity.source_case_id} and identical "
                "non-angle perturbations; only atmospheric-interface flight-path angle changes.",
                "Non-touchdown cases remain in each population's terminal accounting and are never assigned "
                "a surrogate downrange value.",
            ],
        )
    design_region = (
        projection.propulsion_requirement.decision_evidence.design_region
        if projection.propulsion_requirement.decision_evidence is not None
        else None
    )
    if design_region is None or design_region.state != "available":
        return (
            {"data": [], "layout": {"title": "Propulsion requirement unavailable"}},
            [
                (design_region.blocked_reason if design_region is not None else None)
                or projection.propulsion_requirement.blocked_reason
                or "No stored coupled Q3 propulsion design region is available."
            ],
        )
    feasible = [cell for cell in design_region.cells if cell.state == "feasible"]
    infeasible = [cell for cell in design_region.cells if cell.state == "infeasible"]
    region_traces: list[dict[str, Any]] = [
        {
            "type": "scatter",
            "mode": "markers",
            "x": [cell.thrust_n for cell in infeasible],
            "y": [cell.burn_duration_s for cell in infeasible],
            "name": "Outside coupled region",
            "marker": {"color": "#D1D5DB", "size": 6, "symbol": "circle-open"},
            "hovertemplate": "Thrust %{x:.3f} N<br>Duration %{y:.1f} s<extra>Outside coupled region</extra>",
        },
        {
            "type": "scatter",
            "mode": "markers",
            "x": [cell.thrust_n for cell in feasible],
            "y": [cell.burn_duration_s for cell in feasible],
            "name": "Required feasible region",
            "marker": {"color": "#15803D", "size": 7, "symbol": "square", "opacity": 0.85},
            "hovertemplate": "Thrust %{x:.3f} N<br>Duration %{y:.1f} s<extra>Required feasible region</extra>",
        },
    ]
    region_traces.extend(
        {
            "type": "scatter",
            "mode": "lines",
            "x": list(curve.thrust_n),
            "y": list(curve.burn_duration_s),
            "name": curve.label,
            "line": {"color": "#1F2937", "width": 1.7, "dash": "dash"},
            "hovertemplate": "Thrust %{x:.3f} N<br>Duration %{y:.1f} s<extra>" + curve.label + "</extra>",
        }
        for curve in design_region.curves
    )
    annotations = [
        {
            "text": boundary.kind.replace("_", " "),
            "x": 1.0,
            "y": 1.0 - index * 0.065,
            "xref": "paper",
            "yref": "paper",
            "xanchor": "right",
            "showarrow": False,
            "font": {"size": 10, "color": "#4B5563"},
        }
        for index, boundary in enumerate(design_region.boundaries)
    ]
    return (
        {
            "data": region_traces,
            "layout": {
                "title": "Coupled required propulsion design region",
                "xaxis": {
                    "title": "Required thrust (N)",
                    "gridcolor": "#E5E7EB",
                    "zerolinecolor": "#E5E7EB",
                },
                "yaxis": {
                    "title": "Allowable burn duration (s)",
                    "gridcolor": "#E5E7EB",
                    "zerolinecolor": "#E5E7EB",
                },
                "paper_bgcolor": "#FFFFFF",
                "plot_bgcolor": "#FFFFFF",
                "font": {"family": "Inter, sans-serif", "size": 12, "color": "#374151"},
                "legend": {"orientation": "h", "y": -0.2, "font": {"size": 11}},
                "annotations": annotations,
                "margin": {"l": 70, "r": 24, "t": 52, "b": 90},
            },
        },
        [
            "Every plotted point is retained from the stored all-insertion, all-mass analytic requirement screen; "
            "no candidate hardware is plotted.",
            "Dashed curves show the stored total-delta-v requirement at the reviewed low and high wet masses. "
            "Named boundaries are provenance for the coupled limits, not candidate margins.",
        ],
    )


def _validate_summary_record(record: AnalysisResultRecord, summary: EntryDescentAnalysisSummary) -> None:
    _validate_primary_record(record, _digest(summary.model_dump(mode="json")), summary.identity)
    if record.dependencies != [reference.record_id for reference in summary.dependencies]:
        raise ValueError("stored Entry & Descent summary dependencies do not match its typed references")


def _validate_primary_record(
    record: AnalysisResultRecord,
    expected_digest: str,
    identity: EntryDescentIdentity,
) -> None:
    if record.provenance.get("content_digest") != expected_digest:
        raise ValueError(f"stored Entry & Descent digest mismatch: {record.id}")
    if record.provenance.get("identity") != identity.model_dump(mode="json"):
        raise ValueError(f"stored Entry & Descent identity mismatch: {record.id}")
    _validated_run_context(record, identity)


def _validated_run_context(
    record: AnalysisResultRecord,
    identity: EntryDescentIdentity,
) -> ScenarioRunContext:
    try:
        run_context = ScenarioRunContext.model_validate(record.provenance.get("run_context"))
    except ValueError as exc:
        raise ValueError(f"stored Entry & Descent run context is invalid: {record.id}") from exc
    if (
        run_context.kind != "exploratory_child"
        or run_context.run_id != identity.run_id
        or run_context.scenario_key != identity.scenario_key
        or run_context.body_id != identity.body_id
    ):
        raise ValueError(f"stored Entry & Descent run context mismatch: {record.id}")
    return run_context


def _stored_identity_value(record: AnalysisResultRecord, key: str) -> object:
    identity = record.provenance.get("identity")
    return identity.get(key) if isinstance(identity, dict) else None


def _parse_primary_result(role: str, value: dict[str, Any]) -> object:
    if role == "recovery_requirements":
        return RecoveryRequirementResult.model_validate(value)
    if role == "insertion_orbit_envelope":
        return InsertionOrbitEnvelopeResult.model_validate(value)
    if role == "entry_descent":
        return EntryDescentPopulationResult.model_validate(value)
    if role == "entry_tps":
        return EntryTPSResult.model_validate(value)
    if role == "propulsion_requirement":
        return PropulsionRequirementResult.model_validate(value)
    raise ValueError(f"stored Entry & Descent summary has an unknown role: {role}")


def _require_result[T](results: dict[str, object], role: str, model: type[T]) -> T:
    value = results.get(role)
    if not isinstance(value, model):
        raise ValueError(f"stored Entry & Descent result has invalid type for {role}")
    return value


def _missing_evidence(record: AnalysisResultRecord) -> tuple[dict[str, str], ...]:
    value = record.values.get("missing_evidence")
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError("stored Entry & Descent summary has malformed missing-evidence entries")
    required = {"code", "statement", "consequence", "affected_section", "evidence_reference"}
    if any(set(item) != required or any(not isinstance(item[key], str) for key in required) for item in value):
        raise ValueError("stored Entry & Descent summary has invalid missing-evidence entries")
    return tuple(value)


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _polygon_trace(
    polygon: Any,
    *,
    name: str,
    line: dict[str, Any],
    fill: str | None = None,
    fillcolor: str | None = None,
) -> dict[str, Any]:
    vertices = (*polygon.vertices, polygon.vertices[0])
    trace: dict[str, Any] = {
        "type": "scattergeo",
        "mode": "lines",
        "lat": [point.latitude_deg for point in vertices],
        "lon": [point.longitude_deg for point in vertices],
        "name": name,
        "line": line,
        "hoverinfo": "name",
    }
    if fill is not None:
        trace["fill"] = fill
    if fillcolor is not None:
        trace["fillcolor"] = fillcolor
    return trace


def _ellipse_trace(ellipse: Any, *, name: str, line: dict[str, Any]) -> dict[str, Any]:
    latitudes: list[float] = []
    longitudes: list[float] = []
    bearing = math.radians(ellipse.bearing_deg)
    for index in range(73):
        angle = 2.0 * math.pi * index / 72.0
        along_major = ellipse.semi_major_m * math.cos(angle)
        along_minor = ellipse.semi_minor_m * math.sin(angle)
        east_m = along_major * math.sin(bearing) + along_minor * math.cos(bearing)
        north_m = along_major * math.cos(bearing) - along_minor * math.sin(bearing)
        latitude, longitude = _destination_from_offset_m(
            ellipse.centre.latitude_deg,
            ellipse.centre.longitude_deg,
            east_m,
            north_m,
        )
        latitudes.append(latitude)
        longitudes.append(longitude)
    return {
        "type": "scattergeo",
        "mode": "lines",
        "lat": latitudes,
        "lon": longitudes,
        "name": name,
        "line": line,
        "hovertemplate": (
            f"{name}<br>{ellipse.confidence_level * 100:.1f}% contour"
            f"<br>{ellipse.semi_major_m / 1000:.1f} × {ellipse.semi_minor_m / 1000:.1f} km"
            "<extra></extra>"
        ),
    }


def _destination_from_offset_m(
    latitude_deg: float,
    longitude_deg: float,
    east_m: float,
    north_m: float,
) -> tuple[float, float]:
    distance = math.hypot(east_m, north_m)
    if distance <= 1e-12:
        return latitude_deg, longitude_deg
    bearing = math.atan2(east_m, north_m)
    angular_distance = distance / 6_378_137.0
    latitude = math.radians(latitude_deg)
    longitude = math.radians(longitude_deg)
    destination_latitude = math.asin(
        math.sin(latitude) * math.cos(angular_distance)
        + math.cos(latitude) * math.sin(angular_distance) * math.cos(bearing)
    )
    destination_longitude = longitude + math.atan2(
        math.sin(bearing) * math.sin(angular_distance) * math.cos(latitude),
        math.cos(angular_distance) - math.sin(latitude) * math.sin(destination_latitude),
    )
    return math.degrees(destination_latitude), (math.degrees(destination_longitude) + 180.0) % 360.0 - 180.0
