"""Unit tests for knowledge/orbit.py (PHYS-31)."""
from __future__ import annotations

import math

import pytest

from analyses.astrodynamics.orbit import (
    AVAILABLE_METHODS,
    eclipse_fraction,
    orbital_period,
    radiation_dose_rate,
    solar_flux,
)
from analyses.types import OrbitalResult


class TestOrbitalPeriod:
    def test_returns_orbital_result(self) -> None:
        r = orbital_period(400.0)
        assert isinstance(r, OrbitalResult)

    def test_400km_period_known_value(self) -> None:
        # Kepler's third law: 400 km LEO with R_e=6371 km mean radius
        # T = 2π * sqrt((6371+400)^3 km^3 / 398600.4418 km^3/s^2) ≈ 5544.9 s (~92.4 min)
        r = orbital_period(400.0)
        assert r.period_s == pytest.approx(5544.9, abs=5.0)

    def test_higher_altitude_longer_period(self) -> None:
        r_low = orbital_period(400.0)
        r_high = orbital_period(2000.0)
        assert r_high.period_s > r_low.period_s

    def test_kepler_formula_exact(self) -> None:
        R_e_m = 6_371_000.0  # noqa: N806  # R = radius symbol, m = metres
        mu = 3.986004418e14
        alt_km = 600.0
        r_m = R_e_m + alt_km * 1000.0
        expected = 2.0 * math.pi * math.sqrt(r_m**3 / mu)
        assert orbital_period(alt_km).period_s == pytest.approx(expected, rel=1e-9)

    def test_bundle_fields_populated(self) -> None:
        r = orbital_period(400.0)
        assert r.period_s > 0
        assert 0.0 <= r.eclipse_fraction <= 0.5
        assert r.solar_flux_W_m2 == pytest.approx(1361.0, rel=1e-6)
        assert r.radiation_dose_rate_rad_day > 0


class TestEclipseFraction:
    def test_400km_beta0_in_expected_range(self) -> None:
        ef = eclipse_fraction(400.0, 0.0)
        assert 0.30 < ef < 0.40

    def test_higher_altitude_lower_fraction(self) -> None:
        ef_low = eclipse_fraction(400.0, 0.0)
        ef_high = eclipse_fraction(2000.0, 0.0)
        assert ef_high < ef_low

    def test_clamped_to_half(self) -> None:
        assert eclipse_fraction(400.0, 0.0) <= 0.5

    def test_high_beta_no_eclipse(self) -> None:
        # At beta=90 deg, sun is perpendicular to orbit plane — no eclipse possible
        ef = eclipse_fraction(400.0, 90.0)
        assert ef == 0.0

    def test_intermediate_beta_reduces_eclipse(self) -> None:
        ef_0 = eclipse_fraction(400.0, 0.0)
        ef_30 = eclipse_fraction(400.0, 30.0)
        assert ef_30 < ef_0

    def test_default_beta_is_zero(self) -> None:
        assert eclipse_fraction(400.0) == eclipse_fraction(400.0, 0.0)

    def test_beta_sign_symmetry(self) -> None:
        assert eclipse_fraction(400.0, 30.0) == pytest.approx(eclipse_fraction(400.0, -30.0), rel=1e-12)


class TestSolarFlux:
    def test_returns_solar_constant(self) -> None:
        assert solar_flux(400.0) == pytest.approx(1361.0, rel=1e-9)

    def test_independent_of_altitude(self) -> None:
        assert solar_flux(400.0) == solar_flux(2000.0)


class TestRadiationDoseRate:
    def test_zero_at_sea_level(self) -> None:
        assert radiation_dose_rate(0.0) == 0.0

    def test_base_dose_at_400km(self) -> None:
        assert radiation_dose_rate(400.0) == pytest.approx(10.0, rel=1e-9)

    def test_increases_with_altitude(self) -> None:
        assert radiation_dose_rate(800.0) > radiation_dose_rate(400.0)

    def test_scaling_exponent(self) -> None:
        # Confirm 1.5 power law: dose(800)/dose(400) == 2^1.5
        ratio = radiation_dose_rate(800.0) / radiation_dose_rate(400.0)
        assert ratio == pytest.approx(2.0**1.5, rel=1e-9)


class TestAvailableMethods:
    def test_registry_keys(self) -> None:
        assert set(AVAILABLE_METHODS.keys()) == {
            "orbital_period",
            "eclipse_fraction",
            "solar_flux",
            "radiation_dose_rate",
        }

    def test_all_callable(self) -> None:
        for fn in AVAILABLE_METHODS.values():
            assert callable(fn)
