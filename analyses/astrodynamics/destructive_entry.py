"""Destructive re-entry analysis for uncontrolled ballistic debris (Hosted_IOD).

Wraps the existing integrate_3dof 3-DoF integrator to characterise:
  - Entry trajectory from EIP (120 km) to ground
  - Aerothermal environment via Sutton-Graves
  - Ablation mass fraction (simplified enthalpy budget for CubeSat-class aluminium debris)
  - Terminal (ground-impact) velocity
  - NASA-STD-8719.14 expected casualty Ec

All physics are the same models used by Entry.evaluate() (trajectory.py integrate_3dof,
thermal.py Sutton-Graves) — no new physics constants introduced.
"""
from __future__ import annotations

import math

from analyses.astrodynamics.trajectory import integrate_3dof
from analyses.astrodynamics.reentry_ec_mc import compute_reentry_ec_mc
from analyses.types import DestructiveEntryResult

# Ablation enthalpy for mixed CubeSat debris (aluminium-dominated structure).
# Al melting + vaporisation combined ≈ 1.0 MJ/kg (conservative; steel components
# survive longer, raising effective H_abl slightly).  Literature: Lips & Fritsche
# 2005, "A Comparison of Commonly Used Re-entry Analysis Tools", ESA SP-587.
_H_ABL_J_KG = 1.0e6  # J/kg

# Human casualty radius (NASA-STD-8719.14A §4.7.2)
_R_HUMAN_M = 0.6  # m


def _ground_impact_velocity(vel_ms_series: tuple[float, ...]) -> float:
    """Return terminal velocity from the last non-zero element of a velocity series."""
    for v in reversed(vel_ms_series):
        if v > 0.5:
            return float(v)
    return 0.0


def _downrange_km(ts: object) -> float:
    """Integrate entry downrange from trajectory time series.

    Uses the same Earth-curvature correction convention as platform dispersion.
    """
    if ts is None or not hasattr(ts, "time_s"):
        return 1500.0
    time_s = getattr(ts, "time_s", ())
    alt_km = getattr(ts, "alt_km", ())
    vel_ms = getattr(ts, "vel_ms", ())
    fpa_deg = getattr(ts, "fpa_deg", ())
    if (
        len(time_s) < 2
        or len(alt_km) != len(time_s)
        or len(vel_ms) != len(time_s)
        or len(fpa_deg) != len(time_s)
    ):
        return 1500.0

    re_m = 6_371_000.0
    downrange_m = 0.0
    for i in range(1, len(time_s)):
        dt = float(time_s[i]) - float(time_s[i - 1])
        if dt <= 0.0:
            continue
        h_avg_m = 0.5 * (float(alt_km[i]) + float(alt_km[i - 1])) * 1000.0
        v_avg = 0.5 * (float(vel_ms[i]) + float(vel_ms[i - 1]))
        gamma_avg = math.radians(0.5 * (float(fpa_deg[i]) + float(fpa_deg[i - 1])))
        downrange_m += v_avg * math.cos(gamma_avg) * (re_m / (re_m + h_avg_m)) * dt
    downrange_km = downrange_m / 1000.0
    if not math.isfinite(downrange_km) or downrange_km <= 0.0:
        return 1500.0
    return downrange_km


def compute_destructive_entry(
    mass_kg: float,
    diameter_m: float,
    cd: float,
    fpa_deg: float,
    velocity_ms: float = 7700.0,
    altitude_km: float = 120.0,
    nose_radius_ratio: float = 0.16,
    h_abl_J_kg: float = _H_ABL_J_KG,
    inclination_deg: float = 97.5,
    length_m: float | None = None,
    width_m: float | None = None,
    height_m: float | None = None,
    cg_fraction_x: float = 0.50,
    density_scale: float = 1.0,
) -> DestructiveEntryResult:
    """Compute destructive ballistic re-entry from EIP to ground.

    Integrates the 4-EOM ballistic equations of motion (NRLMSISE-00 atmosphere,
    Sutton-Graves stagnation heating) then derives:
      - ablated_mass_fraction   = min(1, heat_load_J / (mass_kg × h_abl))
      - surviving_mass_kg       = (1 - ablated_fraction) × mass_kg
      - ground_impact_velocity  = final velocity in time series
      - Ec (NASA-STD-8719.14A)  = ρ_pop × π(R_human + r_frag)²

    Parameters
    ----------
    mass_kg:
        Entry mass at EIP.
    diameter_m:
        Reference diameter for drag area and nose radius.
    cd:
        Ballistic drag coefficient.
    fpa_deg:
        Entry flight-path angle at EIP, degrees (negative = below horizon).
    velocity_ms:
        Entry speed at EIP, m/s.
    altitude_km:
        EIP altitude, km.
    nose_radius_ratio:
        Nose radius as fraction of diameter (default 0.16 → nose_radius = 0.16 × D).
    h_abl_J_kg:
        Effective ablation enthalpy of vehicle material mix, J/kg.
    length_m:
        Body long axis [m].  When provided together with width_m and height_m,
        triggers the cuboid static-stability check and Cd-band sweep.
    width_m:
        Cross-section width [m] (e.g. 0.10 for a 1U face).
    height_m:
        Cross-section height [m].
    cg_fraction_x:
        CG as fraction of length_m from the nose (0 = at nose, 0.5 = geometric
        centre).  Only used when cuboid dims are provided.
    density_scale:
        Multiplier applied to NRLMSISE atmospheric density at every integrator
        step (passed through to integrate_3dof). Default 1.0 = unmodified
        atmosphere. Added in P40.Bundle-A to support the M1 ablation-saturation
        sensitivity argument: sweeping density_scale below 1.0 quantifies how
        far below nominal atmospheric density the ablation saturation would
        break (the regulatory defense surface for the deterministic-bounding
        statement). The cd_band sub-call still runs at default density_scale=1.0
        because cd_band is a sensitivity diagnostic, not the primary Ec
        compute path.
    """
    rn_m = nose_radius_ratio * diameter_m

    traj = integrate_3dof(
        mass_kg=mass_kg,
        diameter_m=diameter_m,
        cd=cd,
        fpa_deg=fpa_deg,
        velocity_ms=velocity_ms,
        altitude_km=altitude_km,
        rn_m=rn_m,
        density_scale=density_scale,
    )

    ts = traj.time_series
    peak_heating_rate_W_m2 = (
        max(ts.heating_rate_W_m2) if ts and ts.heating_rate_W_m2 else 0.0
    )
    heat_load_J = traj.heat_load_proxy_J

    ablated_fraction = min(1.0, heat_load_J / max(mass_kg * h_abl_J_kg, 1.0))
    surviving_mass_kg = (1.0 - ablated_fraction) * mass_kg

    # Average forebody surface recession depth: volume ablated / forebody projected area.
    # Uses aluminium structural density (2700 kg/m³) as representative for CubeSat-class debris.
    _RHO_STRUCT = 2700.0  # kg/m³ — Al alloy 6061 (dominant CubeSat structural material)
    forebody_area_m2 = math.pi * (diameter_m / 2.0) ** 2
    recession_depth_m = (ablated_fraction * mass_kg) / max(_RHO_STRUCT * forebody_area_m2, 1e-9)

    impact_velocity_ms = (
        _ground_impact_velocity(ts.vel_ms) if ts and ts.vel_ms else 0.0
    )

    # Fragment cross-section radius from projected area of surviving mass
    # Approximate surviving fragment as a sphere: r = (3m/(4πρ))^(1/3)
    # Use aluminium density 2700 kg/m³ as representative debris material.
    _RHO_AL = 2700.0  # kg/m³
    if surviving_mass_kg > 1e-6:
        r_frag_m = (3.0 * surviving_mass_kg / (4.0 * math.pi * _RHO_AL)) ** (1.0 / 3.0)
    else:
        r_frag_m = 0.0

    casualty_area_m2 = math.pi * (_R_HUMAN_M + r_frag_m) ** 2
    downrange_km = _downrange_km(ts)
    mc = compute_reentry_ec_mc(
        inclination_deg=inclination_deg,
        casualty_area_m2=casualty_area_m2,
        downrange_km=downrange_km,
    )
    expected_casualty_Ec = mc.ec_mean

    # ── Optional: cuboid aerodynamic stability check + Cd-band sweep ───────
    stability_result = None
    cd_band = None
    if length_m is not None and width_m is not None and height_m is not None:
        from analyses.aerodynamics.cuboid_stability import compute_cuboid_stability  # noqa: PLC0415
        from analyses.aerodynamics.entry_cd_band import compute_entry_cd_band        # noqa: PLC0415
        stability_result = compute_cuboid_stability(
            length_m=length_m,
            width_m=width_m,
            height_m=height_m,
            cg_fraction_x=cg_fraction_x,
        )
        cd_band = compute_entry_cd_band(
            mass_kg=mass_kg,
            diameter_m=diameter_m,
            fpa_deg=fpa_deg,
            velocity_ms=velocity_ms,
            altitude_km=altitude_km,
            rn_m=rn_m,
        )

    return DestructiveEntryResult(
        peak_decel_g=traj.peak_decel_g,
        peak_heating_rate_W_m2=peak_heating_rate_W_m2,
        heat_load_J=heat_load_J,
        ablated_mass_fraction=ablated_fraction,
        recession_depth_m=recession_depth_m,
        surviving_mass_kg=surviving_mass_kg,
        ground_impact_velocity_ms=impact_velocity_ms,
        expected_casualty_Ec=expected_casualty_Ec,
        trajectory=ts,
        constraint_violated=traj.constraint_violated,
        mc_result=mc,
        stability_result=stability_result,
        cd_band=cd_band,
    )


AVAILABLE_METHODS: dict[str, object] = {
    "compute_destructive_entry": compute_destructive_entry,
}
