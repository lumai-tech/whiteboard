"""P3.1 deterministic scheduling checks for typed scenario declarations."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from process.platform.scenario_graph import (
    NodeHandlerResult,
    NodeState,
    LegacySegmentWalkerAdapter,
    SeparationTransitionHandler,
    ScenarioGraph,
    ScenarioGraphExecutor,
    ScheduledScenarioNode,
)
from schema.scenario_model import (
    BodyPhase,
    DataService,
    EnvironmentService,
    ExternalAsset,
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


def _services() -> PhaseServices:
    return PhaseServices(
        environment=EnvironmentService(kind="on_orbit_flux"),
        thermal_boundary=ThermalBoundaryService(kind="free_surface_flux"),
        power=PowerService(kind="solar_battery"),
        data=DataService(kind="nominal_downlink"),
    )


def _roles() -> RoleSet:
    return RoleSet(
        owner="operator",
        operator="operator",
        manoeuvre_executor="operator",
        licence_holder="operator",
    )


def _definition(
    *,
    phases: list[BodyPhase],
    transitions: list[TransitionEvent] | None = None,
    bodies: tuple[PropagatedBody, ...] | None = None,
) -> ScenarioDefinition:
    return ScenarioDefinition(
        key=ScenarioKey(slug="graph_test", configuration="nominal"),
        bodies=bodies
        or (
            PropagatedBody(id="vehicle", role="vehicle"),
            PropagatedBody(id="capsule", role="return_object"),
        ),
        phases=tuple(phases),
        transitions=tuple(transitions or ()),
        success=SuccessModel(
            claims=(SuccessClaim(id="executed", required_outputs=("mission.entry_trajectory",)),),
            required_claim_ids=("executed",),
        ),
    )


def test_scheduler_uses_predecessors_then_declaration_order() -> None:
    definition = _definition(
        phases=[
            BodyPhase(id="later_name", body_id="vehicle", kind="on_orbit", services=_services(), roles=_roles()),
            BodyPhase(id="earlier_name", body_id="vehicle", kind="on_orbit", services=_services(), roles=_roles()),
            BodyPhase(
                id="entry",
                body_id="capsule",
                kind="entry",
                predecessors=("release",),
                services=_services(),
                roles=_roles(),
            ),
        ],
        transitions=[
            TransitionEvent(
                id="release",
                kind="release",
                participants=("vehicle", "capsule"),
                predecessors=("earlier_name",),
            )
        ],
    )

    graph = ScenarioGraph.from_definition(definition)

    assert [node.id for node in graph.topological_order()] == [
        "later_name",
        "earlier_name",
        "release",
        "entry",
    ]


def test_scheduler_is_stable_for_independent_branches() -> None:
    definition = _definition(
        phases=[
            BodyPhase(id="branch_b", body_id="vehicle", kind="on_orbit", services=_services(), roles=_roles()),
            BodyPhase(id="branch_a", body_id="capsule", kind="on_orbit", services=_services(), roles=_roles()),
        ]
    )

    graph = ScenarioGraph.from_definition(definition)

    assert [node.id for node in graph.topological_order()] == ["branch_b", "branch_a"]
    assert graph.topological_order() == graph.topological_order()


def test_definition_rejects_a_phase_over_an_external_asset() -> None:
    with pytest.raises(ValidationError, match="cannot propagate external bodies"):
        ScenarioDefinition(
            key=ScenarioKey(slug="graph_test", configuration="external"),
            bodies=(ExternalAsset(id="host", role="carrier"),),
            phases=(
                BodyPhase(
                    id="invalid",
                    body_id="host",
                    kind="attached",
                    services=_services(),
                    roles=_roles(),
                ),
            ),
            success=SuccessModel(
                claims=(SuccessClaim(id="executed", required_outputs=("mission.entry_trajectory",)),),
                required_claim_ids=("executed",),
            ),
        )


def test_legacy_adapter_accepts_a_linear_single_body_chain_and_delegates() -> None:
    definition = _definition(
        phases=[
            BodyPhase(id="orbit", body_id="vehicle", kind="on_orbit", services=_services(), roles=_roles()),
            BodyPhase(
                id="entry",
                body_id="vehicle",
                kind="entry",
                predecessors=("orbit",),
                services=_services(),
                roles=_roles(),
            ),
        ],
        bodies=(PropagatedBody(id="vehicle", role="vehicle"),),
    )

    adapter = LegacySegmentWalkerAdapter.from_definition(definition)

    assert adapter.projection.body_id == "vehicle"
    assert adapter.projection.phase_ids == ("orbit", "entry")
    assert adapter.execute(lambda: "legacy-result") == "legacy-result"


def test_legacy_adapter_rejects_lossy_graph_shapes() -> None:
    multibody = ScenarioDefinition(
        key=ScenarioKey(slug="graph_test", configuration="multibody"),
        bodies=(
            PropagatedBody(id="vehicle", role="vehicle"),
            PropagatedBody(id="capsule", role="capsule"),
        ),
        phases=(BodyPhase(id="orbit", body_id="vehicle", kind="on_orbit", services=_services(), roles=_roles()),),
        success=SuccessModel(
            claims=(SuccessClaim(id="executed", required_outputs=("mission.entry_trajectory",)),),
            required_claim_ids=("executed",),
        ),
    )
    transition = _definition(
        phases=[BodyPhase(id="orbit", body_id="vehicle", kind="on_orbit", services=_services(), roles=_roles())],
        transitions=[
            TransitionEvent(
                id="release",
                kind="release",
                participants=("vehicle", "capsule"),
                predecessors=("orbit",),
            )
        ],
    )

    with pytest.raises(ValueError, match="exactly one propagated body"):
        LegacySegmentWalkerAdapter.from_definition(multibody)
    with pytest.raises(ValueError, match="cannot project transitions"):
        LegacySegmentWalkerAdapter.from_definition(transition)


class _Handler:
    def __init__(self, result_by_node: dict[str, NodeHandlerResult | Exception]) -> None:
        self.result_by_node = result_by_node
        self.calls: list[tuple[str, tuple[tuple[str, str], ...]]] = []

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: object,
    ) -> NodeHandlerResult:
        states = predecessor_states  # type: ignore[assignment]
        self.calls.append((node.id, tuple(states)))
        result = self.result_by_node[node.id]
        if isinstance(result, Exception):
            raise result
        return result


def test_executor_commits_atomically_blocks_descendants_and_runs_independent_nodes() -> None:
    definition = _definition(
        phases=[
            BodyPhase(id="root", body_id="vehicle", kind="on_orbit", services=_services(), roles=_roles()),
            BodyPhase(
                id="blocked_child",
                body_id="vehicle",
                kind="on_orbit",
                predecessors=("root",),
                services=_services(),
                roles=_roles(),
            ),
            BodyPhase(id="independent", body_id="capsule", kind="on_orbit", services=_services(), roles=_roles()),
        ]
    )
    phase_handler = _Handler(
        {
            "root": NodeHandlerResult(
                states=(NodeState(body_id="capsule", node_id="root"),),
            ),
            "independent": NodeHandlerResult(
                states=(NodeState(body_id="capsule", node_id="independent"),),
            ),
        }
    )

    result = ScenarioGraphExecutor({"phase": phase_handler}).execute(
        ScenarioGraph.from_definition(definition)
    )

    assert [(record.node_id, record.status) for record in result.records] == [
        ("root", "failed"),
        ("independent", "succeeded"),
        ("blocked_child", "blocked"),
    ]
    assert set(result.states) == {("capsule", "independent")}
    assert phase_handler.calls == [("root", ()), ("independent", ())]


def test_transition_handler_receives_predecessor_state_and_commits_each_participant() -> None:
    definition = _definition(
        phases=[
            BodyPhase(id="attached", body_id="vehicle", kind="attached", services=_services(), roles=_roles()),
        ],
        transitions=[
            TransitionEvent(
                id="release",
                kind="release",
                participants=("vehicle", "capsule"),
                predecessors=("attached",),
            )
        ],
    )
    phase_handler = _Handler(
        {"attached": NodeHandlerResult(states=(NodeState(body_id="vehicle", node_id="attached"),))}
    )
    transition_handler = _Handler(
        {
            "release": NodeHandlerResult(
                states=(
                    NodeState(body_id="vehicle", node_id="release"),
                    NodeState(body_id="capsule", node_id="release"),
                ),
                provenance=("mass-transfer-v1",),
            )
        }
    )

    result = ScenarioGraphExecutor(
        {"phase": phase_handler, "transition": transition_handler}
    ).execute(ScenarioGraph.from_definition(definition))

    assert [record.status for record in result.records] == ["succeeded", "succeeded"]
    assert transition_handler.calls == [("release", (("vehicle", "attached"),))]
    assert result.records[-1].provenance == ("mass-transfer-v1",)


def test_separation_handler_transfers_all_participants_and_conserves_declared_state() -> None:
    definition = _definition(
        phases=[
            BodyPhase(id="attached", body_id="vehicle", kind="attached", services=_services(), roles=_roles()),
        ],
        transitions=[
            TransitionEvent(
                id="separate",
                kind="separation",
                participants=("vehicle", "capsule"),
                predecessors=("attached",),
                parameters={
                    "conserved_quantities": [
                        "mass_kg",
                        "energy_wh",
                        "power_w",
                        "navigation_covariance_trace",
                    ],
                    "post_states": {
                        "vehicle": {
                            "mass_kg": 8.0,
                            "energy_wh": 60.0,
                            "power_w": 15.0,
                            "navigation_covariance_trace": 3.0,
                        },
                        "capsule": {
                            "mass_kg": 2.0,
                            "energy_wh": 40.0,
                            "power_w": 5.0,
                            "navigation_covariance_trace": 1.0,
                        },
                    },
                },
            )
        ],
    )
    phase_handler = _Handler(
        {
            "attached": NodeHandlerResult(
                states=(
                    NodeState(
                        body_id="vehicle",
                        node_id="attached",
                        values={
                            "mass_kg": 10.0,
                            "energy_wh": 100.0,
                            "power_w": 20.0,
                            "navigation_covariance_trace": 4.0,
                        },
                    ),
                )
            )
        }
    )

    result = ScenarioGraphExecutor(
        {"phase": phase_handler, "transition": SeparationTransitionHandler()}
    ).execute(ScenarioGraph.from_definition(definition))

    assert [record.status for record in result.records] == ["succeeded", "succeeded"]
    assert set(result.states) == {
        ("vehicle", "attached"),
        ("vehicle", "separate"),
        ("capsule", "separate"),
    }


def test_separation_handler_rejects_nonconservation_without_committing_transition_state() -> None:
    definition = _definition(
        phases=[
            BodyPhase(id="attached", body_id="vehicle", kind="attached", services=_services(), roles=_roles()),
        ],
        transitions=[
            TransitionEvent(
                id="separate",
                kind="separation",
                participants=("vehicle", "capsule"),
                predecessors=("attached",),
                parameters={
                    "conserved_quantities": ["mass_kg"],
                    "post_states": {
                        "vehicle": {"mass_kg": 8.0},
                        "capsule": {"mass_kg": 1.0},
                    },
                },
            )
        ],
    )
    phase_handler = _Handler(
        {"attached": NodeHandlerResult(states=(NodeState(body_id="vehicle", node_id="attached", values={"mass_kg": 10.0}),))}
    )

    result = ScenarioGraphExecutor(
        {"phase": phase_handler, "transition": SeparationTransitionHandler()}
    ).execute(ScenarioGraph.from_definition(definition))

    assert [record.status for record in result.records] == ["succeeded", "failed"]
    assert set(result.states) == {("vehicle", "attached")}
    assert "does not conserve 'mass_kg'" in result.records[-1].warnings[0]
