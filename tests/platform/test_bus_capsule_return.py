from __future__ import annotations

from process.platform.bus_capsule_return import (
    BusCapsuleReturnPhaseHandler,
    BusCapsuleSeparationHandler,
)
from process.platform.scenario_compiler import compile_legacy_scenarios
from process.platform.scenario_graph import ScenarioGraph, ScenarioGraphExecutor
from process.platform.registry import AnalysisRegistry
from process.platform.runner import PlatformRunner
from schema.scenario_model import ScenarioFeature, derive_features


def _pioneer_definition():
    compiled = compile_legacy_scenarios("MISSION.yaml")
    return next(
        item.resolved.definition
        for item in compiled
        if item.resolved.key.slug == "bus_capsule_return"
        and item.resolved.key.configuration == "pioneer"
    )


def test_bus_capsule_return_executes_dimensioned_two_body_handover() -> None:
    definition = _pioneer_definition()

    result = ScenarioGraphExecutor(
        {
            "phase": BusCapsuleReturnPhaseHandler(),
            "transition": BusCapsuleSeparationHandler(),
        }
    ).execute(ScenarioGraph.from_definition(definition))

    assert [record.status for record in result.records] == ["succeeded"] * 9
    separation = next(record for record in result.records if record.node_id == "t_separation")
    evidence = separation.analysis_records[0]
    assert evidence.values["pre_separation_mass_kg"] == 420.0
    assert evidence.values["post_separation_mass_kg"] == 420.0
    assert evidence.values["bus_mass_kg"] == 300.0
    assert evidence.values["capsule_mass_kg"] == 120.0
    assert evidence.values["conserved_quantities"] == [
        "mass_kg",
        "thermal_energy_j",
        "battery_energy_wh",
    ]


def test_bus_capsule_return_is_multibody_but_external_assets_are_not() -> None:
    definition = _pioneer_definition()

    assert ScenarioFeature.is_multibody in derive_features(definition)


def test_runner_projects_one_terminal_disposition_for_each_bus_capsule_body(tmp_path) -> None:
    stack_path = tmp_path / "empty-stack.yaml"
    stack_path.write_text("schema_version: '1.0'\nname: test\nmodules: {}\n")
    store = PlatformRunner(registry=AnalysisRegistry([]), enforce_claim_coverage=False).run(
        "MISSION.yaml",
        stack_path,
        {"scenario_slug": "bus_capsule_return", "scenario_configuration": "mira"},
    )

    assert store.require("mission.terminal_disposition.bus.p_bus_disposal").values["disposition_kind"] == "passive_decay"
    assert store.require("mission.terminal_disposition.capsule.p_capsule_recovery").values["disposition_kind"] == "controlled_recovery"
    assert store.run_metadata["scenario_graph_execution"]["terminal_dispositions"] == [
        {
            "body_id": "bus",
            "terminal_node_id": "p_bus_disposal",
            "disposition_kind": "passive_decay",
            "result_id": "mission.terminal_disposition.bus.p_bus_disposal",
            "status": "warning",
        },
        {
            "body_id": "capsule",
            "terminal_node_id": "p_capsule_recovery",
            "disposition_kind": "controlled_recovery",
            "result_id": "mission.terminal_disposition.capsule.p_capsule_recovery",
            "status": "valid",
        },
    ]
