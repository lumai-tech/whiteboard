"""De-orbit ΔV budget kernel (DEORBIT-01 / Phase 11).

Pure-physics module — no I/O, no Dash, no DataFrame. Mirrors the structure of
knowledge/orbit.py (frozen dataclass return, stdlib math only, mypy --strict).

Per CONTEXT.md D-09: the Hohmann ΔV formula is REPLICATED inline rather than
imported from the trajectory module to keep knowledge/ modules independent.

Formulas (from CONTEXT.md D-09 through D-15):
    altitude  : Hohmann transfer (replicated from trajectory.deorbit_delta_v)
    plane     : 2 * v_circ * sin(Δi / 2)         [vis-viva + plane-change]
    targeting : max(0.05 * (altitude + plane), 10.0)  m/s   [fixed heuristic]
    margin    : 0.15 * (altitude + plane + targeting) m/s   [15% MCR-level contingency]
    total     : sum of all four
    propellant: m * (1 - exp(-Δv_total / (Isp * g0)))   if Isp else 0.0  [Tsiolkovsky]
    eip_v     : solved from transfer geometry at (eip_alt, eip_fpa) [vis-viva]
    coast     : solved transfer time from burn-point apogee to EIP crossing
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from analyses.astrodynamics.groundtrack import descending_ground_track_azimuth_rad
from analyses.types import DeorbitResult

# ── Module constants ───────────────────────────────────────────────────────
# Standard gravitational parameter and Earth radius — matches knowledge/orbit.py
# and knowledge/trajectory.py for cross-module physics consistency.
_MU_KM3_S2 = 398600.4418        # km^3/s^2 — Earth gravitational parameter (km domain)
_R_EARTH_KM = 6371.0            # km — Earth mean equatorial radius (km domain)
_MU_M3_S2 = 3.986004418e14      # m^3/s^2 — Earth gravitational parameter (SI domain)
_R_EARTH_M = 6_371_000.0        # m — Earth mean equatorial radius (SI domain)
_G0_M_S2 = 9.80665              # m/s^2 — standard gravity for Tsiolkovsky equation
_OMEGA_E_RAD_S = 7.2921e-5      # rad/s — Earth sidereal rotation rate (Phase 14 gap B)

# Targeting/margin heuristic constants (D-11, D-12)
_TARGETING_FRACTION = 0.05      # 5% of (altitude + plane) ΔV
_TARGETING_FLOOR_MS = 10.0      # m/s minimum targeting ΔV (engine shut-off dispersion)
_MARGIN_FRACTION = 0.15         # 15% MCR-level contingency per ESA ECSS / NASA STD-5017A


def _delta_v_altitude_ms(orbit_alt_km: float, eip_alt_km: float) -> float:
    """Hohmann transfer ΔV from circular orbit to EIP altitude, m/s.

    Formula replicated inline per D-09 (trajectory module NOT imported here).
    Reference: knowledge/trajectory.py deorbit_delta_v() lines 145-163.
    """
    r1 = _R_EARTH_KM + orbit_alt_km                     # circular orbit radius, km
    r2 = _R_EARTH_KM + eip_alt_km                       # transfer perigee = EIP altitude, km
    a_transfer = (r1 + r2) / 2.0                        # transfer semi-major axis, km
    v_circ = math.sqrt(_MU_KM3_S2 / r1)                 # circular orbit velocity, km/s
    v_transfer_apo = math.sqrt(_MU_KM3_S2 * (2.0 / r1 - 1.0 / a_transfer))  # km/s
    delta_v_kms = v_circ - v_transfer_apo
    return delta_v_kms * 1000.0  # m/s


@dataclass(frozen=True)
class _TransferState:
    delta_v_altitude_ms: float
    eip_velocity_ms: float
    coast_duration_min: float
    transfer_apogee_alt_km: float
    transfer_perigee_alt_km: float
    semi_major_axis_m: float
    eccentricity: float


def _hohmann_transfer_state(orbit_alt_km: float, eip_alt_km: float) -> _TransferState:
    """Return the degenerate transfer state where EIP is the transfer perigee."""
    r_apo_m = _R_EARTH_M + orbit_alt_km * 1000.0
    r_peri_m = _R_EARTH_M + eip_alt_km * 1000.0
    a_m = (r_apo_m + r_peri_m) / 2.0
    e = (r_apo_m - r_peri_m) / (r_apo_m + r_peri_m)
    v_circ_apo = math.sqrt(_MU_M3_S2 / r_apo_m)
    v_apo = math.sqrt(_MU_M3_S2 * (2.0 / r_apo_m - 1.0 / a_m))
    v_eip = math.sqrt(_MU_M3_S2 * (2.0 / r_peri_m - 1.0 / a_m))
    coast_s = math.pi * math.sqrt(a_m**3 / _MU_M3_S2)
    return _TransferState(
        delta_v_altitude_ms=v_circ_apo - v_apo,
        eip_velocity_ms=v_eip,
        coast_duration_min=coast_s / 60.0,
        transfer_apogee_alt_km=orbit_alt_km,
        transfer_perigee_alt_km=eip_alt_km,
        semi_major_axis_m=a_m,
        eccentricity=e,
    )


def _solve_entry_transfer_state(
    orbit_alt_km: float,
    eip_alt_km: float,
    eip_fpa_deg: float,
) -> _TransferState:
    """Solve a single transfer state that matches orbit altitude + EIP altitude/FPA.

    The de-orbit burn is modelled as a tangential impulse at the circular orbit
    altitude (transfer apogee). The transfer then crosses the EIP altitude with
    the requested |FPA| on the descending branch.

    Returns a Hohmann-perigee state fallback if the requested geometry is
    numerically degenerate.
    """
    r_apo_m = _R_EARTH_M + orbit_alt_km * 1000.0
    r_eip_m = _R_EARTH_M + eip_alt_km * 1000.0
    if r_apo_m <= r_eip_m + 1e-6:
        v_circ = math.sqrt(_MU_M3_S2 / r_eip_m)
        return _TransferState(
            delta_v_altitude_ms=0.0,
            eip_velocity_ms=v_circ,
            coast_duration_min=0.0,
            transfer_apogee_alt_km=orbit_alt_km,
            transfer_perigee_alt_km=eip_alt_km,
            semi_major_axis_m=r_eip_m,
            eccentricity=0.0,
        )

    gamma_rad = math.radians(abs(eip_fpa_deg))
    cos_gamma = math.cos(gamma_rad)
    denom = 1.0 - (r_eip_m * r_eip_m * cos_gamma * cos_gamma) / (r_apo_m * r_apo_m)
    numer = 2.0 * _MU_M3_S2 * (1.0 / r_eip_m - 1.0 / r_apo_m)
    if denom <= 1e-12 or numer <= 0.0:
        return _hohmann_transfer_state(orbit_alt_km, eip_alt_km)

    v_eip_sq = numer / denom
    if not math.isfinite(v_eip_sq) or v_eip_sq <= 0.0:
        return _hohmann_transfer_state(orbit_alt_km, eip_alt_km)
    v_eip = math.sqrt(v_eip_sq)

    h = r_eip_m * v_eip * cos_gamma
    v_apo = h / r_apo_m
    if not math.isfinite(v_apo) or v_apo <= 0.0:
        return _hohmann_transfer_state(orbit_alt_km, eip_alt_km)
    v_circ_apo = math.sqrt(_MU_M3_S2 / r_apo_m)
    dv_alt_ms = v_circ_apo - v_apo

    epsilon = 0.5 * v_eip_sq - _MU_M3_S2 / r_eip_m
    if epsilon >= 0.0:
        return _hohmann_transfer_state(orbit_alt_km, eip_alt_km)
    a_m = -_MU_M3_S2 / (2.0 * epsilon)
    p_m = h * h / _MU_M3_S2
    e_sq = 1.0 - p_m / a_m
    if e_sq < 0.0:
        e_sq = 0.0
    e = math.sqrt(e_sq)
    if e < 1e-12:
        return _hohmann_transfer_state(orbit_alt_km, eip_alt_km)

    cos_nu = (p_m / r_eip_m - 1.0) / e
    cos_nu = max(-1.0, min(1.0, cos_nu))
    theta = math.acos(cos_nu)
    nu = 2.0 * math.pi - theta

    sin_half_nu = math.sin(nu / 2.0)
    cos_half_nu = math.cos(nu / 2.0)
    e_anom = 2.0 * math.atan2(
        math.sqrt(1.0 - e) * sin_half_nu,
        math.sqrt(1.0 + e) * cos_half_nu,
    )
    if e_anom < 0.0:
        e_anom += 2.0 * math.pi
    mean_anom = e_anom - e * math.sin(e_anom)
    mean_motion = math.sqrt(_MU_M3_S2 / (a_m**3))
    period_s = 2.0 * math.pi / mean_motion
    t_since_peri_s = mean_anom / mean_motion
    t_apo_s = math.pi / mean_motion
    coast_s = t_since_peri_s - t_apo_s
    if coast_s < 0.0:
        coast_s += period_s

    r_peri_m = a_m * (1.0 - e)
    return _TransferState(
        delta_v_altitude_ms=dv_alt_ms,
        eip_velocity_ms=v_eip,
        coast_duration_min=coast_s / 60.0,
        transfer_apogee_alt_km=orbit_alt_km,
        transfer_perigee_alt_km=(r_peri_m - _R_EARTH_M) / 1000.0,
        semi_major_axis_m=a_m,
        eccentricity=e,
    )


def _delta_v_plane_ms(orbit_alt_km: float, inclination_change_deg: float) -> float:
    """Plane-change ΔV at circular orbit velocity (D-10), m/s.

    delta_v = 2 * v_circ * sin(Δi / 2)   where Δi is in radians.
    For Δi = 0 (no plane change), returns 0.0 exactly.
    """
    if inclination_change_deg == 0.0:
        return 0.0
    r_orbit_m = _R_EARTH_M + orbit_alt_km * 1000.0      # noqa: N806  # m suffix matches existing knowledge/orbit.py convention
    v_circ_ms = math.sqrt(_MU_M3_S2 / r_orbit_m)        # m/s — circular orbit velocity
    delta_i_rad = math.radians(inclination_change_deg)
    return 2.0 * v_circ_ms * math.sin(delta_i_rad / 2.0)


def _propellant_mass_kg(mass_kg: float, dv_total_ms: float, isp_s: float | None) -> float:
    """Tsiolkovsky propellant mass (D-14), kg.

    Stage_Ride (isp_s=None): returns 0.0 (passive deorbit; ΔV is launch-vehicle requirement).
    Free_Flyer (isp_s>0): m_prop = m * (1 - exp(-Δv / (Isp * g0))).
    """
    if isp_s is None or isp_s <= 0.0:
        return 0.0
    return mass_kg * (1.0 - math.exp(-dv_total_ms / (isp_s * _G0_M_S2)))


def host_theoretical_deorbit_delta_v_ms(
    *,
    isp_s: float | None,
    max_prop_kg: float | None,
    dry_mass_kg: float | None,
    payload_mass_kg: float | None,
) -> float | None:
    """Return host theoretical delta-v capacity (m/s) from propulsion limits.

    This uses the Tsiolkovsky equation with:
      m0 = dry + payload + max_prop
      m1 = dry + payload

    Returns None when the required propulsion/mass inputs are unavailable.
    """
    if isp_s is None or max_prop_kg is None:
        return None
    if isp_s <= 0.0 or max_prop_kg <= 0.0:
        return None
    payload = max(payload_mass_kg or 0.0, 0.0)
    dry = max(dry_mass_kg or 0.0, 0.0)
    m1 = dry + payload
    m0 = m1 + max_prop_kg
    if m1 <= 0.0 or m0 <= m1:
        return None
    return _G0_M_S2 * isp_s * math.log(m0 / m1)


def compute_deorbit_authority_metrics(
    *,
    required_delta_v_ms: float,
    required_propellant_mass_kg: float | None,
    mass_kg: float,
    maneuver_count: int,
    thrust_n: float | None,
    burn_power_w: float | None,
    isp_s: float | None,
    max_prop_kg: float | None,
    dry_mass_kg: float | None,
    payload_mass_kg: float | None,
    total_impulse_capacity_ns: float | None = None,
) -> dict[str, float | int | None]:
    """Compute maneuver-level authority and host-capability margins.

    This function centralizes propulsion/authority arithmetic so platform
    orchestration code can remain physics-thin.
    """
    safe_maneuver_count = max(int(maneuver_count), 1)
    delta_v_total_ms = float(required_delta_v_ms)
    total_impulse_required_ns = float(mass_kg) * delta_v_total_ms
    delta_v_per_maneuver_ms = delta_v_total_ms / safe_maneuver_count
    total_impulse_per_maneuver_ns = total_impulse_required_ns / safe_maneuver_count

    thrust_per_maneuver_mn = (
        thrust_n * 1000.0
        if thrust_n is not None and thrust_n > 0.0
        else None
    )
    burn_duration_per_maneuver_s = (
        total_impulse_per_maneuver_ns / thrust_n
        if thrust_n is not None and thrust_n > 0.0
        else None
    )
    burn_duration_total_s = (
        burn_duration_per_maneuver_s * safe_maneuver_count
        if burn_duration_per_maneuver_s is not None
        else None
    )
    power_per_maneuver_w = (
        burn_power_w
        if burn_power_w is not None and burn_power_w >= 0.0
        else None
    )
    total_maneuver_energy_wh = (
        (power_per_maneuver_w * burn_duration_total_s / 3600.0)
        if power_per_maneuver_w is not None and burn_duration_total_s is not None
        else None
    )

    derived_total_impulse_capacity_ns = (
        max_prop_kg * isp_s * _G0_M_S2
        if max_prop_kg is not None and max_prop_kg > 0.0 and isp_s is not None and isp_s > 0.0
        else None
    )
    host_total_impulse_capacity_ns = (
        min(derived_total_impulse_capacity_ns, total_impulse_capacity_ns)
        if derived_total_impulse_capacity_ns is not None
        and total_impulse_capacity_ns is not None
        and total_impulse_capacity_ns > 0.0
        else total_impulse_capacity_ns
        if total_impulse_capacity_ns is not None and total_impulse_capacity_ns > 0.0
        else derived_total_impulse_capacity_ns
    )
    host_delta_v_capacity_ms = host_theoretical_deorbit_delta_v_ms(
        isp_s=isp_s,
        max_prop_kg=max_prop_kg,
        dry_mass_kg=dry_mass_kg,
        payload_mass_kg=payload_mass_kg,
    )
    host_delta_v_margin_ms = (
        host_delta_v_capacity_ms - delta_v_total_ms
        if host_delta_v_capacity_ms is not None
        else None
    )
    host_impulse_margin_ns = (
        host_total_impulse_capacity_ns - total_impulse_required_ns
        if host_total_impulse_capacity_ns is not None
        else None
    )
    host_propellant_margin_kg = (
        max_prop_kg - required_propellant_mass_kg
        if max_prop_kg is not None and required_propellant_mass_kg is not None
        else None
    )

    return {
        "delta_v_total_ms": delta_v_total_ms,
        "delta_v_per_maneuver_ms": delta_v_per_maneuver_ms,
        "total_impulse_Ns": total_impulse_required_ns,
        "total_impulse_per_maneuver_Ns": total_impulse_per_maneuver_ns,
        "maneuver_count": safe_maneuver_count,
        "thrust_per_maneuver_mN": thrust_per_maneuver_mn,
        "burn_duration_per_maneuver_s": burn_duration_per_maneuver_s,
        "burn_duration_total_s": burn_duration_total_s,
        "power_per_maneuver_W": power_per_maneuver_w,
        "total_maneuver_energy_Wh": total_maneuver_energy_wh,
        "host_platform_total_impulse_capacity_Ns": host_total_impulse_capacity_ns,
        "host_platform_delta_v_capacity_ms": host_delta_v_capacity_ms,
        "host_platform_delta_v_margin_ms": host_delta_v_margin_ms,
        "host_platform_impulse_margin_Ns": host_impulse_margin_ns,
        "host_platform_propellant_margin_kg": host_propellant_margin_kg,
    }


def _eip_velocity_ms(eip_alt_km: float) -> float:
    """Circular orbit velocity at EIP altitude (D-15), m/s.

    v = sqrt(mu / (R_earth + eip_alt)).
    """
    r_eip_m = _R_EARTH_M + eip_alt_km * 1000.0          # noqa: N806
    return math.sqrt(_MU_M3_S2 / r_eip_m)


def entry_velocity_relative_ms(
    incl_deg: float,
    landing_lat_deg: float,
    eip_alt_km: float = 120.0,
    inertial_speed_ms: float | None = None,
) -> float:
    """Atmosphere-relative entry speed at EIP for a descending pass (Phase 14 gap B).

    The atmosphere co-rotates with Earth at Ω_E. For a descending pass at
    absolute orbit inclination ``incl_deg`` over a landing-site latitude
    ``landing_lat_deg``:

        az      = π − arcsin(cos(i) / cos(φ))         (descending track bearing, rad)
        V_inert = sqrt(μ / (R_e + h))                  (m/s, inertial circular)
        V_east  = V_inert · sin(az)
        V_earth = Ω_E · (R_e + h) · cos(φ)             (eastward atmosphere speed)
        V_rel_east = V_east − V_earth
        V_rel   = sqrt( V_rel_east² + (V_inert · cos(az))² )

    IMPORTANT: ``incl_deg`` is the ABSOLUTE orbit inclination — it is NOT the
    same parameter as ``inclination_change_deg`` in compute_deorbit_budget,
    which is the plane-change DELTA.

    Returns the inertial circular speed if the azimuth formula is undefined
    (|cos(i)/cos(φ)| > 1, i.e. landing latitude exceeds orbital reach).
    """
    v_inert = float(inertial_speed_ms) if inertial_speed_ms is not None else _eip_velocity_ms(eip_alt_km)
    cos_lat = math.cos(math.radians(landing_lat_deg))
    if abs(cos_lat) < 1e-12:
        return v_inert  # poles — undefined geometry, fall back to inertial
    ratio = math.cos(math.radians(incl_deg)) / cos_lat
    if abs(ratio) > 1.0:
        # Landing latitude exceeds orbital reach — descending-pass azimuth
        # is not defined; conservative fallback to inertial.
        return v_inert
    az_rad = descending_ground_track_azimuth_rad(
        inclination_deg=incl_deg,
        latitude_deg=landing_lat_deg,
    )
    v_east = v_inert * math.sin(az_rad)
    r_eip_m = _R_EARTH_M + eip_alt_km * 1000.0
    v_earth = _OMEGA_E_RAD_S * r_eip_m * cos_lat
    v_rel_east = v_east - v_earth
    v_rel_north = v_inert * math.cos(az_rad)
    return math.sqrt(v_rel_east * v_rel_east + v_rel_north * v_rel_north)


def _coast_duration_min(orbit_alt_km: float, eip_alt_km: float) -> float:
    """Half-period of the transfer ellipse from orbit apogee to EIP perigee (D-15), minutes.

    a_transfer = ((R_e + orbit_alt) + (R_e + eip_alt)) / 2
    T_transfer = 2 * pi * sqrt(a_transfer^3 / mu)
    coast_min = (T_transfer / 2) / 60
    """
    r_apo_m = _R_EARTH_M + orbit_alt_km * 1000.0        # noqa: N806
    r_peri_m = _R_EARTH_M + eip_alt_km * 1000.0         # noqa: N806
    a_transfer_m = (r_apo_m + r_peri_m) / 2.0           # noqa: N806
    t_transfer_s = 2.0 * math.pi * math.sqrt(a_transfer_m**3 / _MU_M3_S2)
    return (t_transfer_s / 2.0) / 60.0


def deorbit_coast_arc(
    orbit_alt_km: float,
    eip_alt_km: float,
    eip_fpa_deg: float = -1.8,
    n_points: int = 30,
) -> list[tuple[float, float]]:
    """Keplerian altitude profile along the solved transfer arc, t=0 at EIP.

    Samples the transfer ellipse from apogee (de-orbit burn) to EIP crossing
    using Kepler's equation. Returns (t_rel_eip_s, alt_km) pairs where
    t_rel_eip_s < 0 (burn precedes EIP).

    Parameters
    ----------
    orbit_alt_km:
        Circular parking orbit altitude, km.
    eip_alt_km:
        Entry interface point altitude, km.
    eip_fpa_deg:
        EIP flight-path angle, degrees. Defaults to -1.8.
    n_points:
        Number of sample points along the arc (inclusive of endpoints).

    Returns
    -------
    list[tuple[float, float]]
        Sorted list of (t_rel_eip_s, alt_km) from burn (most-negative t) to EIP (t=0).
    """
    if n_points < 2:
        raise ValueError(f"n_points must be >= 2, got {n_points}")
    state = _solve_entry_transfer_state(orbit_alt_km, eip_alt_km, eip_fpa_deg)
    a_m = state.semi_major_axis_m
    e = state.eccentricity
    coast_s = state.coast_duration_min * 60.0
    if coast_s <= 0.0 or e <= 0.0:
        return [(-coast_s, orbit_alt_km), (0.0, eip_alt_km)] if n_points == 2 else [
            (float(i) * (0.0 + coast_s) / (n_points - 1) - coast_s, orbit_alt_km + (eip_alt_km - orbit_alt_km) * i / (n_points - 1))
            for i in range(n_points)
        ]
    n_mean = math.sqrt(_MU_M3_S2 / (a_m**3))

    # Traverse from burn at apogee (M=π) to solved EIP crossing (M=π+n*t_coast).
    result: list[tuple[float, float]] = []
    for i in range(n_points):
        t_coast = coast_s * i / (n_points - 1)
        mean_anom = math.pi + n_mean * t_coast
        e_anom = mean_anom
        for _ in range(10):
            f = e_anom - e * math.sin(e_anom) - mean_anom
            f_prime = 1.0 - e * math.cos(e_anom)
            if abs(f_prime) < 1e-12:
                break
            step = f / f_prime
            e_anom -= step
            if abs(step) < 1e-12:
                break
        r_m = a_m * (1.0 - e * math.cos(e_anom))
        alt_km = r_m / 1000.0 - _R_EARTH_KM
        result.append((t_coast - coast_s, alt_km))
    return result


def compute_deorbit_budget(
    orbit_alt_km: float,
    inclination_change_deg: float,
    eip_alt_km: float,
    eip_fpa_deg: float,
    mass_kg: float,
    isp_s: float | None = None,
    incl_deg: float = 0.0,           # Phase 14 gap B: ABSOLUTE orbit inclination (deg)
    landing_lat_deg: float = 0.0,    # Phase 14 gap B: landing-site latitude (deg N)
) -> DeorbitResult:
    """Compute end-to-end de-orbit ΔV budget and EIP conditions (DEORBIT-01).

    Parameters
    ----------
    orbit_alt_km:
        Circular orbit altitude before the de-orbit burn, km.
    inclination_change_deg:
        Plane-change angle required for the de-orbit maneuver (delta, NOT
        absolute orbit inclination). Default to 0.0 for ISS-adjacent missions.
    eip_alt_km:
        Entry interface point altitude (typically 120 km for LEO re-entry), km.
    eip_fpa_deg:
        Nominal EIP flight-path angle, deg. Reserved for Phase 12 corridor
        integration; not used in Phase 11 ΔV formulas.
    mass_kg:
        Vehicle mass at burn ignition, kg.
    isp_s:
        Specific impulse, s. None for Stage_Ride (passive deorbit, propellant_mass_kg=0).

    Returns
    -------
    DeorbitResult
        Frozen dataclass with 5 ΔV components, propellant mass, EIP velocity,
        coast duration.
    """
    transfer_state = _solve_entry_transfer_state(orbit_alt_km, eip_alt_km, eip_fpa_deg)
    dv_alt = transfer_state.delta_v_altitude_ms
    dv_plane = _delta_v_plane_ms(orbit_alt_km, inclination_change_deg)
    dv_targeting = max(_TARGETING_FRACTION * (dv_alt + dv_plane), _TARGETING_FLOOR_MS)
    dv_margin = _MARGIN_FRACTION * (dv_alt + dv_plane + dv_targeting)
    dv_total = dv_alt + dv_plane + dv_targeting + dv_margin

    # Phase 14 gap B: compute atmosphere-relative EIP velocity.
    # Sentinel logic: skip computation only when BOTH incl_deg and landing_lat_deg are
    # at their default 0.0 AND isp_s is None (legacy/passive-deorbit caller that did not
    # supply inclination data). Any caller that explicitly passes incl_deg or
    # landing_lat_deg — including equatorial missions (incl=0, lat=0) — will receive the
    # correct physics result rather than the 0.0 sentinel.
    # NOTE: incl=0 lat=0 equatorial result is ~7363 m/s (not 0.0). The sentinel is
    # intentionally scoped to legacy callers only. # noqa: E501
    _compute_relative = not (incl_deg == 0.0 and landing_lat_deg == 0.0 and isp_s is None)
    if _compute_relative:
        v_rel_ms = entry_velocity_relative_ms(
            incl_deg,
            landing_lat_deg,
            eip_alt_km,
            inertial_speed_ms=transfer_state.eip_velocity_ms,
        )
    else:
        v_rel_ms = 0.0  # sentinel: not computed (legacy caller, no inclination data)

    return DeorbitResult(
        delta_v_total_ms=dv_total,
        delta_v_plane_ms=dv_plane,
        delta_v_altitude_ms=dv_alt,
        delta_v_targeting_ms=dv_targeting,
        delta_v_margin_ms=dv_margin,
        propellant_mass_kg=_propellant_mass_kg(mass_kg, dv_total, isp_s),
        eip_velocity_ms=transfer_state.eip_velocity_ms,
        coast_duration_min=transfer_state.coast_duration_min,
        eip_velocity_relative_ms=v_rel_ms,
        transfer_apogee_alt_km=transfer_state.transfer_apogee_alt_km,
        transfer_perigee_alt_km=transfer_state.transfer_perigee_alt_km,
        entry_fpa_deg=float(eip_fpa_deg),
    )
