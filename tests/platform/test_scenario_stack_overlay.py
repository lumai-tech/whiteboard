from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from process.platform.scenario_compiler import compile_legacy_scenarios
from process.platform.stack import apply_scenario_stack_overlay
from schema.analysis_contracts import AnalysisStackSpec
from schema.scenario_model import ScenarioStackOverlay


def test_overlay_removes_and_replaces_declared_base_modules() -> None:
    stack = AnalysisStackSpec(
        name="unit",
        modules={
            "mission": {
                "deorbit": "mission.deorbit_disposal.low",
                "entry": "mission.entry_trajectory.low",
            },
            "safety": {"casualty": "safety.expected_casualty_ec.low"},
        },
    )
    overlay = ScenarioStackOverlay(
        removed_module_ids=("mission.deorbit_disposal.low",),
        replaced_module_ids={"safety.expected_casualty_ec.low": "safety.expected_casualty_ec.native"},
    )

    effective = apply_scenario_stack_overlay(stack, overlay)

    assert effective.module_ids() == [
        "mission.entry_trajectory.low",
        "safety.expected_casualty_ec.native",
    ]
    assert stack.module_ids() == [
        "mission.deorbit_disposal.low",
        "mission.entry_trajectory.low",
        "safety.expected_casualty_ec.low",
    ]


def test_descriptor_analysis_selection_is_included_in_compiled_scenario_identity(
    tmp_path: Path,
) -> None:
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    original_path = tmp_path / "MISSION.yaml"
    original_path.write_text(yaml.safe_dump(raw, sort_keys=False))
    original = compile_legacy_scenarios(original_path)[0].resolved.content_hash

    definition_path = Path(raw["scenario_instances"][0]["definition_path"])
    definition = yaml.safe_load(definition_path.read_text())
    definition["wiring"]["inactive_modules"].append("mission.deorbit_disposal.low")
    definition["wiring"]["active_modules"].remove("mission.deorbit_disposal.low")
    copied_definition = tmp_path / definition_path
    copied_definition.parent.mkdir(parents=True)
    copied_definition.write_text(yaml.safe_dump(definition, sort_keys=False))
    changed_path = tmp_path / "MISSION-with-analysis-selection.yaml"
    changed_path.write_text(yaml.safe_dump(raw, sort_keys=False))
    changed = compile_legacy_scenarios(changed_path)[0].resolved.content_hash

    assert changed != original


def test_compiler_rejects_duplicate_instance_stack_overlay(tmp_path: Path) -> None:
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    raw["scenario_instances"][0]["stack_overlay"] = {
        "removed_module_ids": ["mission.deorbit_disposal.low"]
    }
    path = tmp_path / "MISSION.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))

    with pytest.raises(ValueError, match="duplicates analysis selection"):
        compile_legacy_scenarios(path)


def test_overlay_can_ignore_removed_modules_absent_from_a_test_subset() -> None:
    stack = AnalysisStackSpec(
        name="subset",
        modules={"mission": {"entry": "mission.entry_trajectory.low"}},
    )
    overlay = ScenarioStackOverlay(
        removed_module_ids=("mission.deorbit_disposal.low",),
    )

    effective = apply_scenario_stack_overlay(
        stack,
        overlay,
        allow_absent_removed=True,
    )

    assert effective.module_ids() == ["mission.entry_trajectory.low"]
