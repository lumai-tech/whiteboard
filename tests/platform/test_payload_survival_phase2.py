from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from analyses.thermal_orbital import first_limit_crossing_time_s
from process.platform.modules.domain_modules import (
    _stable_minimum_thermal_case,
    _thermal_sample_gradient_k,
)
from process.platform.runner import PlatformRunner


def _write_payload_thermal_stack(path: Path) -> None:
    path.write_text(
        "schema_version: '1.0'\n"
        "name: payload-thermal-only\n"
        "modules:\n"
        "  system:\n"
        "    payload_thermal_control: system.payload_thermal_control.low\n"
    )


def test_first_limit_crossing_time_s_returns_interpolated_first_crossing() -> None:
    t_s = np.array([0.0, 10.0, 20.0, 30.0], dtype=float)
    sample_k = np.array([310.15, 309.0, 307.0, 305.0], dtype=float)

    crossing = first_limit_crossing_time_s(
        t_s=t_s,
        t_sample_mean_K_history=sample_k,
        min_limit_K=308.15,
        max_limit_K=312.15,
    )

    assert crossing is not None
    assert crossing == pytest.approx(14.25, abs=1e-9)


def test_thermal_sample_gradient_canonicalises_only_numerical_zero() -> None:
    equal_nodes_with_solver_residue = np.array(
        [[273.15, 273.15], [280.0, 280.0], [280.0, 280.0 + 5.684341886080802e-14]],
        dtype=float,
    )
    material_gradient = np.array(
        [[273.15], [280.0], [280.0 + 1e-9]], dtype=float
    )

    assert _thermal_sample_gradient_k(
        [0, 1, 2], equal_nodes_with_solver_residue
    ) == 0.0
    assert _thermal_sample_gradient_k([0, 1, 2], material_gradient) == pytest.approx(1e-9)
    assert _thermal_sample_gradient_k([0, 1], material_gradient) is None


def test_thermal_case_minimum_has_stable_tie_break_without_masking_real_difference() -> None:
    near_tie = [("H2", -256153.891609525), ("C2", -256153.8916095255)]
    material_difference = [("H2", -256153.891609525), ("C2", -256153.892609525)]

    assert _stable_minimum_thermal_case(near_tie) == near_tie[0]
    assert _stable_minimum_thermal_case(material_difference) == material_difference[1]


def test_payload_thermal_control_maps_unpowered_cases_to_survival_tier(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_thermal_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    thermal = store.require("system.payload_thermal_control")

    cases = thermal.values.get("thermal_cases")
    assert isinstance(cases, list)
    by_id = {str(row.get("case_id")): row for row in cases if isinstance(row, dict)}

    for unpowered_case_id in ("H2", "C2", "D2"):
        assert by_id[unpowered_case_id]["powered"] is False
        assert by_id[unpowered_case_id]["tier_applied"] == "survival"
    for powered_case_id in ("H1", "C1", "X1", "X2", "X3", "D1"):
        assert by_id[powered_case_id]["powered"] is True
        assert by_id[powered_case_id]["tier_applied"] == "science_quality"

    assert thermal.values.get("science_worst_case_hot_id") not in {"H2", "C2", "D2"}
    assert thermal.values.get("science_worst_case_cold_id") not in {"H2", "C2", "D2"}


def test_payload_thermal_heater_sufficiency_flips_with_installed_power_override(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_thermal_stack(stack_path)

    runner = PlatformRunner()
    high_store = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "payload_heater_max_w_per_element": [5.0, 5.0],
        },
    )
    low_store = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "payload_heater_max_w_per_element": [0.05, 0.05],
        },
    )

    high = high_store.require("system.payload_thermal_control").values
    low = low_store.require("system.payload_thermal_control").values

    assert high.get("heater_sufficient") is True
    assert low.get("heater_sufficient") is False
    assert float(low.get("heater_required_W") or 0.0) >= float(low.get("heater_installed_W") or 0.0)
    assert low.get("heater_installed_w") == low.get("heater_installed_W")
    assert low.get("heater_required_w") == low.get("heater_required_W")


def test_payload_thermal_sun_pointing_whatif_has_proxy_tag_and_improves_cold_side(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_thermal_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    thermal = store.require("system.payload_thermal_control")

    whatif = thermal.values.get("sun_pointing_whatif")
    assert isinstance(whatif, dict)
    assert whatif.get("basis") == "host-boundary-temperature proxy for attitude"

    nadir = whatif.get("nadir")
    sun = whatif.get("sun_pointing")
    if isinstance(nadir, dict) and isinstance(sun, dict):
        nadir_ttl = nadir.get("time_to_limit_s")
        sun_ttl = sun.get("time_to_limit_s")
        if isinstance(nadir_ttl, (int, float)) and isinstance(sun_ttl, (int, float)):
            assert sun_ttl >= nadir_ttl
        else:
            nadir_margin = nadir.get("cold_margin_K")
            sun_margin = sun.get("cold_margin_K")
            assert isinstance(nadir_margin, (int, float))
            assert isinstance(sun_margin, (int, float))
            assert sun_margin >= nadir_margin


def test_payload_thermal_control_emits_powered_safe_mode_hold_case(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_thermal_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    thermal = store.require("system.payload_thermal_control").values

    assert thermal.get("survival_thermal_basis") == "powered_safe_mode"
    assert thermal.get("survival_worst_case_id") == "X2_SAFE_HOLD"
    required_hold_s = thermal.get("required_survival_hold_s")
    assert isinstance(required_hold_s, (int, float))

    rows = thermal.get("thermal_cases")
    assert isinstance(rows, list)
    by_id = {str(row.get("case_id")): row for row in rows if isinstance(row, dict)}
    safe_hold = by_id.get("X2_SAFE_HOLD")
    assert isinstance(safe_hold, dict)
    assert safe_hold.get("powered") is True
    assert safe_hold.get("tier_applied") == "survival"
    simulated_duration_s = safe_hold.get("simulated_duration_s")
    assert isinstance(simulated_duration_s, (int, float))
    assert float(simulated_duration_s) >= float(required_hold_s)
