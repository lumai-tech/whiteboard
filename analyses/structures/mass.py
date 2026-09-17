from __future__ import annotations

from collections.abc import Callable

from analyses.types import MassResult, RecoveryResult

# Defaults (workbook_spec_v2.json cells B65..B70; D-10)
# _STRUCTURAL_FRACTION is NOT hardcoded — scenario struct_mass_frac (0.18) is used
_GROWTH_MARGIN = 0.15           # 15% mass growth margin
_PARACHUTE_MASS_PER_M2 = 0.12  # kg/m² canopy areal density (workbook cell B67)
_CHUTE_FIXED_MASS_KG = 1.5     # kg fixed recovery hardware (mortar, risers, bag)
_CD_CHUTE = 1.5                # parachute drag coefficient (ringsail; workbook cell B66)
_V_TERMINAL_MS = 8.0           # target terminal velocity, m/s
_RHO_SL = 1.226                # sea-level density, kg/m³
_MASS_CLOSURE_TOL = 0.02       # 2% closure tolerance (D-10)
_STRUCT_MASS_FRAC = 0.18       # fallback structural fraction if not passed by caller


def structural_mass(
    fixed_mass_kg: float,
    recovery_mass_kg: float,
    struct_mass_frac: float = _STRUCT_MASS_FRAC,
    growth_margin: float = _GROWTH_MARGIN,
) -> float:
    """Structural mass from total subsystem masses, including growth.

    struct = struct_frac × total_dry_mass × (1 + growth)
    Solved analytically (circular):
        dry = fixed + recovery + struct
        struct = frac × dry × (1 + g) = frac × (1+g) × (fixed + recovery + struct)
        struct × (1 - frac×(1+g)) = frac×(1+g) × (fixed + recovery)
        struct = frac×(1+g) / (1 - frac×(1+g)) × (fixed + recovery)

    Source: workbook_spec_v2.json cell B65; decision D-10.
    """
    k = struct_mass_frac * (1.0 + growth_margin)
    return k / (1.0 - k) * (fixed_mass_kg + recovery_mass_kg)


def recovery_parachute(
    mass_kg: float,
    v_terminal_ms: float = _V_TERMINAL_MS,
    rho_sl_kg_m3: float = _RHO_SL,
    cd_chute: float = _CD_CHUTE,
) -> RecoveryResult:
    """Size main recovery parachute for target terminal velocity.

    A_chute = (2 × m × g₀) / (ρ × v_term² × Cd_chute)   [Cd_chute=1.5 ringsail]
    m_chute = A_chute × 0.12 + 1.5 kg                    [canopy areal + hardware]

    Source: workbook_spec_v2.json cells B66..B67.
    """
    g0 = 9.80665
    chute_area_m2 = (2.0 * mass_kg * g0) / (rho_sl_kg_m3 * v_terminal_ms ** 2 * cd_chute)
    recovery_mass_kg = chute_area_m2 * _PARACHUTE_MASS_PER_M2 + _CHUTE_FIXED_MASS_KG
    return RecoveryResult(chute_area_m2=chute_area_m2, recovery_mass_kg=recovery_mass_kg)


def ballistic_coefficient_check(
    mass_kg: float,
    cd: float,
    ref_area_m2: float,
) -> float:
    """β = m / (Cd × A)  [kg/m²]."""
    return mass_kg / (cd * ref_area_m2)


def closed_loop(
    fixed_mass_kg: float,
    tps_mass_kg: float,
    cd: float,
    ref_area_m2: float,
    growth_margin: float = _GROWTH_MARGIN,
    v_terminal_ms: float = _V_TERMINAL_MS,
    max_iterations: int = 30,
    tolerance: float = _MASS_CLOSURE_TOL,
    struct_mass_frac: float = _STRUCT_MASS_FRAC,
    entry_mass_kg: float | None = None,
) -> MassResult:
    """Mass closure loop: iterates recovery mass until |Δm/m| < tolerance.

    Workbook formula (D-10):
        struct = struct_frac × entry_mass_kg  (non-circular; entry_mass is a design input)
        closed_dry = (struct + fixed_mass + recovery) × (1 + growth_margin)

    Parameters
    ----------
    fixed_mass_kg:
        Sum of all fixed subsystem masses: payload + avionics + battery + solar + tps.
    tps_mass_kg:
        TPS mass (included in fixed_mass_kg; tracked separately for MassResult).
    cd, ref_area_m2:
        Geometry for ballistic coefficient.
    entry_mass_kg:
        Declared entry mass from scenario config (used for struct sizing).
        If None, falls back to fixed_mass_kg as the seed.

    Source: workbook_spec_v2.json cells B65..B70; decision D-10.
    """
    # Structural mass from declared entry mass (non-circular workbook formula)
    seed = entry_mass_kg if entry_mass_kg is not None else fixed_mass_kg
    struct = struct_mass_frac * seed

    # Recovery sizing loop: only recovery varies (weakly) with total dry mass
    dry_mass = (struct + fixed_mass_kg) * (1.0 + growth_margin)  # initial seed
    rec = recovery_parachute(dry_mass, v_terminal_ms)

    for _ in range(max_iterations):
        dry_new = (struct + fixed_mass_kg + rec.recovery_mass_kg) * (1.0 + growth_margin)
        rec_new = recovery_parachute(dry_new, v_terminal_ms)
        closure_error_kg = abs(dry_new - dry_mass)
        dry_mass = dry_new
        rec = rec_new
        if closure_error_kg / max(dry_mass, 1.0) < tolerance:
            break

    final_dry = (struct + fixed_mass_kg + rec.recovery_mass_kg) * (1.0 + growth_margin)
    closure_err = abs(final_dry - dry_mass)
    mass_ok = closure_err / max(final_dry, 1.0) < tolerance
    beta = ballistic_coefficient_check(final_dry, cd, ref_area_m2)

    return MassResult(
        struct_mass_kg=struct,
        total_tps_mass_kg=tps_mass_kg,
        recovery_mass_kg=rec.recovery_mass_kg,
        closed_dry_mass_kg=final_dry,
        ballistic_coeff_kg_m2=beta,
        chute_area_m2=rec.chute_area_m2,
        closure_error_kg=closure_err,
        mass_closure_ok=mass_ok,
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "structural_mass": structural_mass,
    "structural_fraction": structural_mass,  # alias used in MISSION.yaml
    "recovery_parachute": recovery_parachute,
    "closed_loop": closed_loop,
    "ballistic_coefficient_check": ballistic_coefficient_check,
}
