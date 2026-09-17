"""Unit tests for knowledge/atmosphere.py — edge-case branch coverage."""
from __future__ import annotations

import math

from analyses.astrodynamics.atmosphere import (
    AVAILABLE_METHODS,
    exponential_density,
    scale_height_m,
    sea_level_density_kg_m3,
)

_RHO0 = 1.226
_HD_M = 7256.0


class TestExponentialDensity:
    def test_sea_level_returns_rho0(self) -> None:
        """alt_km=0 → altitude_m=0 → rho = rho0 * exp(0) = rho0."""
        rho = exponential_density(0.0)
        assert isinstance(rho, float)
        assert rho == math.approx(_RHO0) if False else abs(rho - _RHO0) < 1e-9

    def test_alt_zero_no_zerodivision(self) -> None:
        """altitude_m=0 must not raise ZeroDivisionError."""
        result = exponential_density(0.0)
        assert result > 0.0

    def test_negative_altitude_returns_float(self) -> None:
        """Negative altitude (below sea level) returns a float > rho0."""
        rho_neg = exponential_density(-500.0)  # 500 m below sea level
        assert isinstance(rho_neg, float)
        # exp(-(-500)/Hd) = exp(+500/Hd) > 1, so density > rho0
        assert rho_neg > _RHO0

    def test_very_high_altitude_near_zero(self) -> None:
        """Very high altitude (120 km) returns a very small positive density."""
        rho_high = exponential_density(120_000.0)  # 120 km in metres
        assert isinstance(rho_high, float)
        assert 0.0 < rho_high < 1e-6  # order of 1e-7 kg/m³ at 120 km

    def test_nominal_altitude_decreases_with_height(self) -> None:
        """Density decreases monotonically with altitude."""
        rho_low = exponential_density(10_000.0)   # 10 km
        rho_high = exponential_density(80_000.0)  # 80 km
        assert rho_high < rho_low

    def test_scale_height_e_fold(self) -> None:
        """At h = scale_height, density falls to 1/e of sea-level value."""
        rho_at_hd = exponential_density(_HD_M)
        assert abs(rho_at_hd - _RHO0 / math.e) < 1e-9


class TestScaleHeightM:
    def test_returns_expected_value(self) -> None:
        """scale_height_m() must return the constant 7256.0."""
        result = scale_height_m()
        assert isinstance(result, float)
        assert result == _HD_M


class TestSeaLevelDensity:
    def test_returns_expected_value(self) -> None:
        """sea_level_density_kg_m3() must return 1.226."""
        result = sea_level_density_kg_m3()
        assert isinstance(result, float)
        assert result == _RHO0


class TestAvailableMethods:
    def test_exponential_key_present(self) -> None:
        assert "exponential" in AVAILABLE_METHODS

    def test_callable(self) -> None:
        fn = AVAILABLE_METHODS["exponential"]
        assert callable(fn)
        # Call with a nominal altitude (5 km = 5000 m)
        result = fn(5000.0)
        assert isinstance(result, float)
        assert result > 0.0
