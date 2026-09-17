"""Unit tests for knowledge/thermal.py."""
from __future__ import annotations

import pytest

from analyses.structures.thermal import hybrid_hbi_recession, sutton_graves
from analyses.astrodynamics.trajectory import smith_ballistic

RHO0 = 1.226
HD_KM = 7.256

_PICA = {
    "density_kg_m3": 270.0,
    "k_W_mK": 0.06,
    "cp_J_kgK": 1200.0,
    "H_abl_J_kg": 2_800_000.0,
    "emissivity": 0.88,
    "surface_T_K": 1450.0,
    "min_gauge_m": 0.008,
    "bondline_m": 0.003,
}


class TestSuttonGraves:
    def test_returns_positive(self) -> None:
        q = sutton_graves(5e-4, 0.15, 6600.0)
        assert q > 0.0

    def test_units_are_w_cm2_not_w_m2(self) -> None:
        # W/cm² for stagnation entry should be O(100–10000), not O(1e6–1e10)
        q = sutton_graves(5e-4, 0.15, 6600.0)
        assert 10.0 < q < 50_000.0, (
            f"sutton_graves returned {q:.3e} — check units: must be W/cm², not W/m²"
        )

    def test_velocity_unit_guard(self) -> None:
        # Passing V in km/s instead of m/s gives a wildly wrong (tiny) result
        q_ms = sutton_graves(5e-4, 0.15, 6600.0)     # correct: m/s
        q_kms = sutton_graves(5e-4, 0.15, 6.6)        # wrong: km/s by mistake
        # Ratio should be (6600/6.6)^3 = 1e9
        assert q_ms / q_kms == pytest.approx(1e9, rel=1e-3)

    def test_scales_with_nose_radius(self) -> None:
        q_small = sutton_graves(5e-4, 0.10, 6600.0)
        q_large = sutton_graves(5e-4, 0.40, 6600.0)
        # q ∝ 1/sqrt(R) → doubling R reduces q by sqrt(2)
        assert q_small > q_large

    def test_scales_with_velocity_cubed(self) -> None:
        q1 = sutton_graves(5e-4, 0.25, 5000.0)
        q2 = sutton_graves(5e-4, 0.25, 10000.0)
        assert q2 / q1 == pytest.approx(8.0, rel=1e-3)  # (10000/5000)^3 = 8


class TestHybridHbiRecession:
    def _nominal_traj(self) -> object:
        return smith_ballistic(
            mass_kg=50.0,
            nose_radius_m=0.25,
            cd=1.05,
            entry_velocity_kms=7.8,
            efpa_deg=-1.4,
            rho0_kg_m3=RHO0,
            scale_height_km=HD_KM,
            guardrails={"payload_decel_limit_g": 200.0},
        )

    def test_returns_feasible_result(self) -> None:
        traj = self._nominal_traj()
        result = hybrid_hbi_recession(
            traj=traj,
            material=_PICA,
            cal_factor=2.5,
            net_load_equiv_s=110.0,
            pulse_s=220.0,
            nose_radius_m=0.25,
            forebody_area_m2=0.196,
        )
        assert result.feasible is True
        assert result.constraint_violated is None

    def test_thickness_at_least_min_gauge(self) -> None:
        traj = self._nominal_traj()
        result = hybrid_hbi_recession(
            traj=traj, material=_PICA, cal_factor=2.5,
            net_load_equiv_s=110.0, pulse_s=220.0,
            nose_radius_m=0.25, forebody_area_m2=0.196,
        )
        assert result.tps_thickness_m >= _PICA["min_gauge_m"]

    def test_thickness_positive(self) -> None:
        traj = self._nominal_traj()
        result = hybrid_hbi_recession(
            traj=traj, material=_PICA, cal_factor=2.5,
            net_load_equiv_s=110.0, pulse_s=220.0,
            nose_radius_m=0.25, forebody_area_m2=0.196,
        )
        assert result.tps_thickness_m > 0.0

    def test_tps_mass_positive(self) -> None:
        traj = self._nominal_traj()
        result = hybrid_hbi_recession(
            traj=traj, material=_PICA, cal_factor=2.5,
            net_load_equiv_s=110.0, pulse_s=220.0,
            nose_radius_m=0.25, forebody_area_m2=0.196,
        )
        assert result.total_tps_mass_kg > 0.0

    def test_backface_limit_higher_reduces_thickness(self) -> None:
        traj = self._nominal_traj()
        kwargs = dict(
            traj=traj, material=_PICA, cal_factor=2.5,
            net_load_equiv_s=110.0, pulse_s=220.0,
            nose_radius_m=0.25, forebody_area_m2=0.196,
        )
        r_strict = hybrid_hbi_recession(**kwargs, T_backface_limit_K=400.0)
        r_lenient = hybrid_hbi_recession(**kwargs, T_backface_limit_K=600.0)
        # Higher backface limit → lower strictness → thinner insulation
        assert r_lenient.tps_thickness_m <= r_strict.tps_thickness_m

    def test_thermal_diffusivity_formula(self) -> None:
        # alpha = k / (rho × cp) — verify formula is applied correctly
        # If alpha doubles (halve rho), insulation thickness increases by sqrt(2)
        traj = self._nominal_traj()
        mat_half_rho = {**_PICA, "density_kg_m3": 135.0}  # half density → 2× alpha
        kwargs = dict(
            traj=traj, cal_factor=2.5, net_load_equiv_s=0.0,  # zero recession for isolation
            pulse_s=220.0, nose_radius_m=0.25, forebody_area_m2=0.196,
        )
        r_nominal = hybrid_hbi_recession(material=_PICA, **kwargs)
        r_low_rho = hybrid_hbi_recession(material=mat_half_rho, **kwargs)
        # Insulation term scales as sqrt(alpha) → sqrt(2) ≈ 1.414 times thicker
        ratio = r_low_rho.hbi_thickness_m / r_nominal.hbi_thickness_m
        assert ratio == pytest.approx(2.0 ** 0.5, rel=0.02)

    def test_sanity_cap_triggers_infeasible(self) -> None:
        """Lines 132-133: q_stag_W_m2 > 1e8 sets feasible=False and records violation.

        Force extreme heating by using very high entry velocity and tiny nose radius
        with near-vacuum density so Sutton-Graves returns >100 MW/m².
        """
        from analyses.types import TrajectoryResult

        # Craft a TrajectoryResult that will produce q_stag > 1e8 W/m²
        # sutton_graves = 1.75e-8 * sqrt(rho/R) * V^3
        # At V=10000 m/s, rho=0.01, R=0.001:
        #   = 1.75e-8 * sqrt(0.01/0.001) * 1e12
        #   = 1.75e-8 * 3.162 * 1e12
        #   = 5.53e4 W/cm² = 5.53e8 W/m²  (> 1e8)
        extreme_traj = TrajectoryResult(
            peak_decel_g=10.0,
            peak_heating_alt_km=60.0,
            peak_heating_vel_ms=10_000.0,  # 10 km/s
            rho_stag_peak_kg_m3=0.01,      # unusually dense at peak
            heat_load_proxy_J=1e6,
            shear_proxy_Pa=1e4,
            feasible=True,
            constraint_violated=None,
        )
        result = hybrid_hbi_recession(
            traj=extreme_traj,
            material=_PICA,
            cal_factor=2.5,
            net_load_equiv_s=110.0,
            pulse_s=220.0,
            nose_radius_m=0.001,  # tiny nose radius amplifies heating
            forebody_area_m2=0.196,
        )
        assert result.feasible is False
        assert result.constraint_violated is not None
        assert "heating_rate" in result.constraint_violated
