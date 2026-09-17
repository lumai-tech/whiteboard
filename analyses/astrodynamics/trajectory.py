from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from numpy.typing import NDArray
from scipy.integrate import solve_ivp

from analyses.types import EllipseResult, TrajectoryResult, TrajectoryTimeSeries

# NumPy 1.x/2.x compat: np.trapezoid added in 2.0; np.trapz deprecated in 2.0 but present in both.
_trapezoid = getattr(np, "trapezoid", np.trapz)

# Atmosphere constants (D-17)
_RHO0 = 1.226   # kg/m³
_HD_M = 7256.0  # m

# Guardrail defaults (D-26)
_PAYLOAD_DECEL_LIMIT_G_DEFAULT = 12.0
_MAX_SURFACE_TEMP_K_DEFAULT = 1450.0

# 3-DoF integrator constants (TRAJ-01 / Phase 12)
_RE_M = 6_371_000.0          # m — Earth mean radius
_MU_M3_S2 = 3.986004418e14   # m^3/s^2 — Earth gravitational parameter
_G0_M_S2 = 9.80665           # m/s^2 — standard gravity
_T_MAX_S = 2400.0            # s — generous integration upper bound (terminal event fires earlier)
_K_SG = 1.7415e-4            # Sutton-Graves constant (SI: W m^-2 (kg/m^3)^-0.5 (m/s)^-3)
_RHO0_EXP = 1.226            # kg/m^3 — exponential atmosphere sea-level density (fallback)
_H_EXP_M = 7256.0            # m — exponential scale height (fallback)
_NRLMSISE_REF_DATE = datetime(2024, 6, 1, 12, 0, 0)  # representative date (3.10 compat: no timezone.utc needed)
_NRLMSISE_F107A = 150.0
_NRLMSISE_F107 = 150.0
_NRLMSISE_AP = 4
_NRLMSISE_MIN_ALT_KM = 0.5
_NRLMSISE_TABLE_MAX_ALT_KM = 220.0
_NRLMSISE_TABLE_STEP_KM = 0.1
_NRLMSISE_TAIL_EXPONENT_MIN = -700.0

try:
    from nrlmsise00 import msise_model  # type: ignore[import-untyped]
    HAS_NRLMSISE: bool = True
except ImportError:
    HAS_NRLMSISE = False

# Guards the fallback warning so it fires at most once per process regardless of
# how many sweep points call _density_kg_m3().
_nrlmsise_fallback_warned: bool = False
_nrlmsise_altitude_grid_km: NDArray[np.float64] | None = None
_nrlmsise_density_grid_kg_m3: NDArray[np.float64] | None = None


def _nrlmsise_density_direct(h_km: float) -> float:
    """Direct NRLMSISE density query at altitude h_km, kg/m^3."""
    d, _t = msise_model(
        _NRLMSISE_REF_DATE,
        h_km,
        0.0,
        0.0,
        _NRLMSISE_F107A,
        _NRLMSISE_F107,
        _NRLMSISE_AP,
    )
    return max(float(d[5]) * 1e3, 0.0)


def _get_nrlmsise_density_table() -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Build or return cached NRLMSISE altitude-density interpolation table."""
    global _nrlmsise_altitude_grid_km  # noqa: PLW0603
    global _nrlmsise_density_grid_kg_m3  # noqa: PLW0603
    if _nrlmsise_altitude_grid_km is not None and _nrlmsise_density_grid_kg_m3 is not None:
        return _nrlmsise_altitude_grid_km, _nrlmsise_density_grid_kg_m3
    alt_km = np.arange(
        _NRLMSISE_MIN_ALT_KM,
        _NRLMSISE_TABLE_MAX_ALT_KM + (_NRLMSISE_TABLE_STEP_KM * 0.5),
        _NRLMSISE_TABLE_STEP_KM,
        dtype=float,
    )
    rho_kg_m3 = np.array([_nrlmsise_density_direct(float(h)) for h in alt_km], dtype=float)
    _nrlmsise_altitude_grid_km = alt_km
    _nrlmsise_density_grid_kg_m3 = rho_kg_m3
    return alt_km, rho_kg_m3


def _nrlmsise_table_tail_density(
    h_km: float,
    alt_grid: NDArray[np.float64],
    rho_grid: NDArray[np.float64],
) -> float:
    """Continue the cached NRLMSISE table above its entry-model domain.

    A skip-out integration can climb well above the 220 km entry-atmosphere
    table. Calling the Python NRLMSISE wrapper at every ODE evaluation there
    turns a negligible-density tail into the dominant runtime cost. Continue
    the final logarithmic table gradient instead: it is continuous with the
    reviewed NRLMSISE table and avoids a nonphysical density floor or a fresh
    external-model query on every solver step.
    """
    endpoint_km = float(alt_grid[-1])
    tiny = float(np.finfo(float).tiny)
    epsilon = float(np.finfo(float).eps)
    endpoint_density = max(float(rho_grid[-1]), tiny)
    previous_density = max(float(rho_grid[-2]), tiny)
    step_km = max(endpoint_km - float(alt_grid[-2]), epsilon)
    log_gradient_per_km = math.log(endpoint_density / previous_density) / step_km
    exponent = max(log_gradient_per_km * (h_km - endpoint_km), _NRLMSISE_TAIL_EXPONENT_MIN)
    return endpoint_density * math.exp(exponent)


def ballistic_coefficient(
    mass_kg: float,
    cd: float,
    ref_area_m2: float,
) -> float:
    """β = m / (Cd × A)  [kg/m²].

    Source: workbook_spec_v2.json cell B22.
    """
    return mass_kg / (cd * ref_area_m2)


def smith_ballistic_fast(
    mass_kg: float,
    nose_radius_m: float,
    cd: float,
    entry_velocity_kms: float,
    efpa_deg: float,
    rho0_kg_m3: float,
    scale_height_km: float,
    guardrails: dict[str, Any] | None = None,
) -> TrajectoryResult:
    """Smith closed-form ballistic entry kinematics.

    Returns TrajectoryResult with peak_heating_vel_ms in m/s (NOT km/s).

    Source: workbook_spec_v2.json cells B23..B42; decisions D-07, D-08.

    Parameters
    ----------
    mass_kg:
        Vehicle total mass at entry.
    nose_radius_m:
        Nose radius for heating geometry.
    cd:
        Drag coefficient.
    entry_velocity_kms:
        Entry velocity at interface, km/s.
    efpa_deg:
        Entry Flight Path Angle, degrees (negative = below horizon).
    rho0_kg_m3:
        Sea-level density, kg/m³ (D-17: 1.226).
    scale_height_km:
        Atmospheric scale height, km (D-17: 7.256).
    guardrails:
        Optional dict with 'payload_decel_limit_g' (default 12 g).
    """
    if guardrails is None:
        guardrails = {}
    decel_limit_g: float = float(guardrails.get("payload_decel_limit_g", _PAYLOAD_DECEL_LIMIT_G_DEFAULT))

    # Reference area from nose radius (hemisphere cap approximation)
    ref_area_m2 = math.pi * nose_radius_m ** 2

    # Derived constants
    V0_ms = entry_velocity_kms * 1000.0  # noqa: N806  # m/s = metres per second velocity unit
    Hd_m = scale_height_km * 1000.0  # noqa: N806  # Hd = scale height symbol, m = metres
    B_inv_m = 1.0 / Hd_m  # noqa: N806  # B = atmospheric decay constant (Smith ballistic notation)

    # sin|γ| — always positive (workbook cell B25)
    sin_gamma = abs(math.sin(math.radians(efpa_deg)))

    # Peak stagnation velocity (Smith approximation): V_stag = V0 × exp(-1/6)
    # Workbook cell B27
    V_stag_ms = V0_ms * math.exp(-1.0 / 6.0)  # noqa: N806  # m/s = metres per second velocity unit

    # Altitude of peak stagnation heating (workbook cell B28)
    # Alt_stag = (1/B) × ln(3 × ρ₀ × A × Cd / (B × m × sin_γ)) / 1000  [km]
    # Note: (1/B) = Hd_m; dividing by 1000 gives km
    numerator_arg = 3.0 * rho0_kg_m3 * ref_area_m2 * cd
    denominator_arg = B_inv_m * mass_kg * sin_gamma
    if denominator_arg <= 0.0 or numerator_arg <= 0.0:
        # Degenerate case — return infeasible
        return TrajectoryResult(
            peak_decel_g=0.0,
            peak_heating_alt_km=0.0,
            peak_heating_vel_ms=0.0,
            rho_stag_peak_kg_m3=0.0,
            heat_load_proxy_J=0.0,
            shear_proxy_Pa=0.0,
            feasible=False,
            constraint_violated="invalid_geometry",
        )

    alt_stag_km = Hd_m * math.log(numerator_arg / denominator_arg) / 1000.0
    alt_stag_m = alt_stag_km * 1000.0

    # Density at peak stagnation
    rho_stag = rho0_kg_m3 * math.exp(-alt_stag_m / Hd_m)

    # Peak deceleration (workbook cell B30)
    # a_max = (ρ_stag × V_stag² × Cd × A) / (2 × m × g₀)
    g0 = 9.80665
    a_max_ms2 = (rho_stag * V_stag_ms ** 2 * cd * ref_area_m2) / (2.0 * mass_kg)
    peak_decel_g = a_max_ms2 / g0

    # Heat load proxy — workbook cell B36 proxy formula (Phase 1 approximation)
    # Q_proxy = rho_stag × V_stag³ × (ref_area_m2 / mass_kg)  [J/kg equivalent]
    heat_load_proxy_J = rho_stag * V_stag_ms ** 3 * (ref_area_m2 / mass_kg)  # noqa: N806  # J = Joules energy unit

    # Shear proxy (workbook Shear_Coeff × dynamic pressure at stag)
    # Using generic coefficient — trajectory class shear_coeff applied in MDA kernel
    q_dyn_stag = 0.5 * rho_stag * V_stag_ms ** 2
    shear_proxy_Pa = q_dyn_stag  # noqa: N806  # Pa = Pascals pressure unit; class coeff applied by kernel

    # Feasibility check
    feasible = True
    constraint_violated: str | None = None
    if peak_decel_g > decel_limit_g:
        feasible = False
        constraint_violated = f"peak_decel_{peak_decel_g:.1f}g_exceeds_limit_{decel_limit_g:.1f}g"

    return TrajectoryResult(
        peak_decel_g=peak_decel_g,
        peak_heating_alt_km=alt_stag_km,
        peak_heating_vel_ms=V_stag_ms,  # m/s — Sutton-Graves input
        rho_stag_peak_kg_m3=rho_stag,
        heat_load_proxy_J=heat_load_proxy_J,
        shear_proxy_Pa=shear_proxy_Pa,
        feasible=feasible,
        constraint_violated=constraint_violated,
    )


# TRAJ-05: backward-compat alias — all existing call sites continue to work.
smith_ballistic = smith_ballistic_fast


def _atmosphere_density(h_m: float) -> float:
    """Atmospheric mass density at altitude h_m (metres). Returns kg/m^3.

    Uses NRLMSISE-00 via nrlmsise00.msise_model() when available (TRAJ-02).
    Falls back to exponential model with a logging warning when the package
    is not installed (D-02).

    Critical: msise_model returns a tuple (d, t); d[5] is total mass density
    in g/cm^3; multiply by 1e3 for kg/m^3. ANY other index = wrong physics.
    """
    if HAS_NRLMSISE:
        h_km = max(h_m / 1000.0, _NRLMSISE_MIN_ALT_KM)  # nrlmsise00 undefined below ~0.5 km
        alt_grid, rho_grid = _get_nrlmsise_density_table()
        if h_km >= float(alt_grid[-1]):
            return _nrlmsise_table_tail_density(h_km, alt_grid, rho_grid)
        return float(np.interp(h_km, alt_grid, rho_grid))
    global _nrlmsise_fallback_warned  # noqa: PLW0603
    if not _nrlmsise_fallback_warned:
        logging.warning(
            "nrlmsise00 not available; falling back to exponential atmosphere. "
            "Install with: pip install nrlmsise00>=0.1.2"
        )
        _nrlmsise_fallback_warned = True
    return _RHO0_EXP * math.exp(-max(h_m, 0.0) / _H_EXP_M)


def _heating_rate_W_m2(rho: float, vel_ms: float, rn_m: float) -> float:  # noqa: N802
    """Sutton-Graves stagnation heating rate (TRAJ-03), W/m^2.

    q_dot = K_SG * sqrt(rho / Rn) * V^3.  Returns 0.0 below 100 m/s.
    """
    if vel_ms < 100.0 or rho <= 0.0 or rn_m <= 0.0:
        return 0.0
    return _K_SG * math.sqrt(rho / rn_m) * vel_ms ** 3


def _gravity_m_s2(radius_m: float) -> float:
    """Point-mass gravity magnitude at radius `radius_m` from Earth center."""
    r = max(radius_m, 1.0)
    return _MU_M3_S2 / (r * r)


def _nonimpact_termination_reason(
    *,
    speed_m_s: float,
    flight_path_angle_rad: float,
    altitude_m: float,
    initial_altitude_m: float,
) -> str:
    """Distinguish a physical escape from a bound trajectory that times out."""
    radius_m = _RE_M + altitude_m
    specific_energy_m2_s2 = speed_m_s**2 / 2.0 - _MU_M3_S2 / radius_m
    if (
        altitude_m > initial_altitude_m
        and flight_path_angle_rad > 0.0
        and specific_energy_m2_s2 >= 0.0
    ):
        return "skip_out"
    return "duration_limit_exceeded"


def _density_scale_at_altitude(
    *,
    h_m: float,
    density_scale: float,
    density_scale_low_alt: float | None,
    density_scale_high_alt: float | None,
    density_transition_alt_km: float,
) -> float:
    """Resolve atmospheric scale factor at altitude `h_m`.

    Default behavior matches historical scalar scaling (`density_scale` only).
    When both low/high-altitude scales are provided, use a linear blend across
    a +/- 20 km band around `density_transition_alt_km`.
    """
    if density_scale_low_alt is None or density_scale_high_alt is None:
        return max(float(density_scale), 0.01)

    h_km = max(h_m / 1000.0, 0.0)
    low = max(float(density_scale_low_alt), 0.01)
    high = max(float(density_scale_high_alt), 0.01)
    transition = max(float(density_transition_alt_km), 0.0)
    half_band_km = 20.0
    lo_km = transition - half_band_km
    hi_km = transition + half_band_km
    if h_km <= lo_km:
        return low
    if h_km >= hi_km:
        return high
    w = (h_km - lo_km) / max(hi_km - lo_km, 1e-9)
    return low * (1.0 - w) + high * w


def integrate_3dof(
    mass_kg: float,
    diameter_m: float,
    cd: float,
    fpa_deg: float,
    velocity_ms: float = 7800.0,
    altitude_km: float = 120.0,
    dt_max_s: float = 1.0,
    rn_m: float = 0.15,
    density_scale: float = 1.0,
    density_scale_low_alt: float | None = None,
    density_scale_high_alt: float | None = None,
    density_transition_alt_km: float = 60.0,
) -> TrajectoryResult:
    """3-DoF ballistic entry trajectory integration (TRAJ-01 / Phase 12).

    Solves the 4-EOM ballistic (L=0) entry from EIP at (velocity_ms, fpa_deg, altitude_km)
    using scipy DOP853 with rtol=1e-6, atol=1e-8. Terminal event at h=0.
    Atmosphere via nrlmsise00 (TRAJ-02) with exponential fallback (D-02).
    Heat load via Sutton-Graves integrated by numpy.trapz (TRAJ-03).
    `density_scale` multiplies local atmospheric density at every integrator step
    (Phase 13 MC dispersion hook). Default 1.0 = unmodified atmosphere.
    Optional `density_scale_low_alt` + `density_scale_high_alt` apply an
    altitude-correlated two-layer density perturbation (linear blend around
    `density_transition_alt_km`).

    Rotating-frame Coriolis/centrifugal terms are intentionally omitted at this
    low-fidelity 3-DoF level; gravity uses point-mass `mu/r^2`.
    """
    ref_area_m2 = math.pi * (diameter_m / 2.0) ** 2

    def _rhs(_t: float, y: list[float]) -> list[float]:
        vel, gamma, h, _x = y
        if vel < 10.0:  # numerical guard near touchdown
            return [0.0, 0.0, 0.0, 0.0]
        r = _RE_M + h
        rho_scale = _density_scale_at_altitude(
            h_m=h,
            density_scale=density_scale,
            density_scale_low_alt=density_scale_low_alt,
            density_scale_high_alt=density_scale_high_alt,
            density_transition_alt_km=density_transition_alt_km,
        )
        rho = _atmosphere_density(h) * rho_scale
        g_local = _gravity_m_s2(r)
        drag_n = 0.5 * rho * vel * vel * cd * ref_area_m2
        dV_dt = -drag_n / mass_kg - g_local * math.sin(gamma)  # noqa: N806
        dgamma_dt = (-g_local * math.cos(gamma) + vel * vel * math.cos(gamma) / r) / vel
        dh_dt = vel * math.sin(gamma)
        dx_dt = vel * math.cos(gamma) * _RE_M / r
        return [dV_dt, dgamma_dt, dh_dt, dx_dt]

    def _surface_hit(_t: float, y: list[float]) -> float:
        return y[2]

    _surface_hit.terminal = True   # type: ignore[attr-defined]
    _surface_hit.direction = -1    # type: ignore[attr-defined]

    y0 = [velocity_ms, math.radians(fpa_deg), altitude_km * 1e3, 0.0]
    sol = solve_ivp(  # type: ignore[call-overload]
        _rhs,
        [0.0, _T_MAX_S],
        y0,
        method="DOP853",
        rtol=1e-6,
        atol=1e-8,
        events=[_surface_hit],
        dense_output=False,
        max_step=dt_max_s,
    )

    if not sol.success:
        return TrajectoryResult(
            peak_decel_g=0.0,
            peak_heating_alt_km=0.0,
            peak_heating_vel_ms=0.0,
            rho_stag_peak_kg_m3=0.0,
            heat_load_proxy_J=0.0,
            shear_proxy_Pa=0.0,
            feasible=False,
            constraint_violated="solver_failed",
            time_series=None,
        )

    t_arr = np.asarray(sol.t, dtype=float)
    v_arr = np.asarray(sol.y[0], dtype=float)
    gamma_arr = np.asarray(sol.y[1], dtype=float)
    h_arr = np.asarray(sol.y[2], dtype=float)

    # Check whether the terminal surface-hit event fired (TRAJ-04 feasibility contract).
    # A non-impact is not automatically an escape: most shallow LEO cases remain
    # bound and simply exceed this entry model's declared propagation duration.
    hit_surface: bool = bool(sol.t_events and len(sol.t_events[0]) > 0)
    nonimpact_reason = None
    if not hit_surface:
        nonimpact_reason = _nonimpact_termination_reason(
            speed_m_s=float(v_arr[-1]),
            flight_path_angle_rad=float(gamma_arr[-1]),
            altitude_m=float(h_arr[-1]),
            initial_altitude_m=altitude_km * 1_000.0,
        )

    rho_arr = np.array(
        [
            _atmosphere_density(float(h))
            * _density_scale_at_altitude(
                h_m=float(h),
                density_scale=density_scale,
                density_scale_low_alt=density_scale_low_alt,
                density_scale_high_alt=density_scale_high_alt,
                density_transition_alt_km=density_transition_alt_km,
            )
            for h in h_arr
        ],
        dtype=float,
    )
    q_arr = np.array(
        [_heating_rate_W_m2(float(rho), float(v), rn_m) for rho, v in zip(rho_arr, v_arr, strict=True)],
        dtype=float,
    )

    drag_n_arr = 0.5 * rho_arr * v_arr * v_arr * cd * ref_area_m2
    decel_g_arr = drag_n_arr / mass_kg / _G0_M_S2
    peak_decel_g = float(np.max(decel_g_arr)) if decel_g_arr.size else 0.0
    peak_idx = int(np.argmax(q_arr)) if q_arr.size else 0
    heat_load_J = float(_trapezoid(q_arr, t_arr)) if t_arr.size > 1 else 0.0  # noqa: N806

    ts = TrajectoryTimeSeries(
        time_s=tuple(float(t) for t in t_arr),
        alt_km=tuple(float(h) / 1000.0 for h in h_arr),
        vel_ms=tuple(float(v) for v in v_arr),
        fpa_deg=tuple(math.degrees(float(g)) for g in gamma_arr),
        heating_rate_W_m2=tuple(float(q) for q in q_arr),
    )

    return TrajectoryResult(
        peak_decel_g=peak_decel_g,
        peak_heating_alt_km=float(h_arr[peak_idx]) / 1000.0 if h_arr.size else 0.0,
        peak_heating_vel_ms=float(v_arr[peak_idx]) if v_arr.size else 0.0,
        rho_stag_peak_kg_m3=float(rho_arr[peak_idx]) if rho_arr.size else 0.0,
        heat_load_proxy_J=heat_load_J,
        shear_proxy_Pa=0.5 * float(rho_arr[peak_idx]) * float(v_arr[peak_idx]) ** 2 if rho_arr.size else 0.0,
        feasible=hit_surface,
        constraint_violated=None if hit_surface else nonimpact_reason,
        time_series=ts,
    )


def deorbit_delta_v(
    orbit_alt_km: float,
    perigee_alt_km: float = 80.0,
    mu_km3_s2: float = 398600.4418,
    R_earth_km: float = 6371.0,  # noqa: N803  # km = kilometres; R = radius symbol
) -> float:
    """Hohmann transfer Δv for deorbit burn, m/s.

    Source: workbook_spec_v2.json cell B43.
    """
    r1 = R_earth_km + orbit_alt_km     # circular orbit radius, km
    r2 = R_earth_km + perigee_alt_km   # transfer perigee radius, km
    a_transfer = (r1 + r2) / 2.0       # semi-major axis of transfer orbit, km

    v_circ = math.sqrt(mu_km3_s2 / r1)                  # circular orbit velocity, km/s
    v_transfer_apo = math.sqrt(mu_km3_s2 * (2.0 / r1 - 1.0 / a_transfer))  # km/s

    delta_v_kms = v_circ - v_transfer_apo
    return delta_v_kms * 1000.0  # m/s


def _has_tbd_sentinel(interface_path: Path) -> bool:
    """Return True if interface_data.yaml contains any TBD sentinel values."""
    with open(interface_path) as f:
        text = f.read()
    return "TBD" in text


def landing_ellipse(
    mass_kg: float,
    cd: float,
    ref_area_m2: float,
    interface_data_path: str = "data/interface_data.yaml",
) -> EllipseResult:
    """Compute landing ellipse semi-axes.

    If interface_data.yaml contains TBD sentinel for OQ-001, returns
    EllipseResult(feasible=False, constraint_violated='interface_data_unavailable_OQ-001').

    Source: workbook_spec_v2.json cell B44; CONTEXT.md D-25.
    """
    ipath = Path(interface_data_path)

    if not ipath.exists():
        return EllipseResult(
            semi_major_km=None,
            semi_minor_km=None,
            feasible=False,
            constraint_violated="interface_data_unavailable_OQ-001",
        )

    if _has_tbd_sentinel(ipath):
        return EllipseResult(
            semi_major_km=None,
            semi_minor_km=None,
            feasible=False,
            constraint_violated="interface_data_unavailable_OQ-001",
        )

    # Load covariance values (only reached when TBD sentinel is absent)
    with open(ipath) as f:
        idata: dict[str, Any] = yaml.safe_load(f)

    sep = idata.get("separation_interface", {})
    omega_rad_s: float = float(sep.get("angular_rate_rad_s", 0.0))
    pos_sigma_m: float = float(sep.get("position_uncertainty_m", 0.0))

    # Simple ellipse estimate: semi-major driven by position uncertainty + drag
    beta_kg_m2 = ballistic_coefficient(mass_kg, cd, ref_area_m2)
    # Scale factor from beta (higher beta → smaller ellipse)
    semi_major_km = (pos_sigma_m + omega_rad_s * 1000.0) / max(beta_kg_m2, 1.0) * 10.0
    semi_minor_km = semi_major_km * 0.4  # 40% aspect ratio placeholder (Phase 1)

    return EllipseResult(
        semi_major_km=semi_major_km,
        semi_minor_km=semi_minor_km,
        feasible=True,
        constraint_violated=None,
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "smith_ballistic": smith_ballistic,             # alias → smith_ballistic_fast
    "smith_ballistic_fast": smith_ballistic_fast,   # NEW (TRAJ-05)
    "numeric_3dof": integrate_3dof,                 # NEW (TRAJ-01)
    "deorbit_delta_v": deorbit_delta_v,
    "ballistic_coefficient": ballistic_coefficient,
}
