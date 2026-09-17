"""1D transient heat conduction through a TPS layer (instrumented TPS stretch objective).

Crank-Nicolson finite-difference scheme on a uniform spatial grid from the outer
surface (x=0) to the backface (x=L).  Boundary conditions:

  x=0 (surface): Neumann — applied heat flux q(t) from trajectory time series
                 (Sutton-Graves stagnation point, W/m²)
  x=L (backface): adiabatic (insulated) — conservative for casualty/biology check

Sensor depths define virtual thermocouple positions within the TPS — these map
to the instrumented TPS stretch objective where thermocouples or miniature
pyrometers are embedded at known depths to measure the thermal wave as it
propagates inward during re-entry.

The scheme is unconditionally stable so the spatial node count drives accuracy
rather than stability.  N_NODES=40 is adequate for SRR-level fidelity (< 2%
error vs. analytical solution at q=const).
"""
from __future__ import annotations

import numpy as np

from analyses.types import TpsInDepthResult

# Default material: PICA-family representative properties
# Source: Milos & Chen 2009 "Two-Temperature PICA Ablation Model", JTHT 23(4)
_PICA_K = 0.27           # W/(m·K)  — through-thickness conductivity
_PICA_RHO = 270.0        # kg/m³    — virgin PICA density
_PICA_CP = 1260.0        # J/(kg·K) — specific heat at 500 K representative

_N_NODES = 40            # spatial nodes (surface=0 … backface=N-1)
_T_SPACE_K = 200.0       # initial / far-field temperature, K
_STEFAN_BOLTZMANN_W_M2_K4 = 5.670374419e-8
_MAX_SURFACE_ITER_TEMP_K = 8000.0


def _thomas(lo: np.ndarray, diag: np.ndarray, hi: np.ndarray, rhs: np.ndarray) -> np.ndarray:
    """Thomas algorithm for a tridiagonal system.  Modifies diag and rhs in-place."""
    n = len(diag)
    diag = diag.copy()
    rhs = rhs.copy()
    for i in range(1, n):
        m = lo[i - 1] / diag[i - 1]
        diag[i] -= m * hi[i - 1]
        rhs[i] -= m * rhs[i - 1]
    x = np.zeros(n)
    x[-1] = rhs[-1] / diag[-1]
    for i in range(n - 2, -1, -1):
        x[i] = (rhs[i] - hi[i] * x[i + 1]) / diag[i]
    return x


def compute_tps_in_depth_response(
    heating_rates_W_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    thickness_m: float,
    sensor_depths_m: tuple[float, ...],
    k_W_mK: float = _PICA_K,
    rho_kg_m3: float = _PICA_RHO,
    cp_J_kgK: float = _PICA_CP,
    T_initial_K: float = _T_SPACE_K,
    T_biology_limit_K: float = 310.0,
    surface_boundary: str = "applied_flux",
    surface_emissivity: float = 0.85,
    surface_absorptivity: float = 1.0,
    incident_radiative_flux_W_m2: tuple[float, ...] | None = None,
    surface_iteration_max: int = 40,
    surface_iteration_tol_K: float = 1.0e-3,
    surface_iteration_relaxation: float = 0.6,
    surface_flux_half_cell_factor: float | None = None,
) -> TpsInDepthResult:
    """Compute 1D transient temperature profiles through a TPS layer.

    Uses Crank-Nicolson implicit finite differences with a Thomas algorithm
    tridiagonal solver.  Applied to the Hosted_IOD instrumented-TPS stretch
    objective — predicts temperature at sensor depths during re-entry.

    Parameters
    ----------
    heating_rates_W_m2:
        Surface stagnation heating flux time history (W/m²).  Length must equal
        len(time_s).  Zero values before/after peak heating are valid.
    time_s:
        Time grid (seconds).  Must be monotonically increasing.
    thickness_m:
        Total TPS layer thickness (m).
    sensor_depths_m:
        Depths from outer surface where temperatures are recorded (m).
        Values outside [0, thickness_m] are clipped to nearest boundary.
    k_W_mK, rho_kg_m3, cp_J_kgK:
        TPS thermal conductivity (W/m·K), density (kg/m³), specific heat (J/kg·K).
    T_initial_K:
        Uniform initial temperature of TPS slab (K).
    T_biology_limit_K:
        Backface temperature threshold for biology survivability check (K).
    surface_boundary:
        `"applied_flux"` (legacy Neumann boundary) or `"radiative_equilibrium"`
        for Eq. 8b-style reradiating surface balance.
    surface_emissivity:
        Surface emissivity used by reradiation term (`epsilon * sigma * T_w^4`).
    surface_absorptivity:
        Absorptivity multiplier on optional incident radiative flux input.
    incident_radiative_flux_W_m2:
        Optional incident radiative heat-flux time series. If provided, this is
        added to the convective history after multiplying by absorptivity.
    surface_iteration_max, surface_iteration_tol_K, surface_iteration_relaxation:
        Controls for local nonlinear surface-temperature iteration under
        radiative-equilibrium boundary mode.
    surface_flux_half_cell_factor:
        Multiplier applied to surface source term in the finite-difference
        update. Defaults to `1.0` for legacy `"applied_flux"` and `2.0` for
        `"radiative_equilibrium"`.
    """
    n = _N_NODES
    dx = thickness_m / (n - 1)
    alpha = k_W_mK / (rho_kg_m3 * cp_J_kgK)  # thermal diffusivity, m²/s

    n_t = len(time_s)
    boundary = surface_boundary.strip().lower()
    if boundary not in {"applied_flux", "radiative_equilibrium"}:
        raise ValueError(
            "surface_boundary must be 'applied_flux' or 'radiative_equilibrium'"
        )

    if incident_radiative_flux_W_m2 is not None:
        if len(incident_radiative_flux_W_m2) != n_t:
            raise ValueError(
                "incident_radiative_flux_W_m2 must be aligned with time_s/heating_rates_W_m2"
            )
        q_incident = np.asarray(incident_radiative_flux_W_m2, dtype=float)
    else:
        q_incident = np.zeros(n_t, dtype=float)

    if surface_flux_half_cell_factor is None:
        surface_flux_half_cell_factor = 2.0 if boundary == "radiative_equilibrium" else 1.0
    surface_uses_half_cell = abs(float(surface_flux_half_cell_factor) - 2.0) <= 1.0e-12

    # Map sensor depths to nearest node indices
    sensor_indices: list[int] = [
        min(round(max(0.0, min(thickness_m, d)) / dx), n - 1)
        for d in sensor_depths_m
    ]

    n_sensors = len(sensor_depths_m)
    profiles: list[list[float]] = [[] for _ in range(n_sensors)]

    T = np.full(n, T_initial_K, dtype=float)
    time_to_biology_limit_s: float | None = None
    surface_balance_converged = True
    max_surface_balance_residual_K = 0.0
    max_surface_balance_iterations = 0

    def _solve_cn_step(previous: np.ndarray, dt_s: float, q_surface_w_m2: float) -> np.ndarray:
        r = alpha * dt_s / (dx * dx)

        rhs = np.empty(n)
        rhs[1:-1] = (
            0.5 * r * previous[:-2]
            + (1.0 - r) * previous[1:-1]
            + 0.5 * r * previous[2:]
        )
        if surface_uses_half_cell:
            rhs[0] = (
                (1.0 - r) * previous[0]
                + r * previous[1]
                + (2.0 * q_surface_w_m2 * dt_s / (rho_kg_m3 * cp_J_kgK * dx))
            )
        else:
            rhs[0] = (
                (1.0 - 0.5 * r) * previous[0]
                + 0.5 * r * previous[1]
                + (
                    surface_flux_half_cell_factor
                    * q_surface_w_m2
                    * dt_s
                    / (rho_kg_m3 * cp_J_kgK * dx)
                )
            )
        rhs[-1] = (1.0 - 0.5 * r) * previous[-1] + 0.5 * r * previous[-2]

        lo_vec = np.full(n - 1, -0.5 * r)
        hi_vec = np.full(n - 1, -0.5 * r)
        diag_vec = np.full(n, 1.0 + r)
        if surface_uses_half_cell:
            diag_vec[0] = 1.0 + r
            hi_vec[0] = -r
        else:
            diag_vec[0] = 1.0 + 0.5 * r
        diag_vec[-1] = 1.0 + 0.5 * r
        return _thomas(lo_vec, diag_vec, hi_vec, rhs)

    for step in range(n_t):
        for si, ni in enumerate(sensor_indices):
            profiles[si].append(float(T[ni]))

        if step == n_t - 1:
            break

        dt = time_s[step + 1] - time_s[step]
        if dt <= 0.0:
            continue

        q_in = float(heating_rates_W_m2[step]) + (
            float(surface_absorptivity) * float(q_incident[step])
        )
        T_previous = T
        if boundary == "applied_flux":
            T = _solve_cn_step(T_previous, dt, q_in)
        else:
            tw_guess = min(max(float(T_previous[0]), 0.0), _MAX_SURFACE_ITER_TEMP_K)
            tw_prev_iter: float | None = None
            g_prev: float | None = None
            solved = T_previous
            converged_this_step = False
            step_residual_k = 0.0
            step_iterations = 0
            for iteration_idx in range(max(1, surface_iteration_max)):
                tw_eval = min(max(tw_guess, 0.0), _MAX_SURFACE_ITER_TEMP_K)
                q_surface = q_in - (
                    float(surface_emissivity)
                    * _STEFAN_BOLTZMANN_W_M2_K4
                    * tw_eval ** 4
                )
                solved = _solve_cn_step(T_previous, dt, q_surface)
                tw_next = float(solved[0])
                step_iterations = iteration_idx + 1
                if not np.isfinite(tw_next):
                    step_residual_k = float("inf")
                    break
                g_current = tw_next - tw_eval
                step_residual_k = abs(g_current)
                if step_residual_k <= surface_iteration_tol_K:
                    tw_guess = tw_next
                    converged_this_step = True
                    break
                if (
                    tw_prev_iter is not None
                    and g_prev is not None
                    and abs(g_current - g_prev) > 1.0e-9
                ):
                    tw_candidate = tw_eval - (
                        g_current * (tw_eval - tw_prev_iter) / (g_current - g_prev)
                    )
                else:
                    tw_candidate = (
                        tw_eval + float(surface_iteration_relaxation) * g_current
                    )
                if not np.isfinite(tw_candidate):
                    step_residual_k = float("inf")
                    break
                tw_prev_iter = tw_eval
                g_prev = g_current
                tw_guess = min(
                    max(float(tw_candidate), 0.0),
                    _MAX_SURFACE_ITER_TEMP_K,
                )
            if not converged_this_step:
                surface_balance_converged = False
            max_surface_balance_residual_K = max(
                max_surface_balance_residual_K,
                float(step_residual_k),
            )
            max_surface_balance_iterations = max(
                max_surface_balance_iterations,
                step_iterations,
            )
            T = solved

        if time_to_biology_limit_s is None and T[-1] > T_biology_limit_K:
            time_to_biology_limit_s = float(time_s[step + 1])

    peak_surface_temp_K = max(profiles[0]) if profiles and profiles[0] else T_initial_K
    peak_backface_temp_K = max(profiles[-1]) if profiles and profiles[-1] else T_initial_K

    return TpsInDepthResult(
        sensor_depths_m=tuple(float(d) for d in sensor_depths_m),
        time_s=tuple(float(t) for t in time_s),
        temperature_profiles_K=tuple(tuple(row) for row in profiles),
        peak_surface_temp_K=peak_surface_temp_K,
        peak_backface_temp_K=peak_backface_temp_K,
        time_to_biology_limit_s=time_to_biology_limit_s,
        surface_balance_converged=surface_balance_converged,
        max_surface_balance_residual_K=max_surface_balance_residual_K,
        max_surface_balance_iterations=max_surface_balance_iterations,
    )


AVAILABLE_METHODS: dict[str, object] = {
    "compute_tps_in_depth_response": compute_tps_in_depth_response,
}
