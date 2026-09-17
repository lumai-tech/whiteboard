"""Trajectory sensitivity sweep across attitude-dependent Cd range for a CubeSat.

Runs integrate_3dof three times — face-on stable, nominal (current model),
and worst-case tumble — to bound the heat load and peak deceleration uncertainty
introduced by the unknown attitude state during re-entry.

Cd values are effective drag coefficients referenced to the circular reference
area A = π(D/2)² used by integrate_3dof (D = diameter_m input).  They are
derived from physically motivated ballistic coefficients β = m/(Cd·A):

  Case         Physical interpretation            β [kg/m²]
  ----------   ---------------------------------  ---------
  stable       Face-on: small 10×10 cm forward    ~270
               face, Cd_plate ≈ 2.2, A = 0.01 m²
  nominal      Current model default (approx       ~180
               tumbling average over circular
               reference area)
  tumbling     Worst-case: largest face (10×34 cm  ~120
               at 0°), Cd_plate ≈ 1.5, A = 0.034 m²

Because integrate_3dof uses A_ref = π(D/2)² regardless of attitude, the
effective Cd is back-calculated so that β_eff = m / (Cd_eff · A_ref) matches
the physical β of each case.  For default geometry (m=6 kg, D=0.20 m,
A_ref = 0.0314 m²):

  cd_stable   = 6 / (270 × 0.0314) ≈ 0.71
  cd_nominal  = 1.05  (default, unchanged)
  cd_tumbling = 6 / (120 × 0.0314) ≈ 1.59

These scale automatically when mass_kg or diameter_m are varied.
"""
from __future__ import annotations

import math

from analyses.astrodynamics.trajectory import integrate_3dof
from analyses.types import EntryTrajectoryBand

# Physical ballistic coefficients for each attitude case [kg/m²]
_BETA_STABLE_KG_M2   = 270.0   # face-on, 10×10 cm forward face, Cd_plate ≈ 2.2
_BETA_NOMINAL_KG_M2  = 180.0   # approximate tumbling average (matches Cd=1.05 default)
_BETA_TUMBLING_KG_M2 = 120.0   # worst-case large face (10×34 cm) exposed


def _cd_from_beta(beta: float, mass_kg: float, diameter_m: float) -> float:
    """Back-calculate effective Cd for integrate_3dof's circular reference area."""
    a_ref = math.pi * (diameter_m / 2.0) ** 2
    return mass_kg / max(beta * a_ref, 1e-9)


def compute_entry_cd_band(
    mass_kg: float,
    diameter_m: float,
    fpa_deg: float,
    velocity_ms: float = 7700.0,
    altitude_km: float = 120.0,
    rn_m: float = 0.03,
) -> EntryTrajectoryBand:
    """Trajectory sensitivity sweep: stable, nominal, tumbling Cd cases.

    Parameters
    ----------
    mass_kg:
        Entry mass at EIP [kg].
    diameter_m:
        Reference diameter used for integrate_3dof area calculation [m].
    fpa_deg:
        Entry flight-path angle at EIP, degrees (negative below horizon).
    velocity_ms:
        Entry speed at EIP [m/s].
    altitude_km:
        EIP altitude [km].
    rn_m:
        Nose radius for Sutton-Graves heating [m].  For a flat-face CubeSat
        the stagnation radius is small (~30 mm); use caution interpreting
        absolute heating values for non-spherical noses.
    """
    cd_stable   = _cd_from_beta(_BETA_STABLE_KG_M2,   mass_kg, diameter_m)
    cd_nominal  = _cd_from_beta(_BETA_NOMINAL_KG_M2,  mass_kg, diameter_m)
    cd_tumbling = _cd_from_beta(_BETA_TUMBLING_KG_M2, mass_kg, diameter_m)

    _common = dict(
        mass_kg=mass_kg,
        diameter_m=diameter_m,
        fpa_deg=fpa_deg,
        velocity_ms=velocity_ms,
        altitude_km=altitude_km,
        rn_m=rn_m,
    )
    result_stable   = integrate_3dof(cd=cd_stable,   **_common)
    result_nominal  = integrate_3dof(cd=cd_nominal,  **_common)
    result_tumbling = integrate_3dof(cd=cd_tumbling, **_common)

    # Heat load and decel ratios (stable / tumbling)
    hl_stable   = result_stable.heat_load_proxy_J
    hl_tumbling = result_tumbling.heat_load_proxy_J
    heat_load_ratio = hl_stable / max(hl_tumbling, 1.0)

    pd_stable   = result_stable.peak_decel_g
    pd_tumbling = result_tumbling.peak_decel_g
    peak_decel_ratio = pd_stable / max(pd_tumbling, 1e-6)

    return EntryTrajectoryBand(
        cd_stable=cd_stable,
        cd_nominal=cd_nominal,
        cd_tumbling=cd_tumbling,
        result_stable=result_stable,
        result_nominal=result_nominal,
        result_tumbling=result_tumbling,
        heat_load_ratio=heat_load_ratio,
        peak_decel_ratio=peak_decel_ratio,
    )


AVAILABLE_METHODS: dict[str, object] = {
    "compute_entry_cd_band": compute_entry_cd_band,
}
