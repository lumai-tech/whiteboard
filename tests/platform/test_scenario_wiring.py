from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from process.platform.modules import default_modules
from process.platform.modules.domain_modules import _recovery_target_lat_deg
from process.platform.registry import AnalysisRegistry
from process.platform.runner import PlatformRunner
from process.platform.scenario_compiler import compile_legacy_scenarios
from process.platform.stack import apply_scenario_stack_overlay, load_stack
from process.platform.wiring import validate_execution_wiring
from schema.scenario_model import TerminalDispositionKind, TerminalDispositionProfile


def test_checked_in_scenarios_have_validated_wiring_manifests() -> None:
    stack = load_stack("data/analysis_stacks/default.yaml")

    for scenario in compile_legacy_scenarios():
        definition = scenario.resolved.definition
        assert definition.wiring is not None
        validate_execution_wiring(
            definition,
            apply_scenario_stack_overlay(stack, scenario.analysis_overlay),
        )
        assert {
            item.body_id: item.kind
            for item in definition.wiring.body_dispositions
        } == {
            item.body_id: item.kind
            for item in definition.terminal_dispositions
        }


def test_wiring_manifest_fails_when_effective_module_ownership_changes() -> None:
    stack = load_stack("data/analysis_stacks/default.yaml")
    definition = compile_legacy_scenarios()[0].resolved.definition
    assert definition.wiring is not None
    invalid_definition = definition.model_copy(
        update={
            "wiring": definition.wiring.model_copy(
                update={"active_modules": definition.wiring.active_modules[1:]}
            )
        }
    )

    with pytest.raises(ValueError, match="active_modules does not match"):
        validate_execution_wiring(invalid_definition, stack)


def test_non_recovery_wiring_explicitly_prohibits_recovery_zone_input() -> None:
    for scenario in compile_legacy_scenarios():
        definition = scenario.resolved.definition
        assert definition.wiring is not None
        non_recovery_bodies = {
            profile.body_id
            for profile in definition.terminal_dispositions
            if profile.kind.value != "controlled_recovery"
        }
        assert {
            binding.body_id for binding in definition.wiring.forbidden_bindings
        } == non_recovery_bodies
        assert all(
            binding.prohibited_input_ref == "recovery_zone.centre_lat_deg"
            for binding in definition.wiring.forbidden_bindings
        )


def test_shared_physics_never_reads_a_recovery_zone_for_non_recovery_bodies() -> None:
    controlled = TerminalDispositionProfile(
        body_id="capsule",
        terminal_node_id="p_recovery",
        kind=TerminalDispositionKind.controlled_recovery,
        recovery_zone_ref="mission.recovery_zone",
    )
    passive = TerminalDispositionProfile(
        body_id="bus",
        terminal_node_id="p_disposal",
        kind=TerminalDispositionKind.passive_decay,
    )
    context = SimpleNamespace(
        mission=SimpleNamespace(
            recovery_zone=SimpleNamespace(centre_lat_deg=36.35),
        ),
    )

    context.terminal_dispositions = (passive,)
    assert _recovery_target_lat_deg(context) is None

    context.terminal_dispositions = (passive, controlled)
    assert _recovery_target_lat_deg(context) is None

    context.terminal_dispositions = (controlled,)
    assert _recovery_target_lat_deg(context) == 36.35


def test_passive_disposal_records_an_untargeted_coordinate_reference(tmp_path: Path) -> None:
    selected_module_ids = {
        "mission.deorbit_disposal.low",
        "safety.reentry_dispersion.low",
    }
    modules = [
        module for module in default_modules() if module.spec.id in selected_module_ids
    ]
    stack_path = tmp_path / "passive-disposal-stack.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\n"
        "name: passive-disposal-regression\n"
        "modules:\n"
        "  mission:\n"
        "    deorbit_disposal: mission.deorbit_disposal.low\n"
        "  safety:\n"
        "    reentry_dispersion: safety.reentry_dispersion.low\n"
    )

    store = PlatformRunner(
        registry=AnalysisRegistry(modules), enforce_claim_coverage=False
    ).run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "dispersion_samples": 20,
        },
    )

    deorbit = store.require("mission.deorbit_disposal")
    dispersion = store.require("safety.reentry_dispersion")
    assert deorbit.values["recovery_target_lat_deg"] is None
    assert deorbit.values["terminal_geometry"] == "non_localised"
    assert dispersion.values["ground_track_coordinate_reference_lat_deg"] == 0.0
    assert dispersion.values["ground_track_reference_kind"] == "untargeted_equatorial_coordinate"
    assert dispersion.provenance["ground_track_reference_lat_deg"] is None
    assert dispersion.provenance["ground_track_coordinate_reference_lat_deg"] == 0.0
