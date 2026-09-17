from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from process.platform.runner import PlatformRunner


def _write_payload_phase3_stack(path: Path) -> None:
    path.write_text(
        "schema_version: '1.0'\n"
        "name: payload-phase3-stack\n"
        "modules:\n"
        "  system:\n"
        "    payload_thermal_control: system.payload_thermal_control.low\n"
        "    power_budget: system.power_budget.low\n"
    )


def _write_mission_with_power_overrides(
    *,
    path: Path,
    kit_power_budget_w: float,
    battery_capacity_wh: float,
) -> None:
    payload = yaml.safe_load(Path("MISSION.yaml").read_text())
    assert isinstance(payload, dict)
    missions = payload.get("missions")
    assert isinstance(missions, list)
    m1 = next((mission for mission in missions if mission.get("name") == "Hosted_IOD"), None)
    assert isinstance(m1, dict)
    vehicle = m1.get("vehicle")
    assert isinstance(vehicle, dict)
    payload_block = vehicle.get("payload")
    assert isinstance(payload_block, dict)
    biology = payload_block.get("biological_requirements")
    assert isinstance(biology, dict)
    biology["kit_power_budget_W"] = float(kit_power_budget_w)
    biology["battery_capacity_Wh"] = float(battery_capacity_wh)
    biology["thermal_heater_installed_W"] = 2.3
    path.write_text(yaml.safe_dump(payload, sort_keys=False))


def test_system_power_budget_derives_mode_heater_draw_from_installed_x_duty(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_phase3_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    power = store.require("system.power_budget").values
    rows = power.get("power_modes")
    assert isinstance(rows, list)
    safe = next((row for row in rows if isinstance(row, dict) and row.get("mode_id") == "safe"), None)
    assert isinstance(safe, dict)
    installed = float(power.get("heater_installed_W") or 0.0)
    duty = float(safe.get("heater_duty_fraction") or 0.0)
    heater_w = float(safe.get("heater_w") or 0.0)
    assert heater_w == pytest.approx(installed * duty, abs=1e-9)
    assert safe.get("thermal_case_id") == "X2"
    assert isinstance(safe.get("thermal_case_source"), str)
    assert str(safe.get("thermal_case_source")).strip() != ""


def test_system_power_and_thermal_share_single_heater_source(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_phase3_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    thermal = store.require("system.payload_thermal_control").values
    power = store.require("system.power_budget").values
    assert float(power.get("heater_installed_W") or 0.0) == pytest.approx(
        float(thermal.get("heater_installed_W") or 0.0),
        abs=1e-9,
    )
    assert str(power.get("heater_source") or "") == str(thermal.get("heater_source") or "")


def test_kit_peak_status_flips_at_budget_threshold(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_phase3_stack(stack_path)
    mission_high = tmp_path / "MISSION-high.yaml"
    mission_low = tmp_path / "MISSION-low.yaml"
    _write_mission_with_power_overrides(path=mission_high, kit_power_budget_w=40.0, battery_capacity_wh=2000.0)
    _write_mission_with_power_overrides(path=mission_low, kit_power_budget_w=5.0, battery_capacity_wh=2000.0)

    runner = PlatformRunner()
    high_store = runner.run(mission_high, stack_path, {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"})
    low_store = runner.run(mission_low, stack_path, {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"})
    high = high_store.require("system.power_budget").values
    low = low_store.require("system.power_budget").values

    assert high.get("kit_peak_status") == "CLOSED"
    assert high.get("closes_at_kit_class") is True
    assert low.get("kit_peak_status") == "INFEASIBLE"
    assert low.get("closes_at_kit_class") is False


def test_survival_energy_closure_flips_with_battery_capacity(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_phase3_stack(stack_path)
    mission_high = tmp_path / "MISSION-energy-high.yaml"
    mission_low = tmp_path / "MISSION-energy-low.yaml"
    _write_mission_with_power_overrides(path=mission_high, kit_power_budget_w=40.0, battery_capacity_wh=2000.0)
    _write_mission_with_power_overrides(path=mission_low, kit_power_budget_w=40.0, battery_capacity_wh=50.0)

    runner = PlatformRunner()
    high_store = runner.run(mission_high, stack_path, {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"})
    low_store = runner.run(mission_low, stack_path, {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"})
    high = high_store.require("system.power_budget").values
    low = low_store.require("system.power_budget").values

    assert high.get("survival_energy_pass") is True
    assert high.get("kit_survival_status") == "CLOSED"
    assert low.get("survival_energy_pass") is False
    assert low.get("kit_survival_status") == "INFEASIBLE"


def test_kit_budget_catalogue_includes_12u_placeholder_band() -> None:
    payload = yaml.safe_load(Path("data/catalogue/power/kit_budgets.yaml").read_text())
    assert isinstance(payload, dict)
    rows = payload.get("kit_power_budgets")
    assert isinstance(rows, list)
    twelve_u = next(
        (
            row
            for row in rows
            if isinstance(row, dict) and str(row.get("form_factor") or "").strip().upper() == "12U"
        ),
        None,
    )
    assert isinstance(twelve_u, dict)
    assert float(twelve_u.get("power_budget_W") or 0.0) > 0.0
    assert float(twelve_u.get("survival_energy_budget_Wh") or 0.0) > 0.0
    assert bool(twelve_u.get("is_placeholder")) is True
