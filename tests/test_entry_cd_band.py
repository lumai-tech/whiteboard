"""Unit tests for analyses/aerodynamics/entry_cd_band.py."""
import math

from analyses.aerodynamics.entry_cd_band import compute_entry_cd_band


_MASS_KG    = 6.0
_DIAMETER_M = 0.20
_FPA_DEG    = -1.8


class TestEntryCdBandPhysics:
    def test_three_distinct_heat_loads(self):
        r = compute_entry_cd_band(_MASS_KG, _DIAMETER_M, _FPA_DEG)
        hl_s = r.result_stable.heat_load_proxy_J
        hl_n = r.result_nominal.heat_load_proxy_J
        hl_t = r.result_tumbling.heat_load_proxy_J
        # All three cases must differ (different Cd → different trajectory)
        assert abs(hl_s - hl_n) > 0.0
        assert abs(hl_n - hl_t) > 0.0
        assert abs(hl_s - hl_t) > 0.0

    def test_cd_ordering(self):
        r = compute_entry_cd_band(_MASS_KG, _DIAMETER_M, _FPA_DEG)
        # tumbling has lowest β (highest effective Cd) → most drag
        assert r.cd_tumbling > r.cd_nominal > r.cd_stable

    def test_all_trajectories_hit_surface(self):
        r = compute_entry_cd_band(_MASS_KG, _DIAMETER_M, _FPA_DEG)
        assert r.result_stable.feasible is True
        assert r.result_nominal.feasible is True
        assert r.result_tumbling.feasible is True

    def test_heat_load_ratio_positive(self):
        r = compute_entry_cd_band(_MASS_KG, _DIAMETER_M, _FPA_DEG)
        assert r.heat_load_ratio > 0.0
        assert math.isfinite(r.heat_load_ratio)

    def test_peak_decel_ratio_positive(self):
        r = compute_entry_cd_band(_MASS_KG, _DIAMETER_M, _FPA_DEG)
        assert r.peak_decel_ratio > 0.0
        assert math.isfinite(r.peak_decel_ratio)

    def test_ratio_matches_individual_results(self):
        r = compute_entry_cd_band(_MASS_KG, _DIAMETER_M, _FPA_DEG)
        expected_ratio = (
            r.result_stable.heat_load_proxy_J
            / r.result_tumbling.heat_load_proxy_J
        )
        assert abs(r.heat_load_ratio - expected_ratio) < 1e-9

    def test_cd_from_beta_scales_with_mass(self):
        r1 = compute_entry_cd_band(6.0,  _DIAMETER_M, _FPA_DEG)
        r2 = compute_entry_cd_band(12.0, _DIAMETER_M, _FPA_DEG)
        # Doubling mass doubles β → halves effective Cd
        assert abs(r2.cd_stable - r1.cd_stable * 2.0) < 1e-9

    def test_custom_eip_conditions(self):
        r = compute_entry_cd_band(
            _MASS_KG, _DIAMETER_M, _FPA_DEG,
            velocity_ms=7500.0, altitude_km=115.0,
        )
        assert r.result_stable.feasible is True
