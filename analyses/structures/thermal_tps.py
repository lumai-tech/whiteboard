"""HARLEM L1 ablation sizing (Phase 25 / D-03).

Pure-physics leaf module: no I/O, no Dash, no DataFrame, no analyses
siblings. Imports stdlib only (math + dataclasses).

Implements the L1 nose-cap TPS sizing formulas locked in
``.planning/phases/25-hosted-iod-step-2/25-CONTEXT.md`` D-03:

    t_rec  = Q_total / (rho * H_abl)
    t_TPS  = (t_rec + T_RES_MIN_M) * TPS_MARGIN_FACTOR
    m_TPS  = t_TPS * A_nose * rho
    delta_pen     = sqrt(4 * alpha * t_exposure_s)   (semi-infinite slab)
    bondline_safe = (t_TPS > delta_pen)

The recession path is **heat-load-driven** per D-03 — the peak heat flux
``q_peak_W_m2`` is accepted as an input (it is shown on the Section D2
metric card panel in UX-SPEC v5.1) but is **not used** in the L1 formula.
A heat-flux-driven recession path (``recession_hf_mm`` in UX-SPEC v5.1
§6.832-845) is intentionally NOT implemented — D-03 is the locked decision.

Constants conflict resolution (25-RESEARCH §"CONSTANTS CONFLICT"):
  USE    D-03 values  : T_RES_MIN_M = 0.002 m, TPS_MARGIN_FACTOR = 1.25
  IGNORE UX-SPEC      : 1 mm residual, 1.5x margin
  IGNORE ANALYSIS-SPEC: 5 mm residual, 1.5x margin

See ``v5/ANALYSIS-SPEC-HOSTED-IOD-STEP2.md`` §6 for governing equations.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# --- Module-level constants (CONTEXT.md D-03 locked values) -----------------
HARLEM_DENSITY_KG_M3: float = 270.0       # 0.27 g/cm^3
HARLEM_H_ABL_MJ_KG: float = 417.0         # effective heat of ablation [MJ/kg]
HARLEM_H_ABL_J_KG: float = HARLEM_H_ABL_MJ_KG * 1e6  # = 4.17e8 J/kg
T_RES_MIN_M: float = 0.002                # 2 mm residual margin (D-03)
TPS_MARGIN_FACTOR: float = 1.25           # 25% design margin (D-03)
A_NOSE_M2: float = 0.01                   # 10x10 cm nose face for 6U / 12 cm cap

# Material properties for the bondline penetration gate (carbon-phenolic
# heritage values; not part of the D-03 locked block but locally bounded).
HARLEM_ALPHA_M2_S: float = 1.5e-7         # thermal diffusivity at ~500 K
HARLEM_K_W_MK: float = 0.30               # thermal conductivity at ~500 K

# Representative t_eip_to_80km_s for Hosted_IOD entry; used when the caller
# does not pass an explicit exposure duration.
DEFAULT_T_EXPOSURE_S: float = 150.0


# Electronics survival limit per IPC-9592B commercial grade (85°C = 358 K).
T_MAX_ELECTRONICS_K: float = 358.0
# Default pre-entry surface temperature (LEO orbital equilibrium, conservative).
DEFAULT_T_INITIAL_K: float = 280.0


@dataclass(frozen=True)
class TpsBondlineResult:
    """1D steady-state conduction bondline temperature estimate.

    Attributes
    ----------
    delta_T_bondline_K:
        Conduction temperature rise ΔT = q_peak × t_TPS / k_TPS [K].
    T_bondline_K:
        Estimated bondline temperature T_initial + ΔT [K].
    T_max_electronics_K:
        Survival unit electronics limit [K] (IPC-9592B commercial grade).
    electronics_safe:
        True iff T_bondline_K ≤ T_max_electronics_K.
    fidelity_note:
        Conservative assumption description for display.
    """

    delta_T_bondline_K: float           # noqa: N815
    T_bondline_K: float                 # noqa: N815
    T_max_electronics_K: float          # noqa: N815
    electronics_safe: bool
    fidelity_note: str


def tps_bondline_budget(
    q_peak_W_m2: float,          # noqa: N803
    t_TPS_design_m: float,       # noqa: N803
    T_eq_K: float = DEFAULT_T_INITIAL_K,  # noqa: N803
) -> TpsBondlineResult:
    """1D steady-state conduction bondline temperature (ANALYSIS-SPEC §9 E5).

    Conservative estimate: peak heat flux applied for full exposure, no
    ablation cooling. Over-estimates bondline temperature rise; SAFE result
    is a robust engineering demonstration.

        ΔT_bondline = q_peak_W_m2 × t_TPS_design_m / k_TPS
        T_bondline  = T_eq_K + ΔT_bondline
        electronics_safe = T_bondline ≤ T_MAX_ELECTRONICS_K (358 K / 85°C)

    Parameters
    ----------
    q_peak_W_m2:
        Peak stagnation heat flux from entry_corridor.json [W/m²].
    t_TPS_design_m:
        HARLEM design thickness from compute_harlem_sizing() [m].
    T_eq_K:
        Pre-entry surface temperature (orbital equilibrium) [K].
        Defaults to 280 K when not available from pipeline.
    """
    delta_T = q_peak_W_m2 * t_TPS_design_m / HARLEM_K_W_MK
    T_bondline = T_eq_K + delta_T
    return TpsBondlineResult(
        delta_T_bondline_K=delta_T,
        T_bondline_K=T_bondline,
        T_max_electronics_K=T_MAX_ELECTRONICS_K,
        electronics_safe=T_bondline <= T_MAX_ELECTRONICS_K,
        fidelity_note=(
            "Conservative: peak flux × full TPS thickness, no ablation cooling. "
            "Actual bondline temperature is lower."
        ),
    )


@dataclass(frozen=True)
class HarlemSizingResult:
    """L1 HARLEM TPS sizing outputs (Phase 25 / D-03).

    Attributes
    ----------
    t_rec_m:
        Recession depth Q_total / (rho * H_abl) [m].
    t_TPS_m:
        Design thickness (t_rec + T_RES_MIN_M) * TPS_MARGIN_FACTOR [m].
    m_TPS_kg:
        Nose-cap TPS mass t_TPS * A_nose * rho [kg].
    bondline_safe:
        True iff t_TPS_m > sqrt(4 * alpha * t_exposure_s) — semi-infinite
        slab thermal penetration depth.
    """

    t_rec_m: float
    t_TPS_m: float                    # noqa: N815
    m_TPS_kg: float                   # noqa: N815
    bondline_safe: bool
    bondline_penetration_ratio: float  # delta_pen / t_TPS; < 1.0 = safe


def compute_harlem_sizing(
    q_peak_W_m2: float,                      # noqa: N803  # acronym in unit suffix
    Q_total_J_m2: float,                     # noqa: N803  # acronym in unit suffix
    A_nose_m2: float = A_NOSE_M2,            # noqa: N803  # capital A = projected area
    t_exposure_s: float = DEFAULT_T_EXPOSURE_S,
) -> HarlemSizingResult:
    """L1 HARLEM ablation sizing for the nose-cap TPS slab.

    Parameters
    ----------
    q_peak_W_m2:
        Peak stagnation heat flux from ``outputs/entry_corridor.json``
        [W/m^2]. **Not used in the L1 formula** — the recession path is
        heat-load-driven per CONTEXT.md D-03. Accepted for forward
        compatibility with the UX-SPEC Section D2 metric card panel.
    Q_total_J_m2:
        Integrated heat load over the entry trajectory [J/m^2]. This is
        the input that drives recession depth.
    A_nose_m2:
        Nose-cap projected area [m^2]. Defaults to the 6U 10x10 cm face.
    t_exposure_s:
        Bondline gate exposure duration [s]. Defaults to a representative
        Hosted_IOD entry duration (~150 s from EIP to 80 km).

    Returns
    -------
    HarlemSizingResult
        Frozen dataclass with recession depth, design thickness, TPS
        mass, and the bondline safety boolean.

    Notes
    -----
    Formulas (CONTEXT.md D-03):

        t_rec        = Q_total / (rho * H_abl)
        t_TPS        = (t_rec + T_RES_MIN_M) * TPS_MARGIN_FACTOR
        m_TPS        = t_TPS * A_nose * rho
        delta_pen    = sqrt(4 * alpha * t_exposure_s)
        bondline_safe = t_TPS > delta_pen
    """
    del q_peak_W_m2  # accepted for caller-facing signature; not used at L1
    t_rec_m: float = Q_total_J_m2 / (HARLEM_DENSITY_KG_M3 * HARLEM_H_ABL_J_KG)
    t_TPS_m: float = (t_rec_m + T_RES_MIN_M) * TPS_MARGIN_FACTOR
    m_TPS_kg: float = t_TPS_m * A_nose_m2 * HARLEM_DENSITY_KG_M3
    delta_pen_m: float = math.sqrt(4.0 * HARLEM_ALPHA_M2_S * t_exposure_s)
    bondline_safe: bool = t_TPS_m > delta_pen_m
    bondline_penetration_ratio: float = delta_pen_m / t_TPS_m if t_TPS_m > 0.0 else 0.0
    return HarlemSizingResult(
        t_rec_m=t_rec_m,
        t_TPS_m=t_TPS_m,
        m_TPS_kg=m_TPS_kg,
        bondline_safe=bondline_safe,
        bondline_penetration_ratio=bondline_penetration_ratio,
    )
