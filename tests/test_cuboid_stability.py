"""Unit tests for analyses/aerodynamics/cuboid_stability.py."""
import math

import pytest

from analyses.aerodynamics.cuboid_stability import compute_cuboid_stability


# 3U CubeSat default dimensions
_L, _W, _H = 0.34, 0.10, 0.10


class TestCuboidStabilityGeometry:
    def test_symmetric_cg_is_neutral(self):
        # CG exactly at L/2 → SM = 0, stable=False (not strictly positive)
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.50)
        assert r.stable is False
        assert r.static_margin == 0.0

    def test_aft_cg_is_unstable_negative_margin(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.60)
        assert r.stable is False
        assert r.static_margin < 0.0

    def test_forward_cg_is_stable(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.20)
        assert r.stable is True
        assert r.static_margin > 0.0

    def test_aft_cg_is_unstable(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.75)
        assert r.stable is False
        assert r.static_margin < 0.0

    def test_static_margin_formula(self):
        cg_frac = 0.30
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=cg_frac)
        expected_sm = (0.5 - cg_frac)  # (L/2 - x_cg) / L
        assert abs(r.static_margin - expected_sm) < 1e-9

    def test_x_cp_at_mid_body(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.30)
        assert abs(r.x_cp_m - _L / 2.0) < 1e-9

    def test_x_cg_matches_fraction(self):
        cg_frac = 0.35
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=cg_frac)
        assert abs(r.x_cg_m - cg_frac * _L) < 1e-9


class TestCuboidStabilityCmCurve:
    def test_cm_zero_at_zero_aoa(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.30)
        assert abs(r.Cm[0]) < 1e-12

    def test_cm_negative_throughout_for_stable(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.20)
        # All Cm values (excluding α=0) should be ≤ 0 for a stable configuration
        assert all(c <= 1e-12 for c in r.Cm)

    def test_cm_positive_throughout_for_unstable(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.70)
        # All Cm values (excluding α=0) should be ≥ 0 for an unstable configuration
        assert all(c >= -1e-12 for c in r.Cm)

    def test_cm_proportional_to_sin_squared(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.20, n_alpha=10)
        # Cm[i] / sin²(alpha[i]) should be constant (excluding α=0)
        ratios = []
        for a_deg, cm in zip(r.alpha_deg[1:], r.Cm[1:]):
            sin2 = math.sin(math.radians(a_deg)) ** 2
            if sin2 > 1e-9:
                ratios.append(cm / sin2)
        assert len(ratios) > 0
        assert max(ratios) - min(ratios) < 1e-9

    def test_alpha_sweep_length(self):
        n = 21
        r = compute_cuboid_stability(_L, _W, _H, n_alpha=n)
        assert len(r.alpha_deg) == n
        assert len(r.Cm) == n

    def test_alpha_sweep_bounds(self):
        r = compute_cuboid_stability(_L, _W, _H, alpha_max_deg=30.0, n_alpha=31)
        assert r.alpha_deg[0] == pytest.approx(0.0)
        assert r.alpha_deg[-1] == pytest.approx(30.0)


class TestCuboidStabilityOutputFields:
    def test_stable_max_deflection_equals_alpha_max(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.20, alpha_max_deg=45.0)
        assert r.max_stable_deflection_deg == pytest.approx(45.0)

    def test_unstable_max_deflection_is_zero(self):
        r = compute_cuboid_stability(_L, _W, _H, cg_fraction_x=0.70)
        assert r.max_stable_deflection_deg == pytest.approx(0.0)

    def test_fidelity_caveat_non_empty(self):
        r = compute_cuboid_stability(_L, _W, _H)
        assert isinstance(r.fidelity_caveat, str)
        assert len(r.fidelity_caveat) > 0

    def test_non_square_cross_section(self):
        # 6U flat (200×100×340 mm) — ensure no division errors
        r = compute_cuboid_stability(0.34, 0.20, 0.10, cg_fraction_x=0.40)
        assert isinstance(r.stable, bool)
        assert math.isfinite(r.static_margin)
