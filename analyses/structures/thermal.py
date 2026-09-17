from __future__ import annotations

import math
from collections.abc import Callable

from analyses.types import TPSResult, TrajectoryResult

# Sutton-Graves constant (workbook cell B43; D-08)
_SG_CONST = 1.75e-8  # kg^0.5 / (m^1.5) — returns W/cm² when V in m/s
_STEFAN_BOLTZMANN = 5.67e-8  # W/(m²·K⁴)


def sutton_graves(
    rho_stag_kg_m3: float,
    nose_radius_m: float,
    V_stag_ms: float,  # noqa: N803  # m/s = metres per second velocity unit
) -> float:
    """Sutton-Graves convective heating rate, W/cm².

    q_W_cm2 = 1.75e-8 × sqrt(ρ_stag / R_nose) × V_stag³

    CRITICAL: V_stag must be in m/s, not km/s.
    MDA kernel converts to W/m² via × 1e4 for DesignPoint storage.
    Source: workbook_spec_v2.json cell B43 (q_conv_W_cm2); decision D-08.

    Returns
    -------
    float
        Peak stagnation heating rate in W/cm² (positive).
    """
    return _SG_CONST * math.sqrt(rho_stag_kg_m3 / nose_radius_m) * V_stag_ms ** 3


def hybrid_hbi_recession(
    traj: TrajectoryResult,
    material: dict[str, float],
    cal_factor: float,
    net_load_equiv_s: float,
    pulse_s: float,
    nose_radius_m: float,
    forebody_area_m2: float,
    backshell_fraction: float = 0.08,
    T_backface_limit_K: float = 450.0,  # noqa: N803  # K = Kelvin temperature unit
    T_env_K: float = 300.0,  # noqa: N803  # K = Kelvin temperature unit
    recession_margin: float = 1.2,
) -> TPSResult:
    """Hybrid HBI insulation + recession TPS thickness model.

    Insulation term:
        backface_strictness = sqrt(max((T_surface-T_env) / max(T_backface-T_env, 25), 1))
        t_ins = CalFactor × backface_strictness × sqrt(α × Pulse_s)

    Recession term:
        q_net = max(q_stag_W_m2 - ε·σ·(T_surface⁴-T_env⁴), 0)
        t_rec = recession_margin × (q_net × Net_Load_Equiv_s) / (ρ_TPS × H_abl)

    Total: t_total = max(t_ins + t_rec + bondline_m, min_gauge_m)

    Source: workbook_spec_v2.json cells B55..B61; decision D-09.

    Parameters
    ----------
    traj:
        TrajectoryResult from smith_ballistic (peak_heating_vel_ms in m/s).
    material:
        Dict with keys: density_kg_m3, k_W_mK, cp_J_kgK, H_abl_J_kg,
        emissivity, surface_T_K, min_gauge_m, bondline_m.
    cal_factor:
        HBI calibration factor for trajectory class.
    net_load_equiv_s:
        Net load equivalent exposure duration, s (ablation time proxy).
    pulse_s:
        HBI effective pulse duration, s (insulation time proxy).
    nose_radius_m:
        Vehicle nose radius of curvature, m (stagnation point geometry).
    forebody_area_m2:
        Forebody projected area, m².
    backshell_fraction:
        Fraction of forebody TPS mass added for backshell coverage.
    T_backface_limit_K:
        Maximum allowable backface temperature, K (from constraints).
    T_env_K:
        Ambient environment temperature, K.
    recession_margin:
        Safety factor on recession depth (from constraints).
    """
    rho_tps: float = material["density_kg_m3"]
    k: float = material["k_W_mK"]
    cp: float = material["cp_J_kgK"]
    H_abl: float = material["H_abl_J_kg"]  # noqa: N806  # J/kg = heat of ablation energy density
    emissivity: float = material["emissivity"]
    surface_T_K: float = material["surface_T_K"]  # noqa: N806  # K = Kelvin temperature unit
    min_gauge_m: float = material["min_gauge_m"]
    bondline_m: float = material["bondline_m"]

    # Backface strictness (workbook formula: D-09)
    T_delta = max(T_backface_limit_K - T_env_K, 25.0)  # noqa: N806  # K = Kelvin temperature delta
    backface_strictness = math.sqrt(max((surface_T_K - T_env_K) / T_delta, 1.0))

    # Thermal diffusivity and insulation thickness (HBI term)
    alpha_m2_s = k / (rho_tps * cp)
    t_ins = cal_factor * backface_strictness * math.sqrt(alpha_m2_s * pulse_s)

    # Stagnation heating — sutton_graves returns W/cm²; convert to W/m²
    q_stag_W_cm2 = sutton_graves(  # noqa: N806  # W/cm² = stagnation heating rate unit
        traj.rho_stag_peak_kg_m3,
        nose_radius_m,
        traj.peak_heating_vel_ms,
    )
    q_stag_W_m2 = q_stag_W_cm2 * 1e4  # noqa: N806  # W/m² = heating rate per square metre

    # Re-radiation from surface reduces net ablative load
    q_rerad_W_m2 = emissivity * _STEFAN_BOLTZMANN * (surface_T_K ** 4 - T_env_K ** 4)  # noqa: N806  # W/m²
    q_net_W_m2 = max(q_stag_W_m2 - q_rerad_W_m2, 0.0)  # noqa: N806  # W/m² net heating rate

    # Ablative recession depth
    ablative_load_J_m2 = net_load_equiv_s * q_net_W_m2  # noqa: N806  # J/m² = ablative energy load per unit area
    t_rec = recession_margin * ablative_load_J_m2 / (rho_tps * H_abl)

    # Total thickness: insulation + recession + bondline, clamped to min gauge
    t_total = max(t_ins + t_rec + bondline_m, min_gauge_m)

    # Areal density (kg/m²) and masses
    areal_density_kg_m2 = rho_tps * t_total
    forebody_tps_mass_kg = areal_density_kg_m2 * forebody_area_m2
    backshell_tps_mass_kg = forebody_tps_mass_kg * backshell_fraction
    total_tps_mass_kg = forebody_tps_mass_kg + backshell_tps_mass_kg

    feasible = True
    constraint_violated: str | None = None
    if q_stag_W_m2 > 1e8:  # sanity cap — 100 MW/m² is off-nominal
        feasible = False
        constraint_violated = f"heating_rate_{q_stag_W_m2:.2e}_W_m2_exceeds_sanity_cap"

    return TPSResult(
        tps_thickness_m=t_total,
        tps_areal_density_kg_m2=areal_density_kg_m2,
        forebody_tps_mass_kg=forebody_tps_mass_kg,
        backshell_tps_mass_kg=backshell_tps_mass_kg,
        total_tps_mass_kg=total_tps_mass_kg,
        recession_depth_m=t_rec,
        hbi_thickness_m=t_ins,
        feasible=feasible,
        constraint_violated=constraint_violated,
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "sutton_graves": sutton_graves,
    "hybrid_hbi_recession": hybrid_hbi_recession,
}
