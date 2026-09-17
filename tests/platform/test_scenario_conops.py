from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.api._mission import _selected_scenario_phase_definitions
from process.platform.api.conops import build_conops_response
from process.platform.api.models import SystemPhysicalEvidenceResponse
from process.platform.result_store import ResultStore
from process.platform.scenario_compiler import CompiledLegacyScenario, compile_legacy_scenarios
from process.platform.scenario_conops import compile_scenario_conops


_SELECTABLE_SCENARIOS = compile_legacy_scenarios()


def test_every_selectable_scenario_compiles_exact_conops_topology() -> None:
    compiled_scenarios = compile_legacy_scenarios()

    assert compiled_scenarios
    for scenario in compiled_scenarios:
        definition = scenario.resolved.definition
        conops = compile_scenario_conops(definition)

        assert conops.scenario_key == definition.key
        assert [phase.phase_id for phase in conops.phases] == [
            phase.id for phase in definition.phases
        ]
        assert [phase.body_id for phase in conops.phases] == [
            phase.body_id for phase in definition.phases
        ]
        assert [phase.predecessor_ids for phase in conops.phases] == [
            phase.predecessors for phase in definition.phases
        ]
        assert [transition.transition_id for transition in conops.transitions] == [
            transition.id for transition in definition.transitions
        ]


@pytest.mark.parametrize(
    "scenario",
    _SELECTABLE_SCENARIOS,
    ids=lambda scenario: (
        f"{scenario.resolved.key.slug}-{scenario.resolved.key.configuration}"
    ),
)
def test_every_selectable_scenario_projects_exact_conops_contract_through_api(
    scenario: CompiledLegacyScenario,
    tmp_path: Path,
) -> None:
    definition = scenario.resolved.definition
    expected = compile_scenario_conops(definition)
    store = ResultStore(
        run_metadata={
            "selected_architecture": scenario.legacy_architecture,
            "selected_concept": scenario.resolved.instance.active_concept,
            "selected_scenario": definition.key.model_dump(mode="json"),
        }
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(
        create_app(result_store_path=store_path, mission_path=Path("MISSION.yaml"))
    ).get("/api/v2/conops")

    assert response.status_code == 200, response.json()
    payload = response.json()
    assert payload["evidence_authority"] == "scenario_definition"
    assert payload["legacy_adapter_id"] is None
    assert payload["selected_scenario"] == definition.key.model_dump(mode="json")
    assert [phase["phase_id"] for phase in payload["phases"]] == [
        phase.phase_id for phase in expected.phases
    ]
    for actual, expected_phase in zip(payload["phases"], expected.phases, strict=True):
        assert actual["body_id"] == expected_phase.body_id
        assert actual["phase_kind"] == expected_phase.phase_kind
        assert actual["predecessor_ids"] == list(expected_phase.predecessor_ids)
        assert actual["roles"] == expected_phase.roles.model_dump(mode="json")
        assert actual["services"] == {
            name: {"kind": binding.kind, "provider": binding.provider}
            for name, binding in (
                ("environment", expected_phase.services.environment),
                ("thermal_boundary", expected_phase.services.thermal_boundary),
                ("power", expected_phase.services.power),
                ("data", expected_phase.services.data),
            )
        }
        assert actual["source"] == "scenario.definition.phases"


def test_controlled_return_conops_preserves_roles_services_and_bodies() -> None:
    scenario = next(
        item
        for item in compile_legacy_scenarios()
        if item.resolved.definition.key.slug == "hosted_reentry"
        and item.resolved.definition.key.configuration == "controlled_land_recovery"
    )

    phases = {
        phase.phase_id: phase
        for phase in compile_scenario_conops(scenario.resolved.definition).phases
    }

    attached = phases["p_cubesat_attached"]
    entry = phases["p_cubesat_entry"]
    recovery = phases["p_cubesat_recovery"]
    assert attached.body_id == entry.body_id == recovery.body_id == "reentry_cubesat"
    assert attached.services.power.kind == "provider_supplied"
    assert attached.services.power.provider == "service_module"
    assert entry.roles.owner == "Lumai"
    assert entry.roles.operator == "Lumai"
    assert entry.roles.manoeuvre_executor == "hosted_service_provider"
    assert recovery.roles.manoeuvre_executor == "Lumai"
    assert recovery.predecessor_ids == ("p_cubesat_descent",)


def test_scenario_conops_compilation_is_deterministic() -> None:
    definition = compile_legacy_scenarios()[0].resolved.definition

    assert compile_scenario_conops(definition) == compile_scenario_conops(definition)


def test_every_scenario_trace_binding_names_exact_graph_phases() -> None:
    expected_trace_keys = {
        "payload-thermal",
        "comms-downlink",
        "entry-survivability",
    }
    for scenario in compile_legacy_scenarios():
        definition = scenario.resolved.definition
        phase_ids = {phase.id for phase in definition.phases}
        bindings = {
            binding.trace_key: set(binding.phase_ids)
            for binding in definition.conops_trace_bindings
        }

        assert set(bindings) == expected_trace_keys
        assert all(bound_ids <= phase_ids for bound_ids in bindings.values())


def test_controlled_return_api_rows_expose_compiled_descriptor_identity() -> None:
    scenario_phases = _selected_scenario_phase_definitions(
        mission_path=Path("MISSION.yaml"),
        run_metadata={
            "selected_scenario": {
                "slug": "hosted_reentry",
                "configuration": "controlled_land_recovery",
            }
        },
    )

    payload = build_conops_response(
        evidence_authority="scenario_definition",
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission={
            "mission_phases": [
                {"id": "recovery", "label": "Historical global recovery"}
            ]
        },
        mission_entry={"operational_states": []},
        system_evidence=SystemPhysicalEvidenceResponse(),
        compatibility_rows=[],
        scenario_phases=scenario_phases,
    )

    phases = {phase.phase_id: phase for phase in payload.phases}
    assert "recovery" not in phases
    assert phases["p_cubesat_entry"].body_id == "reentry_cubesat"
    assert phases["p_cubesat_entry"].phase_kind == "entry"
    assert phases["p_cubesat_entry"].predecessor_ids == ["t_separation"]
    assert phases["p_cubesat_entry"].services is not None
    assert phases["p_cubesat_entry"].services.power.kind == "primary_battery"
    assert phases["p_cubesat_entry"].services.power.provider is None
    assert phases["p_cubesat_entry"].roles is not None
    assert phases["p_cubesat_entry"].roles.model_dump() == {
        "owner": "Lumai",
        "operator": "Lumai",
        "manoeuvre_executor": "hosted_service_provider",
        "licence_holder": "Lumai",
    }
    assert phases["p_cubesat_entry"].source == "scenario.definition.phases"
