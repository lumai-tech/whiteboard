"""Pure P4 geographic, passive zero-lift atmospheric-entry propagation."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

import numpy as np
import numpy.typing as npt
from scipy.integrate import solve_ivp

from analyses.astrodynamics.oed_access import greenwich_mean_sidereal_time_deg
from schema.oed import (
    CartesianState,
    EnvironmentModel,
    GeographicEntryPopulation,
    GeographicEntryRequest,
    GeographicEntrySample,
    GeographicEntryTracePoint,
)

# NumPy 1.x/2.x compat: np.trapezoid was added in 2.0 and np.trapz deprecated there.
_trapezoid = getattr(np, "trapezoid", np.trapz)

_G0_M_S2 = 9.80665
_SUTTON_GRAVES_SI = 1.7415e-4
_MAX_PUBLIC_TRACE_POINTS = 240

_LIMITATIONS = (
    "Architecture-envelope screening only; no provider state or flight probability is represented.",
    "Passive zero-lift 3-DoF point-mass entry is not 6-DoF stability or guidance qualification.",
    "Earth-fixed propagation uses WGS-84 coordinates, GMST(1982) UTC≈UT1 and a rigidly rotating atmosphere.",
    "The declared exponential atmosphere is a screening model: versus US Standard 1976 it is "
    "approximately within 25% from 20–80 km, over-predicts density by about 2.3× at 100 km and "
    "3.6× at 120 km, and under-predicts by about 25% at 10 km. Near peak loads this implies "
    "approximately 12% heating-rate and 25% deceleration sensitivity before P5/P6 uncertainty.",
    "Surface intercept ends the atmospheric propagation and is not a parachute, touchdown or containment result.",
    "The P3 corridor is an EIP-location screen, not a landing polygon; P5 must derive its EIP "
    "envelope by back-propagating from the permitted recovery geometry.",
    "Downrange/crossrange use a spherical great-circle conversion at the WGS-84 semi-major axis; "
    "this differs from an ellipsoidal geodesic by up to about 0.3% (about 8 km over 2900 km).",
    "Longitudinal integrate_3dof parity is validated with Earth rotation disabled; the active result is geographic.",
)


@dataclass(frozen=True)
class LosslessAerothermalTrace:
    """One full solver-grid heat history, separate from the P4 plotting trace."""

    lineage_id: str
    time_s: tuple[float, ...]
    heating_rate_w_m2: tuple[float, ...]
    altitude_m: tuple[float, ...]
    speed_m_s: tuple[float, ...]
    density_kg_m3: tuple[float, ...]


@dataclass(frozen=True)
class GeographicEntryPopulationWithHistories:
    """P4 population plus full, undecimated histories for thermally valid paths."""

    population: GeographicEntryPopulation
    lossless_histories: tuple[LosslessAerothermalTrace, ...]


@dataclass(frozen=True)
class GeographicInterfaceState:
    """Earth-fixed interface state used consistently by P4 and the T5 adapter."""

    latitude_deg: float
    longitude_deg: float
    altitude_m: float
    speed_m_s: float
    flight_path_angle_deg: float
    heading_deg: float


def j2000_to_earth_fixed(
    state: CartesianState,
    environment: EnvironmentModel,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Transform J2000 position and velocity to the declared rotating frame."""
    if state.reference_frame != "J2000":
        raise ValueError("geographic entry requires a J2000 EIP state")
    theta = math.radians(greenwich_mean_sidereal_time_deg(state.epoch_utc))
    position = _rotate_z(state.position_m, -theta)
    inertial_velocity = _rotate_z(state.velocity_m_s, -theta)
    atmosphere_velocity = _cross((0.0, 0.0, environment.earth_rotation_rate_rad_s), position)
    velocity = _subtract(inertial_velocity, atmosphere_velocity)
    return position, velocity


def describe_geographic_interface(state: CartesianState, environment: EnvironmentModel) -> GeographicInterfaceState:
    """Describe a J2000 EIP in the same rotating-Earth convention as P4 propagation."""
    position, velocity = j2000_to_earth_fixed(state, environment)
    latitude_deg, longitude_deg, altitude_m = _geodetic(position, environment)
    return GeographicInterfaceState(
        latitude_deg=latitude_deg,
        longitude_deg=longitude_deg,
        altitude_m=altitude_m,
        speed_m_s=_norm(velocity),
        flight_path_angle_deg=_flight_path_angle_deg(position, velocity),
        heading_deg=math.degrees(_heading_rad(velocity, latitude_deg, longitude_deg)) % 360.0,
    )


def with_geographic_interface_flight_path_angle(
    state: CartesianState,
    environment: EnvironmentModel,
    flight_path_angle_deg: float,
) -> CartesianState:
    """Return the same interface position, speed and heading at a new FPA.

    The adjustment is made in the rotating-atmosphere frame used by the entry
    propagator and transformed back to J2000. It is a controlled sensitivity
    transformation, not an orbital manoeuvre or navigation-error model.
    """

    if not -90.0 < flight_path_angle_deg < 0.0:
        raise ValueError("entry flight-path-angle sensitivity requires a descending angle in (-90, 0) deg")
    position, velocity = j2000_to_earth_fixed(state, environment)
    radial = _scale(position, 1.0 / _norm(position))
    radial_speed = _dot(velocity, radial)
    horizontal_velocity = _subtract(velocity, _scale(radial, radial_speed))
    horizontal_speed = _norm(horizontal_velocity)
    if horizontal_speed <= 1e-12:
        raise ValueError("entry flight-path-angle sensitivity requires a resolvable horizontal direction")
    horizontal = _scale(horizontal_velocity, 1.0 / horizontal_speed)
    speed = _norm(velocity)
    angle = math.radians(flight_path_angle_deg)
    adjusted_relative_velocity = _add(
        _scale(radial, speed * math.sin(angle)),
        _scale(horizontal, speed * math.cos(angle)),
    )
    atmosphere_velocity = _cross((0.0, 0.0, environment.earth_rotation_rate_rad_s), position)
    adjusted_rotating_inertial_velocity = _add(adjusted_relative_velocity, atmosphere_velocity)
    theta = math.radians(greenwich_mean_sidereal_time_deg(state.epoch_utc))
    return CartesianState(
        epoch_utc=state.epoch_utc,
        reference_frame=state.reference_frame,
        position_m=state.position_m,
        velocity_m_s=_rotate_z(adjusted_rotating_inertial_velocity, theta),
    )


def propagate_geographic_entry(request: GeographicEntryRequest) -> GeographicEntryPopulation:
    """Propagate and account for every declared EIP lineage in one P4 population."""
    return propagate_geographic_entry_with_lossless_histories(request).population


def propagate_geographic_entry_with_lossless_histories(
    request: GeographicEntryRequest,
) -> GeographicEntryPopulationWithHistories:
    """Propagate P4 and retain full solver-grid thermal histories without decimation."""
    completed = tuple(
        _propagate_case_with_history(lineage_id=case.lineage_id, state=case.eip_state, request=request)
        for case in request.cases
    )
    samples = tuple(sample for sample, _history in completed)
    representative = next(
        (sample.lineage_id for sample in samples if sample.outcome == "surface_intercept"),
        samples[0].lineage_id if samples else None,
    )
    population = GeographicEntryPopulation(
        body_id=request.body_id,
        model_version="oed-p4-geographic-entry-v2",
        samples=samples,
        attempted_sample_count=len(samples),
        surface_intercept_count=sum(sample.outcome == "surface_intercept" for sample in samples),
        skip_out_count=sum(sample.outcome == "skip_out" for sample in samples),
        duration_limit_exceeded_count=sum(sample.outcome == "duration_limit_exceeded" for sample in samples),
        stability_rejection_count=sum(sample.outcome == "stability_outside_envelope" for sample in samples),
        solver_failure_count=sum(sample.outcome == "solver_failure" for sample in samples),
        vehicle=request.vehicle,
        environment=request.environment,
        representative_lineage_id=representative,
        limitations=tuple(
            dict.fromkeys((*_LIMITATIONS, *request.vehicle.limitations, *request.environment.limitations))
        ),
    )
    return GeographicEntryPopulationWithHistories(
        population=population,
        lossless_histories=tuple(history for _sample, history in completed if history is not None),
    )


def _propagate_case_with_history(
    *,
    lineage_id: str,
    state: CartesianState,
    request: GeographicEntryRequest,
) -> tuple[GeographicEntrySample, LosslessAerothermalTrace | None]:
    environment = request.environment
    vehicle = request.vehicle
    position, velocity = j2000_to_earth_fixed(state, environment)
    initial_speed = _norm(velocity)
    initial_fpa = _flight_path_angle_deg(position, velocity)
    stability = vehicle.stability_envelope
    stability_accepted = (
        stability.minimum_fpa_deg <= initial_fpa <= stability.maximum_fpa_deg
        and stability.minimum_speed_m_s <= initial_speed <= stability.maximum_speed_m_s
    )
    if not stability_accepted:
        return (
            GeographicEntrySample(
                lineage_id=lineage_id,
                eip_epoch_utc=state.epoch_utc,
                eip_reference_frame=state.reference_frame,
                outcome="stability_outside_envelope",
                stability_accepted=False,
                initial_fpa_deg=initial_fpa,
                initial_speed_m_s=initial_speed,
            ),
            None,
        )

    initial_latitude, initial_longitude, _ = _geodetic(position, environment)
    initial_heading = _heading_rad(velocity, initial_latitude, initial_longitude)
    area_m2 = math.pi * (vehicle.reference_diameter_m / 2.0) ** 2
    omega = (0.0, 0.0, environment.earth_rotation_rate_rad_s)

    def _rhs(_time_s: float, state_vector: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        position_vector = _vector3(state_vector[:3])
        velocity_vector = _vector3(state_vector[3:])
        radius = _norm(position_vector)
        _, _, altitude_m = _geodetic(position_vector, environment)
        density = _density_kg_m3(altitude_m, environment)
        speed = _norm(velocity_vector)
        gravity = _scale(
            position_vector,
            -environment.gravitational_parameter_m3_s2 / radius**3,
        )
        drag = _scale(
            velocity_vector,
            -0.5 * density * speed * vehicle.drag_coefficient * area_m2 / vehicle.mass_kg,
        )
        coriolis = _scale(_cross(omega, velocity_vector), -2.0)
        centrifugal = _scale(_cross(omega, _cross(omega, position_vector)), -1.0)
        acceleration = _add(_add(gravity, drag), _add(coriolis, centrifugal))
        return np.asarray((*velocity_vector, *acceleration), dtype=float)

    def _surface_intercept(_time_s: float, state_vector: npt.NDArray[np.float64]) -> float:
        position_vector = _vector3(state_vector[:3])
        return _geodetic(position_vector, environment)[2]

    _surface_intercept.terminal = True  # type: ignore[attr-defined]
    _surface_intercept.direction = -1  # type: ignore[attr-defined]
    solution = solve_ivp(
        _rhs,
        (0.0, environment.maximum_duration_s),
        np.asarray((*position, *velocity), dtype=float),
        method="DOP853",
        rtol=1e-7,
        atol=1e-9,
        events=[_surface_intercept],
        max_step=environment.integration_step_s,
    )
    hit_surface = bool(solution.t_events and len(solution.t_events[0]) > 0)
    outcome: Literal["surface_intercept", "skip_out", "duration_limit_exceeded", "solver_failure"] = (
        "surface_intercept" if hit_surface else "duration_limit_exceeded"
    )
    if not solution.success:
        outcome = "solver_failure"
    elif not hit_surface and _is_physical_skip_out(
        position=_vector3(np.asarray(solution.y[:3, -1], dtype=float)),
        velocity=_vector3(np.asarray(solution.y[3:, -1], dtype=float)),
        initial_altitude_m=_geodetic(position, environment)[2],
        environment=environment,
    ):
        outcome = "skip_out"

    full_trace = _build_trace(
        times=np.asarray(solution.t, dtype=float),
        states=np.asarray(solution.y, dtype=float),
        request=request,
        initial_latitude_deg=initial_latitude,
        initial_longitude_deg=initial_longitude,
        initial_heading_rad=initial_heading,
    )
    trace = _decimate_trace(full_trace)
    final = full_trace[-1]
    time_values = np.asarray([point.time_s for point in full_trace], dtype=float)
    heating_values = np.asarray([point.heating_rate_w_m2 for point in full_trace], dtype=float)
    time_to_subsonic = next(
        (point.time_s for point in full_trace if point.speed_m_s <= environment.subsonic_speed_m_s),
        None,
    )
    sample = GeographicEntrySample(
        lineage_id=lineage_id,
        eip_epoch_utc=state.epoch_utc,
        eip_reference_frame=state.reference_frame,
        outcome=outcome,
        stability_accepted=True,
        initial_fpa_deg=initial_fpa,
        initial_speed_m_s=initial_speed,
        end_epoch_utc=state.epoch_utc + timedelta(seconds=final.time_s),
        end_latitude_deg=final.latitude_deg,
        end_longitude_deg=final.longitude_deg,
        # A terminal event has defined the surface intercept. Retain real terminal
        # altitudes for skip-out and duration-limit outcomes, but do not publish a
        # platform-dependent root-finder residue as surface altitude evidence.
        end_altitude_m=0.0 if outcome == "surface_intercept" else final.altitude_m,
        downrange_m=final.downrange_m,
        crossrange_m=final.crossrange_m,
        peak_heating_rate_w_m2=max(point.heating_rate_w_m2 for point in full_trace),
        heat_load_j_m2=float(_trapezoid(heating_values, time_values)),
        peak_deceleration_g=max(point.deceleration_g for point in full_trace),
        peak_dynamic_pressure_pa=max(point.dynamic_pressure_pa for point in full_trace),
        time_to_subsonic_s=time_to_subsonic,
        trace=trace,
    )
    return (
        sample,
        LosslessAerothermalTrace(
            lineage_id=lineage_id,
            time_s=tuple(point.time_s for point in full_trace),
            heating_rate_w_m2=tuple(point.heating_rate_w_m2 for point in full_trace),
            altitude_m=tuple(max(0.0, point.altitude_m) for point in full_trace),
            speed_m_s=tuple(point.speed_m_s for point in full_trace),
            density_kg_m3=tuple(_density_kg_m3(max(0.0, point.altitude_m), environment) for point in full_trace),
        ),
    )


def _build_trace(
    *,
    times: npt.NDArray[np.float64],
    states: npt.NDArray[np.float64],
    request: GeographicEntryRequest,
    initial_latitude_deg: float,
    initial_longitude_deg: float,
    initial_heading_rad: float,
) -> tuple[GeographicEntryTracePoint, ...]:
    vehicle = request.vehicle
    environment = request.environment
    area_m2 = math.pi * (vehicle.reference_diameter_m / 2.0) ** 2
    points: list[GeographicEntryTracePoint] = []
    for index, time_s in enumerate(times):
        position = _vector3(states[:3, index])
        velocity = _vector3(states[3:, index])
        latitude, longitude, altitude = _geodetic(position, environment)
        speed = _norm(velocity)
        density = _density_kg_m3(altitude, environment)
        dynamic_pressure = 0.5 * density * speed**2
        drag_acceleration = dynamic_pressure * vehicle.drag_coefficient * area_m2 / vehicle.mass_kg
        downrange, crossrange = _downrange_crossrange(
            initial_latitude_deg=initial_latitude_deg,
            initial_longitude_deg=initial_longitude_deg,
            latitude_deg=latitude,
            longitude_deg=longitude,
            initial_heading_rad=initial_heading_rad,
            radius_m=environment.earth_semi_major_axis_m,
        )
        points.append(
            GeographicEntryTracePoint(
                time_s=float(time_s),
                latitude_deg=latitude,
                longitude_deg=longitude,
                altitude_m=altitude,
                speed_m_s=speed,
                flight_path_angle_deg=_flight_path_angle_deg(position, velocity),
                downrange_m=downrange,
                crossrange_m=crossrange,
                heating_rate_w_m2=_heating_rate(density, speed, vehicle.nose_radius_m),
                dynamic_pressure_pa=dynamic_pressure,
                deceleration_g=drag_acceleration / _G0_M_S2,
            )
        )
    return tuple(points)


def _decimate_trace(
    trace: tuple[GeographicEntryTracePoint, ...],
) -> tuple[GeographicEntryTracePoint, ...]:
    if len(trace) <= _MAX_PUBLIC_TRACE_POINTS:
        return trace
    indices = np.linspace(0, len(trace) - 1, _MAX_PUBLIC_TRACE_POINTS, dtype=int)
    return tuple(trace[int(index)] for index in dict.fromkeys(indices.tolist()))


def _density_kg_m3(altitude_m: float, environment: EnvironmentModel) -> float:
    return (
        environment.sea_level_density_kg_m3
        * environment.density_scale
        * math.exp(-max(altitude_m, 0.0) / environment.density_scale_height_m)
    )


def _heating_rate(density_kg_m3: float, speed_m_s: float, nose_radius_m: float) -> float:
    if density_kg_m3 <= 0.0 or speed_m_s < 100.0:
        return 0.0
    return _SUTTON_GRAVES_SI * math.sqrt(density_kg_m3 / nose_radius_m) * speed_m_s**3


def _geodetic(
    position: tuple[float, float, float],
    environment: EnvironmentModel,
) -> tuple[float, float, float]:
    x_m, y_m, z_m = position
    semi_major = environment.earth_semi_major_axis_m
    flattening = environment.earth_flattening
    eccentricity_squared = flattening * (2.0 - flattening)
    transverse = math.hypot(x_m, y_m)
    longitude = math.atan2(y_m, x_m)
    if transverse < 1e-12:
        latitude = math.copysign(math.pi / 2.0, z_m)
        semi_minor = semi_major * (1.0 - flattening)
        altitude = abs(z_m) - semi_minor
    else:
        latitude = math.atan2(z_m, transverse * (1.0 - eccentricity_squared))
        altitude = 0.0
        for _ in range(10):
            sin_latitude = math.sin(latitude)
            prime_vertical = semi_major / math.sqrt(1.0 - eccentricity_squared * sin_latitude**2)
            altitude = transverse / max(math.cos(latitude), 1e-12) - prime_vertical
            updated = math.atan2(
                z_m,
                transverse * (1.0 - eccentricity_squared * prime_vertical / max(prime_vertical + altitude, 1.0)),
            )
            if abs(updated - latitude) < 1e-13:
                latitude = updated
                break
            latitude = updated
        sin_latitude = math.sin(latitude)
        prime_vertical = semi_major / math.sqrt(1.0 - eccentricity_squared * sin_latitude**2)
        altitude = transverse / max(math.cos(latitude), 1e-12) - prime_vertical
    return (
        math.degrees(latitude),
        _normalise_longitude(math.degrees(longitude)),
        altitude,
    )


def _is_physical_skip_out(
    *,
    position: tuple[float, float, float],
    velocity: tuple[float, float, float],
    initial_altitude_m: float,
    environment: EnvironmentModel,
) -> bool:
    """Require an ascending atmospheric exit and positive inertial energy for skip-out."""
    radius = _norm(position)
    altitude_m = _geodetic(position, environment)[2]
    radial_velocity_m_s = _dot(position, velocity) / radius
    atmosphere_velocity = _cross((0.0, 0.0, environment.earth_rotation_rate_rad_s), position)
    inertial_velocity = _add(velocity, atmosphere_velocity)
    specific_energy_j_kg = (
        0.5 * _dot(inertial_velocity, inertial_velocity) - environment.gravitational_parameter_m3_s2 / radius
    )
    return altitude_m > initial_altitude_m and radial_velocity_m_s > 0.0 and specific_energy_j_kg > 0.0


def _heading_rad(
    velocity: tuple[float, float, float],
    latitude_deg: float,
    longitude_deg: float,
) -> float:
    latitude = math.radians(latitude_deg)
    longitude = math.radians(longitude_deg)
    east = (-math.sin(longitude), math.cos(longitude), 0.0)
    north = (
        -math.sin(latitude) * math.cos(longitude),
        -math.sin(latitude) * math.sin(longitude),
        math.cos(latitude),
    )
    return math.atan2(_dot(velocity, east), _dot(velocity, north))


def _downrange_crossrange(
    *,
    initial_latitude_deg: float,
    initial_longitude_deg: float,
    latitude_deg: float,
    longitude_deg: float,
    initial_heading_rad: float,
    radius_m: float,
) -> tuple[float, float]:
    lat1 = math.radians(initial_latitude_deg)
    lat2 = math.radians(latitude_deg)
    lon_delta = math.radians(_normalise_longitude(longitude_deg - initial_longitude_deg))
    central_angle = math.acos(
        max(
            -1.0,
            min(1.0, math.sin(lat1) * math.sin(lat2) + math.cos(lat1) * math.cos(lat2) * math.cos(lon_delta)),
        )
    )
    if central_angle < 1e-14:
        return 0.0, 0.0
    bearing = math.atan2(
        math.sin(lon_delta) * math.cos(lat2),
        math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon_delta),
    )
    heading_delta = bearing - initial_heading_rad
    crossrange_angle = math.asin(max(-1.0, min(1.0, math.sin(central_angle) * math.sin(heading_delta))))
    downrange_angle = math.atan2(
        math.sin(central_angle) * math.cos(heading_delta),
        math.cos(central_angle),
    )
    return radius_m * downrange_angle, radius_m * crossrange_angle


def _flight_path_angle_deg(
    position: tuple[float, float, float],
    velocity: tuple[float, float, float],
) -> float:
    speed = _norm(velocity)
    radial_speed = _dot(velocity, _scale(position, 1.0 / _norm(position)))
    return math.degrees(math.asin(max(-1.0, min(1.0, radial_speed / speed))))


def _rotate_z(vector: tuple[float, float, float], angle_rad: float) -> tuple[float, float, float]:
    cosine = math.cos(angle_rad)
    sine = math.sin(angle_rad)
    x_value, y_value, z_value = vector
    return (
        cosine * x_value - sine * y_value,
        sine * x_value + cosine * y_value,
        z_value,
    )


def _normalise_longitude(value: float) -> float:
    return (value + 180.0) % 360.0 - 180.0


def _vector3(values: npt.NDArray[np.float64]) -> tuple[float, float, float]:
    return float(values[0]), float(values[1]), float(values[2])


def _add(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple(a + b for a, b in zip(left, right, strict=True))  # type: ignore[return-value]


def _subtract(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple(a - b for a, b in zip(left, right, strict=True))  # type: ignore[return-value]


def _scale(vector: tuple[float, float, float], scalar: float) -> tuple[float, float, float]:
    return tuple(component * scalar for component in vector)  # type: ignore[return-value]


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def _cross(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _norm(vector: tuple[float, float, float]) -> float:
    return math.sqrt(_dot(vector, vector))


__all__ = [
    "describe_geographic_interface",
    "j2000_to_earth_fixed",
    "propagate_geographic_entry",
    "with_geographic_interface_flight_path_angle",
]
