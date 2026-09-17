"""Entry corridor computation (CORR-01 / CORR-02 / CORR-03 / Phase 12).

Pure-physics module — no I/O, no Dash, no DataFrame. Mirrors the structure of
knowledge/deorbit.py (frozen dataclass return, mypy --strict, >=95% coverage).

Per CONTEXT.md D-01: compute_entry_corridor() is called ONCE per concept in
process/run.py (post-sweep, nominal design point). NEVER inside the MDA inner
loop or Pool.map sweep worker.

Per architectural responsibility map: this module MAY import from
knowledge.trajectory (integrate_3dof) and knowledge.types (CorridorResult). It
MUST NOT import from any other knowledge.* sibling (deorbit, orbit,
power_budget, adcs, comms, thermal_orbital).
"""
from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
from scipy.optimize import root_scalar

# NumPy 1.x/2.x compat: np.trapezoid added in 2.0; np.trapz deprecated in 2.0 but present in both.
_trapezoid = getattr(np, "trapezoid", np.trapz)

from analyses.astrodynamics.trajectory import integrate_3dof
from analyses.types import CorridorResult, TrajectoryResult

_LOG = logging.getLogger(__name__)

# FPA sweep brackets — degrees (negative = below local horizontal)
_FPA_LO_DEG = -10.0    # steepest end for decel/heat-flux constraints
_FPA_HL_LO_DEG = -13.0 # steepest end for heat-load constraint (wider bracket needed: at
                        # v=7750-8000 m/s the limit is crossed between -10° and -13°)
_FPA_HI_DEG = -0.5     # shallowest end for decel/HF/HL constraints
_FPA_SKIP_LO_DEG = -5.0   # steeper end for skip-out search (impacts at steep angles)
_FPA_SKIP_HI_DEG = -0.1   # shallowest end for skip-out search (skips out at shallow angles)

# Default velocity sweep — 6000..8500 m/s in 250 m/s steps (11 points)
_DEFAULT_VELOCITY_SWEEP_MS: tuple[float, ...] = tuple(
    float(v) for v in range(6000, 8501, 250)
)

# Nominal EIP (matches MISSION.yaml + plan 12-01 integrate_3dof defaults)
_NOMINAL_VELOCITY_MS = 7800.0
_NOMINAL_FPA_DEG = -1.8
_NOMINAL_ALTITUDE_KM = 120.0

# Degenerate-corridor threshold (CORR-03)
_DEGENERATE_WIDTH_DEG = 0.1


def _peak_decel_g(traj: TrajectoryResult) -> float:
    """Return peak deceleration in g from a trajectory result.

    Returns 0.0 when the trajectory is infeasible or peak_decel_g is not finite,
    so that a shallower FPA monotonically lowers decel in the bracket search.
    """
    if not traj.feasible:
        return 0.0
    val = traj.peak_decel_g
    if not math.isfinite(val):
        return 0.0
    return float(val)


def _peak_heat_flux_W_m2(traj: TrajectoryResult) -> float:  # noqa: N802
    """Return peak stagnation heat flux, W/m^2.

    Returns 0.0 when time_series is None or empty.
    """
    if traj.time_series is None or len(traj.time_series.heating_rate_W_m2) == 0:
        return 0.0
    return float(max(traj.time_series.heating_rate_W_m2))


def _heat_load_J(traj: TrajectoryResult) -> float:  # noqa: N802
    """Return integrated heat load, J, using numpy trapezoid rule.

    Returns 0.0 when time_series is None or has fewer than 2 points.
    """
    if traj.time_series is None:
        return 0.0
    rates = traj.time_series.heating_rate_W_m2
    times = traj.time_series.time_s
    if len(rates) < 2 or len(times) < 2:
        return 0.0
    return float(_trapezoid(np.asarray(rates, dtype=float), np.asarray(times, dtype=float)))


def _impacts_surface(traj: TrajectoryResult) -> bool:
    """Return True when the trajectory impacts the surface (not a skip-out).

    Criteria: feasible is True AND time_series is not None AND alt_km is non-empty
    AND alt_km[-1] < 1.0 km.
    """
    if not traj.feasible:
        return False
    if traj.time_series is None:
        return False
    if not traj.time_series.alt_km:  # guard against empty tuple from degenerate solver call
        return False
    alt_last = traj.time_series.alt_km[-1]
    return alt_last < 1.0


def _find_fpa_for_constraint(
    metric_fn: Any,      # callable(fpa_deg: float) -> float
    limit: float,
    fpa_lo: float,       # steeper end (more negative)
    fpa_hi: float,       # shallower end (less negative)
) -> float:
    """Return the FPA where metric_fn(fpa) == limit, or float('nan') if none.

    Uses scipy.optimize.root_scalar (brentq) on f(fpa) = metric_fn(fpa) - limit.
    Returns float('nan') (NEVER None) on bracket sign-match or convergence
    failure so callers can store it directly in a tuple[float, ...] field.
    """
    try:
        f_lo = metric_fn(fpa_lo) - limit
        f_hi = metric_fn(fpa_hi) - limit
        if not math.isfinite(f_lo) or not math.isfinite(f_hi):
            return float("nan")
        if f_lo * f_hi > 0:
            return float("nan")
        result = root_scalar(
            lambda fpa: metric_fn(fpa) - limit,
            bracket=(fpa_lo, fpa_hi),
            method="brentq",
            xtol=1e-3,
            rtol=1e-4,
            maxiter=40,
        )
        if result.converged:
            return float(result.root)
        return float("nan")
    except (ValueError, RuntimeError, IndexError):
        return float("nan")


def _find_skip_out_fpa(
    mass_kg: float,
    diameter_m: float,
    cd: float,
    velocity_ms: float,
    fpa_lo: float,
    fpa_hi: float,
) -> float:
    """Return the FPA boundary where trajectory transitions from skip-out to surface impact.

    Searches for the FPA where _impacts_surface() flips False->True as FPA steepens.
    Returns float('nan') if no such boundary is found in [fpa_lo, fpa_hi].
    """
    def _residual_metric(fpa_deg: float) -> float:
        traj = integrate_3dof(
            mass_kg=mass_kg, diameter_m=diameter_m, cd=cd,
            fpa_deg=fpa_deg, velocity_ms=velocity_ms,
            altitude_km=_NOMINAL_ALTITUDE_KM,
        )
        # Returns -1.0 for impact (feasible entry), +1.0 for skip-out
        # The sign flip at the skip-out boundary is what brentq finds
        return -1.0 if _impacts_surface(traj) else 1.0

    return _find_fpa_for_constraint(
        metric_fn=_residual_metric,
        limit=0.0,
        fpa_lo=fpa_lo,
        fpa_hi=fpa_hi,
    )


def compute_entry_corridor(
    mass_kg: float,
    diameter_m: float,
    cd: float,
    constraints: dict[str, Any],
    velocity_sweep_ms: tuple[float, ...] | None = None,
    nominal_fpa_deg: float | None = None,
    nominal_velocity_ms: float | None = None,
    trajectory_dt_max_s: float = 1.0,
) -> CorridorResult:
    """Compute the 4-boundary entry corridor + TPS design driver (CORR-01..03).

    Per D-01: called once per concept in process/run.py post-sweep. Never inside
    the MDA inner loop.

    Parameters
    ----------
    mass_kg, diameter_m, cd
        Vehicle ballistic geometry at the nominal design point.
    constraints
        Dict with optional keys (any subset accepted):
          - "payload_decel_limit_g"      -> peak deceleration limit, g
          - "peak_heat_flux_limit_W_m2"  -> stagnation heat flux limit, W/m^2
          - "heat_load_limit_J"          -> integrated heat load limit, J
        Missing keys => that boundary tuple is all NaN (no constraint to invert).
    velocity_sweep_ms
        Tuple of EIP velocities to evaluate (m/s). Defaults to
        _DEFAULT_VELOCITY_SWEEP_MS (6000..8500 in 250 m/s steps).
    nominal_fpa_deg
        Nominal EIP flight-path angle (deg). Passed from MISSION.yaml shared.eip_fpa_deg
        via the pipeline. Falls back to _NOMINAL_FPA_DEG if not supplied.
    nominal_velocity_ms
        Transfer-solved nominal EIP velocity (m/s). The returned nominal
        velocity is the sweep point closest to this value. Falls back to the
        legacy _NOMINAL_VELOCITY_MS when not supplied.
    trajectory_dt_max_s
        Maximum integration step size passed to integrate_3dof().

    Returns
    -------
    CorridorResult
        13-field frozen dataclass with 4 boundary tuples, corridor_width_deg,
        4 margins, nominal FPA/velocity, tps_design_driver.
    """
    # (a) Resolve velocity sweep
    v_sweep: tuple[float, ...] = velocity_sweep_ms if velocity_sweep_ms is not None else _DEFAULT_VELOCITY_SWEEP_MS
    n = len(v_sweep)

    # Extract constraint limits (None if absent)
    decel_limit: float | None = constraints.get("payload_decel_limit_g")
    hf_limit: float | None = constraints.get("peak_heat_flux_limit_W_m2")
    hl_limit: float | None = constraints.get("heat_load_limit_J")

    # (b)+(c) Build boundary lists for the 3 physical constraints
    fpa_decel_list: list[float] = []
    fpa_heat_flux_list: list[float] = []
    fpa_heat_load_list: list[float] = []
    fpa_skip_out_list: list[float] = []

    for v in v_sweep:
        trajectory_cache: dict[float, TrajectoryResult] = {}

        def _trajectory_for_fpa(fpa_deg: float, _v: float = v) -> TrajectoryResult:
            key = float(fpa_deg)
            cached = trajectory_cache.get(key)
            if cached is not None:
                return cached
            traj = integrate_3dof(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                fpa_deg=key,
                velocity_ms=_v,
                altitude_km=_NOMINAL_ALTITUDE_KM,
                dt_max_s=trajectory_dt_max_s,
            )
            trajectory_cache[key] = traj
            return traj

        # Decel boundary
        if decel_limit is not None:
            def _decel_metric(fpa_deg: float, _v: float = v) -> float:
                del _v
                return _peak_decel_g(_trajectory_for_fpa(fpa_deg))
            fpa_decel_list.append(_find_fpa_for_constraint(_decel_metric, decel_limit, _FPA_LO_DEG, _FPA_HI_DEG))
        else:
            fpa_decel_list.append(float("nan"))

        # Heat flux boundary
        if hf_limit is not None:
            def _hf_metric(fpa_deg: float, _v: float = v) -> float:
                del _v
                return _peak_heat_flux_W_m2(_trajectory_for_fpa(fpa_deg))
            fpa_heat_flux_list.append(_find_fpa_for_constraint(_hf_metric, hf_limit, _FPA_LO_DEG, _FPA_HI_DEG))
        else:
            fpa_heat_flux_list.append(float("nan"))

        # Heat load boundary
        if hl_limit is not None:
            def _hl_metric(fpa_deg: float, _v: float = v) -> float:
                del _v
                return _heat_load_J(_trajectory_for_fpa(fpa_deg))
            fpa_heat_load_list.append(_find_fpa_for_constraint(_hl_metric, hl_limit, _FPA_HL_LO_DEG, _FPA_HI_DEG))
        else:
            fpa_heat_load_list.append(float("nan"))
        # (d) Skip-out boundary (physical, not configurable)
        def _skip_metric(fpa_deg: float, _v: float = v) -> float:
            del _v
            return -1.0 if _impacts_surface(_trajectory_for_fpa(fpa_deg)) else 1.0

        fpa_skip_out_list.append(
            _find_fpa_for_constraint(
                metric_fn=_skip_metric,
                limit=0.0,
                fpa_lo=_FPA_SKIP_LO_DEG,
                fpa_hi=_FPA_SKIP_HI_DEG,
            )
        )

    # (e) Confirm lengths
    assert len(fpa_decel_list) == n
    assert len(fpa_heat_flux_list) == n
    assert len(fpa_heat_load_list) == n
    assert len(fpa_skip_out_list) == n

    # (f) Compute corridor_width_deg
    widths: list[float] = []
    for i in range(n):
        sk = fpa_skip_out_list[i]
        active = [x for x in (
            fpa_decel_list[i],
            fpa_heat_flux_list[i],
            fpa_heat_load_list[i],
        ) if math.isfinite(x)]
        if not active or not math.isfinite(sk):
            continue
        steep_edge = min(active)   # most negative across active boundaries
        width = sk - steep_edge    # positive when corridor is non-empty
        if width > 0:
            widths.append(width)
    corridor_width_deg = min(widths) if widths else 0.0
    if corridor_width_deg < _DEGENERATE_WIDTH_DEG:
        corridor_width_deg = 0.0

    # (g) Find nominal velocity index
    nominal_velocity_target_ms = (
        float(nominal_velocity_ms)
        if nominal_velocity_ms is not None and math.isfinite(float(nominal_velocity_ms))
        else _NOMINAL_VELOCITY_MS
    )
    i_nom = int(min(range(n), key=lambda i: abs(v_sweep[i] - nominal_velocity_target_ms)))
    nominal_velocity_ms = float(v_sweep[i_nom])
    nominal_fpa_deg = nominal_fpa_deg if nominal_fpa_deg is not None else _NOMINAL_FPA_DEG

    # (h) Compute 4 margins at i_nom
    def _margin(boundary_value: float) -> float:
        if not math.isfinite(boundary_value):
            return float("nan")
        return nominal_fpa_deg - boundary_value

    margin_decel_deg = _margin(fpa_decel_list[i_nom])
    margin_heat_flux_deg = _margin(fpa_heat_flux_list[i_nom])
    margin_heat_load_deg = _margin(fpa_heat_load_list[i_nom])
    margin_skip_out_deg = _margin(fpa_skip_out_list[i_nom])

    # (i) Resolve tps_design_driver (CORR-03) and capture sizing trajectory thermal fields
    #
    # Phase 25 / Plan 25-01 / D-02: q_peak_W_m2 and Q_total_J_m2 are now exposed on
    # CorridorResult. They come from the sizing trajectory selected by tps_design_driver.
    # When the corridor is degenerate (no width), no sizing trajectory is available and
    # both fields are left as None.
    tps_design_driver: str
    _sizing_traj: TrajectoryResult | None = None
    if corridor_width_deg == 0.0:
        tps_design_driver = "hf_sizing"
        # No sizing trajectory available for degenerate corridor — leave thermal fields as None.
    else:
        half = 0.5 * corridor_width_deg
        hf_traj = integrate_3dof(
            mass_kg=mass_kg, diameter_m=diameter_m, cd=cd,
            fpa_deg=nominal_fpa_deg + half, velocity_ms=nominal_velocity_ms,
            dt_max_s=trajectory_dt_max_s,
        )
        hl_traj = integrate_3dof(
            mass_kg=mass_kg, diameter_m=diameter_m, cd=cd,
            fpa_deg=nominal_fpa_deg - half, velocity_ms=nominal_velocity_ms,
            dt_max_s=trajectory_dt_max_s,
        )
        hf_load = _heat_load_J(hf_traj)
        hl_load = _heat_load_J(hl_traj)
        tps_design_driver = "hf_sizing" if hf_load > hl_load else "hl_sizing"
        _sizing_traj = hf_traj if tps_design_driver == "hf_sizing" else hl_traj

    # Compute q_peak and Q_total from the sizing trajectory (None when degenerate or zero heating)
    q_peak_W_m2: float | None = None  # noqa: N806  # W/m2 = stagnation peak heat flux
    Q_total_J_m2: float | None = None  # noqa: N806  # J/m2 = integrated heat load
    if _sizing_traj is not None:
        _q = _peak_heat_flux_W_m2(_sizing_traj)
        _Q = _heat_load_J(_sizing_traj)
        q_peak_W_m2 = _q if _q > 0.0 else None
        Q_total_J_m2 = _Q if _Q > 0.0 else None

    # (j) Construct and return CorridorResult
    return CorridorResult(
        velocity_sweep_ms=tuple(v_sweep),
        fpa_decel_deg=tuple(fpa_decel_list),
        fpa_heat_flux_deg=tuple(fpa_heat_flux_list),
        fpa_heat_load_deg=tuple(fpa_heat_load_list),
        fpa_skip_out_deg=tuple(fpa_skip_out_list),
        corridor_width_deg=corridor_width_deg,
        margin_decel_deg=margin_decel_deg,
        margin_heat_flux_deg=margin_heat_flux_deg,
        margin_heat_load_deg=margin_heat_load_deg,
        margin_skip_out_deg=margin_skip_out_deg,
        nominal_fpa_deg=nominal_fpa_deg,
        nominal_velocity_ms=nominal_velocity_ms,
        tps_design_driver=tps_design_driver,
        q_peak_W_m2=q_peak_W_m2,
        Q_total_J_m2=Q_total_J_m2,
    )
