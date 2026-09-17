"""Deterministic P2 two-body and Earth-rotation orbital-access screening.

This is an architecture-envelope kernel: it screens declared Keplerian orbit
families and ideal retrograde impulses.  It does not consume provider state,
model finite burns, or make a landing/containment claim.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Literal

from schema.oed import (
    CartesianState,
    CoarseEntryCorridor,
    InsertionOrbit,
    OrbitalAccessMap,
    OrbitalAccessOpportunity,
    OrbitalAccessScreeningRequest,
)

_MU_EARTH_M3_S2 = 3.986004418e14
_EARTH_RADIUS_M = 6_371_000.0
_J2000_UTC = datetime(2000, 1, 1, 12, tzinfo=UTC)
_TWO_PI = 2.0 * math.pi
_GMST_J2000_DEG = 280.46061837
_GMST_RATE_DEG_PER_DAY = 360.98564736629
_WGS84_SEMI_MAJOR_AXIS_M = 6_378_137.0
_WGS84_FLATTENING = 1.0 / 298.257223563
_WGS84_ECCENTRICITY_SQUARED = _WGS84_FLATTENING * (2.0 - _WGS84_FLATTENING)
_TerminalStatus = Literal["burn_infeasible", "solver_failure"]
_TerminalReason = Literal["retrograde_delta_v_exceeds_speed", "solver_nonconvergence"]

_LIMITATIONS = (
    "Architecture-envelope screening only; no provider flight state or commitment is represented.",
    "Impulse is ideal and instantaneous; finite-burn execution belongs to OED P3.",
    "The coarse entry corridor is an upstream EIP screen, not a landing or containment result.",
    "A corridor intersection is accepted only when the post-burn osculating perigee is at or below "
    "the declared F0 atmospheric-commitment threshold; this is not a high-fidelity capture analysis.",
    "Earth-fixed locations use WGS-84 geodetic latitude/longitude and a "
    "GMST(1982) UTC≈UT1 screening convention; precision Earth-orientation data is out of scope.",
    "The EIP event uses a 6,371 km spherical screening altitude, not a WGS-84 ellipsoidal altitude event.",
    "Candidate epochs are a declared sparse time grid, not a per-revolution true-anomaly opportunity-rate search.",
)


def orbital_period_s(semi_major_axis_m: float) -> float:
    """Return the analytic two-body period for a bound Earth orbit."""
    if semi_major_axis_m <= _EARTH_RADIUS_M:
        raise ValueError("semi_major_axis_m must exceed the Earth radius")
    return _TWO_PI * math.sqrt(semi_major_axis_m**3 / _MU_EARTH_M3_S2)


def vis_viva_speed_m_s(*, radius_m: float, semi_major_axis_m: float) -> float:
    """Return speed from the analytic two-body vis-viva relation."""
    if radius_m <= 0.0 or semi_major_axis_m <= 0.0:
        raise ValueError("radius_m and semi_major_axis_m must be positive")
    speed_squared = _MU_EARTH_M3_S2 * (2.0 / radius_m - 1.0 / semi_major_axis_m)
    if speed_squared <= 0.0:
        raise ValueError("radius_m and semi_major_axis_m do not describe a bound orbit state")
    return math.sqrt(speed_squared)


def apply_tangential_separation_delta_v(orbit: InsertionOrbit, separation_delta_v_m_s: float) -> InsertionOrbit:
    """Return the osculating orbit after a bounded epoch-tangent separation impulse.

    This is intentionally a two-body injected-state transform, not a deployment
    attitude or finite-burn model.  A positive value is prograde and a negative
    value retrograde; the result is rejected if it ceases to be a bound orbit.
    """

    if not math.isfinite(separation_delta_v_m_s):
        raise ValueError("separation_delta_v_m_s must be finite")
    state = propagate_two_body(orbit, orbit.epoch_utc)
    speed = _norm(state.velocity_m_s)
    if speed + separation_delta_v_m_s <= 0.0:
        raise ValueError("separation delta-v reverses or eliminates the orbital velocity")
    transformed = CartesianState(
        epoch_utc=state.epoch_utc,
        reference_frame=state.reference_frame,
        position_m=state.position_m,
        velocity_m_s=_scale(state.velocity_m_s, (speed + separation_delta_v_m_s) / speed),
    )
    result = reconstruct_insertion_orbit(transformed)
    if result.semi_major_axis_m <= _EARTH_RADIUS_M or result.eccentricity >= 1.0:
        raise ValueError("separation delta-v does not retain a bound Earth orbit")
    return result


def mean_anomaly_from_true_anomaly_deg(*, true_anomaly_deg: float, eccentricity: float) -> float:
    """Return the epoch mean anomaly for a bounded Keplerian orbit, in degrees."""
    if not 0.0 <= eccentricity < 1.0:
        raise ValueError("eccentricity must be in [0, 1)")
    eccentric_anomaly = _eccentric_anomaly_from_true(math.radians(true_anomaly_deg), eccentricity)
    return math.degrees(eccentric_anomaly - eccentricity * math.sin(eccentric_anomaly)) % 360.0


def propagate_two_body(orbit: InsertionOrbit, epoch_utc: datetime) -> CartesianState:
    """Propagate declared elements to a J2000 Cartesian state using Kepler motion."""
    _require_utc(epoch_utc)
    elapsed_s = (epoch_utc - orbit.epoch_utc).total_seconds()
    eccentric_anomaly_at_epoch = _eccentric_anomaly_from_true(math.radians(orbit.true_anomaly_deg), orbit.eccentricity)

    mean_anomaly = (
        eccentric_anomaly_at_epoch
        - orbit.eccentricity * math.sin(eccentric_anomaly_at_epoch)
        + math.sqrt(_MU_EARTH_M3_S2 / orbit.semi_major_axis_m**3) * elapsed_s
    ) % _TWO_PI
    eccentric_anomaly = _solve_kepler(mean_anomaly, orbit.eccentricity)
    true_anomaly = _true_anomaly_from_eccentric(eccentric_anomaly, orbit.eccentricity)
    radius_m = orbit.semi_major_axis_m * (1.0 - orbit.eccentricity * math.cos(eccentric_anomaly))
    semilatus_rectum_m = orbit.semi_major_axis_m * (1.0 - orbit.eccentricity**2)
    position_perifocal = (radius_m * math.cos(true_anomaly), radius_m * math.sin(true_anomaly), 0.0)
    speed_factor = math.sqrt(_MU_EARTH_M3_S2 / semilatus_rectum_m)
    velocity_perifocal = (
        -speed_factor * math.sin(true_anomaly),
        speed_factor * (orbit.eccentricity + math.cos(true_anomaly)),
        0.0,
    )
    return CartesianState(
        epoch_utc=epoch_utc,
        reference_frame="J2000",
        position_m=_rotate_perifocal_to_j2000(
            position_perifocal,
            inclination_deg=orbit.inclination_deg,
            raan_deg=orbit.raan_deg,
            argument_of_perigee_deg=orbit.argument_of_perigee_deg,
        ),
        velocity_m_s=_rotate_perifocal_to_j2000(
            velocity_perifocal,
            inclination_deg=orbit.inclination_deg,
            raan_deg=orbit.raan_deg,
            argument_of_perigee_deg=orbit.argument_of_perigee_deg,
        ),
    )


def propagate_cartesian_two_body(state: CartesianState, epoch_utc: datetime) -> CartesianState:
    """Propagate a declared J2000 Cartesian state through the bounded Kepler model.

    F1 accepts a Cartesian provider/synthetic state rather than silently falling
    back to a scenario orbit family. The conversion is deliberately restricted
    to non-degenerate, bound LEO states supported by :class:`InsertionOrbit`.
    """
    if state.reference_frame != "J2000":
        raise ValueError("two-body Cartesian propagation requires a J2000 state")
    _require_utc(epoch_utc)
    return propagate_two_body(reconstruct_insertion_orbit(state), epoch_utc)


def reconstruct_insertion_orbit(state: CartesianState) -> InsertionOrbit:
    """Recover the bounded Keplerian elements from a J2000 Cartesian state.

    The corrective campaign uses this as a round-trip guard for its synthetic
    catalogue-cell state derivation; it remains unsuitable for degenerate or
    non-LEO operational ephemerides.
    """
    if state.reference_frame != "J2000":
        raise ValueError("two-body Cartesian reconstruction requires a J2000 state")
    return _insertion_orbit_from_cartesian(state)


def _insertion_orbit_from_cartesian(state: CartesianState) -> InsertionOrbit:
    """Recover the non-degenerate Keplerian elements used by the F1 propagator."""
    position = state.position_m
    velocity = state.velocity_m_s
    radius = _norm(position)
    speed_squared = _dot(velocity, velocity)
    angular_momentum = _cross(position, velocity)
    angular_momentum_norm = _norm(angular_momentum)
    if radius <= 0.0 or angular_momentum_norm <= 0.0:
        raise ValueError("Cartesian state is singular")
    energy = speed_squared / 2.0 - _MU_EARTH_M3_S2 / radius
    if energy >= 0.0:
        raise ValueError("Cartesian state must describe a bound orbit")
    semi_major_axis = -_MU_EARTH_M3_S2 / (2.0 * energy)
    eccentricity_vector = _subtract(
        _scale(_cross(velocity, angular_momentum), 1.0 / _MU_EARTH_M3_S2),
        _scale(position, 1.0 / radius),
    )
    eccentricity = _norm(eccentricity_vector)
    node = (-angular_momentum[1], angular_momentum[0], 0.0)
    node_norm = _norm(node)
    if eccentricity < 1e-8 or node_norm < 1e-8:
        raise ValueError("F1 Cartesian propagation requires non-circular, non-equatorial state")
    inclination = math.degrees(math.acos(max(-1.0, min(1.0, angular_momentum[2] / angular_momentum_norm))))
    raan = math.degrees(math.atan2(node[1], node[0])) % 360.0
    argument_of_perigee = (
        math.degrees(
            math.atan2(
                _dot(_cross(node, eccentricity_vector), angular_momentum)
                / (node_norm * eccentricity * angular_momentum_norm),
                _dot(node, eccentricity_vector) / (node_norm * eccentricity),
            )
        )
        % 360.0
    )
    true_anomaly = (
        math.degrees(
            math.atan2(
                _dot(_cross(eccentricity_vector, position), angular_momentum)
                / (eccentricity * radius * angular_momentum_norm),
                _dot(eccentricity_vector, position) / (eccentricity * radius),
            )
        )
        % 360.0
    )
    return InsertionOrbit(
        epoch_utc=state.epoch_utc,
        semi_major_axis_m=semi_major_axis,
        eccentricity=eccentricity,
        inclination_deg=inclination,
        raan_deg=raan,
        argument_of_perigee_deg=argument_of_perigee,
        true_anomaly_deg=true_anomaly,
    )


def screen_impulsive_orbital_access(request: OrbitalAccessScreeningRequest) -> OrbitalAccessMap:
    """Screen every declared burn epoch against a coarse Earth-fixed EIP corridor."""
    candidate_count = int(math.floor(request.mission_duration_s / request.candidate_spacing_s)) + 1
    plane_can_reach = _plane_reaches_corridor(request.insertion_orbit.inclination_deg, request.corridor)
    opportunities: list[OrbitalAccessOpportunity] = []
    for candidate_index in range(candidate_count):
        burn_epoch = request.insertion_orbit.epoch_utc + timedelta(
            seconds=candidate_index * request.candidate_spacing_s
        )
        if not plane_can_reach:
            opportunities.append(
                OrbitalAccessOpportunity(
                    candidate_index=candidate_index,
                    burn_epoch_utc=burn_epoch,
                    status="no_orbital_access",
                    rejection_reason="unreachable_latitude",
                )
            )
            continue
        try:
            pre_burn = propagate_two_body(request.insertion_orbit, burn_epoch)
            applied_delta_v_m_s = _resolve_retrograde_delta_v(pre_burn, request)
            post_burn = _apply_retrograde_impulse(pre_burn, applied_delta_v_m_s)
            eip_state = propagate_to_descending_entry_interface(post_burn, request.entry_interface.altitude_m)
        except ValueError as exc:
            status, reason = _terminal_screening_outcome(exc)
            opportunities.append(
                OrbitalAccessOpportunity(
                    candidate_index=candidate_index,
                    burn_epoch_utc=burn_epoch,
                    status=status,
                    rejection_reason=reason,
                )
            )
            continue
        if eip_state is None:
            opportunities.append(
                OrbitalAccessOpportunity(
                    candidate_index=candidate_index,
                    burn_epoch_utc=burn_epoch,
                    status="no_deorbit_opportunity",
                    rejection_reason="no_descending_entry_interface",
                )
            )
            continue
        latitude_deg, longitude_deg = earth_fixed_latitude_longitude(eip_state)
        inside = _inside_corridor(latitude_deg, longitude_deg, request.corridor)
        perigee_altitude_m = osculating_perigee_altitude_m(post_burn)
        entry_committed = inside and (
            perigee_altitude_m <= request.maximum_committed_perigee_altitude_m
        )
        opportunities.append(
            OrbitalAccessOpportunity(
                candidate_index=candidate_index,
                burn_epoch_utc=burn_epoch,
                status="reachable" if entry_committed else "no_deorbit_opportunity",
                rejection_reason=(
                    None
                    if entry_committed
                    else "grazing_entry_not_committed"
                    if inside
                    else "outside_entry_corridor"
                ),
                eip_state=eip_state,
                eip_latitude_deg=latitude_deg,
                eip_longitude_deg=longitude_deg,
                applied_retrograde_delta_v_m_s=applied_delta_v_m_s,
                osculating_perigee_altitude_m=perigee_altitude_m,
                geometrically_reachable=inside,
                entry_committed=entry_committed,
            )
        )
    reachable = sum(item.status == "reachable" for item in opportunities)
    geometrically_reachable = sum(item.geometrically_reachable for item in opportunities)
    return OrbitalAccessMap(
        body_id=request.body_id,
        model_version="oed-p2-two-body-v3",
        opportunities=tuple(opportunities),
        reachable_opportunity_count=reachable,
        geometrically_reachable_opportunity_count=geometrically_reachable,
        rejected_opportunity_count=len(opportunities) - reachable,
        limitations=_LIMITATIONS,
    )


def osculating_perigee_altitude_m(state: CartesianState) -> float:
    """Return two-body osculating perigee altitude above the P2 screening sphere."""
    if state.reference_frame != "J2000":
        raise ValueError("perigee derivation requires a J2000 state")
    radius_m = _norm(state.position_m)
    speed_squared_m2_s2 = _dot(state.velocity_m_s, state.velocity_m_s)
    specific_energy_m2_s2 = speed_squared_m2_s2 / 2.0 - _MU_EARTH_M3_S2 / radius_m
    if specific_energy_m2_s2 >= 0.0:
        raise ValueError("perigee derivation requires a bound orbit")
    angular_momentum = _cross(state.position_m, state.velocity_m_s)
    eccentricity_vector = _subtract(
        _scale(_cross(state.velocity_m_s, angular_momentum), 1.0 / _MU_EARTH_M3_S2),
        _scale(state.position_m, 1.0 / radius_m),
    )
    semi_major_axis_m = -_MU_EARTH_M3_S2 / (2.0 * specific_energy_m2_s2)
    return semi_major_axis_m * (1.0 - _norm(eccentricity_vector)) - _EARTH_RADIUS_M


def _resolve_retrograde_delta_v(
    state: CartesianState,
    request: OrbitalAccessScreeningRequest,
) -> float:
    if request.retrograde_delta_v_m_s is not None:
        return request.retrograde_delta_v_m_s
    target_m = request.target_perigee_altitude_m
    if target_m is None:
        raise ValueError("orbital-access request has no impulsive burn definition")
    current_perigee_m = osculating_perigee_altitude_m(state)
    if current_perigee_m <= target_m:
        return 0.0
    target_radius_m = _EARTH_RADIUS_M + target_m
    if target_radius_m <= 0.0:
        raise ValueError("target perigee radius must be positive")
    radius_m = _norm(state.position_m)
    speed_m_s = _norm(state.velocity_m_s)
    angular_momentum_m2_s = _norm(_cross(state.position_m, state.velocity_m_s))
    numerator = 2.0 * _MU_EARTH_M3_S2 * (1.0 / radius_m - 1.0 / target_radius_m)
    denominator = speed_m_s**2 - (angular_momentum_m2_s / target_radius_m) ** 2
    if denominator == 0.0:
        raise ValueError("target perigee is unreachable with a retrograde impulse")
    speed_scale_squared = numerator / denominator
    if not 0.0 < speed_scale_squared <= 1.0:
        raise ValueError("target perigee is unreachable with a retrograde impulse")
    return speed_m_s * (1.0 - math.sqrt(speed_scale_squared))


def greenwich_mean_sidereal_time_deg(epoch_utc: datetime) -> float:
    """Return the P2 GMST(1982) screening angle, using UTC as the declared UT1 proxy.

    The constants are the standard IAU 1982/Meeus form used by USNO's sidereal-time
    documentation.  This bounded convention is deliberately explicit so a future
    precision Earth-orientation provider can replace it without changing the
    evidence contract.
    """
    _require_utc(epoch_utc)
    elapsed_days = (epoch_utc - _J2000_UTC).total_seconds() / 86_400.0
    return (_GMST_J2000_DEG + _GMST_RATE_DEG_PER_DAY * elapsed_days) % 360.0


def earth_fixed_latitude_longitude(state: CartesianState) -> tuple[float, float]:
    """Transform J2000 position to WGS-84 geodetic Earth-fixed latitude/longitude."""
    if state.reference_frame != "J2000":
        raise ValueError("Earth-fixed screening transform requires a J2000 state")
    theta = math.radians(greenwich_mean_sidereal_time_deg(state.epoch_utc))
    x, y, z = state.position_m
    cos_theta = math.cos(theta)
    sin_theta = math.sin(theta)
    earth_fixed_x = cos_theta * x + sin_theta * y
    earth_fixed_y = -sin_theta * x + cos_theta * y
    latitude_deg = _wgs84_geodetic_latitude_deg(earth_fixed_x, earth_fixed_y, z)
    longitude_deg = _normalise_longitude(math.degrees(math.atan2(earth_fixed_y, earth_fixed_x)))
    return latitude_deg, longitude_deg


def _wgs84_geodetic_latitude_deg(x_m: float, y_m: float, z_m: float) -> float:
    """Convert an Earth-fixed Cartesian position to WGS-84 geodetic latitude."""
    transverse_radius_m = math.hypot(x_m, y_m)
    if transverse_radius_m == 0.0:
        return 90.0 if z_m >= 0.0 else -90.0
    latitude = math.atan2(z_m, transverse_radius_m * (1.0 - _WGS84_ECCENTRICITY_SQUARED))
    for _ in range(8):
        sin_latitude = math.sin(latitude)
        prime_vertical_radius_m = _WGS84_SEMI_MAJOR_AXIS_M / math.sqrt(
            1.0 - _WGS84_ECCENTRICITY_SQUARED * sin_latitude**2
        )
        updated = math.atan2(
            z_m + _WGS84_ECCENTRICITY_SQUARED * prime_vertical_radius_m * sin_latitude,
            transverse_radius_m,
        )
        if abs(updated - latitude) < 1e-14:
            latitude = updated
            break
        latitude = updated
    return math.degrees(latitude)


def _terminal_screening_outcome(exc: ValueError) -> tuple[_TerminalStatus, _TerminalReason]:
    if "retrograde_delta_v_m_s" in str(exc):
        return "burn_infeasible", "retrograde_delta_v_exceeds_speed"
    return "solver_failure", "solver_nonconvergence"


def _apply_retrograde_impulse(state: CartesianState, delta_v_m_s: float) -> CartesianState:
    speed_m_s = _norm(state.velocity_m_s)
    if delta_v_m_s >= speed_m_s:
        raise ValueError("retrograde_delta_v_m_s must remain below orbital speed")
    scale = (speed_m_s - delta_v_m_s) / speed_m_s
    return state.model_copy(update={"velocity_m_s": tuple(component * scale for component in state.velocity_m_s)})


def propagate_to_descending_entry_interface(state: CartesianState, altitude_m: float) -> CartesianState | None:
    position = state.position_m
    velocity = state.velocity_m_s
    radius_m = _norm(position)
    angular_momentum = _cross(position, velocity)
    angular_momentum_magnitude = _norm(angular_momentum)
    if angular_momentum_magnitude == 0.0:
        return None
    h_hat = _scale(angular_momentum, 1.0 / angular_momentum_magnitude)
    eccentricity_vector = _subtract(
        _scale(_cross(velocity, angular_momentum), 1.0 / _MU_EARTH_M3_S2),
        _scale(position, 1.0 / radius_m),
    )
    eccentricity = _norm(eccentricity_vector)
    if eccentricity < 1e-10:
        return None
    specific_energy = 0.5 * _dot(velocity, velocity) - _MU_EARTH_M3_S2 / radius_m
    if specific_energy >= 0.0:
        return None
    semi_major_axis_m = -_MU_EARTH_M3_S2 / (2.0 * specific_energy)
    semilatus_rectum_m = angular_momentum_magnitude**2 / _MU_EARTH_M3_S2
    event_radius_m = _EARTH_RADIUS_M + altitude_m
    cosine_true_anomaly = (semilatus_rectum_m / event_radius_m - 1.0) / eccentricity
    if cosine_true_anomaly < -1.0 or cosine_true_anomaly > 1.0:
        return None
    target_true_anomaly = _TWO_PI - math.acos(max(-1.0, min(1.0, cosine_true_anomaly)))
    p_hat = _scale(eccentricity_vector, 1.0 / eccentricity)
    q_hat = _cross(h_hat, p_hat)
    current_true_anomaly = math.atan2(_dot(position, q_hat), _dot(position, p_hat)) % _TWO_PI
    elapsed_s = _time_between_true_anomalies(
        current_true_anomaly,
        target_true_anomaly,
        eccentricity,
        semi_major_axis_m,
    )
    target_position = _scale(
        _add(_scale(p_hat, math.cos(target_true_anomaly)), _scale(q_hat, math.sin(target_true_anomaly))),
        event_radius_m,
    )
    speed_factor = math.sqrt(_MU_EARTH_M3_S2 / semilatus_rectum_m)
    target_velocity = _scale(
        _add(
            _scale(p_hat, -math.sin(target_true_anomaly)),
            _scale(q_hat, eccentricity + math.cos(target_true_anomaly)),
        ),
        speed_factor,
    )
    return CartesianState(
        epoch_utc=state.epoch_utc + timedelta(seconds=elapsed_s),
        reference_frame=state.reference_frame,
        position_m=target_position,
        velocity_m_s=target_velocity,
    )


def _time_between_true_anomalies(
    current_true_anomaly: float,
    target_true_anomaly: float,
    eccentricity: float,
    semi_major_axis_m: float,
) -> float:
    current_eccentric_anomaly = _eccentric_anomaly_from_true(current_true_anomaly, eccentricity)
    target_eccentric_anomaly = _eccentric_anomaly_from_true(target_true_anomaly, eccentricity)
    current_mean_anomaly = current_eccentric_anomaly - eccentricity * math.sin(current_eccentric_anomaly)
    target_mean_anomaly = target_eccentric_anomaly - eccentricity * math.sin(target_eccentric_anomaly)
    mean_motion = math.sqrt(_MU_EARTH_M3_S2 / semi_major_axis_m**3)
    return ((target_mean_anomaly - current_mean_anomaly) % _TWO_PI) / mean_motion


def _plane_reaches_corridor(inclination_deg: float, corridor: CoarseEntryCorridor) -> bool:
    maximum_latitude_deg = min(inclination_deg, 180.0 - inclination_deg)
    return not (
        corridor.minimum_latitude_deg > maximum_latitude_deg or corridor.maximum_latitude_deg < -maximum_latitude_deg
    )


def _inside_corridor(latitude_deg: float, longitude_deg: float, corridor: CoarseEntryCorridor) -> bool:
    latitude_inside = corridor.minimum_latitude_deg <= latitude_deg <= corridor.maximum_latitude_deg
    longitude_offset = abs(_normalise_longitude(longitude_deg - corridor.central_longitude_deg))
    return latitude_inside and longitude_offset <= corridor.longitude_half_width_deg


def _rotate_perifocal_to_j2000(
    vector: tuple[float, float, float],
    *,
    inclination_deg: float,
    raan_deg: float,
    argument_of_perigee_deg: float,
) -> tuple[float, float, float]:
    inclination = math.radians(inclination_deg)
    raan = math.radians(raan_deg)
    argument_of_perigee = math.radians(argument_of_perigee_deg)
    cos_raan, sin_raan = math.cos(raan), math.sin(raan)
    cos_i, sin_i = math.cos(inclination), math.sin(inclination)
    cos_arg, sin_arg = math.cos(argument_of_perigee), math.sin(argument_of_perigee)
    x, y, z = vector
    return (
        (cos_raan * cos_arg - sin_raan * sin_arg * cos_i) * x
        + (-cos_raan * sin_arg - sin_raan * cos_arg * cos_i) * y
        + sin_raan * sin_i * z,
        (sin_raan * cos_arg + cos_raan * sin_arg * cos_i) * x
        + (-sin_raan * sin_arg + cos_raan * cos_arg * cos_i) * y
        - cos_raan * sin_i * z,
        sin_arg * sin_i * x + cos_arg * sin_i * y + cos_i * z,
    )


def _solve_kepler(mean_anomaly: float, eccentricity: float) -> float:
    eccentric_anomaly = mean_anomaly
    for _ in range(16):
        residual = eccentric_anomaly - eccentricity * math.sin(eccentric_anomaly) - mean_anomaly
        correction = residual / (1.0 - eccentricity * math.cos(eccentric_anomaly))
        eccentric_anomaly -= correction
        if abs(correction) <= 1e-13:
            return eccentric_anomaly
    raise ValueError("Kepler solver did not converge")


def _eccentric_anomaly_from_true(true_anomaly: float, eccentricity: float) -> float:
    return (
        2.0
        * math.atan2(
            math.sqrt(1.0 - eccentricity) * math.sin(true_anomaly / 2.0),
            math.sqrt(1.0 + eccentricity) * math.cos(true_anomaly / 2.0),
        )
        % _TWO_PI
    )


def _true_anomaly_from_eccentric(eccentric_anomaly: float, eccentricity: float) -> float:
    return (
        2.0
        * math.atan2(
            math.sqrt(1.0 + eccentricity) * math.sin(eccentric_anomaly / 2.0),
            math.sqrt(1.0 - eccentricity) * math.cos(eccentric_anomaly / 2.0),
        )
        % _TWO_PI
    )


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("epoch_utc must be timezone-aware UTC")


def _normalise_longitude(value: float) -> float:
    return (value + 180.0) % 360.0 - 180.0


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
    "apply_tangential_separation_delta_v",
    "earth_fixed_latitude_longitude",
    "greenwich_mean_sidereal_time_deg",
    "orbital_period_s",
    "propagate_cartesian_two_body",
    "propagate_two_body",
    "propagate_to_descending_entry_interface",
    "reconstruct_insertion_orbit",
    "screen_impulsive_orbital_access",
    "vis_viva_speed_m_s",
]
