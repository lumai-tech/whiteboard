"""Unit tests for knowledge/thermal_orbital.py (PHYS-35)."""
from __future__ import annotations

import pytest

from analyses.structures.thermal_orbital import (
    AVAILABLE_METHODS,
    heater_power,
    orbital_thermal_balance,
    thermal_control_mass,
)
from analyses.types import ThermalOrbitalResult


class TestOrbitalThermalBalance:
    def test_returns_thermal_orbital_result(self) -> None:
        r = orbital_thermal_balance(1.0, 0.3, 0.85, 0.35)
        assert isinstance(r, ThermalOrbitalResult)

    def test_equilibrium_in_leo_range(self) -> None:
        r = orbital_thermal_balance(1.0, 0.3, 0.85, 0.35)
        assert 200.0 < r.equilibrium_T_K < 400.0

    def test_q_emitted_equals_q_absorbed(self) -> None:
        r = orbital_thermal_balance(1.0, 0.3, 0.85, 0.35)
        assert r.q_emitted_W == pytest.approx(r.q_absorbed_W, rel=1e-9)

    def test_higher_eclipse_lower_temp(self) -> None:
        r_low = orbital_thermal_balance(1.0, 0.3, 0.85, 0.10)
        r_high = orbital_thermal_balance(1.0, 0.3, 0.85, 0.50)
        assert r_high.equilibrium_T_K < r_low.equilibrium_T_K

    def test_higher_alpha_higher_temp(self) -> None:
        r_low = orbital_thermal_balance(1.0, 0.2, 0.85, 0.35)
        r_high = orbital_thermal_balance(1.0, 0.8, 0.85, 0.35)
        assert r_high.equilibrium_T_K > r_low.equilibrium_T_K

    def test_higher_emissivity_lower_temp(self) -> None:
        r_low = orbital_thermal_balance(1.0, 0.3, 0.50, 0.35)
        r_high = orbital_thermal_balance(1.0, 0.3, 0.95, 0.35)
        assert r_high.equilibrium_T_K < r_low.equilibrium_T_K

    def test_zero_area_raises(self) -> None:
        with pytest.raises(ValueError, match="area_m2"):
            orbital_thermal_balance(0.0, 0.3, 0.85, 0.35)

    def test_negative_area_raises(self) -> None:
        with pytest.raises(ValueError, match="area_m2"):
            orbital_thermal_balance(-1.0, 0.3, 0.85, 0.35)

    def test_zero_emissivity_raises(self) -> None:
        with pytest.raises(ValueError, match="emissivity"):
            orbital_thermal_balance(1.0, 0.3, 0.0, 0.35)

    def test_heater_and_mass_default_zero(self) -> None:
        r = orbital_thermal_balance(1.0, 0.3, 0.85, 0.35)
        assert r.heater_power_W == 0.0
        assert r.thermal_ctrl_mass_kg == 0.0

    def test_full_eclipse_lower_than_no_eclipse(self) -> None:
        r_eclipse = orbital_thermal_balance(1.0, 0.3, 0.85, 1.0)
        r_sun = orbital_thermal_balance(1.0, 0.3, 0.85, 0.0)
        assert r_eclipse.equilibrium_T_K < r_sun.equilibrium_T_K


class TestHeaterPower:
    def test_zero_when_eq_above_min(self) -> None:
        assert heater_power(280.0, 300.0, 100.0) == 0.0

    def test_zero_when_eq_equals_min(self) -> None:
        assert heater_power(280.0, 280.0, 100.0) == 0.0

    def test_positive_when_eq_below_min(self) -> None:
        assert heater_power(280.0, 250.0, 100.0) > 0.0

    def test_formula_exact(self) -> None:
        # 100 kg * 900 J/(kg K) * 30 K = 2_700_000 J / 3600 s = 750 W
        assert heater_power(280.0, 250.0, 100.0, cp_J_kgK=900.0) == pytest.approx(750.0, rel=1e-9)

    def test_proportional_to_mass(self) -> None:
        p1 = heater_power(280.0, 250.0, 100.0)
        p2 = heater_power(280.0, 250.0, 200.0)
        assert p2 == pytest.approx(2.0 * p1, rel=1e-9)

    def test_proportional_to_delta_t(self) -> None:
        p_small = heater_power(280.0, 270.0, 100.0)  # delta=10
        p_large = heater_power(280.0, 260.0, 100.0)  # delta=20
        assert p_large == pytest.approx(2.0 * p_small, rel=1e-9)


class TestThermalControlMass:
    def test_formula_exact(self) -> None:
        # 0.2 * 10 + 2.5 * 0.5 = 2.0 + 1.25 = 3.25
        assert thermal_control_mass(10.0, 0.5) == pytest.approx(3.25, rel=1e-9)

    def test_zero_inputs(self) -> None:
        assert thermal_control_mass(0.0, 0.0) == 0.0

    def test_negative_inputs_clamped(self) -> None:
        assert thermal_control_mass(-10.0, 0.5) == pytest.approx(1.25, rel=1e-9)
        assert thermal_control_mass(10.0, -0.5) == pytest.approx(2.0, rel=1e-9)

    def test_proportional_to_heater(self) -> None:
        m1 = thermal_control_mass(5.0, 0.0)
        m2 = thermal_control_mass(10.0, 0.0)
        assert m2 == pytest.approx(2.0 * m1, rel=1e-9)

    def test_proportional_to_radiator(self) -> None:
        m1 = thermal_control_mass(0.0, 0.5)
        m2 = thermal_control_mass(0.0, 1.0)
        assert m2 == pytest.approx(2.0 * m1, rel=1e-9)


class TestAvailableMethods:
    def test_registry_keys(self) -> None:
        assert set(AVAILABLE_METHODS.keys()) == {
            "orbital_thermal_balance",
            "heater_power",
            "thermal_control_mass",
        }

    def test_all_callable(self) -> None:
        for fn in AVAILABLE_METHODS.values():
            assert callable(fn)
