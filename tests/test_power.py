"""Unit tests for knowledge/power.py."""
from __future__ import annotations

import math

import pytest

from analyses.power.power import eclipse_fraction, heater_power, size_battery, size_solar_array


class TestEclipseFraction:
    def test_leo_400km_range(self) -> None:
        ef = eclipse_fraction(400.0, 0.0)
        assert 0.30 < ef < 0.40  # geometric formula gives ~0.35 at 400 km LEO

    def test_higher_altitude_lower_fraction(self) -> None:
        ef_low = eclipse_fraction(400.0, 0.0)
        ef_high = eclipse_fraction(2000.0, 0.0)
        assert ef_high < ef_low

    def test_clamped_to_0_99(self) -> None:
        ef = eclipse_fraction(400.0, 0.0)
        assert 0.0 <= ef <= 0.99

    def test_inclination_ignored_in_v1(self) -> None:
        ef_0 = eclipse_fraction(400.0, 0.0)
        ef_90 = eclipse_fraction(400.0, 90.0)
        assert ef_0 == pytest.approx(ef_90, rel=1e-9)

    def test_known_value_400km(self) -> None:
        R_EARTH = 6371.0  # noqa: N806  # standard geodetic constant, matches knowledge/power.py
        r = R_EARTH + 400.0
        rho = math.asin(R_EARTH / r)
        expected = max(0.0, min(0.99, rho / math.pi))
        assert eclipse_fraction(400.0, 0.0) == pytest.approx(expected, rel=1e-9)


class TestHeaterPower:
    def test_positive_power(self) -> None:
        p = heater_power(20.0, -10.0, 1.0)
        assert p == pytest.approx(30.0, rel=1e-9)

    def test_zero_when_setpoint_le_sink(self) -> None:
        p = heater_power(-10.0, 20.0, 1.0)
        assert p == pytest.approx(0.0)

    def test_proportional_to_conductance(self) -> None:
        p1 = heater_power(20.0, 0.0, 1.0)
        p2 = heater_power(20.0, 0.0, 2.0)
        assert p2 == pytest.approx(2.0 * p1, rel=1e-9)

    def test_exact_formula(self) -> None:
        p = heater_power(15.0, -5.0, 0.5)
        assert p == pytest.approx(0.5 * (15.0 - (-5.0)), rel=1e-9)


class TestSizeBattery:
    def test_capacity_formula(self) -> None:
        # capacity = 15.0 * 2.0 * 1.2 / 0.8 = 45.0 Wh
        r = size_battery(15.0, 2.0, dod_limit=0.8, margin=1.2)
        assert r.capacity_Wh == pytest.approx(45.0, rel=1e-9)

    def test_mass_from_specific_energy(self) -> None:
        r = size_battery(15.0, 2.0, dod_limit=0.8, margin=1.2)
        assert r.mass_kg == pytest.approx(45.0 / 150.0, rel=1e-9)

    def test_feasible_within_budget(self) -> None:
        # mass_kg = 0.3 kg; budget = 100 kg; 0.3 < 0.35 * 100 = 35
        r = size_battery(15.0, 2.0, struct_mass_budget_kg=100.0)
        assert r.feasible is True
        assert r.constraint_violated is None

    def test_infeasible_exceeds_budget(self) -> None:
        # mass_kg = 45/150 = 0.3 kg; budget = 0.5 kg; 0.3 > 0.35 * 0.5 = 0.175
        r = size_battery(15.0, 2.0, struct_mass_budget_kg=0.5)
        assert r.feasible is False
        assert r.constraint_violated is not None

    def test_no_budget_always_feasible(self) -> None:
        r = size_battery(15.0, 2.0, struct_mass_budget_kg=None)
        assert r.feasible is True


class TestSizeSolarArray:
    def test_normal_area_formula(self) -> None:
        ef = 0.35
        r = size_solar_array(15.0, ef)
        expected_area = (15.0 * 1.25) / (0.28 * 1361.0 * (1.0 - ef))
        assert r.array_area_m2 == pytest.approx(expected_area, rel=1e-6)

    def test_mass_from_specific_mass(self) -> None:
        r = size_solar_array(15.0, 0.35)
        assert r.mass_kg == pytest.approx(r.array_area_m2 * 1.5, rel=1e-9)

    def test_feasible_normal_case(self) -> None:
        r = size_solar_array(15.0, 0.35)
        assert r.feasible is True

    def test_infeasible_near_total_eclipse(self) -> None:
        r = size_solar_array(15.0, 0.995)
        assert r.feasible is False
        assert r.constraint_violated == "eclipse_fraction_too_high_no_daylight"
