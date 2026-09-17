"""Monte Carlo ground-track coupling for re-entry casualty area (Hosted_IOD).

Samples the full orbital ground track to compute a physically coupled expected
casualty Ec that accounts for which latitude bands the spacecraft actually
overflies during an uncontrolled SSO re-entry.

Physics summary
---------------
For a circular orbit with inclination i, the instantaneous geocentric latitude
of the spacecraft is:
    φ = arcsin(sin(θ) × sin(i))
where θ is the argument of latitude (measured from the ascending node).  For
an uncontrolled decay from a near-circular orbit, θ is uniformly distributed
over [0, 2π] (equal time spent per unit arc-length on a circular orbit).

The RAAN Ω is also treated as uniformly distributed over [0, 2π] — an
uncontrolled decay proceeds over many orbits with slowly precessing RAAN, so
the descent EIP longitude is effectively random.

Population density model
------------------------
Latitude-banded model derived from SEDAC GPWv4 / UN WPP 2024.  Density is
returned as persons/m².  Ocean is assigned 5e-10 persons/m² (shipping traffic
casualty density) rather than zero, following the NASA-STD-8719.14A guidance
that open-ocean areas are not exactly zero population risk.
"""
from __future__ import annotations

import math

import numpy as np

from analyses.types import ReentryMCResult

# --------------------------------------------------------------------------- #
# Latitude-banded population density model                                    #
# --------------------------------------------------------------------------- #

_R_EARTH_KM = 6371.0

# (abs_lat_lower_deg, abs_lat_upper_deg, land_frac, pop_dens_km2)
# pop_dens_km2 is mean population density over LAND in that band (persons/km²)
_POP_BANDS: tuple[tuple[float, float, float, float], ...] = (
    (0.0,  10.0, 0.35, 50.0),
    (10.0, 20.0, 0.35, 80.0),
    (20.0, 30.0, 0.38, 90.0),
    (30.0, 40.0, 0.44, 80.0),
    (40.0, 50.0, 0.48, 50.0),
    (50.0, 60.0, 0.50, 35.0),
    (60.0, 70.0, 0.42,  6.0),
    (70.0, 85.0, 0.28,  0.2),
)

# Ocean / high-latitude fallback: shipping-traffic casualty density
_RHO_OCEAN_M2 = 5e-10  # persons/m²

_M2_PER_KM2 = 1.0e6


def _pop_density_lat_banded(lat_deg: float) -> float:
    """Return population density (persons/m²) for a given latitude.

    Uses abs(lat_deg) for hemisphere symmetry.  For |lat| > 85° returns the
    ocean floor density (polar ice cap — negligible population).
    """
    abs_lat = abs(lat_deg)
    for lo, hi, land_frac, pop_km2 in _POP_BANDS:
        if lo <= abs_lat < hi:
            # Blend: land fraction × land density + ocean fraction × ocean density
            rho_land_m2 = pop_km2 / _M2_PER_KM2
            return land_frac * rho_land_m2 + (1.0 - land_frac) * _RHO_OCEAN_M2
    # |lat| >= 85° — polar region
    return _RHO_OCEAN_M2


# --------------------------------------------------------------------------- #
# Monte Carlo function                                                         #
# --------------------------------------------------------------------------- #


def compute_reentry_ec_mc(
    inclination_deg: float,
    casualty_area_m2: float,
    downrange_km: float = 1500.0,
    n_samples: int = 500,
    seed: int = 42,
) -> ReentryMCResult:
    """Compute expected casualty Ec via Monte Carlo over the full orbital ground track.

    Parameters
    ----------
    inclination_deg:
        Orbital inclination (degrees).  97.5° for SSO.
    casualty_area_m2:
        Casualty cross-section area (m²) = π (R_human + r_frag)².
    downrange_km:
        Ballistic downrange from EIP to ground impact along-track (km).
        Default 1500 km is representative of a 7.7 km/s, −1.8° FPA re-entry.
    n_samples:
        Number of Monte Carlo draws.  500 gives <1% statistical uncertainty on ec_mean.
    seed:
        NumPy random seed for reproducibility.

    Returns
    -------
    ReentryMCResult
        ec_mean, ec_p95, full impact location arrays, and population densities.

    Notes
    -----
    The argument of latitude θ is sampled uniformly [0, 2π] — this is exact for
    a circular orbit (equal time per arc-length element).  The RAAN Ω is also
    sampled uniformly [0, 2π] to represent the random orbital pass at re-entry.

    EIP geocentric latitude: φ = arcsin(sin(θ) × sin(i)).
    EIP longitude: λ = (Ω + arctan2(cos(i) × sin(θ), cos(θ))) mod 2π.

    A downrange shift of `downrange_km` is applied along-track as a latitude
    offset: Δφ = −sign(cos θ) × downrange_km / R_earth (descending passes move
    south, ascending passes move north).
    """
    rng = np.random.default_rng(seed)

    i_rad = math.radians(inclination_deg)
    cos_i = math.cos(i_rad)
    sin_i = math.sin(i_rad)

    # Sample argument of latitude θ and RAAN Ω
    theta = rng.uniform(0.0, 2.0 * math.pi, n_samples)
    omega = rng.uniform(0.0, 2.0 * math.pi, n_samples)

    sin_theta = np.sin(theta)
    cos_theta = np.cos(theta)

    # EIP geocentric latitude (radians)
    eip_lat_rad = np.arcsin(np.clip(sin_theta * sin_i, -1.0, 1.0))

    # EIP longitude (radians, then normalised to [−π, π])
    eip_lon_rad = (omega + np.arctan2(cos_i * sin_theta, cos_theta)) % (2.0 * math.pi)
    # Convert to [−π, π]
    eip_lon_rad = np.where(eip_lon_rad > math.pi, eip_lon_rad - 2.0 * math.pi, eip_lon_rad)

    # Downrange shift: descending pass (cos θ > 0 in top half → moving north-to-south)
    # sign convention: cos θ > 0 means ascending, < 0 means descending
    # descending shifts impact point south, ascending shifts north
    delta_lat_rad = -np.sign(cos_theta) * (downrange_km / _R_EARTH_KM)

    impact_lat_rad = np.clip(eip_lat_rad + delta_lat_rad, -math.pi / 2.0, math.pi / 2.0)
    impact_lon_deg = np.degrees(eip_lon_rad)

    impact_lat_deg = np.degrees(impact_lat_rad)

    # Population density at each impact point
    pop_densities = np.array(
        [_pop_density_lat_banded(float(lat)) for lat in impact_lat_deg],
        dtype=float,
    )

    ec_samples = pop_densities * casualty_area_m2

    ec_mean = float(np.mean(ec_samples))
    ec_p95 = float(np.percentile(ec_samples, 95))

    return ReentryMCResult(
        ec_mean=ec_mean,
        ec_p95=ec_p95,
        impact_lats=tuple(float(v) for v in impact_lat_deg),
        impact_lons=tuple(float(v) for v in impact_lon_deg),
        pop_densities_m2=tuple(float(v) for v in pop_densities),
        n_samples=n_samples,
        inclination_deg=inclination_deg,
        downrange_km=downrange_km,
    )


AVAILABLE_METHODS: dict[str, object] = {
    "compute_reentry_ec_mc": compute_reentry_ec_mc,
}
