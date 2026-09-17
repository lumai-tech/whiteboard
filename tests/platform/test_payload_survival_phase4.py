from __future__ import annotations

from pathlib import Path

import pytest

from process.platform.runner import PlatformRunner


def _write_payload_thermal_stack(path: Path) -> None:
    path.write_text(
        "schema_version: '1.0'\n"
        "name: payload-phase4-stack\n"
        "modules:\n"
        "  system:\n"
        "    payload_thermal_control: system.payload_thermal_control.low\n"
    )


def test_payload_thermal_control_selected_envelope_override_changes_limits(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_payload_thermal_stack(stack_path)

    runner = PlatformRunner()
    strict_store = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only", "selected_requirement_envelope": "strict_37±1"},
    )
    relaxed_store = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only", "selected_requirement_envelope": "relaxed_survival_72h"},
    )

    strict = strict_store.require("system.payload_thermal_control").values
    relaxed = relaxed_store.require("system.payload_thermal_control").values

    assert strict.get("envelope_name") == "strict_37±1"
    assert relaxed.get("envelope_name") == "relaxed_survival_72h"

    assert float(strict.get("science_cold_limit_K") or 0.0) == pytest.approx(309.15, abs=1e-9)
    assert float(strict.get("science_hot_limit_K") or 0.0) == pytest.approx(311.15, abs=1e-9)
    assert float(relaxed.get("science_cold_limit_K") or 0.0) == pytest.approx(308.15, abs=1e-9)
    assert float(relaxed.get("science_hot_limit_K") or 0.0) == pytest.approx(312.15, abs=1e-9)

    assert float(strict.get("survival_hot_limit_K") or 0.0) == pytest.approx(313.15, abs=1e-9)
    assert float(relaxed.get("survival_hot_limit_K") or 0.0) == pytest.approx(318.15, abs=1e-9)
    assert float(relaxed.get("survival_hot_limit_K") or 0.0) > float(strict.get("survival_hot_limit_K") or 0.0)
