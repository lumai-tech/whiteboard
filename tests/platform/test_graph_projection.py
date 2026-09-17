from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.export import assemble_platform_canonical_export
from process.platform.graph_projection import NativeGraphExecutionRequest, project_graph_execution
from process.platform.hosted_data_only import HostedDataOnlyPhaseHandler
from process.platform.registry import AnalysisRegistry
from process.platform.result_store import ResultStore
from process.platform.runner import PlatformRunner
from process.platform.scenario_compiler import compile_legacy_scenarios
from process.platform.scenario_graph import (
    NodeExecutionRecord,
    NodeHandlerResult,
    NodeState,
    ScenarioExecutionResult,
    ScenarioGraph,
    ScenarioGraphExecutor,
    SeparationTransitionHandler,
)
from schema.analysis_contracts import (
    AnalysisDomain,
    AnalysisFidelity,
    AnalysisModuleSpec,
    AnalysisResultRecord,
    AnalysisStatus,
)
from schema.scenario_model import (
    BodyPhase,
    DataService,
    EnvironmentService,
    NativeOutputBinding,
    NativeOutputContract,
    NotApplicableClaim,
    PhaseServices,
    PowerService,
    PropagatedBody,
    RoleSet,
    ScenarioDefinition,
    ScenarioKey,
    SuccessClaim,
    SuccessModel,
    ThermalBoundaryService,
    TransitionEvent,
)

pytestmark = pytest.mark.graph_snapshot


def _synthetic_separation_graph() -> tuple[ScenarioGraph, ScenarioGraphExecutor]:
    services = PhaseServices(
        environment=EnvironmentService(kind="on_orbit_flux"),
        thermal_boundary=ThermalBoundaryService(kind="free_surface_flux"),
        power=PowerService(kind="solar_battery"),
        data=DataService(kind="nominal_downlink"),
    )
    roles = RoleSet(owner="o", operator="o", manoeuvre_executor="o", licence_holder="o")
    definition = ScenarioDefinition(
        key=ScenarioKey(slug="synthetic_separation", configuration="test"),
        bodies=(PropagatedBody(id="carrier", role="carrier"), PropagatedBody(id="capsule", role="capsule")),
        phases=(BodyPhase(id="attached", body_id="carrier", kind="attached", services=services, roles=roles),),
        transitions=(
            TransitionEvent(
                id="separate",
                kind="separation",
                participants=("carrier", "capsule"),
                predecessors=("attached",),
                parameters={
                    "conserved_quantities": ["mass_kg"],
                    "post_states": {"carrier": {"mass_kg": 8.0}, "capsule": {"mass_kg": 2.0}},
                },
            ),
        ),
        success=SuccessModel(
            claims=(
                SuccessClaim(id="handover", required_outputs=("scenario.graph.separate",)),
                SuccessClaim(id="sample_return"),
            ),
            required_claim_ids=("handover",),
            not_applicable=(
                NotApplicableClaim(
                    claim_id="sample_return",
                    reason="data-only fixture has no recovery objective",
                ),
            ),
        ),
    )

    class _AttachedHandler:
        def evaluate(self, node, predecessor_states):
            return NodeHandlerResult(states=(NodeState(body_id="carrier", node_id=node.id, values={"mass_kg": 10.0}),))

    return ScenarioGraph.from_definition(definition), ScenarioGraphExecutor(
        {"phase": _AttachedHandler(), "transition": SeparationTransitionHandler()}
    )


def test_projects_synthetic_separation_into_result_store_and_claim_coverage() -> None:
    graph, executor = _synthetic_separation_graph()
    execution = executor.execute(graph)
    store = ResultStore()
    coverage = project_graph_execution(store, graph, execution)

    assert coverage["status"] == "complete"
    assert store.get("scenario.graph.separate").values["states"][1]["body_id"] == "capsule"
    assert store.get("scenario.graph.separate").provenance["handler_provenance"] == ["transition:separation", "mass_kg"]
    assert coverage["claims"] == [
        {"claim_id": "handover", "missing_outputs": [], "status": "complete"},
        {
            "claim_id": "sample_return",
            "missing_outputs": [],
            "status": "not_applicable",
            "reason": "data-only fixture has no recovery objective",
        },
    ]


def test_graph_claim_coverage_resolves_body_scoped_native_evidence() -> None:
    graph, executor = _synthetic_separation_graph()
    definition = graph.definition.model_copy(
        update={
            "success": SuccessModel(
                claims=(
                    SuccessClaim(
                        id="entry",
                        required_outputs=("mission.entry_trajectory",),
                    ),
                ),
                required_claim_ids=("entry",),
            ),
            "native_output_contract": NativeOutputContract(
                bindings=(
                    NativeOutputBinding(
                        output_id="mission.entry_trajectory",
                        evidence_ids=("mission.entry_trajectory.carrier",),
                    ),
                )
            ),
        }
    )
    graph = ScenarioGraph.from_definition(definition)
    execution = executor.execute(graph)
    execution = ScenarioExecutionResult(
        states=execution.states,
        records=tuple(
            record
            if record.node_id != "attached"
            else NodeExecutionRecord(
                node_id=record.node_id,
                status=record.status,
                warnings=record.warnings,
                provenance=record.provenance,
                analysis_records=(
                    AnalysisResultRecord(
                        id="mission.entry_trajectory.carrier",
                        module_id="scenario.synthetic.execution",
                        status=AnalysisStatus.valid,
                    ),
                ),
            )
            for record in execution.records
        ),
    )

    coverage = project_graph_execution(ResultStore(), graph, execution)

    assert coverage["status"] == "complete"
    assert coverage["claims"] == [
        {"claim_id": "entry", "missing_outputs": [], "status": "complete"}
    ]


def test_platform_runner_executes_explicit_native_graph_only_through_typed_test_seam(tmp_path) -> None:
    class _DummyModule:
        spec = AnalysisModuleSpec(
            id="mission.native_graph_test.low",
            domain=AnalysisDomain.mission,
            discipline="test",
            fidelity=AnalysisFidelity.low,
            version="1.0",
            outputs=["mission.native_graph_test"],
            capabilities={},
        )

        def applies_to(self, context):
            return True

        def evaluate(self, context):
            return AnalysisResultRecord(
                id="mission.native_graph_test",
                module_id=self.spec.id,
                status=AnalysisStatus.valid,
                values={"ran": True},
            )

    stack_path = tmp_path / "stack.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\nname: test\nmodules:\n  mission:\n"
        "    native_graph_test: mission.native_graph_test.low\n"
    )
    graph, executor = _synthetic_separation_graph()
    store = PlatformRunner(registry=AnalysisRegistry([_DummyModule()]), enforce_claim_coverage=False).run(
        "MISSION.yaml",
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
        native_graph_execution=NativeGraphExecutionRequest(graph=graph, executor=executor),
    )

    assert store.require("mission.native_graph_test").status is AnalysisStatus.valid
    assert store.require("scenario.graph.separate").status is AnalysisStatus.valid
    assert store.run_metadata["native_graph_execution"] == {
        "mode": "typed_injected_test_seam",
        "scenario_key": {"slug": "synthetic_separation", "configuration": "test"},
        "coverage_status": "complete",
    }
    assert "execute_native_graph" in {row["step"] for row in store.run_metadata["execution_profile"]["steps"]}


def test_hosted_data_only_phase_handler_projects_native_execution_evidence() -> None:
    hosted = compile_legacy_scenarios()[0].resolved.definition
    graph = ScenarioGraph.from_definition(hosted)
    execution = ScenarioGraphExecutor({"phase": HostedDataOnlyPhaseHandler()}).execute(graph)
    store = ResultStore()
    coverage = project_graph_execution(store, graph, execution)

    assert store.require("scenario.graph.p_science").status is AnalysisStatus.valid
    evidence = store.require("scenario.hosted_data_only.p_science")
    assert evidence.values == {
        "phase_kind": "on_orbit",
        "thermal_boundary": "host_regulated",
        "power_service": "host_provided",
        "data_service": "nominal_downlink",
    }
    assert evidence.provenance == {"handler": "HostedDataOnlyPhaseHandler"}
    assert coverage["status"] == "incomplete"
    assert next(
        claim for claim in coverage["claims"] if claim["claim_id"] == "sample_return"
    ) == {
        "claim_id": "sample_return",
        "missing_outputs": [],
        "status": "not_applicable",
        "reason": (
            "Data-only mission returns telemetry only; no recovery or physical "
            "sample-return objective is declared."
        ),
    }


def test_hosted_data_only_handler_runs_through_platform_runner_test_seam(tmp_path) -> None:
    stack_path = tmp_path / "empty-stack.yaml"
    stack_path.write_text("schema_version: '1.0'\nname: test\nmodules: {}\n")
    hosted = compile_legacy_scenarios()[0].resolved.definition
    store = PlatformRunner(
        registry=AnalysisRegistry([]), enforce_claim_coverage=False
    ).run(
        "MISSION.yaml",
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
        native_graph_execution=NativeGraphExecutionRequest(
            graph=ScenarioGraph.from_definition(hosted),
            executor=ScenarioGraphExecutor({"phase": HostedDataOnlyPhaseHandler()}),
        ),
    )

    assert store.require("scenario.hosted_data_only.p_science").status is AnalysisStatus.valid
    assert store.run_metadata["native_graph_execution"] == {
        "mode": "typed_injected_test_seam",
        "scenario_key": {"slug": "hosted_reentry", "configuration": "data_only"},
        "coverage_status": "incomplete",
    }


def test_runner_selects_host_regulated_data_phase_natively_without_name_dispatch(tmp_path) -> None:
    stack_path = tmp_path / "empty-stack.yaml"
    stack_path.write_text("schema_version: '1.0'\nname: test\nmodules: {}\n")
    runner = PlatformRunner(registry=AnalysisRegistry([]), enforce_claim_coverage=False)

    hosted = runner.run("MISSION.yaml", stack_path, {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"})
    stage = runner.run(
        "MISSION.yaml",
        stack_path,
        {"scenario_slug": "upper_stage_entry_demo", "scenario_configuration": "nominal"},
    )

    assert hosted.require("scenario.hosted_data_only.p_science").status is AnalysisStatus.valid
    assert hosted.run_metadata["native_graph_execution"]["mode"] == "selected_native_scenario"
    assert hosted.require("scenario.hosted_data_only.p_science").provenance[
        "terminal_inputs_supplied"
    ] is True
    assert hosted.require("mission.terminal_disposition.primary.p_disposal").values["disposition_kind"] == "passive_decay"
    assert stage.require("scenario.upper_stage_entry_demo.p_orbit").status is AnalysisStatus.valid
    assert stage.run_metadata["native_graph_execution"]["mode"] == "selected_native_scenario"
    assert stage.require("mission.terminal_disposition.primary.p_entry").values["disposition_kind"] == "burn_dictated_reentry"


def test_synthetic_graph_result_store_replays_through_api_and_export(tmp_path) -> None:
    services = PhaseServices(
        environment=EnvironmentService(kind="on_orbit_flux"),
        thermal_boundary=ThermalBoundaryService(kind="free_surface_flux"),
        power=PowerService(kind="solar_battery"),
        data=DataService(kind="nominal_downlink"),
    )
    roles = RoleSet(owner="o", operator="o", manoeuvre_executor="o", licence_holder="o")
    definition = ScenarioDefinition(
        key=ScenarioKey(slug="synthetic_separation", configuration="test"),
        bodies=(PropagatedBody(id="carrier", role="carrier"), PropagatedBody(id="capsule", role="capsule")),
        phases=(BodyPhase(id="attached", body_id="carrier", kind="attached", services=services, roles=roles),),
        transitions=(
            TransitionEvent(
                id="separate", kind="separation", participants=("carrier", "capsule"), predecessors=("attached",)
            ),
        ),
        success=SuccessModel(
            claims=(SuccessClaim(id="handover", required_outputs=("scenario.graph.separate",)),),
            required_claim_ids=("handover",),
        ),
    )
    graph = ScenarioGraph.from_definition(definition)
    execution = ScenarioExecutionResult(
        states={
            ("carrier", "attached"): NodeState(body_id="carrier", node_id="attached"),
            ("carrier", "separate"): NodeState(body_id="carrier", node_id="separate"),
            ("capsule", "separate"): NodeState(body_id="capsule", node_id="separate"),
        },
        records=(
            NodeExecutionRecord(node_id="attached", status="succeeded"),
            NodeExecutionRecord(node_id="separate", status="succeeded", provenance=("transition:separation",)),
        ),
    )
    store = ResultStore(
        run_metadata={
            "selected_scenario": {
                "slug": "synthetic_separation",
                "configuration": "test",
            }
        }
    )
    project_graph_execution(store, graph, execution)
    path = tmp_path / "store.json"
    store.write_json(path)

    response = TestClient(create_app(result_store_path=path)).get("/api/v2/results")
    exported = assemble_platform_canonical_export(store)

    assert response.status_code == 200
    assert [record["id"] for record in response.json()["results"]] == [
        "scenario.graph.attached",
        "scenario.graph.separate",
    ]
    assert exported["schema_version"] == "4.0"
    assert exported["trusted_picture"]["physics_feasible"] is True
    assert {
        "coverage": store.run_metadata["scenario_graph_execution"],
        "api": [
            {
                "id": record["id"],
                "status": record["status"],
                "dependencies": record["dependencies"],
                "provenance": record["provenance"],
            }
            for record in response.json()["results"]
        ],
        "export": {
            "schema_version": exported["schema_version"],
            "physics_feasible": exported["trusted_picture"]["physics_feasible"],
            "blockers": exported["blockers"],
        },
    } == {
        "coverage": {
            "schema_version": "1.0",
            "nodes": [
                {"node_id": "attached", "result_id": "scenario.graph.attached", "status": "valid"},
                {"node_id": "separate", "result_id": "scenario.graph.separate", "status": "valid"},
                ],
                "claims": [{"claim_id": "handover", "missing_outputs": [], "status": "complete"}],
                "terminal_dispositions": [],
                "status": "complete",
        },
        "api": [
            {
                "id": "scenario.graph.attached",
                "status": "valid",
                "dependencies": [],
                "provenance": {"predecessors": [], "handler_provenance": []},
            },
            {
                "id": "scenario.graph.separate",
                "status": "valid",
                "dependencies": ["scenario.graph.attached"],
                "provenance": {"predecessors": ["attached"], "handler_provenance": ["transition:separation"]},
            },
        ],
        "export": {"schema_version": "4.0", "physics_feasible": True, "blockers": []},
    }


def test_failed_graph_node_and_blocked_descendant_project_as_export_blockers() -> None:
    services = PhaseServices(
        environment=EnvironmentService(kind="on_orbit_flux"),
        thermal_boundary=ThermalBoundaryService(kind="free_surface_flux"),
        power=PowerService(kind="solar_battery"),
        data=DataService(kind="nominal_downlink"),
    )
    roles = RoleSet(owner="o", operator="o", manoeuvre_executor="o", licence_holder="o")
    definition = ScenarioDefinition(
        key=ScenarioKey(slug="synthetic_failure", configuration="test"),
        bodies=(PropagatedBody(id="vehicle", role="vehicle"),),
        phases=(
            BodyPhase(id="failed", body_id="vehicle", kind="on_orbit", services=services, roles=roles),
            BodyPhase(
                id="blocked", body_id="vehicle", kind="entry", predecessors=("failed",), services=services, roles=roles
            ),
        ),
        success=SuccessModel(
            claims=(SuccessClaim(id="execution", required_outputs=("scenario.graph.blocked",)),),
            required_claim_ids=("execution",),
        ),
    )
    graph = ScenarioGraph.from_definition(definition)
    execution = ScenarioExecutionResult(
        states={},
        records=(
            NodeExecutionRecord(node_id="failed", status="failed", warnings=("solver failure",)),
            NodeExecutionRecord(
                node_id="blocked",
                status="blocked",
                warnings=("blocked by predecessors: failed",),
                provenance=("failed",),
            ),
        ),
    )
    store = ResultStore(
        run_metadata={
            "selected_scenario": {
                "slug": "synthetic_failure",
                "configuration": "test",
            }
        }
    )
    coverage = project_graph_execution(store, graph, execution)
    exported = assemble_platform_canonical_export(store)

    assert coverage["status"] == "complete"
    assert store.get("scenario.graph.failed").status.value == "failed"
    assert store.get("scenario.graph.blocked").status.value == "blocked"
    assert store.get("scenario.graph.blocked").provenance["handler_provenance"] == ["failed"]
    assert [blocker["driver"] for blocker in exported["blockers"]] == [
        "scenario.graph.failed",
        "scenario.graph.blocked",
    ]
