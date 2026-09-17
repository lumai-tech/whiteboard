"""Physics benchmark smoke tests — Stardust and Hayabusa-2.

Marked @pytest.mark.smoke; run with: pytest -m smoke -v

Stardust tolerance: ±15% of published 1200 W/cm² → 1020–1380 W/cm² (D-20)
Hayabusa-2 tolerance: ±50% of ~1200 W/cm² → 550–1800 W/cm² (D-21, loose Phase 1 smoke)

These tests are the authoritative check that Sutton-Graves uses correct units
(V in m/s, not km/s) and correct nose radius geometry.
"""
from __future__ import annotations

import pytest

from analyses.structures.thermal import sutton_graves
from analyses.astrodynamics.trajectory import smith_ballistic

_RHO0 = 1.226
_HD_KM = 7.256


@pytest.mark.smoke
@pytest.mark.benchmark
def test_stardust_sutton_graves_benchmark() -> None:
    """Stardust SRC: D=0.81m, m=46kg, V_entry=12.8km/s, EFPA=-8.2°.

    Published peak stagnation heating: ~1200 W/cm² (Allen & Eggers/Sutton-Graves).
    Nose radius of curvature: 0.23m (Stardust SRC documented value).
    Tolerance: ±15% → 1020–1380 W/cm² (D-20).
    """
    # smith_ballistic uses nose_radius_m as frontal-area radius (ref_area = π×R²).
    # Pass D/2 so β = m/(Cd×A_frontal) is correctly computed.
    # Then call sutton_graves with the actual stagnation nose radius (0.23m).
    diameter_m = 0.81
    traj = smith_ballistic(
        mass_kg=46.0,
        nose_radius_m=diameter_m / 2,   # D/2 → ref_area = π(D/2)² = frontal area
        cd=1.05,
        entry_velocity_kms=12.8,
        efpa_deg=-8.2,
        rho0_kg_m3=_RHO0,
        scale_height_km=_HD_KM,
        guardrails={"payload_decel_limit_g": 200.0},
    )

    stag_nose_radius_m = 0.23  # Stardust SRC stagnation nose radius (published)
    # sutton_graves returns W/cm² (not W/m²) — no conversion factor needed
    q_W_cm2 = sutton_graves(traj.rho_stag_peak_kg_m3, stag_nose_radius_m, traj.peak_heating_vel_ms)  # noqa: N806  # W/cm²

    assert 1020 < q_W_cm2 < 1380, (
        f"Stardust benchmark: {q_W_cm2:.0f} W/cm² outside ±15% of published 1200 W/cm². "
        f"rho_stag={traj.rho_stag_peak_kg_m3:.3e} kg/m³, "
        f"V_stag={traj.peak_heating_vel_ms:.0f} m/s. "
        f"Check: V must be in m/s (not km/s); K=1.75e-8 returns W/cm²."
    )


@pytest.mark.smoke
@pytest.mark.benchmark
def test_hayabusa2_sutton_graves_benchmark() -> None:
    """Hayabusa-2 SRC: D=0.40m, m=16.3kg, V_entry=11.6km/s, EFPA=-5.2°.

    Estimated peak stagnation heating: ~1100–1300 W/cm² (Phase 1 reference).
    Nose radius of curvature: 0.20m (Hayabusa-2 SRC approximate value).
    Phase 1 tolerance: ±50% (less-constrained reference; D-21).
    """
    nose_radius_m = 0.20  # Hayabusa-2 SRC approximate nose radius

    traj = smith_ballistic(
        mass_kg=16.3,
        nose_radius_m=nose_radius_m,
        cd=1.2,
        entry_velocity_kms=11.6,
        efpa_deg=-5.2,
        rho0_kg_m3=_RHO0,
        scale_height_km=_HD_KM,
        guardrails={"payload_decel_limit_g": 200.0},
    )

    q_W_cm2 = sutton_graves(traj.rho_stag_peak_kg_m3, nose_radius_m, traj.peak_heating_vel_ms)  # noqa: N806  # W/cm²

    # Order-of-magnitude sanity: between 50 and 10 000 W/cm²
    assert 50 < q_W_cm2 < 10_000, (
        f"Hayabusa-2: {q_W_cm2:.0f} W/cm² — implausible value, check units/formula"
    )

    # Phase 1 ±50% smoke test
    assert 550 < q_W_cm2 < 1800, (
        f"Hayabusa-2 benchmark: {q_W_cm2:.0f} W/cm² outside ±50% of reference ~1200 W/cm². "
        f"rho_stag={traj.rho_stag_peak_kg_m3:.3e} kg/m³, V_stag={traj.peak_heating_vel_ms:.0f} m/s."
    )
