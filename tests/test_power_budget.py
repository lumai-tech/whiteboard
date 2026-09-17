"""Unit tests for knowledge/power_budget.py (PHYS-32)."""
from __future__ import annotations

import pytest

from analyses.power.power_budget import (
    AVAILABLE_METHODS,
    compute_power_modes,
    size_battery,
    size_solar_array,
)
from analyses.types import BatteryResultV2, PowerBudgetResult, SolarArrayResultV2


class TestSizeBattery:
    def test_returns_battery_result_v2(self) -> None:
        r = size_battery(100.0)
        assert isinstance(r, BatteryResultV2)

    def test_capacity_formula_default(self) -> None:
        # 100 Wh / 0.8 * (1+0.2) = 150 Wh
        r = size_battery(100.0)
        assert r.capacity_Wh == pytest.approx(150.0, rel=1e-9)

    def test_mass_from_specific_energy(self) -> None:
        # capacity 150 Wh / 150 Wh/kg = 1.0 kg
        r = size_battery(100.0)
        assert r.mass_kg == pytest.approx(1.0, rel=1e-9)

    def test_dod_increases_capacity(self) -> None:
        r_high_dod = size_battery(100.0, dod_fraction=0.95)
        r_low_dod = size_battery(100.0, dod_fraction=0.5)
        assert r_low_dod.capacity_Wh > r_high_dod.capacity_Wh

    def test_margin_echoed(self) -> None:
        r = size_battery(100.0, margin_fraction=0.5)
        assert r.power_margin_fraction == pytest.approx(0.5, rel=1e-12)

    def test_zero_energy(self) -> None:
        r = size_battery(0.0)
        assert r.capacity_Wh == 0.0
        assert r.mass_kg == 0.0


class TestSizeSolarArray:
    def test_returns_solar_array_result_v2(self) -> None:
        r = size_solar_array(15.0, 0.35)
        assert isinstance(r, SolarArrayResultV2)

    def test_area_formula_default(self) -> None:
        # power_eol = 15 / (1 - 0.03) ; area = power_eol / (1361 * 0.28 * (1-0.35))
        ef = 0.35
        expected_eol = 15.0 / 0.97
        expected_area = expected_eol / (1361.0 * 0.28 * (1.0 - ef))
        r = size_solar_array(15.0, ef)
        assert r.area_m2 == pytest.approx(expected_area, rel=1e-6)

    def test_mass_from_specific_mass(self) -> None:
        r = size_solar_array(15.0, 0.35)
        assert r.mass_kg == pytest.approx(r.area_m2 * 1.5, rel=1e-12)

    def test_peak_power_is_eol(self) -> None:
        r = size_solar_array(15.0, 0.35, degradation=0.10)
        assert r.peak_power_W == pytest.approx(15.0 / 0.90, rel=1e-9)

    def test_total_eclipse_returns_zero(self) -> None:
        r = size_solar_array(15.0, 0.999)
        assert r.area_m2 == 0.0
        assert r.mass_kg == 0.0
        assert r.peak_power_W == 0.0

    def test_higher_eclipse_larger_area(self) -> None:
        r_low = size_solar_array(15.0, 0.10)
        r_high = size_solar_array(15.0, 0.40)
        assert r_high.area_m2 > r_low.area_m2


class TestComputePowerModes:
    def test_returns_power_budget_result(self) -> None:
        r = compute_power_modes([], {})
        assert isinstance(r, PowerBudgetResult)

    def test_empty_modes_zero(self) -> None:
        r = compute_power_modes([], {"adcs": 5.0})
        assert r.peak_W == 0.0
        assert r.average_W == 0.0
        assert r.eclipse_W == 0.0
        assert r.energy_Wh == 0.0

    def test_single_mode_average_equals_peak(self) -> None:
        modes: list[dict[str, object]] = [
            {"name": "nominal", "duty_cycle_frac": 1.0, "active_subsystems": ["adcs", "comms"]},
        ]
        r = compute_power_modes(modes, {"adcs": 5.0, "comms": 3.0})
        assert r.peak_W == pytest.approx(8.0, rel=1e-9)
        assert r.average_W == pytest.approx(8.0, rel=1e-9)
        assert r.eclipse_W == 0.0  # no eclipse mode in this list

    def test_eclipse_mode_extracted(self) -> None:
        modes: list[dict[str, object]] = [
            {"name": "nominal", "duty_cycle_frac": 0.6, "active_subsystems": ["adcs", "comms"]},
            {"name": "eclipse", "duty_cycle_frac": 0.4, "active_subsystems": ["adcs"]},
        ]
        r = compute_power_modes(modes, {"adcs": 5.0, "comms": 3.0})
        assert r.peak_W == pytest.approx(8.0, rel=1e-9)  # nominal mode is highest
        assert r.eclipse_W == pytest.approx(5.0, rel=1e-9)
        assert r.average_W == pytest.approx(0.6 * 8.0 + 0.4 * 5.0, rel=1e-9)

    def test_peak_is_max_across_modes(self) -> None:
        modes: list[dict[str, object]] = [
            {"name": "nominal", "duty_cycle_frac": 0.5, "active_subsystems": ["adcs"]},
            {"name": "peak", "duty_cycle_frac": 0.1, "active_subsystems": ["adcs", "comms", "payload"]},
            {"name": "eclipse", "duty_cycle_frac": 0.4, "active_subsystems": []},
        ]
        r = compute_power_modes(modes, {"adcs": 5.0, "comms": 3.0, "payload": 20.0})
        assert r.peak_W == pytest.approx(28.0, rel=1e-9)

    def test_unknown_subsystem_ignored(self) -> None:
        # Robustness: a mode listing a missing subsystem yields 0 for that subsystem.
        modes: list[dict[str, object]] = [
            {"name": "nominal", "duty_cycle_frac": 1.0, "active_subsystems": ["unknown", "adcs"]},
        ]
        r = compute_power_modes(modes, {"adcs": 5.0})
        assert r.average_W == pytest.approx(5.0, rel=1e-9)


class TestAvailableMethods:
    def test_registry_keys(self) -> None:
        assert set(AVAILABLE_METHODS.keys()) == {
            "size_battery",
            "size_solar_array",
            "compute_power_modes",
        }
