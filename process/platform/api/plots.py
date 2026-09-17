from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import plotly.graph_objects as go
import yaml
from plotly.subplots import make_subplots
from plotly.utils import PlotlyJSONEncoder

from analyses.astrodynamics.orbital_decay import decay_uncertainty_profile


@dataclass(frozen=True)
class PlotPayload:
    plot_id: str
    concept: str
    mode: str
    figure: dict[str, Any]
    notes: list[str]


# Bare `np.ndarray` is the established style in this module but is a strict-mypy
# error; new signatures use this alias so the type ceiling does not grow.
_FloatArray = np.ndarray[Any, np.dtype[np.float64]]


_PHASE_COLORS = {
    "deorbit": "#3B82F6",
    "entry": "#F97316",
    "descent": "#10B981",
}
_STATION_COLORS = ["#6366F1", "#EC4899", "#14B8A6"]


def concept_from_candidates(
    candidates: list[str | None],
    available: list[str],
) -> str:
    available_set = set(available)
    for candidate in candidates:
        if candidate and candidate in available_set:
            return candidate

    normalized = {_norm(name): name for name in available}
    for candidate in candidates:
        if not candidate:
            continue
        mapped = normalized.get(_norm(candidate))
        if mapped:
            return mapped

    if available:
        return available[0]
    raise ValueError("no concept available")


def _offset_arrays_from_dispersion(
    dispersion_values: dict[str, Any] | None,
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Return north/east offset arrays with legacy lat/lon fallback."""
    if dispersion_values is None:
        return None, None
    north_raw = dispersion_values.get("north_offsets_m")
    east_raw = dispersion_values.get("east_offsets_m")
    if not isinstance(north_raw, list):
        north_raw = dispersion_values.get("lat_offsets_m")
    if not isinstance(east_raw, list):
        east_raw = dispersion_values.get("lon_offsets_m")
    if isinstance(north_raw, list) and isinstance(east_raw, list):
        return np.asarray(north_raw or [], dtype=float), np.asarray(east_raw or [], dtype=float)
    return None, None


def build_groundtrack_plot(
    outputs_dir: Path,
    concept: str,
    groundtrack_override: dict[str, Any] | None = None,
) -> PlotPayload:
    if groundtrack_override is not None:
        groundtrack = groundtrack_override
    else:
        path = outputs_dir / "groundtrack.json"
        if not path.exists():
            raise FileNotFoundError(str(path))
        payload = json.loads(path.read_text())
        if concept not in payload:
            raise KeyError(f"groundtrack concept not found: {concept}")
        groundtrack = payload[concept]
    arc = groundtrack.get("arc") or []
    fig = go.Figure()

    band_latitude_deg = _as_float(groundtrack.get("non_localised_band_latitude_deg"))
    if band_latitude_deg is not None:
        band_latitude_deg = abs(band_latitude_deg)
        fig.add_trace(
            go.Scattergeo(
                lat=[-band_latitude_deg, -band_latitude_deg, band_latitude_deg, band_latitude_deg, -band_latitude_deg],
                lon=[-180.0, 180.0, 180.0, -180.0, -180.0],
                mode="lines",
                fill="toself",
                fillcolor="rgba(16, 185, 129, 0.12)",
                line=dict(color="#10B981", width=1),
                name="Non-localised re-entry latitude band",
                hovertemplate="Inclination-bounded band; longitude is unconstrained.<extra></extra>",
            )
        )

    phase_segments: dict[str, tuple[list[float], list[float]]] = {}
    for point in arc:
        phase = str(point.get("phase", "deorbit"))
        seg = phase_segments.setdefault(phase, ([], []))
        seg[0].append(float(point.get("lat_deg", 0.0)))
        seg[1].append(float(point.get("lon_deg", 0.0)))

    phase_order = ["deorbit", "entry", "descent"]
    phase_labels = {"deorbit": "De-orbit arc", "entry": "Entry", "descent": "Descent"}
    for phase in phase_order:
        if phase not in phase_segments:
            continue
        lats, lons = phase_segments[phase]
        fig.add_trace(
            go.Scattergeo(
                lat=lats,
                lon=lons,
                mode="lines",
                name=phase_labels.get(phase, phase),
                line=dict(color=_PHASE_COLORS.get(phase, "#6B7280"), width=2),
                hovertemplate=(
                    f"<b>{phase_labels.get(phase, phase)}</b><br>Lat=%{{lat:.2f}}°<br>Lon=%{{lon:.2f}}°<extra></extra>"
                ),
            )
        )

    zone_boundary = groundtrack.get("zone_boundary") or []
    if isinstance(zone_boundary, list) and len(zone_boundary) >= 3:
        zone_lats = [float(point["lat_deg"]) for point in zone_boundary]
        zone_lons = [float(point["lon_deg"]) for point in zone_boundary]
        zone_lats.append(zone_lats[0])
        zone_lons.append(zone_lons[0])
        fig.add_trace(
            go.Scattergeo(
                lat=zone_lats,
                lon=zone_lons,
                mode="lines",
                fill="toself",
                fillcolor="rgba(16, 185, 129, 0.10)",
                line=dict(color="#10B981", width=2),
                name=str(groundtrack.get("zone_label") or "Recovery zone boundary"),
                hovertemplate="Declared maritime recovery boundary<extra></extra>",
            )
        )

    events: list[tuple[str, str, str, str, str]] = [
        ("De-orbit burn", "burn_lat_deg", "burn_lon_deg", "star", "#3B82F6"),
        ("EIP", "eip_lat_deg", "eip_lon_deg", "diamond", "#F97316"),
        ("Recovery Zone", "recovery_lat_deg", "recovery_lon_deg", "circle", "#10B981"),
    ]
    for name, lat_key, lon_key, symbol, color in events:
        if lat_key not in groundtrack or lon_key not in groundtrack:
            continue
        lat = float(groundtrack[lat_key])
        lon = float(groundtrack[lon_key])
        fig.add_trace(
            go.Scattergeo(
                lat=[lat],
                lon=[lon],
                mode="markers",
                name=name,
                marker=dict(symbol=symbol, size=11, color=color, line=dict(color="white", width=1)),
                hovertemplate=f"<b>{name}</b><br>({lat:.2f}°, {lon:.2f}°)<extra></extra>",
            )
        )

    stations_path = Path("data/ground_stations.yaml")
    if stations_path.exists():
        try:
            stations = (yaml.safe_load(stations_path.read_text()) or {}).get("ground_stations", [])
        except yaml.YAMLError:
            stations = []
    else:
        stations = []

    for idx, station in enumerate(stations):
        lat = float(station.get("lat_deg", 0.0))
        lon = float(station.get("lon_deg", 0.0))
        name = str(station.get("name", f"Station {idx + 1}"))
        color = _STATION_COLORS[idx % len(_STATION_COLORS)]
        fig.add_trace(
            go.Scattergeo(
                lat=[lat],
                lon=[lon],
                mode="markers+text",
                name=name,
                marker=dict(symbol="square", size=9, color=color, line=dict(color="white", width=1)),
                text=[name],
                textposition="top center",
                textfont=dict(size=9, color=color),
                hovertemplate=f"<b>{name}</b><br>({lat:.2f}°, {lon:.2f}°)<extra></extra>",
            )
        )

    center_lat = float(groundtrack.get("eip_lat_deg", 30.0))
    center_lon = float(groundtrack.get("eip_lon_deg", 0.0))
    fig.update_layout(
        height=520,
        margin=dict(t=20, b=10, l=10, r=10),
        legend=dict(x=1.01, y=1.0, xanchor="left", font=dict(size=11)),
        geo=dict(
            projection_type="natural earth",
            center=dict(lat=center_lat, lon=center_lon),
            lataxis_range=[max(center_lat - 55, -85), min(center_lat + 55, 85)],
            lonaxis_range=[center_lon - 70, center_lon + 70],
            showland=True,
            landcolor="#F3F4F6",
            showocean=True,
            oceancolor="#DBEAFE",
            showcountries=True,
            countrycolor="#D1D5DB",
            showcoastlines=True,
            coastlinecolor="#9CA3AF",
            showframe=False,
            bgcolor="white",
        ),
    )
    notes = ["Adapted from Dash Mission Design visibility ground-track figure logic."]
    if band_latitude_deg is not None:
        notes.append(
            "Non-localised re-entry band shown: it crosses land and ocean, has unconstrained longitude, and is not a recovery target."
        )
    selected_launch_vehicle = groundtrack.get("selected_launch_vehicle")
    selected_host_key = groundtrack.get("selected_host_platform_key")
    execution_model = groundtrack.get("deorbit_execution_model")
    spiral_duration_days = _as_float(groundtrack.get("spiral_duration_days"))
    authority_ratio = _as_float(groundtrack.get("authority_ratio"))
    downrange_adjustment_factor = _as_float(groundtrack.get("downrange_adjustment_factor"))
    if isinstance(selected_launch_vehicle, str) and selected_launch_vehicle:
        notes.append(f"Groundtrack generated for selected launch vehicle: {selected_launch_vehicle}.")
    if isinstance(selected_host_key, str) and selected_host_key:
        notes.append(f"Host platform selection applied: {selected_host_key}.")
    if isinstance(execution_model, str) and execution_model:
        notes.append(f"De-orbit execution model: {execution_model}.")
    if spiral_duration_days is not None:
        notes.append(f"Estimated spiral duration: {spiral_duration_days:.1f} days.")
    if authority_ratio is not None:
        notes.append(f"Host de-orbit authority ratio (capacity/required Δv): {authority_ratio:.2f}.")
    if downrange_adjustment_factor is not None and abs(downrange_adjustment_factor - 1.0) > 1e-6:
        notes.append("EIP/groundtrack downrange projection adjusted by host authority and burn-duration constraints.")
    containment_probability = _as_float(groundtrack.get("containment_probability"))
    containment_threshold = _as_float(groundtrack.get("containment_threshold"))
    if containment_probability is not None:
        threshold_text = (
            f" against {100.0 * containment_threshold:.1f}% threshold" if containment_threshold is not None else ""
        )
        notes.append(f"Landing-sample containment: {100.0 * containment_probability:.1f}%{threshold_text}.")
    return PlotPayload(
        plot_id="mission.groundtrack",
        concept=concept,
        mode="nom",
        figure=_to_plotly_json(fig),
        notes=notes,
    )


def build_orbit_access_plot(
    *,
    access_values: dict[str, Any],
    concept: str,
) -> PlotPayload:
    """Render the stored P2 opportunity map; this function never recomputes it."""
    fig = go.Figure()
    screening_input = access_values.get("screening_input")
    screening_input = screening_input if isinstance(screening_input, dict) else {}
    corridor = screening_input.get("corridor")
    corridor = corridor if isinstance(corridor, dict) else {}
    minimum_latitude = _as_float(corridor.get("minimum_latitude_deg"))
    maximum_latitude = _as_float(corridor.get("maximum_latitude_deg"))
    central_longitude = _as_float(corridor.get("central_longitude_deg"))
    longitude_half_width = _as_float(corridor.get("longitude_half_width_deg"))
    if (
        minimum_latitude is not None
        and maximum_latitude is not None
        and central_longitude is not None
        and longitude_half_width is not None
    ):
        west = central_longitude - longitude_half_width
        east = central_longitude + longitude_half_width
        fig.add_trace(
            go.Scattergeo(
                lat=[minimum_latitude, minimum_latitude, maximum_latitude, maximum_latitude, minimum_latitude],
                lon=[west, east, east, west, west],
                mode="lines",
                fill="toself",
                fillcolor="rgba(16, 185, 129, 0.13)",
                line=dict(color="#10B981", width=1),
                name="Coarse entry corridor",
                hovertemplate="Declared coarse corridor<extra></extra>",
            )
        )

    opportunities = access_values.get("opportunities")
    opportunities = opportunities if isinstance(opportunities, list) else []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for opportunity in opportunities:
        if not isinstance(opportunity, dict):
            continue
        if _as_float(opportunity.get("eip_latitude_deg")) is None:
            continue
        if _as_float(opportunity.get("eip_longitude_deg")) is None:
            continue
        status = str(opportunity.get("status") or "unknown")
        grouped.setdefault(status, []).append(opportunity)

    marker_colours = {
        "reachable": "#10B981",
        "no_orbital_access": "#F97316",
        "no_deorbit_opportunity": "#EF4444",
        "burn_infeasible": "#EF4444",
        "solver_failure": "#7C3AED",
        "unknown": "#64748B",
    }
    for status, rows in grouped.items():
        fig.add_trace(
            go.Scattergeo(
                lat=[_as_float(row.get("eip_latitude_deg")) for row in rows],
                lon=[_as_float(row.get("eip_longitude_deg")) for row in rows],
                mode="markers",
                marker=dict(color=marker_colours.get(status, marker_colours["unknown"]), size=10),
                name=status.replace("_", " "),
                customdata=[
                    [
                        row.get("candidate_index", "—"),
                        row.get("burn_epoch_utc", "—"),
                        row.get("rejection_reason") or "—",
                    ]
                    for row in rows
                ],
                hovertemplate=(
                    "Candidate %{customdata[0]}<br>Burn: %{customdata[1]}<br>"
                    "Status: " + status.replace("_", " ") + "<br>Reason: %{customdata[2]}<extra></extra>"
                ),
            )
        )

    fig.update_geos(
        projection_type="natural earth",
        showland=True,
        landcolor="#F8FAFC",
        showocean=True,
        oceancolor="#EFF6FF",
        coastlinecolor="#CBD5E1",
        showcoastlines=True,
    )
    fig.update_layout(
        margin=dict(l=0, r=0, t=20, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=0.01, xanchor="left", x=0.01),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
    )
    return PlotPayload(
        plot_id="mission.orbit_access",
        concept=concept,
        mode="architecture_envelope_screening",
        figure=_to_plotly_json(fig),
        notes=[
            "P2 stored fixed-orbit screening: one marker per attempted de-orbit candidate with an EIP.",
            "Locations are WGS-84 geodetic; the corridor is a coarse EIP screen, not a landing footprint "
            "or range authorisation.",
        ],
    )


def build_finite_burn_access_plot(*, access_values: dict[str, Any], concept: str) -> PlotPayload:
    """Render stored P3 EIP outcomes; no browser-side figure construction."""
    fig = go.Figure()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in access_values.get("opportunities") or []:
        if (
            isinstance(item, dict)
            and _as_float(item.get("eip_latitude_deg")) is not None
            and _as_float(item.get("eip_longitude_deg")) is not None
        ):
            grouped.setdefault(str(item.get("status") or "unknown"), []).append(item)
    colours = {
        "reachable": "#10B981",
        "burn_truncated": "#F97316",
        "no_deorbit_opportunity": "#EF4444",
        "burn_infeasible": "#EF4444",
        "solver_failure": "#7C3AED",
    }
    for status, rows in grouped.items():
        fig.add_trace(
            go.Scattergeo(
                lat=[_as_float(row["eip_latitude_deg"]) for row in rows],
                lon=[_as_float(row["eip_longitude_deg"]) for row in rows],
                mode="markers",
                name=status.replace("_", " "),
                marker=dict(color=colours.get(status, "#64748B"), size=9),
                customdata=[
                    [row.get("injection_case_id"), row.get("execution_case_id"), row.get("ignition_epoch_utc")]
                    for row in rows
                ],
                hovertemplate="Injection: %{customdata[0]}<br>Execution: %{customdata[1]}<br>Ignition: %{customdata[2]}<extra></extra>",
            )
        )
    fig.update_geos(
        projection_type="natural earth",
        showland=True,
        landcolor="#F8FAFC",
        showocean=True,
        oceancolor="#EFF6FF",
        coastlinecolor="#CBD5E1",
        showcoastlines=True,
    )
    fig.update_layout(margin=dict(l=0, r=0, t=20, b=0), paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF")
    return PlotPayload(
        plot_id="mission.finite_burn_access",
        concept=concept,
        mode="architecture_envelope_screening",
        figure=_to_plotly_json(fig),
        notes=["P3 stored finite-burn EIP cases; terminal cases without an EIP are retained in the ledger."],
    )


def build_geographic_entry_plot(*, entry_values: dict[str, Any], concept: str) -> PlotPayload:
    """Render the stored P4 representative trace and terminal population."""
    samples = entry_values.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("P4 geographic-entry evidence has no sample population")
    representative_id = entry_values.get("representative_lineage_id")
    representative = next(
        (sample for sample in samples if isinstance(sample, dict) and sample.get("lineage_id") == representative_id),
        None,
    )
    if not isinstance(representative, dict):
        raise ValueError("P4 geographic-entry evidence lacks its representative lineage")
    trace = representative.get("trace")
    if not isinstance(trace, list) or not trace:
        raise ValueError("P4 representative geographic-entry trace is unavailable")
    fig = go.Figure()
    fig.add_trace(
        go.Scattergeo(
            lat=[_as_float(point.get("latitude_deg")) for point in trace if isinstance(point, dict)],
            lon=[_as_float(point.get("longitude_deg")) for point in trace if isinstance(point, dict)],
            mode="lines+markers",
            line=dict(color="#F97316", width=3),
            marker=dict(color="#F97316", size=4),
            name="Representative atmospheric trace",
            customdata=[
                [
                    point.get("time_s"),
                    point.get("altitude_m"),
                    point.get("speed_m_s"),
                    point.get("dynamic_pressure_pa"),
                ]
                for point in trace
                if isinstance(point, dict)
            ],
            hovertemplate=(
                "t=%{customdata[0]:.1f} s<br>Altitude=%{customdata[1]:.0f} m<br>"
                "Speed=%{customdata[2]:.1f} m/s<br>q=%{customdata[3]:.0f} Pa<extra></extra>"
            ),
        )
    )
    terminal_samples = [
        sample
        for sample in samples
        if isinstance(sample, dict)
        and _as_float(sample.get("end_latitude_deg")) is not None
        and _as_float(sample.get("end_longitude_deg")) is not None
    ]
    fig.add_trace(
        go.Scattergeo(
            lat=[_as_float(sample.get("end_latitude_deg")) for sample in terminal_samples],
            lon=[_as_float(sample.get("end_longitude_deg")) for sample in terminal_samples],
            mode="markers",
            marker=dict(color="#111827", size=7, symbol="circle-open"),
            name="Atmospheric terminal states",
            customdata=[[sample.get("lineage_id"), sample.get("outcome")] for sample in terminal_samples],
            hovertemplate=("Lineage: %{customdata[0]}<br>Outcome: %{customdata[1]}<extra></extra>"),
        )
    )
    fig.update_geos(
        projection_type="natural earth",
        showland=True,
        landcolor="#F8FAFC",
        showocean=True,
        oceancolor="#EFF6FF",
        coastlinecolor="#CBD5E1",
        showcoastlines=True,
        fitbounds="locations",
    )
    fig.update_layout(
        margin=dict(l=0, r=0, t=20, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=0.01, xanchor="left", x=0.01),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
    )
    return PlotPayload(
        plot_id="mission.geographic_entry",
        concept=concept,
        mode=str(entry_values.get("mode") or "architecture_envelope_screening"),
        figure=_to_plotly_json(fig),
        notes=[
            (
                "P4 stored geographic zero-lift atmospheric trace; coordinates and loads are "
                "projected without recomputation."
            ),
            "Surface intercept is an atmospheric terminal state, not a parachute, touchdown or containment result.",
            _geographic_entry_corridor_note(entry_values),
        ],
    )


def _geographic_entry_corridor_note(entry_values: dict[str, Any]) -> str:
    comparison = entry_values.get("eip_corridor_intercept_comparison")
    if not isinstance(comparison, dict):
        return "No P3 EIP-corridor versus P4 surface-intercept comparison is available."
    inside = comparison.get("surface_intercept_inside_eip_corridor_count")
    total = comparison.get("surface_intercept_count")
    downrange_min = _as_float(comparison.get("surface_intercept_downrange_min_m"))
    downrange_max = _as_float(comparison.get("surface_intercept_downrange_max_m"))
    if not isinstance(inside, int) or not isinstance(total, int):
        return "P3 EIP-corridor comparison is malformed; it cannot support a landing conclusion."
    if downrange_min is None or downrange_max is None:
        return (
            f"{inside}/{total} surface intercepts are inside the P3 EIP corridor; P5 must derive "
            "a landing-linked EIP envelope."
        )
    return (
        f"{inside}/{total} surface intercepts are inside the P3 EIP corridor; intercept downrange is "
        f"{downrange_min / 1000:.0f}–{downrange_max / 1000:.0f} km. This EIP screen is not a landing area; "
        "P5 must derive a landing-linked EIP envelope."
    )


def build_geographic_descent_plot(*, descent_values: dict[str, Any], concept: str) -> PlotPayload:
    """Render the stored P5 touchdown population and any declared recovery geometry.

    An absent recovery package is drawn as an absence: when the recovery area is
    declared open there is no polygon, no target and no surrogate boundary, and
    the figure states that rather than leaving the reader to infer containment
    from an empty map.
    """
    samples = descent_values.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("P5 geographic-descent evidence has no sample population")
    touchdowns = [
        sample
        for sample in samples
        if isinstance(sample, dict)
        and _as_float(sample.get("touchdown_latitude_deg")) is not None
        and _as_float(sample.get("touchdown_longitude_deg")) is not None
    ]
    if not touchdowns:
        raise ValueError("P5 geographic-descent evidence contains no touchdown locations")

    recovery_area = descent_values.get("recovery_area")
    recovery_area = recovery_area if isinstance(recovery_area, dict) else {}
    area_status = str(recovery_area.get("status") or "open")
    area_id = str(recovery_area.get("area_id") or "unknown")
    geometry_is_open = area_status == "open"

    fig = go.Figure()
    fig.add_trace(
        go.Scattergeo(
            lat=[_as_float(sample.get("touchdown_latitude_deg")) for sample in touchdowns],
            lon=[_as_float(sample.get("touchdown_longitude_deg")) for sample in touchdowns],
            mode="markers",
            marker=dict(color="#10B981", size=7, symbol="circle"),
            name="Touchdown locations",
            customdata=[
                [
                    sample.get("lineage_id"),
                    sample.get("outcome"),
                    sample.get("touchdown_speed_m_s"),
                    sample.get("touchdown_time_s"),
                ]
                for sample in touchdowns
            ],
            hovertemplate=(
                "Lineage: %{customdata[0]}<br>Outcome: %{customdata[1]}<br>"
                "Touchdown speed=%{customdata[2]:.2f} m/s<br>t=%{customdata[3]:.0f} s<extra></extra>"
            ),
        )
    )

    if not geometry_is_open:
        polygon = recovery_area.get("permitted_polygon")
        if isinstance(polygon, list) and len(polygon) >= 3:
            vertices = [vertex for vertex in polygon if isinstance(vertex, dict)]
            fig.add_trace(
                go.Scattergeo(
                    lat=[_as_float(vertex.get("latitude_deg")) for vertex in [*vertices, vertices[0]]],
                    lon=[_as_float(vertex.get("longitude_deg")) for vertex in [*vertices, vertices[0]]],
                    mode="lines",
                    line=dict(color="#4F46E5", width=2),
                    name=f"Permitted area ({area_status})",
                    hoverinfo="name",
                )
            )
        exclusions = recovery_area.get("exclusion_polygons")
        if isinstance(exclusions, list):
            for index, exclusion in enumerate(exclusions):
                if not isinstance(exclusion, list) or len(exclusion) < 3:
                    continue
                vertices = [vertex for vertex in exclusion if isinstance(vertex, dict)]
                fig.add_trace(
                    go.Scattergeo(
                        lat=[_as_float(vertex.get("latitude_deg")) for vertex in [*vertices, vertices[0]]],
                        lon=[_as_float(vertex.get("longitude_deg")) for vertex in [*vertices, vertices[0]]],
                        mode="lines",
                        line=dict(color="#B91C1C", width=2, dash="dot"),
                        name=f"Exclusion {index + 1}",
                        hoverinfo="name",
                    )
                )
        target = recovery_area.get("target")
        if isinstance(target, dict):
            fig.add_trace(
                go.Scattergeo(
                    lat=[_as_float(target.get("latitude_deg"))],
                    lon=[_as_float(target.get("longitude_deg"))],
                    mode="markers",
                    marker=dict(color="#4F46E5", size=11, symbol="x"),
                    name="Recovery target",
                    hoverinfo="name",
                )
            )
    else:
        # Absence rendered as absence. No polygon is drawn because none is
        # declared, and the reader is told so on the figure itself.
        fig.add_annotation(
            text=(
                f"No permitted polygon drawn: recovery geometry {area_id} is declared OPEN. "
                "No boundary, exclusion, target or authority exists to draw."
            ),
            showarrow=False,
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.0,
            xanchor="center",
            yanchor="bottom",
            align="center",
            font=dict(family="Inter, sans-serif", size=11, color="#B45309"),
            bgcolor="#FFFBEB",
            bordercolor="#E5E7EB",
            borderwidth=1,
            borderpad=4,
        )

    fig.update_geos(
        projection_type="natural earth",
        showland=True,
        landcolor="#F8FAFC",
        showocean=True,
        oceancolor="#EFF6FF",
        coastlinecolor="#CBD5E1",
        showcoastlines=True,
        fitbounds="locations",
    )
    fig.update_layout(
        margin=dict(l=0, r=0, t=20, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=0.01, xanchor="left", x=0.01),
        font=dict(family="Inter, sans-serif", size=12, color="#374151"),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
    )

    notes = [
        f"{len(touchdowns)} stored P5 touchdown locations on WGS-84; coordinates are projected "
        "without recomputation.",
        "Touchdown is an architecture-envelope screening result, not a range authorisation or a "
        "landing probability.",
    ]
    if geometry_is_open:
        notes.append(
            f"No recovery polygon is drawn: {area_id} is declared OPEN. Supply a source-controlled "
            "recovery package (polygon, exclusions, target, datum, authority) to close this."
        )
    else:
        notes.append(f"Recovery geometry {area_id} is declared {area_status}.")
    return PlotPayload(
        plot_id="mission.geographic_descent",
        concept=concept,
        mode=str(descent_values.get("mode") or "architecture_envelope_screening"),
        figure=_to_plotly_json(fig),
        notes=notes,
    )


def build_corridor_overlap_plot(
    *,
    descent_values: dict[str, Any],
    entry_values: dict[str, Any],
    concept: str,
) -> PlotPayload:
    """Render declared and recovery-derived EIP corridors without reconciling them."""
    recovery_envelope = descent_values.get("recovery_linked_eip_envelope")
    recovery_envelope = recovery_envelope if isinstance(recovery_envelope, dict) else {}
    vertices = recovery_envelope.get("vertices")
    comparison = entry_values.get("eip_corridor_intercept_comparison")
    comparison = comparison if isinstance(comparison, dict) else {}
    declared = comparison.get("eip_corridor")
    declared = declared if isinstance(declared, dict) else {}
    if recovery_envelope.get("status") != "derived" or not isinstance(vertices, list) or len(vertices) < 3:
        raise ValueError("recovery-linked EIP envelope is not derived")
    required_latitudes = [_as_float(vertex.get("latitude_deg")) for vertex in vertices if isinstance(vertex, dict)]
    if len(required_latitudes) < 3 or any(value is None for value in required_latitudes):
        raise ValueError("recovery-linked EIP envelope has invalid vertices")
    declared_minimum = _as_float(declared.get("minimum_latitude_deg"))
    declared_maximum = _as_float(declared.get("maximum_latitude_deg"))
    if declared_minimum is None or declared_maximum is None:
        raise ValueError("declared P3 entry corridor is unavailable")
    required_minimum = min(value for value in required_latitudes if value is not None)
    required_maximum = max(value for value in required_latitudes if value is not None)
    overlaps = not (required_maximum < declared_minimum or required_minimum > declared_maximum)
    span_minimum = min(required_minimum, declared_minimum)
    span_maximum = max(required_maximum, declared_maximum)
    padding = max((span_maximum - span_minimum) * 0.12, 1.0)

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            y=["Required recovery-linked EIP envelope"],
            x=[required_maximum - required_minimum],
            base=[required_minimum],
            orientation="h",
            marker=dict(color="#B45309"),
            name="Required recovery-linked EIP envelope",
            hovertemplate=f"Required: {required_minimum:.2f} to {required_maximum:.2f}°<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            y=["Declared P3 EIP corridor"],
            x=[declared_maximum - declared_minimum],
            base=[declared_minimum],
            orientation="h",
            marker=dict(color="#4F46E5"),
            name="Declared P3 EIP corridor",
            hovertemplate=f"Declared: {declared_minimum:.2f} to {declared_maximum:.2f}°<extra></extra>",
        )
    )
    fig.add_annotation(
        text="OVERLAP" if overlaps else "NO OVERLAP",
        showarrow=False,
        xref="paper",
        yref="paper",
        x=0.5,
        y=1.14,
        font=dict(family="Inter, sans-serif", size=12, color="#374151"),
    )
    fig.update_layout(
        barmode="overlay",
        margin=dict(l=200, r=24, t=44, b=44),
        font=dict(family="Inter, sans-serif", size=12, color="#374151"),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        showlegend=False,
    )
    fig.update_xaxes(
        title="Latitude (deg)",
        range=[span_minimum - padding, span_maximum + padding],
        gridcolor="#E5E7EB",
        zerolinecolor="#E5E7EB",
    )
    fig.update_yaxes(
        categoryorder="array",
        categoryarray=["Required recovery-linked EIP envelope", "Declared P3 EIP corridor"],
    )
    return PlotPayload(
        plot_id="mission.corridor_overlap",
        concept=concept,
        mode=str(descent_values.get("mode") or "architecture_envelope_screening"),
        figure=_to_plotly_json(fig),
        notes=[
            "Required recovery-linked and declared P3 EIP corridors are shown independently; "
            "neither input is reconciled.",
            "Overlap is a geographic screening verdict, not a time-tagged operational window.",
        ],
    )


def build_coupled_dispersion_plot(*, dispersion_values: dict[str, Any], concept: str) -> PlotPayload:
    """Render the stored P6 footprint offsets in km with a 1σ covariance ellipse.

    Each offset is measured from its own parent's nominal touchdown, so the parent
    nominal is the origin by construction rather than a fitted centre.
    """
    samples = dispersion_values.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("P6 coupled-dispersion evidence has no sample population")
    offsets = [
        (
            _as_float(sample.get("footprint_offset_north_m")),
            _as_float(sample.get("footprint_offset_east_m")),
        )
        for sample in samples
        if isinstance(sample, dict)
    ]
    paired = [(north, east) for north, east in offsets if north is not None and east is not None]
    if not paired:
        raise ValueError("P6 coupled-dispersion evidence contains no footprint offsets")
    north_m = np.asarray([north for north, _ in paired], dtype=float)
    east_m = np.asarray([east for _, east in paired], dtype=float)

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=(east_m / 1000.0).tolist(),
            y=(north_m / 1000.0).tolist(),
            mode="markers",
            marker=dict(color="#3B82F6", size=6, opacity=0.75),
            name=f"Footprint offsets ({len(paired)})",
            hovertemplate="East=%{x:.2f} km<br>North=%{y:.2f} km<extra></extra>",
        )
    )
    # A covariance needs at least two draws to be defined at all.
    has_ellipse = len(paired) >= 2
    mean_north_m = float(north_m.mean())
    mean_east_m = float(east_m.mean())
    if has_ellipse:
        ellipse_east_m, ellipse_north_m = _ellipse_offsets_from_covariance(
            north_offsets_m=north_m,
            east_offsets_m=east_m,
            n_sigma=1.0,
        )
        # `np.cov` takes the covariance *about the sample mean*, so the contour it
        # describes is centred there. Drawing it about the origin displaced it by
        # the mean offset -- on the current P6 population roughly 0.9 km north --
        # and mislabelled the result as the 1σ ellipse of the distribution. The
        # parent nominal stays a separate marker at the origin.
        fig.add_trace(
            go.Scatter(
                x=((ellipse_east_m + mean_east_m) / 1000.0).tolist(),
                y=((ellipse_north_m + mean_north_m) / 1000.0).tolist(),
                mode="lines",
                line=dict(color="#B45309", width=2),
                name="1σ covariance ellipse (about sample mean)",
                hoverinfo="name",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=[mean_east_m / 1000.0],
                y=[mean_north_m / 1000.0],
                mode="markers",
                marker=dict(color="#B45309", size=9, symbol="x-thin", line=dict(width=2, color="#B45309")),
                name="Sample mean",
                hovertemplate="Sample mean: east=%{x:.2f} km, north=%{y:.2f} km<extra></extra>",
            )
        )
    fig.add_trace(
        go.Scatter(
            x=[0.0],
            y=[0.0],
            mode="markers",
            marker=dict(color="#111827", size=12, symbol="circle-open-dot"),
            name="Parent nominal",
            hovertemplate="Parent nominal (origin by construction)<extra></extra>",
        )
    )
    fig.update_layout(
        margin=dict(l=56, r=16, t=24, b=48),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0.0),
        font=dict(family="Inter, sans-serif", size=12, color="#374151"),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
    )
    fig.update_xaxes(
        title=dict(text="East offset from parent nominal (km)"),
        gridcolor="#E5E7EB",
        zerolinecolor="#E5E7EB",
        tickfont=dict(color="#6B7280", size=11),
    )
    # Equal scaling: an ellipse read off unequal axes misstates its shape.
    fig.update_yaxes(
        title=dict(text="North offset from parent nominal (km)"),
        gridcolor="#E5E7EB",
        zerolinecolor="#E5E7EB",
        tickfont=dict(color="#6B7280", size=11),
        scaleanchor="x",
        scaleratio=1.0,
    )

    notes = [
        f"{len(paired)} stored P6 footprint offsets, each measured from its own parent's nominal "
        "touchdown; the origin is that nominal by construction.",
        "Architecture-envelope screening dispersion. The ellipse is a 1σ covariance contour over "
        "the declared draws, not a confidence region for a flight outcome.",
    ]
    if has_ellipse:
        notes.append(
            f"The 1σ ellipse is centred on the sample mean, which sits "
            f"{abs(mean_north_m) / 1000.0:.2f} km {'north' if mean_north_m >= 0 else 'south'} and "
            f"{abs(mean_east_m) / 1000.0:.2f} km {'east' if mean_east_m >= 0 else 'west'} of the parent "
            "nominal at the origin; the offset between the two is the population's bias."
        )
    else:
        notes.append("No 1σ ellipse is drawn: a covariance requires at least two retained draws.")
    return PlotPayload(
        plot_id="mission.coupled_dispersion",
        concept=concept,
        mode=str(dispersion_values.get("mode") or "architecture_envelope_screening"),
        figure=_to_plotly_json(fig),
        notes=notes,
    )


def build_entry_profile_plot(
    outputs_dir: Path,
    concept: str,
    mode: str = "range",
    entry_corridor_values: dict[str, Any] | None = None,
) -> PlotPayload:
    if entry_corridor_values is not None:
        corridor = entry_corridor_values
    else:
        path = outputs_dir / "entry_corridor.json"
        if not path.exists():
            raise FileNotFoundError(str(path))
        payload = json.loads(path.read_text())
        if concept not in payload:
            raise KeyError(f"entry-corridor concept not found: {concept}")
        corridor = payload[concept]
    trajectories = corridor.get("sizing_trajectories") or {}
    nominal = trajectories.get("nominal") or {}
    if not nominal:
        raise ValueError(f"nominal trajectory unavailable for {concept}")

    t_nom = np.asarray(nominal.get("time_s") or [], dtype=float)
    alt_nom = np.asarray(nominal.get("altitude_km") or [], dtype=float)
    hf_nom = np.asarray(nominal.get("heating_rate_W_m2") or [], dtype=float) / 1e6
    if t_nom.size == 0 or alt_nom.size == 0:
        raise ValueError(f"nominal trajectory arrays empty for {concept}")

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=t_nom,
            y=alt_nom,
            name="Nominal altitude",
            line=dict(color="#2563EB", width=2),
            hovertemplate="t=%{x:.0f} s<br>alt=%{y:.1f} km<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=t_nom,
            y=hf_nom,
            name="Nominal heat flux",
            line=dict(color="#DC2626", width=2),
            hovertemplate="t=%{x:.0f} s<br>q=%{y:.2f} MW/m²<extra></extra>",
        ),
        secondary_y=True,
    )

    shallow_key = "shallow_sizing" if "shallow_sizing" in trajectories else "hf_sizing"
    steep_key = "steep_sizing" if "steep_sizing" in trajectories else "hl_sizing"
    comparison_series = [
        (shallow_key, "#7C3AED", "Shallow sizing"),
        (steep_key, "#0891B2", "Steep sizing"),
    ]

    if mode in {"range", "distribution"}:
        for key, color, label in comparison_series:
            traj = trajectories.get(key) or {}
            t = np.asarray(traj.get("time_s") or [], dtype=float)
            alt = np.asarray(traj.get("altitude_km") or [], dtype=float)
            hf = np.asarray(traj.get("heating_rate_W_m2") or [], dtype=float) / 1e6
            if t.size == 0 or alt.size == 0:
                continue
            fig.add_trace(
                go.Scatter(
                    x=t,
                    y=alt,
                    name=f"{label} altitude",
                    line=dict(color=color, width=1.2, dash="dot"),
                    hovertemplate="t=%{x:.0f} s<br>alt=%{y:.1f} km<extra></extra>",
                ),
                secondary_y=False,
            )
            fig.add_trace(
                go.Scatter(
                    x=t,
                    y=hf,
                    name=f"{label} heat flux",
                    line=dict(color=color, width=1.2, dash="dash"),
                    hovertemplate="t=%{x:.0f} s<br>q=%{y:.2f} MW/m²<extra></extra>",
                    showlegend=False,
                ),
                secondary_y=True,
            )

    if mode == "distribution":
        shallow = trajectories.get(shallow_key) or {}
        steep = trajectories.get(steep_key) or {}
        t_shallow = np.asarray(shallow.get("time_s") or [], dtype=float)
        q_shallow = np.asarray(shallow.get("heating_rate_W_m2") or [], dtype=float) / 1e6
        t_steep = np.asarray(steep.get("time_s") or [], dtype=float)
        q_steep = np.asarray(steep.get("heating_rate_W_m2") or [], dtype=float) / 1e6
        if t_shallow.size > 1 and q_shallow.size > 1 and t_steep.size > 1 and q_steep.size > 1:
            q_shallow_interp = np.interp(t_nom, t_shallow, q_shallow)
            q_steep_interp = np.interp(t_nom, t_steep, q_steep)
            q_min = np.minimum(q_shallow_interp, q_steep_interp)
            q_max = np.maximum(q_shallow_interp, q_steep_interp)
            fig.add_trace(
                go.Scatter(
                    x=np.concatenate([t_nom, t_nom[::-1]]),
                    y=np.concatenate([q_min, q_max[::-1]]),
                    fill="toself",
                    name="Sizing heat-flux envelope",
                    line=dict(color="rgba(0,0,0,0)"),
                    fillcolor="rgba(239,68,68,0.15)",
                    hoverinfo="skip",
                ),
                secondary_y=True,
            )

    fig.update_layout(
        height=420,
        margin=dict(l=48, r=48, t=20, b=36),
        paper_bgcolor="white",
        plot_bgcolor="white",
        legend=dict(orientation="h", y=-0.22),
        xaxis=dict(title="Time from EIP (s)", gridcolor="#E5E7EB"),
    )
    fig.update_yaxes(title_text="Altitude (km)", secondary_y=False, gridcolor="#E5E7EB")
    fig.update_yaxes(title_text="Heat Flux (MW/m²)", secondary_y=True, showgrid=False)

    notes = ["Adapted from Dash Mission Design entry/descent trajectory + heating profile logic."]
    nominal_fpa = _as_float(corridor.get("nominal_fpa_deg"))
    corridor_width = _as_float(corridor.get("corridor_width_deg"))
    fpa_shallow = _as_float(corridor.get("fpa_shallow_deg"))
    fpa_steep = _as_float(corridor.get("fpa_steep_deg"))
    if fpa_shallow is None and nominal_fpa is not None and corridor_width is not None:
        fpa_shallow = nominal_fpa + 0.5 * corridor_width
    if fpa_steep is None and nominal_fpa is not None and corridor_width is not None:
        fpa_steep = nominal_fpa - 0.5 * corridor_width
    if nominal_fpa is not None and fpa_shallow is not None and fpa_steep is not None:
        order_ok = fpa_steep <= nominal_fpa <= fpa_shallow
        notes.append(
            "Corridor FPA ordering: "
            f"steep={fpa_steep:.2f} deg < nominal={nominal_fpa:.2f} deg < shallow={fpa_shallow:.2f} deg."
        )
        notes.append(
            "Interpretation note: for negative entry FPA values, a steeper trajectory is more negative; "
            "a shallower trajectory is closer to zero."
        )
        notes.append(
            "Relative offsets vs nominal: "
            f"steep Δ={fpa_steep - nominal_fpa:+.2f} deg, shallow Δ={fpa_shallow - nominal_fpa:+.2f} deg."
        )
        if not order_ok:
            notes.append("Warning: corridor FPA ordering failed sanity check; verify steep/shallow sign convention.")

    return PlotPayload(
        plot_id="mission.entry_profile",
        concept=concept,
        mode=mode,
        figure=_to_plotly_json(fig),
        notes=notes,
    )


def build_mission_trajectory_story_plot(
    *,
    outputs_dir: Path,
    concept: str,
    mode: str = "distribution",
    deorbit_values: dict[str, Any] | None = None,
    entry_corridor_values: dict[str, Any] | None = None,
    lifetime_values: dict[str, Any] | None = None,
    debris_values: dict[str, Any] | None = None,
    dispersion_values: dict[str, Any] | None = None,
    visibility_values: dict[str, Any] | None = None,
    decay_context: dict[str, Any] | None = None,
    groundtrack_override: dict[str, Any] | None = None,
) -> PlotPayload:
    if groundtrack_override is not None:
        groundtrack = groundtrack_override
    else:
        groundtrack_path = outputs_dir / "groundtrack.json"
        if not groundtrack_path.exists():
            raise FileNotFoundError(str(groundtrack_path))

        payload = json.loads(groundtrack_path.read_text())
        if concept not in payload:
            raise KeyError(f"groundtrack concept not found: {concept}")
        groundtrack = payload[concept]

    deorbit = deorbit_values or {}
    lifetime = lifetime_values or {}
    debris = debris_values or {}
    dispersion = dispersion_values or {}
    delta_v = _as_float(deorbit.get("delta_v_total_ms"))
    delta_v_per_maneuver = _as_float(deorbit.get("delta_v_per_maneuver_ms"))
    prop_mass = _as_float(deorbit.get("propellant_mass_kg"))
    coast_min = _as_float(deorbit.get("coast_duration_min"))
    thrust_per_mn = _as_float(deorbit.get("thrust_per_maneuver_mN"))
    power_per_maneuver_w = _as_float(deorbit.get("power_per_maneuver_W"))
    impulse_per_maneuver_ns = _as_float(deorbit.get("total_impulse_per_maneuver_Ns"))
    total_impulse_ns = _as_float(deorbit.get("total_impulse_Ns"))
    maneuver_count = _as_float(deorbit.get("maneuver_count"))
    burn_duration_per_maneuver_s = _as_float(deorbit.get("burn_duration_per_maneuver_s"))
    host_delta_v_capacity_ms = _as_float(
        deorbit.get("propulsion_delta_v_capacity_ms") or deorbit.get("host_platform_delta_v_capacity_ms")
    )
    host_total_impulse_capacity_ns = _as_float(deorbit.get("host_platform_total_impulse_capacity_Ns"))
    host_prop_capacity_kg = _as_float(deorbit.get("propulsion_max_prop_kg") or deorbit.get("host_platform_max_prop_kg"))
    life_max = _as_float(lifetime.get("lifetime_solar_max_yr"))
    life_min = _as_float(lifetime.get("lifetime_solar_min_yr"))
    threshold = _as_float(debris.get("threshold_yr")) or 25.0

    fig = make_subplots(
        rows=3,
        cols=1,
        specs=[
            [{"type": "xy"}],
            [{"type": "xy"}],
            [{"type": "geo"}],
        ],
        subplot_titles=(
            "De-orbit authority",
            "Natural-decay uncertainty (altitude vs time)",
            "EIP / landing dispersion",
        ),
        vertical_spacing=0.11,
        row_heights=[0.24, 0.31, 0.45],
    )

    margin_rows: list[dict[str, Any]] = []
    if (
        delta_v is not None
        and delta_v > 0.0
        and host_delta_v_capacity_ms is not None
        and host_delta_v_capacity_ms > 0.0
    ):
        margin_rows.append(
            {
                "label": "Delta-V margin",
                "required": delta_v,
                "capability": host_delta_v_capacity_ms,
                "margin_pct": ((host_delta_v_capacity_ms - delta_v) / host_delta_v_capacity_ms) * 100.0,
                "unit": "m/s",
            }
        )
    if (
        total_impulse_ns is not None
        and total_impulse_ns > 0.0
        and host_total_impulse_capacity_ns is not None
        and host_total_impulse_capacity_ns > 0.0
    ):
        margin_rows.append(
            {
                "label": "Impulse margin",
                "required": total_impulse_ns,
                "capability": host_total_impulse_capacity_ns,
                "margin_pct": ((host_total_impulse_capacity_ns - total_impulse_ns) / host_total_impulse_capacity_ns)
                * 100.0,
                "unit": "Ns",
            }
        )
    if prop_mass is not None and prop_mass > 0.0 and host_prop_capacity_kg is not None and host_prop_capacity_kg > 0.0:
        margin_rows.append(
            {
                "label": "Propellant margin",
                "required": prop_mass,
                "capability": host_prop_capacity_kg,
                "margin_pct": ((host_prop_capacity_kg - prop_mass) / host_prop_capacity_kg) * 100.0,
                "unit": "kg",
            }
        )

    if margin_rows:
        margin_values = [row["margin_pct"] for row in margin_rows]
        bar_colors = ["#16A34A" if value >= 0.0 else "#DC2626" for value in margin_values]
        fig.add_trace(
            go.Bar(
                y=[row["label"] for row in margin_rows],
                x=margin_values,
                orientation="h",
                marker_color=bar_colors,
                text=[f"{value:+.1f}%" for value in margin_values],
                textposition="auto",
                customdata=[[row["required"], row["capability"], row["unit"]] for row in margin_rows],
                hovertemplate=(
                    "%{y}<br>"
                    "Margin=%{x:+.1f}%<br>"
                    "Required=%{customdata[0]:.3g} %{customdata[2]}<br>"
                    "Capability=%{customdata[1]:.3g} %{customdata[2]}"
                    "<extra></extra>"
                ),
                name="Authority margin",
            ),
            row=1,
            col=1,
        )
        fig.add_vline(
            x=0.0,
            row=1,
            col=1,
            line_width=1.2,
            line_dash="dash",
            line_color="#6B7280",
        )
        fig.update_xaxes(
            title_text="Host capability margin vs requirement (%)",
            gridcolor="#E5E7EB",
            row=1,
            col=1,
        )
    else:
        deorbit_metrics: list[tuple[str, float | None, str]] = [
            ("Total Delta-V", delta_v, "m/s"),
            ("Total impulse", total_impulse_ns, "Ns"),
            ("Propellant mass", prop_mass, "kg"),
            ("Coast duration", coast_min, "min"),
        ]
        present_metrics = [metric for metric in deorbit_metrics if metric[1] is not None]
        if present_metrics:
            fig.add_trace(
                go.Bar(
                    x=[name for name, _, _ in present_metrics],
                    y=[float(value) for _, value, _ in present_metrics if value is not None],
                    marker_color=["#2563EB", "#F97316", "#059669", "#7C3AED"][: len(present_metrics)],
                    text=[f"{float(value):.2f} {unit}" for _, value, unit in present_metrics if value is not None],
                    textposition="auto",
                    hovertemplate="%{x}<br>%{y:.3g}<extra></extra>",
                    name="De-orbit evidence",
                ),
                row=1,
                col=1,
            )
        else:
            fig.add_annotation(
                row=1,
                col=1,
                text="No de-orbit authority values available",
                showarrow=False,
                font=dict(size=11, color="#6B7280"),
            )

    authority_lines: list[str] = []
    if thrust_per_mn is not None:
        authority_lines.append(f"Thrust/maneuver: {thrust_per_mn:.1f} mN")
    if delta_v_per_maneuver is not None:
        authority_lines.append(f"Delta-V/maneuver: {delta_v_per_maneuver:.2f} m/s")
    if impulse_per_maneuver_ns is not None:
        authority_lines.append(f"Impulse/maneuver: {impulse_per_maneuver_ns:.1f} Ns")
    if power_per_maneuver_w is not None:
        authority_lines.append(f"Power/maneuver: {power_per_maneuver_w:.1f} W")
    if maneuver_count is not None:
        authority_lines.append(f"Maneuver count: {maneuver_count:.0f}")
    if burn_duration_per_maneuver_s is not None:
        authority_lines.append(f"Burn duration/maneuver: {burn_duration_per_maneuver_s:.0f} s")
    if authority_lines:
        fig.add_annotation(
            xref="paper",
            yref="paper",
            x=0.01,
            y=0.98,
            text="<br>".join(authority_lines),
            showarrow=False,
            xanchor="left",
            yanchor="top",
            align="left",
            font=dict(size=10, color="#374151"),
            bgcolor="rgba(255,255,255,0.92)",
            bordercolor="#D1D5DB",
            borderwidth=1,
        )

    decay_ctx = decay_context or {}
    decay_payload = decay_uncertainty_profile(
        orbit_alt_km=_as_float(decay_ctx.get("orbit_alt_km")),
        fallback_h_a_km=_as_float(lifetime.get("h_a_km")),
        fallback_h_p_km=_as_float(lifetime.get("h_p_km")),
        ballistic_coefficient_kg_m2=_as_float(lifetime.get("ballistic_coefficient_kg_m2")),
        cd_baseline=_as_float(decay_ctx.get("cd")),
        payload_mass_kg=_as_float(decay_ctx.get("payload_mass_kg")),
        diameter_m=_as_float(decay_ctx.get("diameter_m")),
        platform_isp_s=_as_float(decay_ctx.get("platform_isp_s")),
        platform_max_prop_kg=_as_float(decay_ctx.get("platform_max_prop_kg")),
        platform_dry_mass_kg=_as_float(decay_ctx.get("platform_dry_mass_kg")),
        platform_prop_system=(
            str(decay_ctx.get("platform_prop_system")) if decay_ctx.get("platform_prop_system") is not None else None
        ),
        platform_thrust_n=_as_float(decay_ctx.get("platform_thrust_n")),
        selected_platform_vendor=(
            str(decay_ctx.get("selected_platform_vendor"))
            if decay_ctx.get("selected_platform_vendor") is not None
            else None
        ),
        selected_platform_model=(
            str(decay_ctx.get("selected_platform_model"))
            if decay_ctx.get("selected_platform_model") is not None
            else None
        ),
    )
    if decay_payload is not None and decay_payload["solar"]:
        solar = decay_payload["solar"]
        execution_model = str(decay_payload.get("execution_model") or "impulsive_burn")
        if mode == "nom":
            mean = solar.get("mean")
            if mean:
                fig.add_trace(
                    go.Scatter(
                        x=mean["time_years"],
                        y=mean["hp_km"],
                        mode="lines",
                        line=dict(color="#2563EB", width=2.2),
                        name="Solar mean (baseline Cd)",
                        hovertemplate="t=%{x:.1f} yr<br>h_p=%{y:.1f} km<extra></extra>",
                    ),
                    row=2,
                    col=1,
                )
        else:
            traces = [
                ("max", "#EF4444", "Solar max activity"),
                ("mean", "#2563EB", "Solar mean activity"),
                ("min", "#10B981", "Solar min activity"),
            ]
            for key, color, label in traces:
                series = solar.get(key)
                if not series:
                    continue
                fig.add_trace(
                    go.Scatter(
                        x=series["time_years"],
                        y=series["hp_km"],
                        mode="lines",
                        line=dict(color=color, width=1.8),
                        name=f"{label} (baseline Cd)",
                        hovertemplate="t=%{x:.1f} yr<br>h_p=%{y:.1f} km<extra></extra>",
                    ),
                    row=2,
                    col=1,
                )

            cd_envelope = decay_payload.get("cd_envelope")
            if cd_envelope and cd_envelope["time_years"]:
                fig.add_trace(
                    go.Scatter(
                        x=np.concatenate(
                            [
                                np.asarray(cd_envelope["time_years"], dtype=float),
                                np.asarray(cd_envelope["time_years"], dtype=float)[::-1],
                            ]
                        ),
                        y=np.concatenate(
                            [
                                np.asarray(cd_envelope["hp_low_km"], dtype=float),
                                np.asarray(cd_envelope["hp_high_km"], dtype=float)[::-1],
                            ]
                        ),
                        fill="toself",
                        name=(f"Cd uncertainty envelope ({cd_envelope['cd_low']:.2f} to {cd_envelope['cd_high']:.2f})"),
                        line=dict(color="rgba(0,0,0,0)"),
                        fillcolor="rgba(124,58,237,0.16)",
                        hoverinfo="skip",
                    ),
                    row=2,
                    col=1,
                )

        start_h_p = _as_float(decay_payload.get("start_perigee_km"))
        y_ceiling = max(
            (max(series["hp_km"]) for series in solar.values() if series and series["hp_km"]),
            default=start_h_p or 1.0,
        )
        y_ceiling = max(y_ceiling, threshold, start_h_p or 0.0)
        fig.add_shape(
            type="line",
            xref="x2",
            yref="y2",
            x0=threshold,
            x1=threshold,
            y0=0.0,
            y1=y_ceiling,
            line=dict(color="#9CA3AF", width=1.4, dash="dash"),
        )
        start_h_p = decay_payload.get("start_perigee_km")
        host_dv = decay_payload.get("host_theoretical_dv_ms")
        platform_label = str(decay_payload.get("platform_label") or "selected host")
        if start_h_p is not None:
            if execution_model == "continuous_low_thrust_spiral":
                start_text = f"continuous-thrust spiral start altitude={start_h_p:.0f} km ({platform_label})"
            else:
                start_text = f"natural-decay start h_p={start_h_p:.0f} km"
                if host_dv is not None:
                    start_text += f" from host theoretical Δv={host_dv:.1f} m/s ({platform_label})"
            fig.add_annotation(
                xref="x2",
                yref="y2",
                x=0.0,
                y=start_h_p,
                text=start_text,
                showarrow=False,
                xanchor="left",
                yanchor="bottom",
                font=dict(size=10, color="#6B7280"),
                bgcolor="rgba(255,255,255,0.85)",
            )
    elif life_max is not None and life_min is not None:
        fig.add_trace(
            go.Scatter(
                x=["Solar max", "Solar min"],
                y=[life_max, life_min],
                mode="lines+markers",
                line=dict(color="#7C3AED", width=3),
                marker=dict(size=8, color="#7C3AED"),
                name="Lifetime",
                hovertemplate="%{x}<br>%{y:.2f} yr<extra></extra>",
            ),
            row=2,
            col=1,
        )
        fig.add_shape(
            type="line",
            xref="x2",
            yref="y2",
            x0="Solar max",
            x1="Solar min",
            y0=threshold,
            y1=threshold,
            line=dict(color="#DC2626", width=1.5, dash="dash"),
        )
        margin = life_min - threshold
        fig.add_annotation(
            x=1,
            y=life_min,
            xref="x2",
            yref="y2",
            text=f"margin {margin:+.1f} yr",
            showarrow=False,
            xanchor="left",
            font=dict(size=11, color="#6B7280"),
        )
    else:
        fig.add_annotation(
            row=2,
            col=1,
            text="No natural-decay uncertainty evidence available",
            showarrow=False,
            font=dict(size=11, color="#6B7280"),
        )

    arc = groundtrack.get("arc") or []
    if arc:
        fig.add_trace(
            go.Scattergeo(
                lat=[float(point.get("lat_deg", 0.0)) for point in arc],
                lon=[float(point.get("lon_deg", 0.0)) for point in arc],
                mode="lines",
                line=dict(color="#3B82F6", width=1.8),
                name="Nominal trajectory arc",
                hoverinfo="skip",
            ),
            row=3,
            col=1,
        )

    eip_lat = float(groundtrack.get("eip_lat_deg", 0.0))
    eip_lon = float(groundtrack.get("eip_lon_deg", 0.0))
    fig.add_trace(
        go.Scattergeo(
            lat=[eip_lat],
            lon=[eip_lon],
            mode="markers",
            marker=dict(symbol="diamond", size=11, color="#F97316", line=dict(color="white", width=1)),
            name="EIP",
            hovertemplate=f"EIP<br>{eip_lat:.2f}°, {eip_lon:.2f}°<extra></extra>",
        ),
        row=3,
        col=1,
    )

    north_offsets_m_np: np.ndarray | None = None
    east_offsets_m_np: np.ndarray | None = None
    heat_flux_series_np: np.ndarray | None = None
    north_offsets_m_np, east_offsets_m_np = _offset_arrays_from_dispersion(dispersion)
    if north_offsets_m_np is not None and east_offsets_m_np is not None:
        if isinstance(dispersion.get("peak_heating_rate_W_m2"), list) and len(
            dispersion.get("peak_heating_rate_W_m2") or []
        ) == len(north_offsets_m_np):
            heat_flux_series_np = np.asarray(dispersion.get("peak_heating_rate_W_m2") or [], dtype=float) / 1e6

    has_bound_dispersion_samples = False
    if (
        north_offsets_m_np is not None
        and east_offsets_m_np is not None
        and north_offsets_m_np.size > 0
        and east_offsets_m_np.size > 0
    ):
        has_bound_dispersion_samples = True
        lon_scale = 111_320.0 * max(math.cos(math.radians(eip_lat)), 1e-6)
        lats = eip_lat + north_offsets_m_np / 111_320.0
        lons = eip_lon + east_offsets_m_np / lon_scale

        if mode == "distribution":
            if heat_flux_series_np is not None and heat_flux_series_np.size == north_offsets_m_np.size:
                marker = dict(
                    size=4,
                    color=heat_flux_series_np.tolist(),
                    colorscale="Turbo",
                    opacity=0.48,
                    colorbar=dict(
                        title="Peak heat flux<br>(MW/m²)",
                        thickness=10,
                        len=0.22,
                        x=1.02,
                        y=0.11,
                        yanchor="middle",
                    ),
                )
                hovertemplate = (
                    "Lat=%{lat:.2f}°<br>Lon=%{lon:.2f}°<br>q_peak=%{marker.color:.2f} MW/m²<extra>dispersion</extra>"
                )
            else:
                marker = dict(size=4, color="#0EA5E9", opacity=0.42)
                hovertemplate = "Lat=%{lat:.2f}°<br>Lon=%{lon:.2f}°<extra>dispersion</extra>"
            fig.add_trace(
                go.Scattergeo(
                    lat=lats.tolist(),
                    lon=lons.tolist(),
                    mode="markers",
                    marker=marker,
                    name="Touchdown samples",
                    hovertemplate=hovertemplate,
                ),
                row=3,
                col=1,
            )

        for n_sigma, color in ((1.0, "#16A34A"), (2.0, "#D97706"), (3.0, "#DC2626")):
            if mode == "range" and n_sigma > 2.0:
                continue
            elats, elons = _ellipse_from_covariance(
                center_lat=eip_lat,
                center_lon=eip_lon,
                north_offsets_m=north_offsets_m_np,
                east_offsets_m=east_offsets_m_np,
                n_sigma=n_sigma,
            )
            fig.add_trace(
                go.Scattergeo(
                    lat=elats,
                    lon=elons,
                    mode="lines",
                    line=dict(color=color, width=1.8),
                    name=f"{int(n_sigma)}σ ellipse",
                    hoverinfo="skip",
                ),
                row=3,
                col=1,
            )
    elif mode in {"range", "distribution", "sensitivity"}:
        fig.add_annotation(
            x=0.5,
            y=0.13,
            xref="paper",
            yref="paper",
            text="No bound landing-dispersion samples available",
            showarrow=False,
            font=dict(size=11, color="#6B7280"),
        )

    fig.update_layout(
        height=1320,
        margin=dict(l=34, r=96, t=66, b=90),
        paper_bgcolor="white",
        plot_bgcolor="white",
        legend=dict(orientation="h", y=1.03, yanchor="bottom", x=0.0, xanchor="left"),
        geo=dict(
            projection_type="natural earth",
            center=dict(lat=eip_lat, lon=eip_lon),
            lataxis_range=[max(eip_lat - 40, -85), min(eip_lat + 40, 85)],
            lonaxis_range=[eip_lon - 55, eip_lon + 55],
            showland=True,
            landcolor="#F3F4F6",
            showocean=True,
            oceancolor="#DBEAFE",
            showcountries=True,
            countrycolor="#D1D5DB",
            showcoastlines=True,
            coastlinecolor="#9CA3AF",
            showframe=False,
            bgcolor="white",
        ),
    )
    fig.update_xaxes(gridcolor="#E5E7EB", row=1, col=1)
    fig.update_xaxes(
        title_text="Years after disposal action",
        gridcolor="#E5E7EB",
        row=2,
        col=1,
    )
    fig.update_yaxes(gridcolor="#E5E7EB", row=1, col=1)
    fig.update_yaxes(
        title_text="Perigee altitude (km)",
        gridcolor="#E5E7EB",
        row=2,
        col=1,
    )

    notes = [
        "Composed trajectory story links de-orbit authority, natural decay, and EIP dispersion.",
        "De-orbit authority panel reports host capability margins and manoeuvre-level propulsion metrics.",
        "Ground-track and any dispersion samples are projected from bound result-store evidence.",
    ]
    if not has_bound_dispersion_samples and mode in {"range", "distribution", "sensitivity"}:
        notes.append(
            "Landing-dispersion samples are not available in the bound result-store record; "
            "no scatter or ellipse is shown."
        )
    selected_launch_vehicle = groundtrack.get("selected_launch_vehicle")
    selected_host_key = groundtrack.get("selected_host_platform_key")
    if isinstance(selected_launch_vehicle, str) and selected_launch_vehicle:
        notes.append(f"Trajectory geometry projected for selected launch vehicle: {selected_launch_vehicle}.")
    if isinstance(selected_host_key, str) and selected_host_key:
        notes.append(f"Trajectory geometry uses selected host platform: {selected_host_key}.")
    if decay_payload is not None and decay_payload["solar"]:
        execution_model = str(decay_payload.get("execution_model") or "impulsive_burn")
        if execution_model == "continuous_low_thrust_spiral":
            notes.append(
                "Decay panel uses continuous low-thrust spiral propagation for electric propulsion systems "
                "with solar and Cd uncertainty overlays."
            )
        else:
            notes.append(
                "Natural-decay uncertainty panel uses altitude-vs-time traces across solar activity "
                "and Cd variation; decay start altitude is derived from host cubesat theoretical deorbit capability."
            )
    return PlotPayload(
        plot_id="mission.trajectory_story",
        concept=concept,
        mode=mode,
        figure=_to_plotly_json(fig),
        notes=notes,
    )


def build_reentry_dispersion_plot(
    outputs_dir: Path,
    concept: str,
    mode: str = "distribution",
    groundtrack_override: dict[str, Any] | None = None,
    dispersion_values: dict[str, Any] | None = None,
) -> PlotPayload:
    groundtrack_path = outputs_dir / "groundtrack.json"
    if groundtrack_override is None and not groundtrack_path.exists():
        raise FileNotFoundError(str(groundtrack_path))

    if groundtrack_override is not None:
        groundtrack = groundtrack_override
    else:
        gt = json.loads(groundtrack_path.read_text())
        if concept not in gt:
            raise KeyError(f"groundtrack concept not found: {concept}")
        groundtrack = gt[concept]

    eip_lat = float(groundtrack.get("eip_lat_deg", 30.0))
    eip_lon = float(groundtrack.get("eip_lon_deg", -165.0))
    recovery_lat = float(groundtrack.get("recovery_lat_deg", eip_lat))
    recovery_lon = float(groundtrack.get("recovery_lon_deg", eip_lon))

    north_offsets_m_np: np.ndarray | None = None
    east_offsets_m_np: np.ndarray | None = None
    color_series: np.ndarray | None = None
    north_offsets_m_np, east_offsets_m_np = _offset_arrays_from_dispersion(dispersion_values)
    if north_offsets_m_np is not None and east_offsets_m_np is not None:
        if isinstance(dispersion_values.get("peak_heating_rate_W_m2"), list) and len(
            dispersion_values.get("peak_heating_rate_W_m2") or []
        ) == len(north_offsets_m_np):
            color_series = (
                np.asarray(
                    dispersion_values.get("peak_heating_rate_W_m2") or [],
                    dtype=float,
                )
                / 1e6
            )
    else:
        raise ValueError("no dispersion offsets available for plot")

    if north_offsets_m_np is None or east_offsets_m_np is None or len(north_offsets_m_np) == 0:
        raise ValueError("no dispersion offsets available for plot")
    if color_series is None or len(color_series) != len(north_offsets_m_np):
        color_series = np.zeros(len(north_offsets_m_np), dtype=float)

    lats = recovery_lat + north_offsets_m_np / 111_320.0
    lon_scale = 111_320.0 * max(math.cos(math.radians(recovery_lat)), 1e-6)
    lons = recovery_lon + east_offsets_m_np / lon_scale

    fig = go.Figure()
    arc = groundtrack.get("arc") or []
    if arc:
        fig.add_trace(
            go.Scattergeo(
                lat=[float(point.get("lat_deg", 0.0)) for point in arc],
                lon=[float(point.get("lon_deg", 0.0)) for point in arc],
                mode="lines",
                name="Nominal ground track",
                line=dict(color="#3B82F6", width=1.4),
                hoverinfo="skip",
            )
        )

    zone_boundary = groundtrack.get("zone_boundary") or []
    if isinstance(zone_boundary, list) and len(zone_boundary) >= 3:
        zone_lats = [float(point["lat_deg"]) for point in zone_boundary]
        zone_lons = [float(point["lon_deg"]) for point in zone_boundary]
        zone_lats.append(zone_lats[0])
        zone_lons.append(zone_lons[0])
        fig.add_trace(
            go.Scattergeo(
                lat=zone_lats,
                lon=zone_lons,
                mode="lines",
                fill="toself",
                fillcolor="rgba(16, 185, 129, 0.10)",
                line=dict(color="#10B981", width=2),
                name=str(groundtrack.get("zone_label") or "Recovery zone boundary"),
                hovertemplate="Declared maritime recovery boundary<extra></extra>",
            )
        )

    if mode in {"distribution", "sensitivity"}:
        fig.add_trace(
            go.Scattergeo(
                lat=lats.tolist(),
                lon=lons.tolist(),
                mode="markers",
                name="MC touchdown dispersion",
                marker=dict(
                    size=6,
                    color=color_series.tolist(),
                    colorscale="Turbo",
                    opacity=0.68,
                    colorbar=dict(title="Peak heat flux (MW/m²)", thickness=12, len=0.5),
                ),
                hovertemplate=(
                    "Lat=%{lat:.2f}°<br>Lon=%{lon:.2f}°<br>q_peak=%{marker.color:.2f} MW/m²<extra>MC</extra>"
                ),
            )
        )

    for n_sigma, color in ((1.0, "#16A34A"), (2.0, "#D97706"), (3.0, "#DC2626")):
        if mode == "nom":
            continue
        if mode == "range" and n_sigma > 2.0:
            continue
        elats, elons = _ellipse_from_covariance(
            center_lat=recovery_lat,
            center_lon=recovery_lon,
            north_offsets_m=north_offsets_m_np,
            east_offsets_m=east_offsets_m_np,
            n_sigma=n_sigma,
        )
        fig.add_trace(
            go.Scattergeo(
                lat=elats,
                lon=elons,
                mode="lines",
                line=dict(color=color, width=1.8),
                name=f"{int(n_sigma)}σ dispersion ellipse",
                hoverinfo="skip",
            )
        )

    fig.add_trace(
        go.Scattergeo(
            lat=[eip_lat],
            lon=[eip_lon],
            mode="markers",
            name="EIP",
            marker=dict(symbol="diamond", size=12, color="#F97316", line=dict(color="white", width=1.2)),
            hovertemplate=f"EIP<br>{eip_lat:.2f}°, {eip_lon:.2f}°<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scattergeo(
            lat=[recovery_lat],
            lon=[recovery_lon],
            mode="markers",
            name="Nominal splashdown",
            marker=dict(symbol="circle", size=12, color="#10B981", line=dict(color="white", width=1.2)),
            hovertemplate=(f"Nominal splashdown<br>{recovery_lat:.2f}°, {recovery_lon:.2f}°<extra></extra>"),
        )
    )

    fig.update_layout(
        height=520,
        margin=dict(t=20, b=10, l=10, r=10),
        legend=dict(x=1.01, y=1.0, xanchor="left", font=dict(size=10)),
        geo=dict(
            projection_type="natural earth",
            center=dict(lat=recovery_lat, lon=recovery_lon),
            lataxis_range=[max(recovery_lat - 20, -85), min(recovery_lat + 20, 85)],
            lonaxis_range=[recovery_lon - 30, recovery_lon + 30],
            showland=True,
            landcolor="#F3F4F6",
            showocean=True,
            oceancolor="#DBEAFE",
            showcountries=True,
            countrycolor="#D1D5DB",
            showcoastlines=True,
            coastlinecolor="#9CA3AF",
            showframe=False,
            bgcolor="white",
        ),
    )

    return PlotPayload(
        plot_id="safety.reentry_dispersion",
        concept=concept,
        mode=mode,
        figure=_to_plotly_json(fig),
        notes=[
            "Adapted from Dash Safety Case re-entry visualisation path.",
            "Scatter uses result-store reentry-dispersion offsets.",
        ],
    )


def build_insertion_acceptance_plot(*, acceptance_values: dict[str, Any], concept: str) -> PlotPayload:
    """Render the server-derived Q1 P3 reachability grid without client-side maths."""
    envelope = acceptance_values.get("launch_envelope")
    cells = acceptance_values.get("cells")
    if not isinstance(envelope, dict) or not isinstance(cells, list) or len(cells) != 9:
        raise ValueError("insertion-acceptance evidence requires a launch envelope and nine cells")
    try:
        vehicle_name = str(envelope["vehicle_name"])
        recovery_site_id = str(acceptance_values["recovery_site_id"])
        reachable_cell_count = int(acceptance_values["reachable_cell_count"])
        whole_envelope_disqualified = bool(acceptance_values["whole_envelope_disqualified"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("insertion-acceptance evidence is missing its Q1 summary") from exc
    axis_order = ("minimum", "nominal", "maximum")
    ordered_cells: dict[tuple[str, str], dict[str, Any]] = {}
    for cell in cells:
        if not isinstance(cell, dict):
            raise ValueError("insertion-acceptance evidence contains a malformed cell")
        altitude_axis = cell.get("altitude_axis")
        inclination_axis = cell.get("inclination_axis")
        if altitude_axis not in axis_order or inclination_axis not in axis_order:
            raise ValueError("insertion-acceptance cell lacks a recognised axis label")
        ordered_cells[(altitude_axis, inclination_axis)] = cell
    if len(ordered_cells) != 9:
        raise ValueError("insertion-acceptance evidence must have one cell per labelled grid point")
    x_labels = [
        f"{axis[:3]} · {float(ordered_cells[(axis_order[1], axis)]['inclination_deg']):.1f}°"
        for axis in axis_order
    ]
    y_labels = [
        f"{axis[:3]} · {float(ordered_cells[(axis, axis_order[1])]['altitude_km']):.0f} km"
        for axis in reversed(axis_order)
    ]
    z_values: list[list[int]] = []
    text_values: list[list[str]] = []
    for altitude_axis in reversed(axis_order):
        row: list[int] = []
        text_row: list[str] = []
        for inclination_axis in axis_order:
            cell = ordered_cells[(altitude_axis, inclination_axis)]
            reachable = int(cell["reachable_opportunity_count"])
            shade = 2 if reachable >= 20 else 1 if reachable else 0
            row.append(shade)
            text_row.append(f"{reachable}<br>P3 opportunities")
        z_values.append(row)
        text_values.append(text_row)
    fig = go.Figure(
        data=go.Heatmap(
            x=x_labels,
            y=y_labels,
            z=z_values,
            text=text_values,
            texttemplate="%{text}",
            textfont={"color": "#111827"},
            hovertemplate="%{y}<br>%{x}<br>%{text}<extra></extra>",
            colorscale=[
                [0.0, "#E5E7EB"],
                [0.49, "#E5E7EB"],
                [0.5, "#FDE68A"],
                [0.74, "#FDE68A"],
                [0.75, "#86EFAC"],
                [1.0, "#86EFAC"],
            ],
            zmin=0,
            zmax=2,
            showscale=False,
        )
    )
    fig.update_layout(
        title="Insertion acceptance · P3 sampled opportunities",
        xaxis_title="Inclination (product min / nominal / max)",
        yaxis_title="Altitude (product min / nominal / max)",
        margin={"l": 100, "r": 30, "t": 55, "b": 80},
        paper_bgcolor="white",
        plot_bgcolor="white",
    )
    state = "disqualified" if whole_envelope_disqualified else "has sampled P3 access"
    return PlotPayload(
        plot_id="mission.insertion_acceptance",
        concept=concept,
        mode="architecture_envelope_screening",
        figure=_to_plotly_json(fig),
        notes=[
            f"{vehicle_name} · {recovery_site_id}: {reachable_cell_count} of 9 grid points {state}.",
            "Green: ≥20 P3 opportunities; amber: 1–19; grey: none (disqualified cell).",
            "NOT DERIVED · finer grid · future",
            "NOT DERIVED · time-tagged windows · RT-1/DC-001",
        ],
    )


def build_synthetic_targeting_campaign_plot(
    *,
    campaign_values: list[dict[str, Any]],
    selected_raan_deg: float,
) -> PlotPayload:
    """Render a selected phasing slice as site/product acceptance-grid small multiples."""
    if not campaign_values:
        raise ValueError("synthetic targeting campaign has no cells for the selected RAAN")
    outcome_style = {
        "inside_preliminary_polygon": ("Nominal hit", "#15803D"),
        "within_200_km_screening_gate": ("≤200 km screening", "#D97706"),
        "target_miss": ("Target miss", "#DC2626"),
        "no_p3_opportunity": ("No P3 opportunity", "#6B7280"),
        "no_touchdown_solution": ("No touchdown solution", "#7C3AED"),
    }
    panel_keys = sorted({(str(cell["recovery_site_id"]), str(cell["vehicle_name"])) for cell in campaign_values})
    if len(panel_keys) > 8:
        raise ValueError("synthetic targeting campaign supports at most eight site/product panels")
    figure = make_subplots(
        rows=2,
        cols=4,
        subplot_titles=[f"{site_id} · {vehicle_name}" for site_id, vehicle_name in panel_keys],
        horizontal_spacing=0.07,
        vertical_spacing=0.18,
    )
    by_panel: dict[tuple[str, str], list[dict[str, Any]]] = {key: [] for key in panel_keys}
    for cell in campaign_values:
        by_panel[(str(cell["recovery_site_id"]), str(cell["vehicle_name"]))].append(cell)
    seen_outcomes: set[str] = set()
    for index, key in enumerate(panel_keys):
        row, col = divmod(index, 4)
        for outcome, (label, color) in outcome_style.items():
            cells = [cell for cell in by_panel[key] if cell.get("outcome") == outcome]
            if not cells:
                continue
            show_legend = outcome not in seen_outcomes
            seen_outcomes.add(outcome)
            figure.add_trace(
                go.Scatter(
                    x=[float(cell["inclination_deg"]) for cell in cells],
                    y=[float(cell["altitude_km"]) for cell in cells],
                    mode="markers",
                    name=label,
                    legendgroup=outcome,
                    showlegend=show_legend,
                    marker=dict(color=color, size=11, line=dict(color="#FFFFFF", width=1)),
                    customdata=[
                        [
                            str(cell["altitude_axis"]),
                            str(cell["inclination_axis"]),
                            float(cell["touchdown_target_miss_m"]) / 1000.0
                            if cell.get("touchdown_target_miss_m") is not None
                            else None,
                        ]
                        for cell in cells
                    ],
                    hovertemplate=(
                        "Altitude=%{y:.0f} km<br>Inclination=%{x:.1f}°"
                        "<br>Altitude axis=%{customdata[0]}<br>Inclination axis=%{customdata[1]}"
                        "<br>Touchdown miss=%{customdata[2]:.1f} km<extra></extra>"
                    ),
                ),
                row=row + 1,
                col=col + 1,
            )
        figure.update_xaxes(title_text="Inclination (°)", row=row + 1, col=col + 1, gridcolor="#E5E7EB")
        figure.update_yaxes(title_text="Altitude (km)", row=row + 1, col=col + 1, gridcolor="#E5E7EB")
    figure.update_layout(
        title=f"Synthetic acceptance grid · RAAN {selected_raan_deg:.0f}°",
        height=660,
        margin=dict(l=55, r=25, t=80, b=45),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
    )
    return PlotPayload(
        plot_id="mission.synthetic_targeting_campaign",
        concept="synthetic_test",
        mode="campaign_screening",
        figure=_to_plotly_json(figure),
        notes=[
            "Selected synthetic RAAN phase only; each panel is one preliminary site and catalogue product.",
            "Colours encode the stored campaign outcome. Nominal hits have no dispersion model "
            "and are not a containment rate.",
            "Synthetic phasing is not a provider launch opportunity.",
        ],
    )


def _ellipse_offsets_from_covariance(
    *,
    north_offsets_m: _FloatArray,
    east_offsets_m: _FloatArray,
    n_sigma: float,
    n_pts: int = 72,
) -> tuple[_FloatArray, _FloatArray]:
    """Covariance ellipse as east/north offsets in metres, centred on the origin.

    Extracted so a metric-space plot and a geographic one share one derivation of
    the ellipse rather than two copies of the eigen-decomposition.
    """
    samples = np.vstack([east_offsets_m, north_offsets_m])
    covariance = np.cov(samples)
    eigenvalues, eigenvectors = np.linalg.eigh(covariance)
    order = np.argsort(eigenvalues)[::-1]
    eigenvalues = eigenvalues[order]
    eigenvectors = eigenvectors[:, order]

    theta = np.linspace(0.0, 2.0 * np.pi, n_pts + 1)
    unit_circle = np.vstack([np.cos(theta), np.sin(theta)])
    scale = n_sigma * np.sqrt(np.clip(eigenvalues, a_min=0.0, a_max=None))
    ellipse_xy_m = eigenvectors @ np.diag(scale) @ unit_circle
    return ellipse_xy_m[0], ellipse_xy_m[1]


def _ellipse_from_covariance(
    *,
    center_lat: float,
    center_lon: float,
    north_offsets_m: np.ndarray,
    east_offsets_m: np.ndarray,
    n_sigma: float,
    n_pts: int = 72,
) -> tuple[list[float], list[float]]:
    east_m, north_m = _ellipse_offsets_from_covariance(
        north_offsets_m=north_offsets_m,
        east_offsets_m=east_offsets_m,
        n_sigma=n_sigma,
        n_pts=n_pts,
    )
    lon_scale = 111_320.0 * max(math.cos(math.radians(center_lat)), 1e-6)
    lons = center_lon + east_m / lon_scale
    lats = center_lat + north_m / 111_320.0
    return lats.tolist(), lons.tolist()


def _to_plotly_json(fig: go.Figure) -> dict[str, Any]:
    return json.loads(json.dumps(fig.to_plotly_json(), cls=PlotlyJSONEncoder))


def _norm(value: str) -> str:
    return "".join(ch.lower() for ch in value if ch.isalnum())


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
