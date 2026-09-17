from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from analyses.types import TpsInDepthResult

_N_NODES = 40
_T_SPACE_K = 200.0
_STEFAN_BOLTZMANN_W_M2_K4 = 5.670374419e-8
_MAX_SURFACE_ITER_TEMP_K = 8000.0
_UNIVERSAL_GAS_CONSTANT_J_MOLK = 8.314462618


@dataclass(frozen=True)
class DecomposingMaterialModel:
    virgin_density_kg_m3: float
    char_density_kg_m3: float
    resin_mass_fraction: float
    fiber_mass_fraction: float
    resin_arrhenius_pre_exponential_1_s: float
    resin_arrhenius_activation_energy_j_mol: float
    fiber_arrhenius_pre_exponential_1_s: float
    fiber_arrhenius_activation_energy_j_mol: float
    temperature_curve_k: tuple[float, ...]
    k_virgin_curve_w_mk: tuple[float, ...]
    k_char_curve_w_mk: tuple[float, ...]
    cp_virgin_curve_j_kgk: tuple[float, ...]
    cp_char_curve_j_kgk: tuple[float, ...]
    surface_emissivity: float
    surface_absorptivity: float
    bondline_allowable_temperature_k: float
    recession_threshold_k: float = 2000.0


@dataclass(frozen=True)
class DecomposingTPSResult:
    thermal: TpsInDepthResult
    char_fraction_profiles: tuple[tuple[float, ...], ...]
    final_node_char_fraction: tuple[float, ...]
    char_depth_m: float


def parse_decomposing_material_model(payload: dict[str, object]) -> DecomposingMaterialModel:
    if not isinstance(payload, dict):
        raise ValueError("material kinetics payload must be a mapping")

    material_kinetics = _nested_mapping(payload, "material_kinetics")
    component_mass_fractions = _nested_mapping(material_kinetics, "component_mass_fractions")
    arrhenius = _nested_mapping(material_kinetics, "arrhenius")
    resin_arrhenius = _nested_mapping(arrhenius, "resin")
    fiber_arrhenius = _nested_mapping(arrhenius, "fiber")
    state_property_curves = _nested_mapping(material_kinetics, "state_property_curves")
    boundary_conditions = _nested_mapping(payload, "boundary_conditions")
    limits = _nested_mapping(payload, "limits")

    temperature_curve_k = _numeric_tuple(state_property_curves.get("temperature_k"), "temperature_k")
    k_virgin_curve_w_mk = _numeric_tuple(
        state_property_curves.get("k_virgin_w_mk"),
        "k_virgin_w_mk",
    )
    k_char_curve_w_mk = _numeric_tuple(
        state_property_curves.get("k_char_w_mk"),
        "k_char_w_mk",
    )
    cp_virgin_curve_j_kgk = _numeric_tuple(
        state_property_curves.get("cp_virgin_j_kgk"),
        "cp_virgin_j_kgk",
    )
    cp_char_curve_j_kgk = _numeric_tuple(
        state_property_curves.get("cp_char_j_kgk"),
        "cp_char_j_kgk",
    )

    n = len(temperature_curve_k)
    if n < 2:
        raise ValueError("temperature_k must contain at least two support points")
    for name, curve in (
        ("k_virgin_w_mk", k_virgin_curve_w_mk),
        ("k_char_w_mk", k_char_curve_w_mk),
        ("cp_virgin_j_kgk", cp_virgin_curve_j_kgk),
        ("cp_char_j_kgk", cp_char_curve_j_kgk),
    ):
        if len(curve) != n:
            raise ValueError(f"{name} must have the same length as temperature_k")

    resin_mass_fraction = _positive_float(component_mass_fractions.get("resin"), "component_mass_fractions.resin")
    fiber_mass_fraction = _positive_float(component_mass_fractions.get("fiber"), "component_mass_fractions.fiber")
    if resin_mass_fraction + fiber_mass_fraction <= 0.0:
        raise ValueError("component_mass_fractions must sum to a positive value")

    return DecomposingMaterialModel(
        virgin_density_kg_m3=_positive_float(
            material_kinetics.get("virgin_density_kg_m3"),
            "material_kinetics.virgin_density_kg_m3",
        ),
        char_density_kg_m3=_positive_float(
            material_kinetics.get("char_density_kg_m3"),
            "material_kinetics.char_density_kg_m3",
        ),
        resin_mass_fraction=resin_mass_fraction,
        fiber_mass_fraction=fiber_mass_fraction,
        resin_arrhenius_pre_exponential_1_s=_positive_float(
            resin_arrhenius.get("pre_exponential_1_s"),
            "material_kinetics.arrhenius.resin.pre_exponential_1_s",
        ),
        resin_arrhenius_activation_energy_j_mol=_positive_float(
            resin_arrhenius.get("activation_energy_j_mol"),
            "material_kinetics.arrhenius.resin.activation_energy_j_mol",
        ),
        fiber_arrhenius_pre_exponential_1_s=_positive_float(
            fiber_arrhenius.get("pre_exponential_1_s"),
            "material_kinetics.arrhenius.fiber.pre_exponential_1_s",
        ),
        fiber_arrhenius_activation_energy_j_mol=_positive_float(
            fiber_arrhenius.get("activation_energy_j_mol"),
            "material_kinetics.arrhenius.fiber.activation_energy_j_mol",
        ),
        temperature_curve_k=temperature_curve_k,
        k_virgin_curve_w_mk=k_virgin_curve_w_mk,
        k_char_curve_w_mk=k_char_curve_w_mk,
        cp_virgin_curve_j_kgk=cp_virgin_curve_j_kgk,
        cp_char_curve_j_kgk=cp_char_curve_j_kgk,
        surface_emissivity=_positive_float(
            boundary_conditions.get("emissivity"),
            "boundary_conditions.emissivity",
        ),
        surface_absorptivity=_positive_float(
            boundary_conditions.get("absorptivity"),
            "boundary_conditions.absorptivity",
        ),
        bondline_allowable_temperature_k=_positive_float(
            limits.get("bondline_allowable_temperature_k"),
            "limits.bondline_allowable_temperature_k",
        ),
        recession_threshold_k=_positive_float(
            material_kinetics.get("recession_threshold_k", 2000.0),
            "material_kinetics.recession_threshold_k",
        ),
    )


def compute_decomposing_tps_response(
    *,
    heating_rates_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    thickness_m: float,
    sensor_depths_m: tuple[float, ...],
    material: DecomposingMaterialModel,
    initial_temperature_k: float = _T_SPACE_K,
    biology_limit_k: float = 310.0,
    incident_radiative_flux_w_m2: tuple[float, ...] | None = None,
    surface_iteration_max: int = 40,
    surface_iteration_tol_k: float = 1.0e-3,
    surface_iteration_relaxation: float = 0.6,
) -> DecomposingTPSResult:
    if len(heating_rates_w_m2) != len(time_s) or len(time_s) < 2:
        raise ValueError("heating-rate and time vectors must be aligned and non-trivial")
    if thickness_m <= 0.0:
        raise ValueError("thickness_m must be positive")

    n = _N_NODES
    dx = thickness_m / (n - 1)
    n_t = len(time_s)

    if incident_radiative_flux_w_m2 is not None:
        if len(incident_radiative_flux_w_m2) != n_t:
            raise ValueError("incident_radiative_flux_w_m2 must align with time grid")
        q_incident = np.asarray(incident_radiative_flux_w_m2, dtype=float)
    else:
        q_incident = np.zeros(n_t, dtype=float)

    sensor_indices: list[int] = [
        min(round(max(0.0, min(thickness_m, d)) / dx), n - 1)
        for d in sensor_depths_m
    ]
    n_sensors = len(sensor_indices)

    t = np.full(n, float(initial_temperature_k), dtype=float)
    resin_remaining = np.ones(n, dtype=float)
    fiber_remaining = np.ones(n, dtype=float)

    temperature_profiles: list[list[float]] = [[] for _ in range(n_sensors)]
    char_profiles: list[list[float]] = [[] for _ in range(n_sensors)]
    time_to_biology_limit_s: float | None = None
    surface_balance_converged = True
    max_surface_balance_residual_k = 0.0
    max_surface_balance_iterations = 0

    for step in range(n_t):
        m_remaining = _mass_remaining_fraction(
            resin_remaining=resin_remaining,
            fiber_remaining=fiber_remaining,
            resin_mass_fraction=material.resin_mass_fraction,
            fiber_mass_fraction=material.fiber_mass_fraction,
        )
        char_fraction = np.clip(1.0 - m_remaining, 0.0, 1.0)
        for si, ni in enumerate(sensor_indices):
            temperature_profiles[si].append(float(t[ni]))
            char_profiles[si].append(float(char_fraction[ni]))
        if step == n_t - 1:
            break

        dt = float(time_s[step + 1]) - float(time_s[step])
        if dt <= 0.0:
            continue

        rho, k_profile, cp_profile = _material_property_fields(
            temperature_k=t,
            mass_remaining=m_remaining,
            material=material,
        )
        rho_cp = np.clip(rho * cp_profile, 1.0e-6, None)
        q_in = float(heating_rates_w_m2[step]) + (
            material.surface_absorptivity * float(q_incident[step])
        )

        t_previous = t.copy()
        tw_guess = min(max(float(t_previous[0]), 0.0), _MAX_SURFACE_ITER_TEMP_K)
        tw_prev_iter: float | None = None
        g_prev: float | None = None
        solved = t_previous
        converged_this_step = False
        step_residual_k = 0.0
        step_iterations = 0
        for iteration_idx in range(max(1, surface_iteration_max)):
            tw_eval = min(max(tw_guess, 0.0), _MAX_SURFACE_ITER_TEMP_K)
            q_surface = q_in - (
                material.surface_emissivity
                * _STEFAN_BOLTZMANN_W_M2_K4
                * tw_eval ** 4
            )
            solved = _solve_variable_property_step(
                previous=t_previous,
                rho_cp=rho_cp,
                conductivity=k_profile,
                dt_s=dt,
                dx_m=dx,
                q_surface_w_m2=q_surface,
            )
            tw_next = float(solved[0])
            step_iterations = iteration_idx + 1
            if not np.isfinite(tw_next):
                step_residual_k = float("inf")
                break
            g_current = tw_next - tw_eval
            step_residual_k = abs(g_current)
            if step_residual_k <= surface_iteration_tol_k:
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
                tw_candidate = tw_eval + float(surface_iteration_relaxation) * g_current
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
        max_surface_balance_residual_k = max(
            max_surface_balance_residual_k,
            float(step_residual_k),
        )
        max_surface_balance_iterations = max(
            max_surface_balance_iterations,
            step_iterations,
        )
        t = solved
        resin_remaining, fiber_remaining = _advance_decomposition_state(
            temperature_k=t,
            dt_s=dt,
            resin_remaining=resin_remaining,
            fiber_remaining=fiber_remaining,
            material=material,
        )

        if time_to_biology_limit_s is None and t[-1] > biology_limit_k:
            time_to_biology_limit_s = float(time_s[step + 1])

    final_m_remaining = _mass_remaining_fraction(
        resin_remaining=resin_remaining,
        fiber_remaining=fiber_remaining,
        resin_mass_fraction=material.resin_mass_fraction,
        fiber_mass_fraction=material.fiber_mass_fraction,
    )
    final_char_fraction = tuple(float(v) for v in np.clip(1.0 - final_m_remaining, 0.0, 1.0))
    peak_surface_temp_k = max(temperature_profiles[0]) if temperature_profiles else float(initial_temperature_k)
    peak_backface_temp_k = max(temperature_profiles[-1]) if temperature_profiles else float(initial_temperature_k)

    thermal = TpsInDepthResult(
        sensor_depths_m=tuple(float(d) for d in sensor_depths_m),
        time_s=tuple(float(v) for v in time_s),
        temperature_profiles_K=tuple(tuple(row) for row in temperature_profiles),
        peak_surface_temp_K=float(peak_surface_temp_k),
        peak_backface_temp_K=float(peak_backface_temp_k),
        time_to_biology_limit_s=time_to_biology_limit_s,
        surface_balance_converged=surface_balance_converged,
        max_surface_balance_residual_K=max_surface_balance_residual_k,
        max_surface_balance_iterations=max_surface_balance_iterations,
    )
    return DecomposingTPSResult(
        thermal=thermal,
        char_fraction_profiles=tuple(tuple(row) for row in char_profiles),
        final_node_char_fraction=final_char_fraction,
        char_depth_m=_char_depth_from_profile(
            final_char_fraction=final_char_fraction,
            thickness_m=thickness_m,
            char_fraction_threshold=0.5,
        ),
    )


def _solve_variable_property_step(
    *,
    previous: np.ndarray,
    rho_cp: np.ndarray,
    conductivity: np.ndarray,
    dt_s: float,
    dx_m: float,
    q_surface_w_m2: float,
) -> np.ndarray:
    n = len(previous)
    lo = np.zeros(n - 1, dtype=float)
    diag = np.ones(n, dtype=float)
    hi = np.zeros(n - 1, dtype=float)
    rhs = previous.copy()

    def interface_k(i: int, j: int) -> float:
        left = max(float(conductivity[i]), 1.0e-12)
        right = max(float(conductivity[j]), 1.0e-12)
        return 2.0 * left * right / (left + right)

    # Surface node (half cell with applied surface flux source).
    k_half = interface_k(0, 1)
    r_surface = dt_s * k_half / (float(rho_cp[0]) * dx_m * dx_m)
    diag[0] = 1.0 + 2.0 * r_surface
    hi[0] = -2.0 * r_surface
    rhs[0] = previous[0] + (2.0 * q_surface_w_m2 * dt_s) / (float(rho_cp[0]) * dx_m)

    # Interior nodes.
    for i in range(1, n - 1):
        k_left = interface_k(i - 1, i)
        k_right = interface_k(i, i + 1)
        r_left = dt_s * k_left / (float(rho_cp[i]) * dx_m * dx_m)
        r_right = dt_s * k_right / (float(rho_cp[i]) * dx_m * dx_m)
        lo[i - 1] = -r_left
        diag[i] = 1.0 + r_left + r_right
        hi[i] = -r_right

    # Backface adiabatic.
    k_back = interface_k(n - 2, n - 1)
    r_back = dt_s * k_back / (float(rho_cp[n - 1]) * dx_m * dx_m)
    lo[n - 2] = -2.0 * r_back
    diag[n - 1] = 1.0 + 2.0 * r_back

    return _thomas(lo=lo, diag=diag, hi=hi, rhs=rhs)


def _thomas(lo: np.ndarray, diag: np.ndarray, hi: np.ndarray, rhs: np.ndarray) -> np.ndarray:
    n = len(diag)
    diag_work = diag.copy()
    rhs_work = rhs.copy()
    for i in range(1, n):
        multiplier = lo[i - 1] / diag_work[i - 1]
        diag_work[i] -= multiplier * hi[i - 1]
        rhs_work[i] -= multiplier * rhs_work[i - 1]
    x = np.zeros(n, dtype=float)
    x[-1] = rhs_work[-1] / diag_work[-1]
    for i in range(n - 2, -1, -1):
        x[i] = (rhs_work[i] - hi[i] * x[i + 1]) / diag_work[i]
    return x


def _material_property_fields(
    *,
    temperature_k: np.ndarray,
    mass_remaining: np.ndarray,
    material: DecomposingMaterialModel,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    temp = np.asarray(temperature_k, dtype=float)
    remaining = np.clip(np.asarray(mass_remaining, dtype=float), 0.0, 1.0)
    rho = material.char_density_kg_m3 + (
        material.virgin_density_kg_m3 - material.char_density_kg_m3
    ) * remaining

    k_virgin = np.interp(temp, material.temperature_curve_k, material.k_virgin_curve_w_mk)
    k_char = np.interp(temp, material.temperature_curve_k, material.k_char_curve_w_mk)
    cp_virgin = np.interp(temp, material.temperature_curve_k, material.cp_virgin_curve_j_kgk)
    cp_char = np.interp(temp, material.temperature_curve_k, material.cp_char_curve_j_kgk)

    k = k_char + (k_virgin - k_char) * remaining
    cp = cp_char + (cp_virgin - cp_char) * remaining
    return (
        np.clip(rho, 1.0e-6, None),
        np.clip(k, 1.0e-6, None),
        np.clip(cp, 1.0e-6, None),
    )


def _advance_decomposition_state(
    *,
    temperature_k: np.ndarray,
    dt_s: float,
    resin_remaining: np.ndarray,
    fiber_remaining: np.ndarray,
    material: DecomposingMaterialModel,
) -> tuple[np.ndarray, np.ndarray]:
    t = np.clip(np.asarray(temperature_k, dtype=float), 1.0, None)
    resin_rate = material.resin_arrhenius_pre_exponential_1_s * np.exp(
        -material.resin_arrhenius_activation_energy_j_mol
        / (_UNIVERSAL_GAS_CONSTANT_J_MOLK * t)
    )
    fiber_rate = material.fiber_arrhenius_pre_exponential_1_s * np.exp(
        -material.fiber_arrhenius_activation_energy_j_mol
        / (_UNIVERSAL_GAS_CONSTANT_J_MOLK * t)
    )
    next_resin = np.clip(resin_remaining * np.exp(-resin_rate * dt_s), 0.0, 1.0)
    next_fiber = np.clip(fiber_remaining * np.exp(-fiber_rate * dt_s), 0.0, 1.0)
    return next_resin, next_fiber


def _mass_remaining_fraction(
    *,
    resin_remaining: np.ndarray,
    fiber_remaining: np.ndarray,
    resin_mass_fraction: float,
    fiber_mass_fraction: float,
) -> np.ndarray:
    normalizer = max(resin_mass_fraction + fiber_mass_fraction, 1.0e-9)
    return (
        resin_mass_fraction * resin_remaining + fiber_mass_fraction * fiber_remaining
    ) / normalizer


def _char_depth_from_profile(
    *,
    final_char_fraction: tuple[float, ...],
    thickness_m: float,
    char_fraction_threshold: float,
) -> float:
    if not final_char_fraction:
        return 0.0
    n = len(final_char_fraction)
    if n <= 1:
        return 0.0
    dx = thickness_m / (n - 1)
    deepest_index = -1
    for index, value in enumerate(final_char_fraction):
        if float(value) >= char_fraction_threshold:
            deepest_index = index
        else:
            break
    if deepest_index < 0:
        return 0.0
    return float(min(thickness_m, deepest_index * dx))


def _nested_mapping(payload: dict[str, object], key: str) -> dict[str, object]:
    node = payload.get(key)
    if not isinstance(node, dict):
        raise ValueError(f"missing mapping for '{key}'")
    return node


def _numeric_tuple(value: object, name: str) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be a list of numeric values")
    out: list[float] = []
    for idx, item in enumerate(value):
        try:
            parsed = float(item)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}[{idx}] must be numeric") from exc
        if not math.isfinite(parsed):
            raise ValueError(f"{name}[{idx}] must be finite")
        out.append(parsed)
    if not out:
        raise ValueError(f"{name} must not be empty")
    return tuple(out)


def _positive_float(value: object, name: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(parsed) or parsed <= 0.0:
        raise ValueError(f"{name} must be positive")
    return parsed
