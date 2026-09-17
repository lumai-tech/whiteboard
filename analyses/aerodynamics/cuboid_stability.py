"""Aerodynamic stability estimate for a rectangular-cross-section re-entry body.

Applies flat-plate Newtonian theory (Cp = 2sin²θ) to a cuboid in the pitch plane.

Physics derivation
------------------
At angle of attack α:
  - Forward face (area w×h, centroid at x=0): Cp = 2cos²(α). The resultant force
    acts along the body axis (-x_b), creating drag but ZERO pitching moment about
    any CG on the centreline (r × F = 0 when r ∥ F).
  - Windward side face (area w×L, centroid at x=L/2): Cp = 2sin²(α). The upward
    normal force acts at x=L/2. Its pitching moment about the CG is:
        M = 2sin²(α) · q · w·L · (x_CG - L/2)
    Sign convention: M > 0 = nose-UP (destabilising for positive α).

Stability condition
-------------------
  M < 0  ⟺  x_CG < L/2  (CG forward of side-face centroid)

  static_margin = (L/2 - x_CG) / L     positive → stable, negative → unstable
  x_CP_aero     = L/2                   centroid of windward side face along body

  dCm/dα|_{α=0} = 0 always (sin²(α) is second-order in α).  Stability manifests
  at finite deflection, not in the linear slope.

Fidelity limits
---------------
This model is ONLY valid above ~Mach 5 (above ~55 km altitude) where thin
shock-layer assumptions hold.  Several effects dominate the REAL stability of a
CubeSat-class cuboid and are NOT captured:

  1. Base pressure on the aft face — always leeward (Cp=0) in pure Newtonian,
     but in practice the base pressure contributes drag and pitching moment that
     can reverse the stability conclusion.
  2. Corner/edge flow — pressure discontinuity at face boundaries drives separated
     flow; ignored by flat-plate assumption.
  3. Aft-mounted deployable panels (AeroSDS-style) — these work by increasing
     base drag at the rear; outside the scope of Newtonian shadow-side Cp=0 model.
  4. Transition and subsonic (< Mach 5, < 55 km) — model is invalid; exactly the
     altitude range where RW authority is lost.

Results from this module should be treated as a QUALITATIVE CG-SENSITIVITY check,
not a quantitative stability prediction.  They do NOT close the stability case.
"""
from __future__ import annotations

import math

from analyses.types import CuboidStabilityResult

_FIDELITY_CAVEAT = (
    "Flat-plate Newtonian, valid Mach > 5 (~above 55 km only). "
    "Base pressure, corner flow, and aft-panel effects are NOT modelled. "
    "Results show CG-sensitivity direction only — do not use to close stability case."
)


def compute_cuboid_stability(
    length_m: float,
    width_m: float,
    height_m: float,
    cg_fraction_x: float = 0.50,
    alpha_max_deg: float = 45.0,
    n_alpha: int = 91,
) -> CuboidStabilityResult:
    """Flat-plate Newtonian stability estimate for a rectangular body.

    Parameters
    ----------
    length_m:
        Body long axis (e.g. 0.34 m for a 3U CubeSat).
    width_m:
        Cross-section width (e.g. 0.10 m).
    height_m:
        Cross-section height (e.g. 0.10 m).  For a square cross-section set
        width_m == height_m.
    cg_fraction_x:
        CG location as fraction of length_m from the nose face (0 = at nose,
        1 = at aft face).  Default 0.5 = geometric centre.
    alpha_max_deg:
        Maximum angle of attack for the sweep (degrees).
    n_alpha:
        Number of sweep points including α = 0 and α = alpha_max_deg.
    """
    L = float(length_m)
    w = float(width_m)
    h = float(height_m)
    x_cg = float(cg_fraction_x) * L

    # Reference quantities for Cm normalisation
    A_ref = w * h          # forward face area [m²]
    L_ref = L              # body length [m]
    A_side = w * L         # windward side face area [m²]

    # Aerodynamic CP: centroid of windward side face along body axis
    x_cp_aero_m = L / 2.0

    # Static margin: positive = stable (CG forward of aero CP)
    static_margin = (x_cp_aero_m - x_cg) / L

    # Cm(α) sweep
    # Cm > 0 → nose-UP moment (destabilising), Cm < 0 → nose-DOWN (stabilising)
    # Cm(α) = [2sin²(α) · A_side · (x_CG - L/2)] / (A_ref · L_ref)
    alpha_arr: list[float] = []
    Cm_arr: list[float] = []
    for i in range(n_alpha):
        a_deg = alpha_max_deg * i / max(n_alpha - 1, 1)
        a_rad = math.radians(a_deg)
        Cm_val = (
            2.0 * math.sin(a_rad) ** 2
            * A_side
            * (x_cg - x_cp_aero_m)
            / (A_ref * L_ref)
        )
        alpha_arr.append(a_deg)
        Cm_arr.append(Cm_val)

    # Numerical dCm/dα at α=0 (finite difference; will be ~0 due to sin²)
    if n_alpha > 1 and alpha_arr[1] > 0.0:
        dCm = (Cm_arr[1] - Cm_arr[0]) / math.radians(alpha_arr[1])
    else:
        dCm = 0.0

    # Maximum stable deflection: for this model Cm does not cross zero after α=0
    # (it is monotonically positive or negative for the whole sweep).
    # Report alpha_max if stable, 0° if unstable.
    max_stable_deflection_deg = float(alpha_max_deg) if static_margin > 0.0 else 0.0

    stable = static_margin > 0.0

    return CuboidStabilityResult(
        alpha_deg=tuple(alpha_arr),
        Cm=tuple(Cm_arr),
        dCm_dalpha_per_deg=float(dCm),
        x_cp_m=float(x_cp_aero_m),
        x_cg_m=float(x_cg),
        static_margin=float(static_margin),
        stable=stable,
        max_stable_deflection_deg=max_stable_deflection_deg,
        fidelity_caveat=_FIDELITY_CAVEAT,
    )


AVAILABLE_METHODS: dict[str, object] = {
    "compute_cuboid_stability": compute_cuboid_stability,
}
