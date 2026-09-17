"""Pure P5 parachute descent, wind-drift and recovery-containment screening."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from schema.oed import (
    GeographicDescentPopulation,
    GeographicDescentRequest,
    GeographicDescentSample,
    GeographicEntrySample,
    GeographicEntryTracePoint,
    GeographicVertex,
    RecoveryAreaModel,
    RecoveryLinkedEipEnvelope,
)

_G0_M_S2 = 9.80665
_EARTH_RADIUS_M = 6_378_137.0
_SPEED_OF_SOUND_M_S = 343.0
_LIMITATIONS = (
    "Architecture-envelope screening only; no range authorisation or landing probability is represented.",
    "Deployment is selected from the stored P4 public trace; P6 must retain a coupled "
    "event state for promoted fidelity.",
    "Flat terrain is a declared screening interface, not terrain/obstacle clearance evidence.",
    "A recovery-linked EIP envelope is emitted only from supplied recovery geometry and "
    "declared reverse approach inputs; it is not P3's EIP box.",
)


@dataclass(frozen=True)
class RecoveryGeometryScreen:
    """Conservative geometry-only landing/heading requirement inputs.

    This is not a dispersed trajectory result or recovery authorisation. It
    preserves a declared fraction of the target's nearest geometry clearance.
    """

    target_clearance_m: float
    retained_clearance_m: float
    heading_lower_deg: float
    heading_upper_deg: float


def propagate_geographic_descent(request: GeographicDescentRequest) -> GeographicDescentPopulation:
    """Propagate every P4 lineage through a simple canopy descent and classify it."""
    samples = tuple(_propagate_sample(sample, request) for sample in request.entry_population.samples)
    representative = next(
        (
            sample.lineage_id
            for sample in samples
            if sample.outcome
            in {"touchdown_inside_permitted_area", "touchdown_outside_permitted_area", "recovery_geometry_open"}
        ),
        samples[0].lineage_id if samples else None,
    )
    return GeographicDescentPopulation(
        body_id=request.body_id,
        model_version="oed-p5-parachute-descent-v1",
        samples=samples,
        attempted_sample_count=len(samples),
        touchdown_inside_permitted_area_count=sum(
            sample.outcome == "touchdown_inside_permitted_area" for sample in samples
        ),
        touchdown_outside_permitted_area_count=sum(
            sample.outcome == "touchdown_outside_permitted_area" for sample in samples
        ),
        recovery_geometry_open_count=sum(sample.outcome == "recovery_geometry_open" for sample in samples),
        deployment_envelope_missed_count=sum(sample.outcome == "deployment_envelope_missed" for sample in samples),
        entry_terminal_non_surface_count=sum(sample.outcome == "entry_terminal_non_surface" for sample in samples),
        solver_failure_count=sum(sample.outcome == "solver_failure" for sample in samples),
        descent_system=request.descent_system,
        terrain=request.terrain,
        recovery_area=request.recovery_area,
        recovery_linked_eip_envelope=derive_recovery_linked_eip_envelope(request.recovery_area),
        representative_lineage_id=representative,
        limitations=tuple(
            dict.fromkeys(
                (
                    *_LIMITATIONS,
                    *request.descent_system.limitations,
                    *request.terrain.limitations,
                    f"Wind state: {request.wind_mode}; {request.wind_source}.",
                    *request.wind_limitations,
                    *request.recovery_area.limitations,
                )
            )
        ),
    )


def _propagate_sample(
    entry_sample: GeographicEntrySample,
    request: GeographicDescentRequest,
) -> GeographicDescentSample:
    if entry_sample.outcome != "surface_intercept":
        return GeographicDescentSample(
            lineage_id=entry_sample.lineage_id,
            outcome="entry_terminal_non_surface",
        )
    deployment = next(
        (point for point in entry_sample.trace if _within_deployment_envelope(point, request)),
        None,
    )
    if deployment is None:
        return GeographicDescentSample(
            lineage_id=entry_sample.lineage_id,
            outcome="deployment_envelope_missed",
        )
    try:
        duration_s, touchdown_speed_m_s, north_m, east_m = _integrate_canopy_descent(
            altitude_m=deployment.altitude_m,
            initial_speed_m_s=deployment.speed_m_s,
            initial_fpa_deg=deployment.flight_path_angle_deg,
            request=request,
        )
    except (ArithmeticError, ValueError):
        return GeographicDescentSample(lineage_id=entry_sample.lineage_id, outcome="solver_failure")
    latitude, longitude = _offset_geographic(
        latitude_deg=deployment.latitude_deg,
        longitude_deg=deployment.longitude_deg,
        north_m=north_m,
        east_m=east_m,
    )
    inside_polygon, inside_exclusion = _touchdown_membership(latitude, longitude, request)
    outcome = _classify_touchdown(
        inside_polygon=inside_polygon,
        inside_exclusion=inside_exclusion,
        recovery_geometry_open=request.recovery_area.status == "open",
    )
    return GeographicDescentSample(
        lineage_id=entry_sample.lineage_id,
        outcome=outcome,
        deployment_time_s=deployment.time_s,
        deployment_latitude_deg=deployment.latitude_deg,
        deployment_longitude_deg=deployment.longitude_deg,
        deployment_altitude_m=deployment.altitude_m,
        deployment_mach=deployment.speed_m_s / _SPEED_OF_SOUND_M_S,
        deployment_dynamic_pressure_pa=deployment.dynamic_pressure_pa,
        deployment_vertical_rate_m_s=abs(
            deployment.speed_m_s * math.sin(math.radians(deployment.flight_path_angle_deg))
        ),
        touchdown_time_s=deployment.time_s + duration_s,
        touchdown_latitude_deg=latitude,
        touchdown_longitude_deg=longitude,
        touchdown_speed_m_s=touchdown_speed_m_s,
        wind_drift_north_m=north_m,
        wind_drift_east_m=east_m,
        touchdown_inside_permitted_polygon=inside_polygon,
        touchdown_inside_exclusion=inside_exclusion,
    )


def _within_deployment_envelope(
    point: GeographicEntryTracePoint,
    request: GeographicDescentRequest,
) -> bool:
    altitude = point.altitude_m
    mach = point.speed_m_s / _SPEED_OF_SOUND_M_S
    dynamic_pressure = point.dynamic_pressure_pa
    envelope = request.descent_system.deployment_envelope
    return (
        envelope.minimum_altitude_m <= altitude <= envelope.maximum_altitude_m
        and envelope.minimum_mach <= mach <= envelope.maximum_mach
        and envelope.minimum_dynamic_pressure_pa <= dynamic_pressure <= envelope.maximum_dynamic_pressure_pa
    )


def _integrate_canopy_descent(
    *,
    altitude_m: float,
    initial_speed_m_s: float,
    initial_fpa_deg: float,
    request: GeographicDescentRequest,
) -> tuple[float, float, float, float]:
    """Return duration, vertical touchdown speed and integrated north/east drift."""
    height_m = altitude_m - request.terrain.elevation_m
    if height_m <= 0.0:
        raise ValueError("deployment altitude must be above flat terrain")
    system = request.descent_system
    vertical_speed_m_s = max(0.1, -initial_speed_m_s * math.sin(math.radians(initial_fpa_deg)))
    elapsed_s = 0.0
    north_m = 0.0
    east_m = 0.0
    while height_m > 0.0 and elapsed_s < system.maximum_duration_s:
        dt = min(system.integration_step_s, system.maximum_duration_s - elapsed_s)
        next_speed, descent_m = _canopy_step(vertical_speed_m_s, height_m, elapsed_s, dt, request)
        actual_dt = dt if descent_m <= height_m else dt * height_m / max(descent_m, 1e-12)
        if actual_dt != dt:
            next_speed, descent_m = _canopy_step(vertical_speed_m_s, height_m, elapsed_s, actual_dt, request)
        mean_height = max(0.0, height_m - 0.5 * min(descent_m, height_m))
        wind_north, wind_east = _wind_at_altitude(mean_height + request.terrain.elevation_m, request)
        north_m += wind_north * actual_dt
        east_m += wind_east * actual_dt
        height_m = max(0.0, height_m - descent_m)
        elapsed_s += actual_dt
        vertical_speed_m_s = next_speed
    if height_m > 1e-6:
        raise ArithmeticError("canopy descent did not reach terrain before duration limit")
    return elapsed_s, vertical_speed_m_s, north_m, east_m


def _canopy_step(
    vertical_speed_m_s: float, height_m: float, elapsed_s: float, dt: float, request: GeographicDescentRequest
) -> tuple[float, float]:
    system = request.descent_system
    cda_m2 = system.canopy_cda_m2 * min(1.0, (elapsed_s + dt) / max(system.canopy_rise_time_s, dt))
    density = _density_kg_m3(height_m + request.terrain.elevation_m, request)
    drag_factor = 0.5 * density * cda_m2 / system.mass_kg
    next_speed = (vertical_speed_m_s + _G0_M_S2 * dt) / (1.0 + drag_factor * vertical_speed_m_s * dt)
    return next_speed, 0.5 * (vertical_speed_m_s + next_speed) * dt


def _density_kg_m3(altitude_m: float, request: GeographicDescentRequest) -> float:
    environment = request.environment
    return (
        environment.sea_level_density_kg_m3
        * environment.density_scale
        * math.exp(-max(altitude_m, 0.0) / environment.density_scale_height_m)
    )


def _wind_at_altitude(altitude_m: float, request: GeographicDescentRequest) -> tuple[float, float]:
    for layer in request.wind_layers:
        if layer.minimum_altitude_m <= altitude_m <= layer.maximum_altitude_m:
            return layer.north_m_s, layer.east_m_s
    raise ValueError("wind layers do not cover the propagated descent altitude")


def _classify_touchdown(
    *,
    inside_polygon: bool,
    inside_exclusion: bool,
    recovery_geometry_open: bool,
) -> Literal[
    "touchdown_inside_permitted_area",
    "touchdown_outside_permitted_area",
    "recovery_geometry_open",
]:
    if recovery_geometry_open:
        return "recovery_geometry_open"
    if not inside_polygon:
        return "touchdown_outside_permitted_area"
    if inside_exclusion:
        return "touchdown_outside_permitted_area"
    return "touchdown_inside_permitted_area"


def _touchdown_membership(
    latitude_deg: float,
    longitude_deg: float,
    request: GeographicDescentRequest,
) -> tuple[bool, bool]:
    """Return the two independent recovery-geometry predicates for a touchdown."""
    area = request.recovery_area
    if area.status == "open":
        return False, False
    return (
        _point_in_polygon(latitude_deg, longitude_deg, area.permitted_polygon),
        any(_point_in_polygon(latitude_deg, longitude_deg, polygon) for polygon in area.exclusion_polygons),
    )


def _point_in_polygon(
    latitude_deg: float,
    longitude_deg: float,
    polygon: tuple[GeographicVertex, ...],
) -> bool:
    """Dateline-safe ray casting around the tested longitude."""
    x = 0.0
    y = latitude_deg
    vertices = [(_relative_longitude(vertex.longitude_deg, longitude_deg), vertex.latitude_deg) for vertex in polygon]
    inside = False
    for (x1, y1), (x2, y2) in zip(vertices, [*vertices[1:], vertices[0]], strict=True):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def derive_recovery_linked_eip_envelope(area: RecoveryAreaModel) -> RecoveryLinkedEipEnvelope:
    """Derive every declared reverse-projection boundary case from recovery geometry.

    This is a geographic requirement screen, not an entry trajectory, landing
    probability, or a substitute for the later dispersed Q2 population.
    """
    if area.status == "open":
        return RecoveryLinkedEipEnvelope(
            status="blocked_recovery_geometry_open",
            source_recovery_area_id=area.area_id,
            limitations=("Recovery geometry is OPEN; no EIP envelope can be derived.",),
        )
    if (
        area.eip_back_propagation_distance_min_m is None
        or area.eip_back_propagation_distance_max_m is None
        or area.eip_approach_heading_deg is None
    ):
        raise ValueError("non-open recovery geometry lacks reverse-projection inputs")
    reverse_heading = (area.eip_approach_heading_deg + 180.0) % 360.0
    return RecoveryLinkedEipEnvelope(
        status="derived",
        source_recovery_area_id=area.area_id,
        vertices=tuple(
            GeographicVertex(latitude_deg=latitude, longitude_deg=longitude)
            for vertex in area.permitted_polygon
            for latitude, longitude in (
                _destination(vertex.latitude_deg, vertex.longitude_deg, reverse_heading, distance_m)
                for distance_m in (area.eip_back_propagation_distance_min_m, area.eip_back_propagation_distance_max_m)
            )
        ),
        limitations=(
            "Geographic reverse-projection uses declared approach heading and distance range; "
            "P6 must derive a state-space EIP envelope from coupled trajectories.",
        ),
    )


def derive_recovery_geometry_screen(
    area: RecoveryAreaModel,
    *,
    retained_clearance_fraction: float,
) -> RecoveryGeometryScreen:
    """Derive a conservative circular landing allowance and heading bound.

    The heading half-width is ``atan(retained_clearance / longest_range)``.
    It is an Earth-fixed ground-track screen based solely on declared geometry,
    not a prediction of vehicle heading accuracy or an entry corridor closure.
    """

    if area.status == "open":
        raise ValueError("open recovery geometry cannot derive a landing or heading requirement")
    if not 0.0 < retained_clearance_fraction <= 1.0:
        raise ValueError("retained clearance fraction must be in (0, 1]")
    assert area.target is not None
    assert area.eip_back_propagation_distance_max_m is not None
    assert area.eip_approach_heading_deg is not None
    clearance_m = min(
        _distance_to_polygon_boundary_m(
            latitude_deg=area.target.latitude_deg,
            longitude_deg=area.target.longitude_deg,
            polygon=polygon,
        )
        for polygon in (area.permitted_polygon, *area.exclusion_polygons)
    )
    retained_clearance_m = clearance_m * retained_clearance_fraction
    half_width_deg = math.degrees(math.atan2(retained_clearance_m, area.eip_back_propagation_distance_max_m))
    return RecoveryGeometryScreen(
        target_clearance_m=clearance_m,
        retained_clearance_m=retained_clearance_m,
        heading_lower_deg=_normalise_heading(area.eip_approach_heading_deg - half_width_deg),
        heading_upper_deg=_normalise_heading(area.eip_approach_heading_deg + half_width_deg),
    )


def _offset_geographic(
    *, latitude_deg: float, longitude_deg: float, north_m: float, east_m: float
) -> tuple[float, float]:
    latitude = math.radians(latitude_deg) + north_m / _EARTH_RADIUS_M
    longitude = math.radians(longitude_deg) + east_m / (_EARTH_RADIUS_M * max(math.cos(latitude), 1e-12))
    return math.degrees(latitude), _normalise_longitude(math.degrees(longitude))


def _destination(
    latitude_deg: float, longitude_deg: float, bearing_deg: float, distance_m: float
) -> tuple[float, float]:
    latitude = math.radians(latitude_deg)
    longitude = math.radians(longitude_deg)
    bearing = math.radians(bearing_deg)
    angular_distance = distance_m / _EARTH_RADIUS_M
    end_latitude = math.asin(
        math.sin(latitude) * math.cos(angular_distance)
        + math.cos(latitude) * math.sin(angular_distance) * math.cos(bearing)
    )
    end_longitude = longitude + math.atan2(
        math.sin(bearing) * math.sin(angular_distance) * math.cos(latitude),
        math.cos(angular_distance) - math.sin(latitude) * math.sin(end_latitude),
    )
    return math.degrees(end_latitude), _normalise_longitude(math.degrees(end_longitude))


def _relative_longitude(longitude_deg: float, origin_deg: float) -> float:
    return (longitude_deg - origin_deg + 180.0) % 360.0 - 180.0


def _distance_to_polygon_boundary_m(
    *,
    latitude_deg: float,
    longitude_deg: float,
    polygon: tuple[GeographicVertex, ...],
) -> float:
    latitude_scale_m = math.pi * _EARTH_RADIUS_M / 180.0
    longitude_scale_m = latitude_scale_m * math.cos(math.radians(latitude_deg))
    vertices = [
        (
            _relative_longitude(vertex.longitude_deg, longitude_deg) * longitude_scale_m,
            (vertex.latitude_deg - latitude_deg) * latitude_scale_m,
        )
        for vertex in polygon
    ]
    return min(
        _distance_to_line_segment_m(0.0, 0.0, start[0], start[1], end[0], end[1])
        for start, end in zip(vertices, [*vertices[1:], vertices[0]], strict=True)
    )


def _distance_to_line_segment_m(
    point_x: float,
    point_y: float,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
) -> float:
    segment_x = end_x - start_x
    segment_y = end_y - start_y
    segment_norm_sq = segment_x**2 + segment_y**2
    if segment_norm_sq == 0.0:
        return math.hypot(point_x - start_x, point_y - start_y)
    projection = max(
        0.0,
        min(1.0, ((point_x - start_x) * segment_x + (point_y - start_y) * segment_y) / segment_norm_sq),
    )
    return math.hypot(point_x - (start_x + projection * segment_x), point_y - (start_y + projection * segment_y))


def _normalise_heading(heading_deg: float) -> float:
    return heading_deg % 360.0


def _normalise_longitude(longitude_deg: float) -> float:
    return (longitude_deg + 180.0) % 360.0 - 180.0
