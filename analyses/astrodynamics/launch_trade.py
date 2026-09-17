"""Launch vehicle compatibility trade against a specified landing site (LAUNCH-01).

Evaluates each launch vehicle from data/launch_vehicles.yaml against:
  1. Geometric coverage  — does the orbit inclination reach the landing latitude?
  2. De-orbit physics    — ΔV, coast duration, entry velocity (via deorbit.py formulas,
                           replicated inline to respect sibling isolation rule).
  3. Mass compatibility  — spacecraft mass ≤ vehicle rideshare capacity.

All orbital mechanics use the same constants as visibility.py / deorbit.py.
"""
from __future__ import annotations

import math
from typing import Any

from analyses.astrodynamics.groundtrack import descending_ground_track_azimuth_deg
from analyses.types import LaunchCompatibilityResult, LaunchVehicle

# ── Shared orbital constants (mirrors deorbit.py / visibility.py) ──────────
_MU_KM3_S2 = 398_600.4418
_R_EARTH_KM = 6_371.0
_G0 = 9.80665


def _max_latitude_deg(inclination_deg: float) -> float:
    """Maximum latitude (degrees) reached by a circular orbit with given inclination.

    Prograde (0–90°): max_lat = inclination.
    Retrograde (90–180°): max_lat = 180° – inclination  (orbit passes beyond poles).
    """
    if inclination_deg <= 90.0:
        return inclination_deg
    return 180.0 - inclination_deg


def _deorbit_dv_ms(orbit_alt_km: float, eip_alt_km: float = 120.0) -> float:
    """Hohmann de-orbit ΔV (m/s) from circular orbit to EIP perigee (inline, no cross-import)."""
    r1 = _R_EARTH_KM + orbit_alt_km
    r2 = _R_EARTH_KM + eip_alt_km
    v_circ = math.sqrt(_MU_KM3_S2 / r1) * 1000.0      # m/s
    v_transfer_apo = math.sqrt(2 * _MU_KM3_S2 * r2 / (r1 * (r1 + r2))) * 1000.0
    return v_circ - v_transfer_apo


def _coast_duration_min(orbit_alt_km: float, eip_alt_km: float = 120.0) -> float:
    """Keplerian half-transfer duration (minutes) from burn to EIP."""
    r_apo = (_R_EARTH_KM + orbit_alt_km) * 1000.0   # m
    r_peri = (_R_EARTH_KM + eip_alt_km) * 1000.0
    a = (r_apo + r_peri) / 2.0
    return math.pi * math.sqrt(a ** 3 / (_MU_KM3_S2 * 1e9)) / 60.0


def _entry_velocity_ms(eip_alt_km: float = 120.0) -> float:
    """Circular orbital speed (m/s) at EIP altitude — conservative entry velocity proxy."""
    return math.sqrt(_MU_KM3_S2 / (_R_EARTH_KM + eip_alt_km)) * 1000.0


def load_launch_vehicles(catalogue: list[dict[str, Any]]) -> list[LaunchVehicle]:
    """Deserialise raw YAML list into LaunchVehicle dataclasses."""
    vehicles: list[LaunchVehicle] = []
    for entry in catalogue:
        try:
            vehicles.append(LaunchVehicle(
                name=str(entry["name"]),
                provider=str(entry.get("provider", "")),
                launch_site=str(entry.get("launch_site", "")),
                launch_site_lat_deg=float(entry.get("launch_site_lat_deg", 0.0)),
                launch_site_lon_deg=float(entry.get("launch_site_lon_deg", 0.0)),
                nominal_inclination_deg=float(entry["nominal_inclination_deg"]),
                inclination_min_deg=float(entry.get("inclination_min_deg", entry["nominal_inclination_deg"])),
                inclination_max_deg=float(entry.get("inclination_max_deg", entry["nominal_inclination_deg"])),
                nominal_altitude_km=float(entry["nominal_altitude_km"]),
                altitude_min_km=float(entry.get("altitude_min_km", entry["nominal_altitude_km"])),
                altitude_max_km=float(entry.get("altitude_max_km", entry["nominal_altitude_km"])),
                max_rideshare_mass_kg=float(entry.get("max_rideshare_mass_kg", 0.0)),
                cost_kGBP_estimate=float(entry.get("cost_kGBP_estimate", 0.0)),
                cadence_per_year=int(entry.get("cadence_per_year", 1)),
                trl=int(entry.get("trl", 9)),
                notes=str(entry.get("notes", "")),
            ))
        except (KeyError, ValueError, TypeError):
            continue
    return vehicles


def evaluate_launch_compatibility(
    landing_lat_deg: float,
    landing_lon_deg: float,
    spacecraft_mass_kg: float,
    vehicles: list[LaunchVehicle],
) -> list[LaunchCompatibilityResult]:
    """Evaluate each launch vehicle against the mission landing site and spacecraft mass.

    Parameters
    ----------
    landing_lat_deg:
        Target landing latitude (degrees N).
    landing_lon_deg:
        Target landing longitude (degrees E, negative = west).  Unused in current
        geometry model but stored for future great-circle analysis.
    spacecraft_mass_kg:
        Spacecraft entry mass — checked against rideshare capacity.
    vehicles:
        List of LaunchVehicle objects from the catalogue.

    Returns
    -------
    List of LaunchCompatibilityResult, one per vehicle, in catalogue order.
    """
    results: list[LaunchCompatibilityResult] = []
    for v in vehicles:
        incl = v.nominal_inclination_deg
        alt = v.nominal_altitude_km

        max_lat = _max_latitude_deg(incl)
        margin = max_lat - abs(landing_lat_deg)
        covers = margin >= 0.0

        azimuth = descending_ground_track_azimuth_deg(incl, landing_lat_deg) if covers else float("nan")

        dv = _deorbit_dv_ms(alt)
        coast = _coast_duration_min(alt)
        v_entry = _entry_velocity_ms()

        mass_ok = spacecraft_mass_kg <= v.max_rideshare_mass_kg

        results.append(LaunchCompatibilityResult(
            vehicle_name=v.name,
            provider=v.provider,
            launch_site=v.launch_site,
            nominal_inclination_deg=incl,
            altitude_km=alt,
            max_latitude_deg=round(max_lat, 1),
            landing_lat_margin_deg=round(margin, 1),
            covers_landing_site=covers,
            ground_track_azimuth_deg=round(azimuth, 1) if math.isfinite(azimuth) else azimuth,
            delta_v_ms=round(dv, 1),
            coast_duration_min=round(coast, 1),
            entry_velocity_ms=round(v_entry, 0),
            mass_compatible=mass_ok,
            max_rideshare_mass_kg=v.max_rideshare_mass_kg,
            cadence_per_year=v.cadence_per_year,
            cost_kGBP_estimate=v.cost_kGBP_estimate,
            trl=v.trl,
            notes=v.notes,
            overall_compatible=covers and mass_ok,
        ))
    return results
