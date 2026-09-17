from __future__ import annotations

import math
from dataclasses import dataclass

from analyses.structures.tps_decomposition import (
    DecomposingMaterialModel,
    compute_decomposing_tps_response,
)
from analyses.structures.tps_response import compute_tps_in_depth_response

TPS_METHOD_ENGINEERING_CORRELATION = "engineering_correlation"
TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC = "engineering_penetration_heuristic"
TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY = "conduction_constant_property"
TPS_METHOD_DEC_BRAUN_DECOMPOSING = "dec_braun_decomposing"
TPS_METHOD_CMA_CHARRING = "cma_charring"

_TPS_METHOD_SELECTABLE = (
    TPS_METHOD_ENGINEERING_CORRELATION,
    TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
    TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    TPS_METHOD_DEC_BRAUN_DECOMPOSING,
    TPS_METHOD_CMA_CHARRING,
)
_TPS_METHOD_ALIAS_MAP = {
    "engineering": TPS_METHOD_ENGINEERING_CORRELATION,
    "engineering_correlation": TPS_METHOD_ENGINEERING_CORRELATION,
    "engineering_penetration_heuristic": TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
    "dec_braun_approximate": TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    "dec_braun": TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    "braun": TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    "conduction_constant_property": TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    "dec_braun_decomposing": TPS_METHOD_DEC_BRAUN_DECOMPOSING,
    "cma_charring": TPS_METHOD_CMA_CHARRING,
}


@dataclass(frozen=True)
class TPSSizingEstimate:
    method: str
    thickness_m: float
    recession_depth_m: float
    char_depth_m: float | None
    remaining_thickness_m: float
    estimated_mass_kg: float
    thermal_penetration_depth_m: float
    notes: tuple[str, ...]


@dataclass(frozen=True)
class TPSMethodSelection:
    requested_method: str
    effective_method: str
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class TPSMethodMetadata:
    method_id: str
    fidelity_rung: str
    fidelity_label: str
    sizing_criterion: str
    physics_claims: tuple[str, ...]
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class TPSResponseEstimate:
    sensor_depths_m: tuple[float, ...]
    time_s: tuple[float, ...]
    heating_rate_w_m2: tuple[float, ...]
    surface_temperature_k: tuple[float, ...]
    backface_temperature_k: tuple[float, ...]
    temperature_profiles_k: tuple[tuple[float, ...], ...]
    peak_surface_temperature_k: float
    peak_backface_temperature_k: float
    time_to_biology_limit_s: float | None
    surface_balance_converged: bool = True
    max_surface_balance_residual_k: float = 0.0
    max_surface_balance_iterations: int = 0
    char_fraction_profiles: tuple[tuple[float, ...], ...] = ()
    final_node_char_fraction: tuple[float, ...] = ()
    char_depth_m: float | None = None


@dataclass(frozen=True)
class TPSSizingConvergence:
    converged: bool
    status: str
    iterations: int
    target_peak_backface_k: float
    achieved_peak_backface_k: float
    residual_k: float
    lower_bound_m: float
    upper_bound_m: float
    thickness_m: float
    message: str | None = None


@dataclass(frozen=True)
class TPSRecessionSummary:
    recession_depth_m: float
    active_time_s: float
    threshold_k: float


@dataclass(frozen=True)
class TPSRecessionCoupledSizing:
    total_thickness_m: float
    effective_insulation_thickness_m: float
    recession: TPSRecessionSummary
    response: TPSResponseEstimate
    convergence: TPSSizingConvergence
    outer_iterations: int
    coupling_mode: str = "single_pass_surviving_insulation_sized_then_recession_added"


def integrate_heat_load(
    *,
    heating_rate_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
) -> float:
    if len(heating_rate_w_m2) != len(time_s) or len(time_s) < 2:
        return 0.0
    total_j_m2 = 0.0
    for idx in range(1, len(time_s)):
        dt = float(time_s[idx]) - float(time_s[idx - 1])
        if dt <= 0.0:
            continue
        q_avg = 0.5 * (float(heating_rate_w_m2[idx]) + float(heating_rate_w_m2[idx - 1]))
        total_j_m2 += q_avg * dt
    return total_j_m2


def compute_thresholded_recession_depth(
    *,
    heating_rate_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    surface_temperature_k: tuple[float, ...],
    density_kg_m3: float,
    h_abl_j_kg: float,
    recession_threshold_k: float = 2000.0,
) -> TPSRecessionSummary:
    if density_kg_m3 <= 0.0 or h_abl_j_kg <= 0.0:
        raise ValueError("density_kg_m3 and h_abl_j_kg must be positive")
    if recession_threshold_k <= 0.0:
        raise ValueError("recession_threshold_k must be positive")
    n = min(len(heating_rate_w_m2), len(time_s), len(surface_temperature_k))
    if n < 2:
        return TPSRecessionSummary(
            recession_depth_m=0.0,
            active_time_s=0.0,
            threshold_k=recession_threshold_k,
        )

    recession_depth_m = 0.0
    active_time_s = 0.0
    for idx in range(1, n):
        dt = float(time_s[idx]) - float(time_s[idx - 1])
        if dt <= 0.0:
            continue
        q_avg = 0.5 * (
            float(heating_rate_w_m2[idx - 1]) + float(heating_rate_w_m2[idx])
        )
        t0 = float(surface_temperature_k[idx - 1])
        t1 = float(surface_temperature_k[idx])

        if t0 >= recession_threshold_k and t1 >= recession_threshold_k:
            active_fraction = 1.0
        elif t0 < recession_threshold_k and t1 < recession_threshold_k:
            active_fraction = 0.0
        else:
            delta = t1 - t0
            if abs(delta) < 1.0e-9:
                active_fraction = 0.5 if t1 >= recession_threshold_k else 0.0
            elif t0 < recession_threshold_k < t1:
                active_fraction = (t1 - recession_threshold_k) / delta
            else:
                active_fraction = (t0 - recession_threshold_k) / (t0 - t1)
            active_fraction = max(0.0, min(1.0, active_fraction))

        active_dt = dt * active_fraction
        active_time_s += active_dt
        recession_depth_m += (
            q_avg * active_dt / (density_kg_m3 * h_abl_j_kg)
        )

    return TPSRecessionSummary(
        recession_depth_m=max(recession_depth_m, 0.0),
        active_time_s=max(active_time_s, 0.0),
        threshold_k=recession_threshold_k,
    )


def selectable_tps_methods() -> tuple[str, ...]:
    return _TPS_METHOD_SELECTABLE


def resolve_tps_method(method: str | None) -> TPSMethodSelection:
    raw = str(method).strip().lower() if method is not None else ""
    if not raw:
        return TPSMethodSelection(
            requested_method=TPS_METHOD_ENGINEERING_CORRELATION,
            effective_method=TPS_METHOD_ENGINEERING_CORRELATION,
            warnings=(),
        )

    mapped = _TPS_METHOD_ALIAS_MAP.get(raw)
    if mapped is None:
        return TPSMethodSelection(
            requested_method=raw,
            effective_method=TPS_METHOD_ENGINEERING_CORRELATION,
            warnings=(
                f"Unsupported TPS method '{raw}'. Falling back to "
                f"'{TPS_METHOD_ENGINEERING_CORRELATION}'.",
            ),
        )

    warnings: list[str] = []
    if raw == "engineering":
        warnings.append(
            "'engineering' is deprecated; use 'engineering_correlation'.",
        )
    if raw in {"dec_braun_approximate", "dec_braun", "braun"}:
        warnings.append(
            f"'{raw}' is deprecated and does not represent Dec/Braun material-response physics; "
            f"using '{TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY}'.",
        )

    if mapped == TPS_METHOD_CMA_CHARRING:
        warnings.append(
            "cma_charring is an external-fidelity method and requires a configured "
            "external solver adapter (not currently available in-platform).",
        )

    return TPSMethodSelection(
        requested_method=raw,
        effective_method=mapped,
        warnings=tuple(warnings),
    )


def normalize_tps_method(method: str | None) -> str:
    return resolve_tps_method(method).effective_method


def tps_method_metadata(method: str | None) -> TPSMethodMetadata:
    resolved = normalize_tps_method(method)
    if resolved == TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC:
        return TPSMethodMetadata(
            method_id=TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
            fidelity_rung="L0",
            fidelity_label=(
                "Engineering penetration heuristic "
                "(interim; not Dec/Braun material-response)"
            ),
            sizing_criterion=(
                "Heat-load recession proxy + penetration allowance + fixed margin factors."
            ),
            physics_claims=(
                "Order-of-magnitude TPS sizing for trades.",
                "Non-decomposing 1D conduction post-check for wall/backface trend only.",
            ),
            limitations=(
                "No radiative-equilibrium surface balance (Eq. 8b).",
                "No iterative bondline sizing loop.",
                "No decomposition/char state evolution; not Dec/Braun Option 2.",
            ),
        )
    if resolved == TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY:
        return TPSMethodMetadata(
            method_id=TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
            fidelity_rung="L1",
            fidelity_label=(
                "Constant-property conduction sizing "
                "(radiative-equilibrium surface; no decomposition)"
            ),
            sizing_criterion=(
                "Bracketed thickness solve against peak backface temperature with "
                "constant-property transient conduction and reradiating surface balance."
            ),
            physics_claims=(
                "Transient wall and backface temperature history for a non-decomposing slab.",
                "Radiative-equilibrium surface treatment with reradiation term (Eq. 8b form).",
            ),
            limitations=(
                "Uses constant virgin properties (no decomposition/char state).",
                "No decomposition/char state evolution and no pyrolysis/blowing correction.",
            ),
        )
    if resolved == TPS_METHOD_DEC_BRAUN_DECOMPOSING:
        return TPSMethodMetadata(
            method_id=TPS_METHOD_DEC_BRAUN_DECOMPOSING,
            fidelity_rung="L2",
            fidelity_label=(
                "Dec/Braun Option 2 decomposing-solid response "
                "(Arrhenius char model; no blowing correction)"
            ),
            sizing_criterion=(
                "Bracketed thickness solve against backface limit with decomposing-solid "
                "state evolution and radiative-equilibrium surface balance."
            ),
            physics_claims=(
                "In-depth material response with decomposition/char state tracking.",
                "Radiative-equilibrium surface balance and thresholded ablation progression.",
            ),
            limitations=(
                "Requires kinetic/decomposition data not currently available in catalogue.",
                "Uses first-order two-component resin/fiber kinetics rather than the full Dec/Braun Eq. 9 density-ratio exponent form.",
                "Neglects pyrolysis-gas energy absorption and blowing correction.",
            ),
        )
    if resolved == TPS_METHOD_CMA_CHARRING:
        return TPSMethodMetadata(
            method_id=TPS_METHOD_CMA_CHARRING,
            fidelity_rung="L3",
            fidelity_label="CMA-class charring ablator (external adapter required)",
            sizing_criterion=(
                "External high-fidelity charring-ablator solve with bondline/response "
                "convergence managed by configured external adapter."
            ),
            physics_claims=(
                "Reserved for high-fidelity external CMA-class charring-ablation response.",
            ),
            limitations=(
                "No in-platform solver implementation for this method.",
                "Selection remains blocked until an external adapter is configured.",
            ),
        )
    return TPSMethodMetadata(
        method_id=TPS_METHOD_ENGINEERING_CORRELATION,
        fidelity_rung="L0",
        fidelity_label="Engineering heat-load correlation (no thermal solve)",
        sizing_criterion=(
            "Closed-form heat-load recession plus residual and margin factors."
        ),
        physics_claims=(
            "Order-of-magnitude TPS thickness and mass for trades.",
        ),
        limitations=(
            "No transient wall/backface temperature history.",
            "No decomposition/char state evolution.",
        ),
    )


def estimate_tps_sizing(
    *,
    method: str,
    total_heat_load_j_m2: float,
    peak_heat_flux_w_m2: float,
    entry_duration_s: float,
    reference_diameter_m: float,
    density_kg_m3: float,
    h_abl_j_kg: float,
    k_w_mk: float,
    cp_j_kgk: float,
    min_gauge_m: float,
    bondline_m: float,
    uq_factor: float = 1.0,
) -> TPSSizingEstimate:
    if total_heat_load_j_m2 <= 0.0:
        raise ValueError("total_heat_load_j_m2 must be positive")
    if reference_diameter_m <= 0.0:
        raise ValueError("reference_diameter_m must be positive")
    if density_kg_m3 <= 0.0 or h_abl_j_kg <= 0.0:
        raise ValueError("density_kg_m3 and h_abl_j_kg must be positive")
    if k_w_mk <= 0.0 or cp_j_kgk <= 0.0:
        raise ValueError("k_w_mk and cp_j_kgk must be positive")
    if entry_duration_s <= 0.0:
        entry_duration_s = 150.0

    area_m2 = math.pi * (reference_diameter_m * 0.5) ** 2
    alpha_m2_s = k_w_mk / (density_kg_m3 * cp_j_kgk)
    thermal_penetration_m = math.sqrt(4.0 * alpha_m2_s * entry_duration_s)
    recession_depth_m = total_heat_load_j_m2 / (density_kg_m3 * h_abl_j_kg)

    method_resolution = resolve_tps_method(method)
    method_norm = method_resolution.effective_method
    if method_norm in {
        TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
        TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    }:
        flux_factor = 1.0
        if peak_heat_flux_w_m2 > 0.0:
            # L0 penetration factors seed/bracket higher-fidelity solves only; L1/L2 final
            # thicknesses come from explicit transient sizing.
            flux_factor = max(0.8, min(1.4, (peak_heat_flux_w_m2 / 1.5e6) ** 0.20))
        recession_design_m = recession_depth_m * 1.10 * flux_factor
        conduction_allowance_m = 0.60 * thermal_penetration_m
        base_thickness_m = max(
            min_gauge_m,
            recession_design_m + conduction_allowance_m + bondline_m,
        )
        thickness_m = base_thickness_m * (1.10 * uq_factor)
        notes = [
            "Heat-load plus penetration sizing path is active.",
            "Thickness combines recession proxy + in-depth penetration allowance.",
            "Method does not compute decomposition/char state.",
        ]
        notes.extend(method_resolution.warnings)
        method_name = method_norm
    else:
        base_thickness_m = max(
            min_gauge_m,
            recession_depth_m + bondline_m + 0.002,
        )
        thickness_m = base_thickness_m * (1.20 * uq_factor)
        notes = [
            "Engineering baseline sizing path is active.",
            "Thickness combines heat-load recession with fixed residual and margin factors.",
            "No transient thermal solve is performed in this method mode.",
        ]
        notes.extend(method_resolution.warnings)
        method_name = TPS_METHOD_ENGINEERING_CORRELATION

    remaining_m = max(thickness_m - recession_depth_m, 0.0)
    estimated_mass_kg = thickness_m * area_m2 * density_kg_m3
    return TPSSizingEstimate(
        method=method_name,
        thickness_m=thickness_m,
        recession_depth_m=recession_depth_m,
        char_depth_m=None,
        remaining_thickness_m=remaining_m,
        estimated_mass_kg=estimated_mass_kg,
        thermal_penetration_depth_m=thermal_penetration_m,
        notes=tuple(notes),
    )


def simulate_tps_response(
    *,
    heating_rate_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    thickness_m: float,
    density_kg_m3: float,
    k_w_mk: float,
    cp_j_kgk: float,
    initial_temperature_k: float = 280.0,
    biology_limit_k: float = 310.0,
    boundary_mode: str = "applied_flux",
    surface_emissivity: float = 0.85,
    surface_absorptivity: float = 1.0,
) -> TPSResponseEstimate:
    if len(heating_rate_w_m2) != len(time_s) or len(time_s) < 2:
        raise ValueError("heating-rate and time vectors must be aligned and non-trivial")
    if thickness_m <= 0.0:
        raise ValueError("thickness_m must be positive")

    sensor_depths_m = (
        0.0,
        thickness_m * 0.25,
        thickness_m * 0.50,
        thickness_m * 0.75,
        thickness_m,
    )
    response = compute_tps_in_depth_response(
        heating_rates_W_m2=heating_rate_w_m2,
        time_s=time_s,
        thickness_m=thickness_m,
        sensor_depths_m=sensor_depths_m,
        k_W_mK=k_w_mk,
        rho_kg_m3=density_kg_m3,
        cp_J_kgK=cp_j_kgk,
        T_initial_K=initial_temperature_k,
        T_biology_limit_K=biology_limit_k,
        surface_boundary=boundary_mode,
        surface_emissivity=surface_emissivity,
        surface_absorptivity=surface_absorptivity,
    )
    profiles = tuple(tuple(float(v) for v in row) for row in response.temperature_profiles_K)
    surface_profile = profiles[0] if profiles else ()
    backface_profile = profiles[-1] if profiles else ()

    return TPSResponseEstimate(
        sensor_depths_m=tuple(float(v) for v in sensor_depths_m),
        time_s=tuple(float(v) for v in time_s),
        heating_rate_w_m2=tuple(float(v) for v in heating_rate_w_m2),
        surface_temperature_k=surface_profile,
        backface_temperature_k=backface_profile,
        temperature_profiles_k=profiles,
        peak_surface_temperature_k=float(response.peak_surface_temp_K),
        peak_backface_temperature_k=float(response.peak_backface_temp_K),
        time_to_biology_limit_s=(
            float(response.time_to_biology_limit_s)
            if response.time_to_biology_limit_s is not None
            else None
        ),
        surface_balance_converged=bool(response.surface_balance_converged),
        max_surface_balance_residual_k=float(response.max_surface_balance_residual_K),
        max_surface_balance_iterations=int(response.max_surface_balance_iterations),
    )


def simulate_decomposing_tps_response(
    *,
    heating_rate_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    thickness_m: float,
    material: DecomposingMaterialModel,
    initial_temperature_k: float = 280.0,
    biology_limit_k: float | None = None,
) -> TPSResponseEstimate:
    target_biology_limit = (
        float(biology_limit_k)
        if biology_limit_k is not None
        else float(material.bondline_allowable_temperature_k)
    )
    sensor_depths_m = (
        0.0,
        thickness_m * 0.25,
        thickness_m * 0.50,
        thickness_m * 0.75,
        thickness_m,
    )
    response = compute_decomposing_tps_response(
        heating_rates_w_m2=heating_rate_w_m2,
        time_s=time_s,
        thickness_m=thickness_m,
        sensor_depths_m=sensor_depths_m,
        material=material,
        initial_temperature_k=initial_temperature_k,
        biology_limit_k=target_biology_limit,
    )
    thermal = response.thermal
    profiles = tuple(tuple(float(v) for v in row) for row in thermal.temperature_profiles_K)
    surface_profile = profiles[0] if profiles else ()
    backface_profile = profiles[-1] if profiles else ()
    return TPSResponseEstimate(
        sensor_depths_m=tuple(float(v) for v in sensor_depths_m),
        time_s=tuple(float(v) for v in time_s),
        heating_rate_w_m2=tuple(float(v) for v in heating_rate_w_m2),
        surface_temperature_k=surface_profile,
        backface_temperature_k=backface_profile,
        temperature_profiles_k=profiles,
        peak_surface_temperature_k=float(thermal.peak_surface_temp_K),
        peak_backface_temperature_k=float(thermal.peak_backface_temp_K),
        time_to_biology_limit_s=(
            float(thermal.time_to_biology_limit_s)
            if thermal.time_to_biology_limit_s is not None
            else None
        ),
        surface_balance_converged=bool(thermal.surface_balance_converged),
        max_surface_balance_residual_k=float(thermal.max_surface_balance_residual_K),
        max_surface_balance_iterations=int(thermal.max_surface_balance_iterations),
        char_fraction_profiles=tuple(
            tuple(float(v) for v in row) for row in response.char_fraction_profiles
        ),
        final_node_char_fraction=tuple(float(v) for v in response.final_node_char_fraction),
        char_depth_m=float(response.char_depth_m),
    )


def size_decomposing_thickness_to_bondline_limit(
    *,
    heating_rate_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    material: DecomposingMaterialModel,
    target_peak_backface_k: float,
    initial_thickness_m: float,
    min_thickness_m: float,
    max_thickness_m: float,
    initial_temperature_k: float = 280.0,
    max_iterations: int = 14,
    temperature_tolerance_k: float = 0.5,
    thickness_tolerance_m: float = 5.0e-5,
) -> tuple[float, TPSResponseEstimate, TPSSizingConvergence]:
    if max_iterations < 1:
        raise ValueError("max_iterations must be >= 1")
    if target_peak_backface_k <= 0.0:
        raise ValueError("target_peak_backface_k must be positive")
    if min_thickness_m <= 0.0 or max_thickness_m <= 0.0:
        raise ValueError("thickness bounds must be positive")
    if min_thickness_m > max_thickness_m:
        raise ValueError("min_thickness_m must be <= max_thickness_m")

    def _evaluate(thickness_m: float) -> tuple[float, TPSResponseEstimate]:
        response = simulate_decomposing_tps_response(
            heating_rate_w_m2=heating_rate_w_m2,
            time_s=time_s,
            thickness_m=thickness_m,
            material=material,
            initial_temperature_k=initial_temperature_k,
            biology_limit_k=target_peak_backface_k,
        )
        return response.peak_backface_temperature_k, response

    iteration_count = 0
    low_m = max(min_thickness_m, 1.0e-4)
    high_m = min(max(initial_thickness_m, low_m), max_thickness_m)
    low_peak_k, low_resp = _evaluate(low_m)
    iteration_count += 1
    if low_peak_k <= target_peak_backface_k:
        convergence = TPSSizingConvergence(
            converged=True,
            status="target_already_met_at_min_thickness",
            iterations=iteration_count,
            target_peak_backface_k=target_peak_backface_k,
            achieved_peak_backface_k=low_peak_k,
            residual_k=low_peak_k - target_peak_backface_k,
            lower_bound_m=low_m,
            upper_bound_m=low_m,
            thickness_m=low_m,
            message="Minimum thickness already satisfies bondline limit.",
        )
        return low_m, low_resp, convergence

    high_peak_k, high_resp = _evaluate(high_m)
    iteration_count += 1
    while high_peak_k > target_peak_backface_k and high_m < max_thickness_m:
        low_m = high_m
        low_peak_k = high_peak_k
        grown_m = max(high_m * 1.4, high_m + 5.0e-4)
        high_m = min(grown_m, max_thickness_m)
        high_peak_k, high_resp = _evaluate(high_m)
        iteration_count += 1
        if iteration_count >= (max_iterations + 6):
            break

    if high_peak_k > target_peak_backface_k:
        convergence = TPSSizingConvergence(
            converged=False,
            status="unbracketed_at_max_thickness",
            iterations=iteration_count,
            target_peak_backface_k=target_peak_backface_k,
            achieved_peak_backface_k=high_peak_k,
            residual_k=high_peak_k - target_peak_backface_k,
            lower_bound_m=low_m,
            upper_bound_m=high_m,
            thickness_m=high_m,
            message="Could not bracket bondline target before reaching max_thickness_m.",
        )
        return high_m, high_resp, convergence

    # Bracket now satisfies: low_peak > target >= high_peak.
    for _ in range(max_iterations):
        residual_k = high_peak_k - target_peak_backface_k
        if abs(residual_k) <= temperature_tolerance_k or (high_m - low_m) <= thickness_tolerance_m:
            convergence = TPSSizingConvergence(
                converged=True,
                status="converged",
                iterations=iteration_count,
                target_peak_backface_k=target_peak_backface_k,
                achieved_peak_backface_k=high_peak_k,
                residual_k=residual_k,
                lower_bound_m=low_m,
                upper_bound_m=high_m,
                thickness_m=high_m,
                message="Bracketed solve converged to bondline target.",
            )
            return high_m, high_resp, convergence

        denom = high_peak_k - low_peak_k
        if abs(denom) > 1.0e-9:
            trial_m = low_m + (target_peak_backface_k - low_peak_k) * (high_m - low_m) / denom
        else:
            trial_m = 0.5 * (low_m + high_m)
        if not (low_m < trial_m < high_m):
            trial_m = 0.5 * (low_m + high_m)

        trial_peak_k, trial_resp = _evaluate(trial_m)
        iteration_count += 1
        if trial_peak_k > target_peak_backface_k:
            low_m = trial_m
            low_peak_k = trial_peak_k
        else:
            high_m = trial_m
            high_peak_k = trial_peak_k
            high_resp = trial_resp

    convergence = TPSSizingConvergence(
        converged=False,
        status="max_iterations_reached",
        iterations=iteration_count,
        target_peak_backface_k=target_peak_backface_k,
        achieved_peak_backface_k=high_peak_k,
        residual_k=high_peak_k - target_peak_backface_k,
        lower_bound_m=low_m,
        upper_bound_m=high_m,
        thickness_m=high_m,
        message="Reached max_iterations before meeting convergence tolerances.",
    )
    return high_m, high_resp, convergence


def size_decomposing_plus_recession_to_bondline_limit(
    *,
    heating_rate_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    material: DecomposingMaterialModel,
    target_peak_backface_k: float,
    initial_thickness_m: float,
    min_thickness_m: float,
    max_thickness_m: float,
    h_abl_j_kg: float,
    initial_temperature_k: float = 280.0,
    max_iterations: int = 14,
    temperature_tolerance_k: float = 0.5,
    thickness_tolerance_m: float = 5.0e-5,
) -> TPSRecessionCoupledSizing:
    """Size surviving insulation to the bondline limit, then add recession allowance."""
    effective_thickness_m, response, convergence = size_decomposing_thickness_to_bondline_limit(
        heating_rate_w_m2=heating_rate_w_m2,
        time_s=time_s,
        material=material,
        target_peak_backface_k=target_peak_backface_k,
        initial_thickness_m=initial_thickness_m,
        min_thickness_m=min_thickness_m,
        max_thickness_m=max_thickness_m,
        initial_temperature_k=initial_temperature_k,
        max_iterations=max_iterations,
        temperature_tolerance_k=temperature_tolerance_k,
        thickness_tolerance_m=thickness_tolerance_m,
    )
    recession = compute_thresholded_recession_depth(
        heating_rate_w_m2=heating_rate_w_m2,
        time_s=time_s,
        surface_temperature_k=response.surface_temperature_k,
        density_kg_m3=float(material.virgin_density_kg_m3),
        h_abl_j_kg=h_abl_j_kg,
        recession_threshold_k=float(material.recession_threshold_k),
    )
    return TPSRecessionCoupledSizing(
        total_thickness_m=effective_thickness_m + recession.recession_depth_m,
        effective_insulation_thickness_m=effective_thickness_m,
        recession=recession,
        response=response,
        convergence=convergence,
        outer_iterations=1,
    )


def size_insulation_thickness_to_bondline_limit(
    *,
    heating_rate_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    density_kg_m3: float,
    k_w_mk: float,
    cp_j_kgk: float,
    target_peak_backface_k: float,
    initial_thickness_m: float,
    min_thickness_m: float,
    max_thickness_m: float,
    initial_temperature_k: float = 280.0,
    boundary_mode: str = "radiative_equilibrium",
    surface_emissivity: float = 0.85,
    surface_absorptivity: float = 1.0,
    max_iterations: int = 14,
    temperature_tolerance_k: float = 0.5,
    thickness_tolerance_m: float = 5.0e-5,
) -> tuple[float, TPSResponseEstimate, TPSSizingConvergence]:
    if max_iterations < 1:
        raise ValueError("max_iterations must be >= 1")
    if target_peak_backface_k <= 0.0:
        raise ValueError("target_peak_backface_k must be positive")
    if min_thickness_m <= 0.0 or max_thickness_m <= 0.0:
        raise ValueError("thickness bounds must be positive")
    if min_thickness_m > max_thickness_m:
        raise ValueError("min_thickness_m must be <= max_thickness_m")

    def _evaluate(thickness_m: float) -> tuple[float, TPSResponseEstimate]:
        response = simulate_tps_response(
            heating_rate_w_m2=heating_rate_w_m2,
            time_s=time_s,
            thickness_m=thickness_m,
            density_kg_m3=density_kg_m3,
            k_w_mk=k_w_mk,
            cp_j_kgk=cp_j_kgk,
            initial_temperature_k=initial_temperature_k,
            biology_limit_k=target_peak_backface_k,
            boundary_mode=boundary_mode,
            surface_emissivity=surface_emissivity,
            surface_absorptivity=surface_absorptivity,
        )
        return response.peak_backface_temperature_k, response

    iteration_count = 0
    low_m = max(min_thickness_m, 1.0e-4)
    high_m = min(max(initial_thickness_m, low_m), max_thickness_m)
    low_peak_k, low_resp = _evaluate(low_m)
    iteration_count += 1
    if low_peak_k <= target_peak_backface_k:
        convergence = TPSSizingConvergence(
            converged=True,
            status="target_already_met_at_min_thickness",
            iterations=iteration_count,
            target_peak_backface_k=target_peak_backface_k,
            achieved_peak_backface_k=low_peak_k,
            residual_k=low_peak_k - target_peak_backface_k,
            lower_bound_m=low_m,
            upper_bound_m=low_m,
            thickness_m=low_m,
            message="Minimum thickness already satisfies bondline limit.",
        )
        return low_m, low_resp, convergence

    high_peak_k, high_resp = _evaluate(high_m)
    iteration_count += 1
    while high_peak_k > target_peak_backface_k and high_m < max_thickness_m:
        low_m = high_m
        low_peak_k = high_peak_k
        grown_m = max(high_m * 1.4, high_m + 5.0e-4)
        high_m = min(grown_m, max_thickness_m)
        high_peak_k, high_resp = _evaluate(high_m)
        iteration_count += 1
        if iteration_count >= (max_iterations + 6):
            break

    if high_peak_k > target_peak_backface_k:
        convergence = TPSSizingConvergence(
            converged=False,
            status="unbracketed_at_max_thickness",
            iterations=iteration_count,
            target_peak_backface_k=target_peak_backface_k,
            achieved_peak_backface_k=high_peak_k,
            residual_k=high_peak_k - target_peak_backface_k,
            lower_bound_m=low_m,
            upper_bound_m=high_m,
            thickness_m=high_m,
            message="Could not bracket bondline target before reaching max_thickness_m.",
        )
        return high_m, high_resp, convergence

    # Bracket now satisfies: low_peak > target >= high_peak
    for _ in range(max_iterations):
        residual_k = high_peak_k - target_peak_backface_k
        if abs(residual_k) <= temperature_tolerance_k or (high_m - low_m) <= thickness_tolerance_m:
            convergence = TPSSizingConvergence(
                converged=True,
                status="converged",
                iterations=iteration_count,
                target_peak_backface_k=target_peak_backface_k,
                achieved_peak_backface_k=high_peak_k,
                residual_k=residual_k,
                lower_bound_m=low_m,
                upper_bound_m=high_m,
                thickness_m=high_m,
                message="Bracketed solve converged to bondline target.",
            )
            return high_m, high_resp, convergence

        denom = high_peak_k - low_peak_k
        if abs(denom) > 1.0e-9:
            trial_m = low_m + (target_peak_backface_k - low_peak_k) * (high_m - low_m) / denom
        else:
            trial_m = 0.5 * (low_m + high_m)
        if not (low_m < trial_m < high_m):
            trial_m = 0.5 * (low_m + high_m)

        trial_peak_k, trial_resp = _evaluate(trial_m)
        iteration_count += 1
        if trial_peak_k > target_peak_backface_k:
            low_m = trial_m
            low_peak_k = trial_peak_k
        else:
            high_m = trial_m
            high_peak_k = trial_peak_k
            high_resp = trial_resp

    convergence = TPSSizingConvergence(
        converged=False,
        status="max_iterations_reached",
        iterations=iteration_count,
        target_peak_backface_k=target_peak_backface_k,
        achieved_peak_backface_k=high_peak_k,
        residual_k=high_peak_k - target_peak_backface_k,
        lower_bound_m=low_m,
        upper_bound_m=high_m,
        thickness_m=high_m,
        message="Reached max_iterations before meeting convergence tolerances.",
    )
    return high_m, high_resp, convergence


def size_insulation_plus_recession_to_bondline_limit(
    *,
    heating_rate_w_m2: tuple[float, ...],
    time_s: tuple[float, ...],
    density_kg_m3: float,
    k_w_mk: float,
    cp_j_kgk: float,
    target_peak_backface_k: float,
    initial_thickness_m: float,
    min_thickness_m: float,
    max_thickness_m: float,
    h_abl_j_kg: float,
    recession_threshold_k: float = 2000.0,
    initial_temperature_k: float = 280.0,
    boundary_mode: str = "radiative_equilibrium",
    surface_emissivity: float = 0.85,
    surface_absorptivity: float = 1.0,
    max_iterations: int = 14,
    temperature_tolerance_k: float = 0.5,
    thickness_tolerance_m: float = 5.0e-5,
) -> TPSRecessionCoupledSizing:
    """Size surviving insulation to the bondline limit, then add recession allowance."""
    effective_thickness_m, response, convergence = size_insulation_thickness_to_bondline_limit(
        heating_rate_w_m2=heating_rate_w_m2,
        time_s=time_s,
        density_kg_m3=density_kg_m3,
        k_w_mk=k_w_mk,
        cp_j_kgk=cp_j_kgk,
        target_peak_backface_k=target_peak_backface_k,
        initial_thickness_m=initial_thickness_m,
        min_thickness_m=min_thickness_m,
        max_thickness_m=max_thickness_m,
        initial_temperature_k=initial_temperature_k,
        boundary_mode=boundary_mode,
        surface_emissivity=surface_emissivity,
        surface_absorptivity=surface_absorptivity,
        max_iterations=max_iterations,
        temperature_tolerance_k=temperature_tolerance_k,
        thickness_tolerance_m=thickness_tolerance_m,
    )
    recession = compute_thresholded_recession_depth(
        heating_rate_w_m2=heating_rate_w_m2,
        time_s=time_s,
        surface_temperature_k=response.surface_temperature_k,
        density_kg_m3=density_kg_m3,
        h_abl_j_kg=h_abl_j_kg,
        recession_threshold_k=recession_threshold_k,
    )
    return TPSRecessionCoupledSizing(
        total_thickness_m=effective_thickness_m + recession.recession_depth_m,
        effective_insulation_thickness_m=effective_thickness_m,
        recession=recession,
        response=response,
        convergence=convergence,
        outer_iterations=1,
    )
