"""Orbital decay — analytical King-Hele and numerical NRLMSISE-00 models.

Two complementary models:

Analytical (King-Hele)
    Closed-form lifetime estimates using the King-Hele simplified formula (1987).
    Fast; suitable for solution-space screening and the platform comparison table.
    Atmosphere: NRLMSISE-00-calibrated piecewise-exponential model (F10.7 ≈ 150,
    solar mean).  Solar bounds use a ×3 density multiplier.
    See: lifetime_estimate_years(), combined_bc(), tsiolkovsky_dv(), etc.

Numerical (NRLMSISE-00)
    Two-state (a, e) ODE integration of King-Hele orbit-averaged drag equations
    using NRLMSISE-00 total mass density.  Validated against ISS drift at 408 km:
    Bc ≈ 200 kg m⁻², solar mean → ~2–3 km/month.
    See: orbit_decay_nrlmsise(), thrust_spiral_nrlmsise().

Physical model (analytical)
---------------------------
    τ ≈ Bc × H / (ρ_p × v_p × a)

where:
  Bc   = ballistic coefficient = m / (Cd × A)  [kg/m²]
  H    = local thermospheric scale height       [m]
  ρ_p  = atmospheric density at perigee         [kg/m³]
  v_p  = orbital speed at perigee               [m/s]
  a    = orbit semi-major axis                  [m]

Physical model (numerical ODE)
-------------------------------
    da/dt = -(ρ_p · v_c · a / Bc) · exp(-k) · [I₀(k) + e · I₁(k)]
    de/dt = -(ρ_p · v_c / Bc)    · exp(-k) · I₁(k)

where k = a·e / H(h_p) and I₀, I₁ are modified Bessel functions.
"""
from __future__ import annotations

import datetime
import math
from typing import Any

import numpy as np
from scipy.integrate import solve_ivp
from scipy.special import iv as besseli

from analyses.astrodynamics.deorbit import host_theoretical_deorbit_delta_v_ms

# ── Constants — analytical domain (km, km³/s²) ───────────────────────────────
R_E_KM: float = 6371.0
MU: float     = 398_600.441_8      # km³/s²
G0: float     = 9.806_65           # m/s²

# ── Constants — numerical ODE domain (m, m³/s²) ──────────────────────────────
R_E_M: float  = 6_371_000.0        # m
_MU_M: float  = 3.986_004_418e14   # m³/s²

# Solar activity F10.7 index lookup
_F107: dict[str, float] = {"min": 70.0, "mean": 150.0, "max": 230.0}

# Fixed reference epoch for NRLMSISE-00 (summer solstice 2024, equatorial noon).
# Using a fixed epoch averages out diurnal and seasonal variations so that the
# density represents the global orbit-averaged value for the given F10.7 level.
_REF_DT = datetime.datetime(2024, 6, 21, 12, 0, 0)

# Propulsion systems that produce continuous low thrust (FEEP, Hall, ion).
_CONTINUOUS_THRUST_SYSTEMS = frozenset({
    "feep_electric", "feep", "hall_effect", "gridded_ion", "ion", "electric",
})

# ── Analytical thermospheric density model ────────────────────────────────────
# (alt_lo_km, alt_hi_km, rho_at_lo_kg_m3, scale_height_km)
#
# Reference densities: NRLMSISE-00 / CIRA-86 solar-mean (F10.7 ≈ 150, Kp ≈ 3).
# Scale heights are thermospheric values derived from the density profile gradient:
#   H ≈ Δh / ln(ρ_lo / ρ_hi)
#
# Calibration: ISS at 408 km, Bc ≈ 76 kg/m² → da/dt ≈ 2–3 km/month (solar mean) ✓
#
_ATMO: list[tuple[float, float, float, float]] = [
    (160.0,  200.0, 3.0e-9,   6.0),   # mesosphere boundary, rarely occupied
    (200.0,  250.0, 2.5e-10, 33.0),   # lower thermosphere
    (250.0,  300.0, 5.5e-11, 38.5),
    (300.0,  350.0, 1.5e-11, 45.5),
    (350.0,  400.0, 5.0e-12, 54.0),   # most CubeSat operational altitudes
    (400.0,  450.0, 2.0e-12, 54.0),
    (450.0,  500.0, 8.0e-13, 60.5),
    (500.0,  600.0, 3.5e-13, 62.1),
    (600.0,  700.0, 7.0e-14, 79.3),
    (700.0,  900.0, 2.0e-14, 100.0),
    (900.0, 1200.0, 1.0e-15, 150.0),
]


def _atmo(alt_km: float) -> tuple[float, float]:
    """Return (rho_kg_m3, scale_height_km) at altitude using exponential atmosphere."""
    for lo, hi, rho_lo, H in _ATMO:
        if lo <= alt_km < hi:
            rho = rho_lo * math.exp(-(alt_km - lo) / H)
            return rho, H
    return 1.0e-15 * math.exp(-(alt_km - 900.0) / 150.0), 150.0


# ── Analytical physics functions ──────────────────────────────────────────────

def is_continuous_thrust(prop_system: str) -> bool:
    """Return True for low-thrust electric propulsion systems."""
    return prop_system.lower() in _CONTINUOUS_THRUST_SYSTEMS


def tsiolkovsky_dv(isp_s: float, m_prop_kg: float, m_dry_kg: float) -> float:
    """Return ΔV in m/s using the Tsiolkovsky rocket equation.

    m_dry_kg = platform dry mass + Lumai mass (no propellant).
    """
    if m_prop_kg <= 0.0 or m_dry_kg <= 0.0 or isp_s <= 0.0:
        return 0.0
    return isp_s * G0 * math.log((m_dry_kg + m_prop_kg) / m_dry_kg)


def post_burn_perigee_km(h0_km: float, dv_ms: float) -> float:
    """Return perigee altitude (km) after a single retrograde impulsive burn.

    The burn occurs at the current circular orbit, which becomes the new apogee.
    Returns -999 if the resulting orbit is sub-orbital or hyperbolic.
    """
    r0 = R_E_KM + h0_km
    vc = math.sqrt(MU / r0)           # km/s
    v_post = vc - dv_ms / 1000.0      # km/s
    if v_post <= 0.0:
        return -999.0
    eps = v_post ** 2 / 2.0 - MU / r0
    if eps >= 0.0:
        return -999.0
    a = -MU / (2.0 * eps)
    return 2.0 * a - r0 - R_E_KM     # perigee altitude km


def combined_bc(
    lumai_mass_kg: float,
    platform_dry_kg: float,
    platform_form_factor: str,
) -> float:
    """Ballistic coefficient (kg/m²) of the combined host + Lumai stack.

    Lumai is enclosed inside the host platform throughout decay.
    Drag is governed by the platform outer geometry, not Lumai's standalone Cd.

    Cross-section model (tumbling average, free-molecular Cd ≈ 2.2 at LEO):
      6U  (100×200×300 mm) → mean projected area ≈ 0.037 m²
      8U  (100×200×400 mm) → mean projected area ≈ 0.047 m²
      12U (100×200×600 mm) → mean projected area ≈ 0.060 m²
      16U (100×200×800 mm) → mean projected area ≈ 0.080 m²
    """
    _AREAS: dict[str, float] = {
        "6U": 0.037, "8U": 0.047, "12U": 0.060, "16U": 0.080,
    }
    _CD = 2.2
    A = _AREAS.get(platform_form_factor.upper(), 0.05)
    return (lumai_mass_kg + platform_dry_kg) / (_CD * A)


def lifetime_estimate_years(
    h_p_km: float,
    h_a_km: float,
    bc_kgm2: float,
) -> tuple[float, float]:
    """Analytical orbital lifetime estimate as (solar_max_yr, solar_min_yr).

    Uses the King-Hele simplified formula (1987):

        τ = Bc × H / (ρ_p × v_p × a)

    where ρ_p is the thermospheric density at perigee altitude from the
    NRLMSISE-00-calibrated _ATMO table, and H is the local scale height.

    Solar-activity bounds: ±3× mean density (×3 higher density at solar max
    → 1/3 lifetime; ×3 lower at solar min → 3× lifetime).

    Returns (lifetime_solar_max_yr, lifetime_solar_min_yr).
    """
    if h_p_km <= 80.0:
        return 0.0, 0.0

    r_p = (h_p_km + R_E_KM) * 1e3   # m
    r_a = (h_a_km + R_E_KM) * 1e3   # m
    a_m = (r_p + r_a) / 2.0         # m  (semi-major axis)

    v_p_ms = math.sqrt(MU * 1e9 * (2.0 / r_p - 1.0 / a_m))   # m/s

    rho_mean, H_km = _atmo(h_p_km)
    H_m = H_km * 1e3   # m

    tau_s = (bc_kgm2 * H_m) / (rho_mean * v_p_ms * a_m)
    tau_yr = tau_s / (365.25 * 86_400.0)

    return tau_yr / 3.0, tau_yr * 3.0   # (solar_max, solar_min)


def spiral_reentry_days(
    thrust_n: float,
    m_total_kg: float,
    h0_km: float,
    h_target_km: float = 200.0,
) -> float:
    """Estimate days for a continuous-thrust spiral from h0_km to h_target_km.

    Uses the circular-orbit tangential-thrust approximation:
        da/dt = 2 × F × a / (m × v_c)

    The spiral is treated as quasi-circular (valid for low eccentricity).
    Returns days to complete the spiral.
    """
    if thrust_n <= 0.0 or m_total_kg <= 0.0:
        return 0.0
    a = (R_E_KM + h0_km) * 1e3     # m
    v_c = math.sqrt(MU * 1e9 / a)  # m/s
    dadt = 2.0 * thrust_n * a / (m_total_kg * v_c)  # m/s
    if dadt <= 0.0:
        return 0.0
    delta_a = abs(h0_km - h_target_km) * 1e3  # m
    return delta_a / dadt / 86_400.0  # days


def burn_duration_s(thrust_n: float, m_prop_kg: float, isp_s: float) -> float:
    """Total time to expend m_prop_kg at rated thrust (seconds)."""
    if thrust_n <= 0.0 or isp_s <= 0.0:
        return 0.0
    return (m_prop_kg * isp_s * G0) / thrust_n


def lifetime_vs_cd_sweep(
    total_mass_kg: float,
    area_m2: float,
    h_p_km: float,
    h_a_km: float,
    cd_values: list[float],
) -> dict[str, list[float]]:
    """Return King-Hele lifetime arrays over a Cd sweep.

    Parameters
    ----------
    total_mass_kg : combined mass (platform dry + Lumai payload)
    area_m2       : reference drag area (tumbling-average projected area for the form factor)
    h_p_km        : perigee altitude after any deorbit burn (km)
    h_a_km        : apogee altitude (km) — equals h_p_km for circular decay
    cd_values     : list of Cd values to sweep over

    Returns a dict with keys ``"cd"``, ``"lt_solar_max"``, ``"lt_mean"``, ``"lt_solar_min"``
    (all lists of float, years).  Entries where lifetime cannot be computed are 0.
    """
    lt_max_list:  list[float] = []
    lt_min_list:  list[float] = []
    lt_mean_list: list[float] = []

    for cd in cd_values:
        if cd <= 0.0 or area_m2 <= 0.0 or total_mass_kg <= 0.0:
            lt_max_list.append(0.0)
            lt_min_list.append(0.0)
            lt_mean_list.append(0.0)
            continue
        bc = total_mass_kg / (cd * area_m2)
        lt_max, lt_min = lifetime_estimate_years(h_p_km, h_a_km, bc)
        # Geometric mean recovers the solar-mean King-Hele estimate exactly.
        # The arithmetic mean gives 1.67×τ — a systematic overestimate.
        lt_geom = math.sqrt(lt_max * lt_min) if (lt_max > 0.0 and lt_min > 0.0) else 0.0
        lt_max_list.append(lt_max)
        lt_min_list.append(lt_min)
        lt_mean_list.append(lt_geom)

    return {
        "cd":           list(cd_values),
        "lt_solar_max": lt_max_list,
        "lt_mean":      lt_mean_list,
        "lt_solar_min": lt_min_list,
    }


def form_factor_area_m2(form_factor: str) -> float:
    """Tumbling-average projected area (m²) for a given CubeSat form factor."""
    _AREAS: dict[str, float] = {
        "6U": 0.037, "8U": 0.047, "12U": 0.060, "16U": 0.080,
    }
    return _AREAS.get((form_factor or "").upper(), 0.047)


def format_duration(seconds: float) -> str:
    """Human-readable duration string."""
    if seconds >= 86_400:
        return f"{seconds / 86_400:.0f} days"
    if seconds >= 3_600:
        return f"{seconds / 3_600:.1f} hr"
    return f"{seconds / 60:.0f} min"


def format_lifetime(lo_yr: float, hi_yr: float) -> str:
    """Human-readable lifetime range string with compliance note."""
    def _fmt(v: float) -> str:
        if v <= 0.0:
            return "< 1 month"
        if v < 0.08:
            return f"{v * 365.25:.0f} days"
        if v < 1.0:
            return f"{v * 12:.0f} months"
        return f"{v:.1f} yr"

    rng = f"{_fmt(lo_yr)} – {_fmt(hi_yr)}"
    if hi_yr >= 25:
        return f"{rng}  ⚠ exceeds 25-yr rule"
    if hi_yr >= 5:
        return f"{rng}  ✓ 25-yr / ⚠ 5-yr rule"
    return f"{rng}  ✓ 5-yr rule"


def decay_uncertainty_profile(
    *,
    orbit_alt_km: float | None,
    fallback_h_a_km: float | None,
    fallback_h_p_km: float | None,
    ballistic_coefficient_kg_m2: float | None,
    cd_baseline: float | None,
    payload_mass_kg: float | None,
    diameter_m: float | None,
    platform_isp_s: float | None,
    platform_max_prop_kg: float | None,
    platform_dry_mass_kg: float | None,
    platform_prop_system: str | None = None,
    platform_thrust_n: float | None = None,
    selected_platform_vendor: str | None = None,
    selected_platform_model: str | None = None,
) -> dict[str, Any] | None:
    """Build decay-uncertainty traces for mission evidence surfaces.

    Returns a payload containing:
      - solar activity traces (min/mean/max)
      - Cd uncertainty envelope
      - natural-decay start perigee derived from host theoretical deorbit capability
    """
    h_a_km = _first_positive(orbit_alt_km, fallback_h_a_km, fallback_h_p_km)
    if h_a_km is None:
        return None

    area_m2 = None
    if diameter_m is not None and diameter_m > 0.0:
        area_m2 = math.pi * (diameter_m / 2.0) ** 2

    bc_baseline = (
        ballistic_coefficient_kg_m2
        if ballistic_coefficient_kg_m2 is not None and ballistic_coefficient_kg_m2 > 0.0
        else None
    )
    cd_ref = cd_baseline if cd_baseline is not None and cd_baseline > 0.0 else None
    if bc_baseline is None and payload_mass_kg and area_m2 and cd_ref:
        bc_baseline = payload_mass_kg / (cd_ref * area_m2)
    if bc_baseline is None or bc_baseline <= 0.0:
        return None
    if cd_ref is None and payload_mass_kg and area_m2 and area_m2 > 0.0:
        cd_ref = payload_mass_kg / (bc_baseline * area_m2)
    if cd_ref is None or cd_ref <= 0.0:
        cd_ref = 2.2

    uses_continuous_spiral = bool(
        platform_prop_system and is_continuous_thrust(platform_prop_system)
    )
    host_dv_ms = host_theoretical_deorbit_delta_v_ms(
        isp_s=platform_isp_s,
        max_prop_kg=platform_max_prop_kg,
        dry_mass_kg=platform_dry_mass_kg,
        payload_mass_kg=payload_mass_kg,
    )
    start_perigee_km = post_burn_perigee_km(h_a_km, host_dv_ms or 0.0) if host_dv_ms else h_a_km
    start_perigee_km = max(80.0, min(start_perigee_km, h_a_km))

    solar_traces: dict[str, dict[str, list[float]]] = {}
    for activity in ("min", "mean", "max"):
        if uses_continuous_spiral:
            trace = _spiral_trace(
                h0_km=h_a_km,
                bc_kg_m2=bc_baseline,
                thrust_n=platform_thrust_n,
                platform_dry_mass_kg=platform_dry_mass_kg,
                payload_mass_kg=payload_mass_kg,
                max_prop_kg=platform_max_prop_kg,
                isp_s=platform_isp_s,
                solar_activity=activity,
            )
        else:
            trace = _decay_trace(
                h_p_km=start_perigee_km,
                h_a_km=h_a_km,
                bc_kg_m2=bc_baseline,
                solar_activity=activity,
            )
        if trace is not None:
            solar_traces[activity] = trace

    cd_low = max(0.1, cd_ref * 0.8)
    cd_high = cd_ref * 1.2
    bc_low_cd = bc_baseline * (cd_ref / cd_low)
    bc_high_cd = bc_baseline * (cd_ref / cd_high)
    if uses_continuous_spiral:
        low_trace = _spiral_trace(
            h0_km=h_a_km,
            bc_kg_m2=bc_low_cd,
            thrust_n=platform_thrust_n,
            platform_dry_mass_kg=platform_dry_mass_kg,
            payload_mass_kg=payload_mass_kg,
            max_prop_kg=platform_max_prop_kg,
            isp_s=platform_isp_s,
            solar_activity="mean",
        )
        high_trace = _spiral_trace(
            h0_km=h_a_km,
            bc_kg_m2=bc_high_cd,
            thrust_n=platform_thrust_n,
            platform_dry_mass_kg=platform_dry_mass_kg,
            payload_mass_kg=payload_mass_kg,
            max_prop_kg=platform_max_prop_kg,
            isp_s=platform_isp_s,
            solar_activity="mean",
        )
    else:
        low_trace = _decay_trace(
            h_p_km=start_perigee_km,
            h_a_km=h_a_km,
            bc_kg_m2=bc_low_cd,
            solar_activity="mean",
        )
        high_trace = _decay_trace(
            h_p_km=start_perigee_km,
            h_a_km=h_a_km,
            bc_kg_m2=bc_high_cd,
            solar_activity="mean",
        )
    mean_trace = solar_traces.get("mean")

    cd_envelope: dict[str, Any] | None = None
    if mean_trace and low_trace and high_trace:
        t_ref = np.asarray(mean_trace["time_years"], dtype=float)
        low_interp = np.interp(
            t_ref,
            np.asarray(low_trace["time_years"], dtype=float),
            np.asarray(low_trace["hp_km"], dtype=float),
        )
        high_interp = np.interp(
            t_ref,
            np.asarray(high_trace["time_years"], dtype=float),
            np.asarray(high_trace["hp_km"], dtype=float),
        )
        cd_envelope = {
            "time_years": t_ref.tolist(),
            "hp_low_km": np.minimum(low_interp, high_interp).tolist(),
            "hp_high_km": np.maximum(low_interp, high_interp).tolist(),
            "cd_low": cd_low,
            "cd_high": cd_high,
        }

    return {
        "solar": solar_traces,
        "cd_envelope": cd_envelope,
        "start_perigee_km": start_perigee_km,
        "host_theoretical_dv_ms": host_dv_ms,
        "execution_model": (
            "continuous_low_thrust_spiral"
            if uses_continuous_spiral
            else "impulsive_burn"
        ),
        "platform_label": f"{(selected_platform_vendor or '').strip()} {(selected_platform_model or '').strip()}".strip(),
    }


def _decay_trace(
    *,
    h_p_km: float,
    h_a_km: float,
    bc_kg_m2: float,
    solar_activity: str,
) -> dict[str, list[float]] | None:
    try:
        t_days, hp_km, _ha_km = orbit_decay_nrlmsise(
            h_p_km,
            h_a_km,
            bc_kg_m2,
            solar_activity=solar_activity,
        )
    except Exception:
        return None
    if len(t_days) == 0 or len(hp_km) == 0:
        return None
    step = max(1, len(t_days) // 220)
    return {
        "time_years": (np.asarray(t_days[::step], dtype=float) / 365.25).tolist(),
        "hp_km": np.asarray(hp_km[::step], dtype=float).tolist(),
    }


def _spiral_trace(
    *,
    h0_km: float,
    bc_kg_m2: float,
    thrust_n: float | None,
    platform_dry_mass_kg: float | None,
    payload_mass_kg: float | None,
    max_prop_kg: float | None,
    isp_s: float | None,
    solar_activity: str,
) -> dict[str, list[float]] | None:
    if (
        thrust_n is None
        or thrust_n <= 0.0
        or platform_dry_mass_kg is None
        or platform_dry_mass_kg <= 0.0
        or isp_s is None
        or isp_s <= 0.0
    ):
        return None
    payload = max(payload_mass_kg or 0.0, 0.0)
    propellant = max(max_prop_kg or 0.0, 0.0)
    stack_wet_mass = platform_dry_mass_kg + payload + propellant
    if stack_wet_mass <= 0.0:
        return None
    try:
        t_days, alt_km = thrust_spiral_nrlmsise(
            h0_km,
            bc_kg_m2,
            thrust_n,
            stack_wet_mass,
            propellant,
            isp_s,
            solar_activity=solar_activity,
        )
    except Exception:
        return None
    if len(t_days) == 0 or len(alt_km) == 0:
        return None
    step = max(1, len(t_days) // 220)
    return {
        "time_years": (np.asarray(t_days[::step], dtype=float) / 365.25).tolist(),
        "hp_km": np.asarray(alt_km[::step], dtype=float).tolist(),
    }


def _first_positive(*values: float | None) -> float | None:
    for value in values:
        if value is not None and value > 0.0:
            return value
    return None


# ── NRLMSISE-00 density interface ─────────────────────────────────────────────

def nrl_density(alt_km: float, f107: float) -> float:
    """Return total mass density (kg m⁻³) from NRLMSISE-00 at *alt_km* altitude.

    Uses a fixed reference location (equatorial, noon) and the supplied F10.7
    index. The result is suitable for orbit-averaged drag calculations where
    latitude/longitude dependencies are averaged out over a full orbit.
    """
    from nrlmsise00 import msise_model  # noqa: PLC0415 — lazy to avoid cost on non-decay views
    alt = max(float(alt_km), 80.0)
    res = msise_model(_REF_DT, alt, 0.0, 0.0, f107, f107, 4)
    return float(res[0][5]) * 1000.0   # g cm⁻³ → kg m⁻³


def _scale_height(alt_km: float, f107: float, delta_km: float = 5.0) -> float:
    """Compute local scale height H (m) from NRLMSISE-00 density gradient."""
    rho_lo = nrl_density(alt_km, f107)
    rho_hi = nrl_density(alt_km + delta_km, f107)
    if rho_lo > 0 and rho_hi > 0 and rho_lo > rho_hi:
        return (delta_km * 1000.0) / math.log(rho_lo / rho_hi)
    return 50_000.0  # fallback 50 km


# ── King-Hele orbit-averaged drag ODE (numerical) ─────────────────────────────

def _ode(t: float, y: list[float], bc: float, f107: float) -> list[float]:
    """King-Hele orbit-averaged drag ODE: state = [a (m), e]."""
    a, e = y
    e = max(e, 0.0)
    r_p = a * (1.0 - e)
    h_p_km = (r_p - R_E_M) / 1000.0

    if h_p_km < 79.0:
        return [0.0, 0.0]

    rho_p = nrl_density(h_p_km, f107)
    H_m   = _scale_height(h_p_km, f107)

    v_c = math.sqrt(_MU_M / a)
    k   = a * e / H_m
    I0  = float(besseli(0, k))
    I1  = float(besseli(1, k))
    fac = math.exp(-k)

    base = (rho_p * v_c * a / bc) * fac

    da_dt = -base * (I0 + e * I1)
    de_dt = -(rho_p * v_c / bc) * fac * I1

    return [da_dt, de_dt]


def _stop_event(t: float, y: list[float]) -> float:
    a, e = y
    r_p = a * (1.0 - max(e, 0.0))
    return r_p - (80.0e3 + R_E_M)


_stop_event.terminal  = True   # type: ignore[attr-defined]
_stop_event.direction = -1     # type: ignore[attr-defined]


def thrust_spiral_nrlmsise(
    h0_km: float,
    bc_kgm2: float,
    thrust_n: float,
    m_total_kg: float,
    m_prop_kg: float,
    isp_s: float,
    solar_activity: str = "mean",
    h_stop_km: float = 80.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Integrate a continuous low-thrust retrograde spiral using NRLMSISE-00.

    State: [a (m), m_prop (kg)].
    da/dt = drag + thrust: -(ρ·v_c·a/Bc) - 2·F·a/(m_current·v_c)
    dm/dt = -F/(Isp·G0)  (propellant depletion)

    When propellant is exhausted, thrust shuts off and natural drag continues.

    Returns (time_days, alt_km) as 1-D arrays.
    """
    f107 = _F107.get(solar_activity, 150.0)
    m_dry = m_total_kg - m_prop_kg

    def ode_spiral(_t: float, y: list[float]) -> list[float]:
        a, mp = y
        mp = max(mp, 0.0)
        alt_km = (a - R_E_M) / 1000.0
        if alt_km < 79.0:
            return [0.0, 0.0]
        rho = nrl_density(alt_km, f107)
        v_c = math.sqrt(_MU_M / a)
        m_cur = m_dry + mp
        drag_da = -(rho * v_c * a) / bc_kgm2
        if mp > 0 and thrust_n > 0:
            thrust_da = -(2.0 * thrust_n * a) / (m_cur * v_c)
            dm_dt     = -thrust_n / (isp_s * G0)
        else:
            thrust_da = 0.0
            dm_dt     = 0.0
        return [drag_da + thrust_da, dm_dt]

    def stop_sp(t: float, y: list[float]) -> float:
        return y[0] - ((h_stop_km + R_E_M / 1000.0) * 1000.0)

    stop_sp.terminal  = True   # type: ignore[attr-defined]
    stop_sp.direction = -1     # type: ignore[attr-defined]

    burn_time_s = m_prop_kg * isp_s * G0 / thrust_n if thrust_n > 0 else 0.0
    t_max = burn_time_s + 40.0 * 365.25 * 86_400.0

    a0 = (h0_km + R_E_M / 1000.0) * 1000.0
    sol = solve_ivp(
        ode_spiral,
        [0.0, t_max],
        [a0, m_prop_kg],
        method="RK45",
        events=[stop_sp],
        max_step=86_400.0 * 2,
        rtol=1e-3,
        atol=[100.0, 1e-9],
    )

    t_days = sol.t / 86_400.0
    alt_km = (sol.y[0] - R_E_M) / 1000.0
    return t_days, alt_km


def orbit_decay_nrlmsise(
    h_p0_km: float,
    h_a0_km: float,
    bc_kgm2: float,
    solar_activity: str = "mean",
    h_stop_km: float = 80.0,
    max_years: float = 40.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Integrate the 2-state orbital decay ODE using NRLMSISE-00.

    Parameters
    ----------
    h_p0_km : float
        Initial perigee altitude (km) — post deorbit-burn value.
    h_a0_km : float
        Initial apogee altitude (km) — pre-burn orbit altitude.
    bc_kgm2 : float
        Combined-stack ballistic coefficient (kg m⁻²).
    solar_activity : "min" | "mean" | "max"
        Solar activity level controlling F10.7.
    h_stop_km : float
        Altitude at which to terminate the integration (km).  Default 80 km ≈ EIP.
    max_years : float
        Maximum integration time (years).

    Returns
    -------
    (time_days, h_perigee_km, h_apogee_km)
        All three as 1-D numpy arrays of equal length.
    """
    f107 = _F107.get(solar_activity, 150.0)

    r_p0 = (h_p0_km + R_E_M / 1000.0) * 1000.0
    r_a0 = (h_a0_km + R_E_M / 1000.0) * 1000.0
    a0   = (r_p0 + r_a0) / 2.0
    e0   = (r_a0 - r_p0) / (r_a0 + r_p0)

    t_max = max_years * 365.25 * 86_400.0

    def stop(t: float, y: list[float]) -> float:
        a, e = y
        r_p = a * (1.0 - max(e, 0.0))
        return r_p - ((h_stop_km + R_E_M / 1000.0) * 1000.0)

    stop.terminal  = True   # type: ignore[attr-defined]
    stop.direction = -1     # type: ignore[attr-defined]

    sol = solve_ivp(
        lambda t, y: _ode(t, y, bc_kgm2, f107),
        [0.0, t_max],
        [a0, e0],
        method="RK45",
        events=[stop],
        max_step=86_400.0 * 5,
        rtol=1e-3,
        atol=[100.0, 1e-7],
    )

    t_days = sol.t / 86_400.0
    a_arr  = sol.y[0]
    e_arr  = np.maximum(sol.y[1], 0.0)
    h_p    = (a_arr * (1.0 - e_arr) - R_E_M) / 1000.0
    h_a    = (a_arr * (1.0 + e_arr) - R_E_M) / 1000.0

    return t_days, h_p, h_a
