"""Five-phase payload thermal budget (Phase 24 / BUDGET-02).

P44B coexistence declaration (D5, 2026-06-14): this module is the MDA-side
thermal aggregator (launch / cruise / entry / descent / recovery phases for
the mass-and-power rollup loop). It is intentionally distinct from the P44B
biology-compliance margin produced by `analyses.thermal_orbital.compute_thermal_margin`,
which consumes the 30-node lumped transient over the nine standard host-cycle
cases (H1/H2/C1/C2/X1/X2/X3/D1/D2). The two computations serve different
consumers (MDA convergence vs P47 ICD compliance) at different fidelities;
do not consolidate them without re-examining both call sites.

DB/KB separation rule (PROJECT.md): this module MUST NOT open files and MUST NOT
import from process/, supply/, or app/. All inputs are passed as parameters by the
caller (process/run.py).

Decisions implemented:
  D-07 — Lives in analyses/structures/ alongside thermal.py + thermal_orbital.py.
  D-08 — Does NOT extend thermal_orbital.py.
  D-09 — Five mission phases: Launch (288 K ± 5 K), Cruise (orbital equilibrium ±
         structure_delta_T_K), Entry bondline (1D conduction), Descent (radiative
         cool-down — first-order lumped), Recovery (308 K UTTR ambient).
  D-10 — Entry bondline closure uses payload.requirement_envelope.survival
         limits (falling back to payload.temperature_limits_K for legacy
         inputs) rather than the hardcoded 450 K from
         analyses.structures.thermal.hybrid_hbi_recession's
         T_backface_limit_K default — see within_limits aggregation below.
  D-11 — Returns None for Stage_Ride / Hosted_IOD (no recovery capsule).
  D-12 — tps_k_W_mK comes from product.performance['k_W_mK'] in the TPS
         catalogue (Pitfall 1 in 24-RESEARCH — caller passes it by name).

Schema note: TPSResult (analyses/types.py) does NOT carry a peak_heat_flux
field — peak_heat_flux_W_m2 is passed as a separate explicit parameter (the
caller in process/run.py extracts it from
MissionResults.segments['entry'].peak_heating_rate_W_m2).
"""
from __future__ import annotations

from collections.abc import Callable

from analyses.types import (
    PayloadThermalBudgetResult,
    ThermalOrbitalResult,
    TPSResult,
)
from schema.mission_model import PayloadBlock

# Module constants (matches analyses/structures/thermal_orbital.py Stefan-Boltzmann).
_STEFAN_BOLTZMANN = 5.67e-8       # W/(m^2 K^4) — same value as thermal_orbital.py
_TPS_HOT_FACE_EMISSIVITY = 0.85   # dimensionless — typical PICA-class hot face
_LAUNCH_T_NOMINAL_K = 288.0       # K — conditioned fairing setpoint (D-09)
_LAUNCH_T_HALF_RANGE_K = 5.0      # K — ± half-range about the launch setpoint
_UTTR_AMBIENT_T_K = 308.0         # K — UTTR summer peak (D-09)
_DESCENT_T_MIN_K = 278.0          # K — first-order lumped descent estimate

# D-11: architectures with no recovery capsule → thermal budget N/A.
# NOTE: `hosted_cubelab_iod` is the hosted compatibility architecture key.
# from core/mission.py:12. The bare `hosted_iod` alias is kept for backward
# compatibility with tests authored before the canonical value was confirmed.
_RECOVERY_ARCHITECTURES_NONE = frozenset({"stage_ride", "hosted_iod", "hosted_cubelab_iod"})


def payload_thermal_budget(
    thermal_orbital: ThermalOrbitalResult,
    tps_result: TPSResult,
    payload: PayloadBlock,
    tps_k_W_mK: float,  # noqa: N803  # W/(m K) — from catalogue performance.k_W_mK
    peak_heat_flux_W_m2: float,  # noqa: N803  # W/m^2 — from segments['entry']
    architecture: str,
    structure_delta_T_K: float = 15.0,  # noqa: N803  # K — ± about orbital equilibrium
) -> PayloadThermalBudgetResult | None:
    """Compute the 5-phase payload temperature envelope (Phase 24 / BUDGET-02).

    Returns None for non-recovery architectures (Stage_Ride, Hosted_IOD — D-11).

    Parameters
    ----------
    thermal_orbital:
        From analyses.structures.thermal_orbital.orbital_thermal_balance.
        Provides equilibrium_T_K for the on-orbit cruise phase.
    tps_result:
        From analyses.structures.thermal.hybrid_hbi_recession. Provides
        tps_thickness_m used by the 1D conduction entry-bondline model.
    payload:
        PayloadBlock; closure limits are sourced from
        payload.requirement_envelope.survival when present (entry is a
        survivability condition). Legacy fallback is
        payload.temperature_limits_K.
    tps_k_W_mK:
        TPS thermal conductivity in W/(m K). Pass from
        product.performance['k_W_mK'] in data/catalogue/tps/ablative_materials.yaml
        (D-12; the catalogue field is `k_W_mK`, not `tps_k_W_mK` — Pitfall 1).
    peak_heat_flux_W_m2:
        Entry peak heat flux in W/m^2. Pass from
        MissionResults.segments['entry'].peak_heating_rate_W_m2.
        TPSResult does NOT carry peak_heat_flux — this is an explicit
        upstream parameter so the caller decides which segment it comes from.
    architecture:
        Declared architecture key string (e.g. "free_flyer_inhouse"). Returns
        None for "stage_ride" and "hosted_iod" per D-11.
    structure_delta_T_K:
        ± K delta around orbital equilibrium for cruise bounds. Default 15 K
        is a lumped first-order structural node estimate.

    Returns
    -------
    PayloadThermalBudgetResult | None
        None for Stage_Ride / Hosted_IOD; otherwise a populated result.

    Raises
    ------
    ValueError
        On non-positive TPS thickness/conductivity, non-positive heat flux,
        or malformed payload temperature limits.
    """
    # D-11 short-circuit. Stage_Ride and Hosted_IOD have no recovery capsule;
    # the 5-phase budget is not defined.
    if architecture in _RECOVERY_ARCHITECTURES_NONE:
        return None

    # Input validation — fail-fast per the analog pattern in
    # analyses/structures/thermal_orbital.py and threat T-24-07.
    if tps_result.tps_thickness_m <= 0.0:
        raise ValueError(
            "thermal_budget.payload_thermal_budget: tps_thickness_m must be > 0 "
            f"(got {tps_result.tps_thickness_m})"
        )
    if tps_k_W_mK <= 0.0:
        raise ValueError(
            "thermal_budget.payload_thermal_budget: tps_k_W_mK must be > 0 "
            f"(got {tps_k_W_mK})"
        )
    if peak_heat_flux_W_m2 <= 0.0:
        raise ValueError(
            "thermal_budget.payload_thermal_budget: peak_heat_flux_W_m2 must be > 0 "
            f"(got {peak_heat_flux_W_m2})"
        )
    survival_tier = payload.requirement_envelope.survival if payload.requirement_envelope is not None else None
    if survival_tier is not None:
        biology_req_min_K = float(min(survival_tier.min_K, survival_tier.max_K))  # noqa: N806  # K = Kelvin
        biology_req_max_K = float(max(survival_tier.min_K, survival_tier.max_K))  # noqa: N806  # K = Kelvin
    else:
        if len(payload.temperature_limits_K) != 2:
            raise ValueError(
                "thermal_budget.payload_thermal_budget: payload.temperature_limits_K "
                f"must be a (min, max) tuple (got {payload.temperature_limits_K!r})"
            )
        biology_req_min_K = float(payload.temperature_limits_K[0])  # noqa: N806  # K = Kelvin
        biology_req_max_K = float(payload.temperature_limits_K[1])  # noqa: N806  # K = Kelvin

    # Phase 1 — Launch (conditioned fairing): asserted 288 K ± 5 K.
    launch_T_min_K = _LAUNCH_T_NOMINAL_K - _LAUNCH_T_HALF_RANGE_K  # noqa: N806  # K
    launch_T_max_K = _LAUNCH_T_NOMINAL_K + _LAUNCH_T_HALF_RANGE_K  # noqa: N806  # K

    # Phase 2 — On-orbit cruise: orbital equilibrium ± structure delta.
    equilibrium_T_K = float(thermal_orbital.equilibrium_T_K)  # noqa: N806  # K
    cruise_T_min_K = equilibrium_T_K - structure_delta_T_K  # noqa: N806  # K
    cruise_T_max_K = equilibrium_T_K + structure_delta_T_K  # noqa: N806  # K

    # Phase 3 — Entry bondline: 1D conduction through the TPS char layer.
    #   T_surface = (q_peak / (epsilon * sigma)) ^ (1/4)   (Stefan-Boltzmann hot face)
    #   ΔT_through_TPS = q_peak * thickness / k             (Fourier conduction)
    #   T_bondline = T_surface − ΔT_through_TPS
    # NB: this is a lumped steady-state estimate, NOT a transient solve.
    t_surface_K = (  # noqa: N806  # K = Kelvin
        peak_heat_flux_W_m2 / (_TPS_HOT_FACE_EMISSIVITY * _STEFAN_BOLTZMANN)
    ) ** 0.25
    delta_T_through_TPS = (  # noqa: N806  # K = Kelvin temperature delta
        peak_heat_flux_W_m2 * tps_result.tps_thickness_m / tps_k_W_mK
    )
    entry_bondline_T_K = t_surface_K - delta_T_through_TPS  # noqa: N806  # K

    # D-10 closure: the within_limits aggregation below uses the resolved
    # biology survival limit (biology_req_max_K) as the closure target for
    # entry_bondline_T_K — replacing the 450 K hardcode that
    # analyses.structures.thermal.hybrid_hbi_recession applies as a generic
    # structural bondline limit.

    # Phase 4 — Post-entry descent: first-order lumped radiative cool-down.
    descent_T_min_K = _DESCENT_T_MIN_K  # noqa: N806  # K

    # Phase 5 — Recovery at UTTR ambient: 308 K summer peak (D-09).
    recovery_T_max_K = _UTTR_AMBIENT_T_K  # noqa: N806  # K

    # Closure check — all non-None temperatures inside payload limits.
    temps_to_check: list[float] = [
        launch_T_min_K,
        launch_T_max_K,
        cruise_T_min_K,
        cruise_T_max_K,
        entry_bondline_T_K,
        descent_T_min_K,
        recovery_T_max_K,
    ]
    within_limits = all(
        biology_req_min_K <= T <= biology_req_max_K for T in temps_to_check  # noqa: N806  # K
    )

    return PayloadThermalBudgetResult(
        launch_T_min_K=launch_T_min_K,
        launch_T_max_K=launch_T_max_K,
        cruise_T_min_K=cruise_T_min_K,
        cruise_T_max_K=cruise_T_max_K,
        entry_bondline_T_K=entry_bondline_T_K,
        descent_T_min_K=descent_T_min_K,
        recovery_T_max_K=recovery_T_max_K,
        biology_req_min_K=biology_req_min_K,
        biology_req_max_K=biology_req_max_K,
        within_limits=within_limits,
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "payload_thermal_budget": payload_thermal_budget,
}
