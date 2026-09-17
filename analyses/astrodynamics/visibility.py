from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from analyses.astrodynamics.groundtrack import descending_ground_track_azimuth_rad

# ── Module constants (D-04) ────────────────────────────────────────────────
_MU_KM3_S2    = 398_600.4418    # km^3/s^2 — gravitational parameter
_R_EARTH_KM   = 6_371.0         # km — mean Earth radius
_OMEGA_E_RAD_S = 2.0 * math.pi / 86_400.0   # rad/s — Earth rotation rate
_DT_S          = 10.0            # s — orbit integration time step


def _great_circle_rho_rad(lat1_rad: float, lon1_rad: float,
                           lat2_rad: float, lon2_rad: float) -> float:
    """Great-circle central angle (radians) between two points on unit sphere."""
    dlat = lat2_rad - lat1_rad
    dlon = lon2_rad - lon1_rad
    a = math.sin(dlat / 2.0) ** 2 + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(dlon / 2.0) ** 2
    return 2.0 * math.asin(math.sqrt(min(a, 1.0)))


def _elevation_deg(rho_rad: float, orbit_alt_km: float) -> float:
    """Elevation angle (degrees) of spacecraft above station horizon (D-04).

    ε = arcsin((cos(ρ)·(Re+h) − Re) / sqrt(Re² + (Re+h)² − 2Re(Re+h)cos(ρ)))
    where ρ is the Earth central angle between station and sub-satellite point.
    Returns negative values for below-horizon geometries.
    """
    re = _R_EARTH_KM
    h = orbit_alt_km
    reh = re + h
    cos_rho = math.cos(rho_rad)
    numer = cos_rho * reh - re
    denom = math.sqrt(re * re + reh * reh - 2.0 * re * reh * cos_rho)
    if denom < 1e-12:
        return 90.0  # rho = 0: zenith pass
    return math.degrees(math.asin(max(-1.0, min(1.0, numer / denom))))


def _extract_blackout_intervals(
    entry_corridor_path: str,
) -> list[dict[str, float]]:
    """Extract RF blackout time intervals from entry_corridor.json (D-05).

    Uses a two-sided altitude window: plasma sheath forms ~80 km on entry and
    clears ~35 km on descent. The trajectory starts at EIP (120 km), so a simple
    upper-bound check would incorrectly fire at t=0.
    Returns empty list if file absent or key path missing (graceful fallback — Risk 3).
    """
    p = Path(entry_corridor_path)
    if not p.exists():
        return []
    try:
        corridor: dict[str, Any] = json.loads(p.read_text())
    except (json.JSONDecodeError, OSError):
        return []

    # Use first concept found (Stage_Ride or Free_Flyer — both have identical blackout 0–210.2 s)
    for concept_key in corridor:
        entry = corridor[concept_key]
        if not isinstance(entry, dict):
            continue
        nominal = entry.get("sizing_trajectories", {}).get("nominal", {})
        t_arr: list[float] = nominal.get("time_s", [])
        a_arr: list[float] = nominal.get("altitude_km", [])
        if not t_arr or not a_arr or len(t_arr) != len(a_arr):
            continue
        # Plasma sheath forms ~80 km on entry and clears ~35 km on descent;
        # trajectory starts at EIP (120 km) so a simple "> threshold" would fire at t=0.
        _BLACKOUT_UPPER_KM = 80.0
        _BLACKOUT_LOWER_KM = 35.0
        blackout_indices = [
            i for i, a in enumerate(a_arr) if _BLACKOUT_LOWER_KM <= a <= _BLACKOUT_UPPER_KM
        ]
        if blackout_indices:
            return [{"start_s": t_arr[blackout_indices[0]], "end_s": t_arr[blackout_indices[-1]]}]
    return []


def entry_downrange_km_from_corridor(
    corridor_path: str,
    active_concept: str = "",
    nominal_fpa_deg: float = -1.8,
) -> float:
    """Integrate velocity × cos(FPA) along the nominal entry trajectory to get downrange in km.

    Uses the first concept key found if active_concept is absent or not found in the file.
    Returns 0.0 on any read/parse failure.
    """
    p = Path(corridor_path)
    if not p.exists():
        return 0.0
    try:
        data: dict[str, Any] = json.loads(p.read_text())
    except (json.JSONDecodeError, OSError):
        return 0.0

    concept_data: dict[str, Any] = {}
    if active_concept and active_concept in data:
        concept_data = data[active_concept]
    elif data:
        concept_data = next(iter(data.values()), {})

    nominal = (concept_data.get("sizing_trajectories") or {}).get("nominal") or {}
    t_arr: list[float] = nominal.get("time_s", [])
    v_arr: list[float] = nominal.get("velocity_ms", [])
    if not t_arr or not v_arr or len(t_arr) != len(v_arr):
        return 0.0

    cos_fpa = math.cos(math.radians(nominal_fpa_deg))
    downrange_m = 0.0
    for i in range(1, len(t_arr)):
        dt = t_arr[i] - t_arr[i - 1]
        if dt <= 0.0:
            continue
        v_avg = 0.5 * (v_arr[i] + v_arr[i - 1])
        downrange_m += v_avg * cos_fpa * dt
    return downrange_m / 1000.0


def back_calculate_eip(
    recovery_lat_deg: float,
    recovery_lon_deg: float,
    incl_deg: float,
    entry_downrange_km: float,
) -> tuple[float, float]:
    """Back-project EIP position from the recovery zone along the orbital ground track.

    Uses great-circle reverse-projection at the track azimuth for a descending SSO pass.
    Returns (eip_lat_deg, eip_lon_deg).  Falls back to recovery zone if |cos(inc)/cos(lat)| > 1.
    """
    lat1 = math.radians(recovery_lat_deg)
    lon1 = math.radians(recovery_lon_deg)
    inc = math.radians(incl_deg)

    # Descending-pass track azimuth (measured from North, clockwise)
    az_track = descending_ground_track_azimuth_rad(
        inclination_deg=incl_deg,
        latitude_deg=recovery_lat_deg,
    )  # e.g. ~192° for SSO 97.5° at 51.5°N
    # Reverse direction to back-project toward EIP
    az_back = az_track - math.pi             # e.g. ~12° (NNE)

    d_rad = entry_downrange_km / _R_EARTH_KM

    sin_lat1 = math.sin(lat1)
    cos_lat1 = math.cos(lat1)
    sin_d = math.sin(d_rad)
    cos_d = math.cos(d_rad)

    lat2 = math.asin(
        max(-1.0, min(1.0, sin_lat1 * cos_d + cos_lat1 * sin_d * math.cos(az_back)))
    )
    dlon = math.atan2(
        math.sin(az_back) * sin_d * cos_lat1,
        cos_d - sin_lat1 * math.sin(lat2),
    )
    lon2 = lon1 + dlon

    return math.degrees(lat2), math.degrees(lon2)


def ground_track_arc(
    eip_lat_deg: float,
    eip_lon_deg: float,
    incl_deg: float,
    orbit_alt_km: float,
    t_start_s: float,
    t_end_s: float,
    n_points: int = 200,
) -> list[dict[str, float]]:
    """Return sub-satellite ground track points from t_start_s to t_end_s (t=0 is EIP).

    Uses closed-form circular orbit equations anchored at the EIP position.
    Each point is a dict with keys: lat_deg, lon_deg, t_s.
    """
    re = _R_EARTH_KM
    h = orbit_alt_km
    t_period = 2.0 * math.pi * math.sqrt(((re + h) ** 3) / _MU_KM3_S2)
    omega = 2.0 * math.pi / t_period

    inc = math.radians(incl_deg)
    lat_eip = math.radians(eip_lat_deg)
    lon_eip = math.radians(eip_lon_deg)

    # Argument of latitude at EIP (descending pass: π - arcsin(sin(lat)/sin(inc)))
    sin_ratio = max(-1.0, min(1.0, math.sin(lat_eip) / max(math.sin(abs(inc)), 1e-9)))
    u_eip = math.pi - math.asin(sin_ratio)

    if n_points < 2:
        n_points = 2
    dt = (t_end_s - t_start_s) / (n_points - 1)

    points: list[dict[str, float]] = []
    for i in range(n_points):
        t = t_start_s + i * dt
        u = u_eip + omega * t
        lat = math.asin(max(-1.0, min(1.0, math.sin(inc) * math.sin(u))))
        # Longitude anchored at EIP: lon(t) = lon_eip + omega*t*cos(inc) - OMEGA_E*t
        lon = lon_eip + omega * t * math.cos(inc) - _OMEGA_E_RAD_S * t
        # Normalise longitude to [-180, 180]
        lon_deg = math.degrees(lon)
        lon_deg = ((lon_deg + 180.0) % 360.0) - 180.0
        points.append({"lat_deg": math.degrees(lat), "lon_deg": lon_deg, "t_s": t})
    return points


def _phase_for_time(t_s: float, phases: dict[str, Any]) -> str:
    """Return phase label for a given time (seconds from de-orbit burn).

    Falls back to 'unknown' if phases dict empty or no match.
    """
    for phase_name, span in phases.items():
        if isinstance(span, dict):
            start = float(span.get("start_s", float("inf")))
            end = float(span.get("end_s", float("-inf")))
            if start <= t_s <= end:
                return phase_name
    return "unknown"


def compute_contact_windows(
    orbit_alt_km: float,
    inc_deg: float,
    stations: list[dict[str, Any]],
    phases: dict[str, Any],
    entry_corridor_path: str = "outputs/entry_corridor.json",
    blackout_intervals: Sequence[Mapping[str, float]] | None = None,
) -> dict[str, Any]:
    """Compute ground station contact windows for all stations (VIS-01 / D-04).

    Circular spherical Earth orbit model. Steps through three orbital periods at
    _DT_S=10 s resolution. Sub-satellite point uses analytical circular orbit
    (no J2, no SGP4). Returns per-station windows and blackout intervals.

    Return structure matches D-06 JSON spec (station-keyed dict):
    {
        "<station_name>": {
            "windows": [{"start_s": float, "end_s": float, "phase": str}],
            "blackout_intervals": [{"start_s": float, "end_s": float}],
            "max_elevation_deg": float,
            "total_contact_min": float,
        }
    }

    Parameters
    ----------
    orbit_alt_km:
        Circular orbit altitude, km.
    inc_deg:
        Orbital inclination, degrees.
    stations:
        List of station dicts with keys: name, lat_deg, lon_deg, min_elevation_deg.
    phases:
        Dict mapping phase name to {"start_s": float, "end_s": float} relative to de-orbit burn.
    entry_corridor_path:
        Path to entry_corridor.json (D-05 blackout source). Graceful fallback if absent.
    """
    re = _R_EARTH_KM
    h = orbit_alt_km
    # Orbital period (circular orbit)
    t_period_s = 2.0 * math.pi * math.sqrt(((re + h) ** 3) / _MU_KM3_S2)

    inc_rad = math.radians(inc_deg)
    omega = 2.0 * math.pi / t_period_s   # mean motion (rad/s)

    # Simulate 3 full orbits to capture all contact opportunities. The returned
    # totals describe this analysis sample; they are not daily operational rates.
    n_steps = int(3 * t_period_s / _DT_S)
    # t_offset: de-orbit burn epoch (seconds before EIP).  Keplerian half-transfer
    # from orbit_alt_km to standard EIP altitude 120 km (sibling isolation — no import
    # from knowledge.deorbit; replicate the formula inline).
    _eip_alt_km = 120.0
    _r_apo  = _R_EARTH_KM + orbit_alt_km
    _r_peri = _R_EARTH_KM + _eip_alt_km
    _a_transfer = (_r_apo + _r_peri) / 2.0
    _t_transfer = 2.0 * math.pi * math.sqrt(_a_transfer ** 3 / _MU_KM3_S2)
    t_offset_s = -_t_transfer / 2.0  # burn = half-transfer before EIP
    # Prefer intervals supplied by the caller. The pipeline passes them from the
    # in-memory entry-corridor artefact, because reading the file here made RF
    # blackout evidence depend on directory state: on a cold run the file did not
    # exist yet and the intervals were silently dropped, while a warm run picked up
    # the *previous* run's file. See ADR-0006 rule 3 and the Arc C3 execution log.
    # The path fallback remains for post-run consumers that legitimately read the
    # completed artefact off disk.
    resolved_blackout = (
        [dict(interval) for interval in blackout_intervals]
        if blackout_intervals is not None
        else _extract_blackout_intervals(entry_corridor_path)
    )

    result: dict[str, Any] = {}

    for station in stations:
        station_name: str = str(station.get("name", "unknown"))
        st_lat_rad = math.radians(float(station.get("lat_deg", 0.0)))
        st_lon_rad = math.radians(float(station.get("lon_deg", 0.0)))
        min_el_deg = float(station.get("min_elevation_deg", 5.0))

        windows: list[dict[str, Any]] = []
        max_el_deg = 0.0
        in_window = False
        window_start_s = 0.0

        for i in range(n_steps):
            t_s = t_offset_s + i * _DT_S
            # Sub-satellite latitude (circular orbit, no J2)
            lat_ss_rad = math.asin(max(-1.0, min(1.0, math.sin(inc_rad) * math.sin(omega * (t_s - t_offset_s)))))
            # Sub-satellite longitude (includes Earth rotation)
            lon_ss_rad = math.radians(0.0) + omega * (t_s - t_offset_s) * math.cos(inc_rad) - _OMEGA_E_RAD_S * (t_s - t_offset_s)

            rho_rad = _great_circle_rho_rad(st_lat_rad, st_lon_rad, lat_ss_rad, lon_ss_rad)
            el_deg = _elevation_deg(rho_rad, orbit_alt_km)

            if el_deg >= min_el_deg:
                if not in_window:
                    in_window = True
                    window_start_s = t_s
                max_el_deg = max(max_el_deg, el_deg)
            else:
                if in_window:
                    in_window = False
                    phase_label = _phase_for_time((window_start_s + t_s) / 2.0, phases)
                    windows.append({
                        "start_s": round(window_start_s, 1),
                        "end_s": round(t_s, 1),
                        "phase": phase_label,
                    })

        # Close any open window at end of simulation
        if in_window:
            t_end = t_offset_s + n_steps * _DT_S
            phase_label = _phase_for_time((window_start_s + t_end) / 2.0, phases)
            windows.append({
                "start_s": round(window_start_s, 1),
                "end_s": round(t_end, 1),
                "phase": phase_label,
            })

        total_contact_s = sum(w["end_s"] - w["start_s"] for w in windows)
        result[station_name] = {
            "windows": windows,
            "blackout_intervals": resolved_blackout,
            "max_elevation_deg": round(max_el_deg, 2),
            "total_contact_min": round(total_contact_s / 60.0, 2),
        }

    return result


def write_visibility_json(
    results: dict[str, Any],
    output_path: str = "outputs/visibility.json",
) -> None:
    """Write visibility results dict to JSON file (D-06).

    Parameters
    ----------
    results:
        Dict as returned by the process layer after wrapping per-concept:
        {"Stage_Ride": {station: {...}}, "Free_Flyer": {station: {...}}}.
    output_path:
        Destination file path (default: outputs/visibility.json).
    """
    Path(output_path).write_text(json.dumps(results, indent=2))
