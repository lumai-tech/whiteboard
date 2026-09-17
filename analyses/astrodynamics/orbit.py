from __future__ import annotations

import math
from collections.abc import Callable

from analyses.types import OrbitalResult

# Module constants (PHYS-31).
_MU_EARTH_M3_S2 = 3.986004418e14   # m^3/s^2 — standard gravitational parameter (Earth)
_R_EARTH_M = 6_371_000.0           # m — mean equatorial radius (matches power.py geodetic constant in km)
_SOLAR_CONSTANT_W_M2 = 1361.0      # W/m^2 — AM0 solar irradiance at 1 AU (matches power.py size_solar_array)
_RAD_DOSE_BASE_RAD_DAY = 10.0      # rad/day — empirical base dose at 400 km LEO (1 mm Al shielding)
_RAD_DOSE_BASE_ALT_KM = 400.0      # km — reference altitude for radiation scaling law


def orbital_period(alt_km: float) -> OrbitalResult:
    """Compute LEO orbital environment scalars for circular orbit. PHYS-31.

    Bundles four orbital outputs into a single OrbitalResult to minimise
    callsite boilerplate in the Phase 7 dual-loop MDA. Internally invokes
    eclipse_fraction(alt_km, beta_deg=0.0), solar_flux(alt_km), and
    radiation_dose_rate(alt_km). Use beta_deg=0.0 default — callers
    needing a non-zero beta should call eclipse_fraction() directly and
    construct OrbitalResult themselves if they want the bundle.

    T = 2 * pi * sqrt((R_e + h)^3 / mu_earth)

    Parameters
    ----------
    alt_km:
        Circular orbit altitude above Earth's surface, kilometres (>= 0).

    Returns
    -------
    OrbitalResult
        period_s, eclipse_fraction (beta=0), solar_flux_W_m2, radiation_dose_rate_rad_day.
    """
    R_orbit_m = _R_EARTH_M + alt_km * 1000.0  # noqa: N806  # R = radius symbol, m = metres
    T_orbit_s = 2.0 * math.pi * math.sqrt(R_orbit_m**3 / _MU_EARTH_M3_S2)  # noqa: N806  # T = period symbol (Kepler), s = seconds
    return OrbitalResult(
        period_s=T_orbit_s,
        eclipse_fraction=eclipse_fraction(alt_km, 0.0),
        solar_flux_W_m2=solar_flux(alt_km),
        radiation_dose_rate_rad_day=radiation_dose_rate(alt_km),
    )


def eclipse_fraction(alt_km: float, beta_deg: float = 0.0) -> float:
    """Geometric eclipse fraction with beta-angle correction. PHYS-31.

    Uses the standard cylindrical Earth-shadow model for circular orbits:
        rho = asin(R_e / (R_e + h))           [half-angle subtended by Earth, radians]
        If |beta_deg| >= degrees(rho):  no eclipse, return 0.0
        Else: ef = (1/pi) * acos(cos(rho) / cos(beta_rad))

    Result is clamped to [0.0, 0.5] (max physical eclipse for circular orbit).

    This SUPERSEDES the v1 knowledge/power.py eclipse_fraction() which
    ignored beta angle. v1 remains for the existing entry-loop MDA.

    Parameters
    ----------
    alt_km:
        Circular orbit altitude, km (>= 0).
    beta_deg:
        Sun-orbit-plane beta angle, degrees. Default 0.0 (worst-case eclipse).

    Returns
    -------
    float
        Eclipse fraction in [0.0, 0.5].
    """
    R_orbit_m = _R_EARTH_M + alt_km * 1000.0  # noqa: N806  # R = radius symbol, m = metres
    rho_rad = math.asin(_R_EARTH_M / R_orbit_m)
    beta_rad = math.radians(beta_deg)
    # No eclipse if beta angle exceeds Earth's apparent half-angle from spacecraft.
    if abs(beta_rad) >= rho_rad:
        return 0.0
    cos_ratio = math.cos(rho_rad) / math.cos(beta_rad)
    # Clamp argument of acos to [-1, 1] to guard against floating-point drift.
    cos_ratio = max(-1.0, min(1.0, cos_ratio))
    ef = math.acos(cos_ratio) / math.pi
    return max(0.0, min(0.5, ef))


def solar_flux(alt_km: float) -> float:
    """Solar irradiance at LEO altitude. PHYS-31.

    Returns the AM0 solar constant (1361 W/m^2). At LEO the spacecraft-Sun
    distance is negligibly different from 1 AU (~0.000003 % variation), so
    the altitude correction is below this fidelity level. The alt_km
    parameter is accepted for API symmetry with eclipse_fraction and
    radiation_dose_rate; it is intentionally unused.

    Parameters
    ----------
    alt_km:
        Orbit altitude, km. Accepted but not used at this fidelity level.

    Returns
    -------
    float
        Solar flux at spacecraft, W/m^2.
    """
    del alt_km  # silence unused-arg linters; intentional API symmetry
    return _SOLAR_CONSTANT_W_M2


def radiation_dose_rate(alt_km: float) -> float:
    """Trapped-radiation dose rate in LEO. PHYS-31.

    Empirical scaling law:
        dose_rad_day = 10 rad/day * (alt_km / 400.0)^1.5
    Base dose ~10 rad/day at 400 km behind 1 mm Al shielding (representative
    equatorial LEO). Full SHIELDOSE analysis is out of scope at pre-phase-0
    fidelity. For alt_km == 0, returns 0.0 (no trapped-radiation flux at
    sea level).

    Parameters
    ----------
    alt_km:
        Circular orbit altitude, km (>= 0).

    Returns
    -------
    float
        Daily absorbed dose rate, rad/day (>= 0).
    """
    if alt_km <= 0.0:
        return 0.0
    return _RAD_DOSE_BASE_RAD_DAY * math.pow(alt_km / _RAD_DOSE_BASE_ALT_KM, 1.5)


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "orbital_period": orbital_period,
    "eclipse_fraction": eclipse_fraction,
    "solar_flux": solar_flux,
    "radiation_dose_rate": radiation_dose_rate,
}
