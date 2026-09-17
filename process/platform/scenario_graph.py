"""Deterministic graph scheduling for typed scenario declarations.

The graph kernel is deliberately independent of the legacy segment walker.  P3.1
only turns a validated ``ScenarioDefinition`` into a stable node order; P3.2 adds
state and handlers, and P3.3 adapts linear graphs to the existing runtime.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import math
from types import MappingProxyType
from typing import Any, Callable, Literal, Protocol, TypeVar

from schema.scenario_model import (
    BodyPhase,
    ExternalAsset,
    PropagatedBody,
    ResolvedScenario,
    ScenarioDefinition,
    ScenarioKey,
    TransitionEvent,
)


ScenarioNode = BodyPhase | TransitionEvent
StateKey = tuple[str, str]
_ResultT = TypeVar("_ResultT")


@dataclass(frozen=True)
class ScheduledScenarioNode:
    """One graph node and the stable tie-break data used by the scheduler."""

    id: str
    kind: Literal["phase", "transition"]
    predecessors: tuple[str, ...]
    declaration_index: int
    node: ScenarioNode


@dataclass(frozen=True)
class ScenarioGraph:
    """Validated scenario nodes with a deterministic topological scheduler."""

    definition: ScenarioDefinition
    nodes: tuple[ScheduledScenarioNode, ...]

    @classmethod
    def from_definition(cls, definition: ScenarioDefinition) -> ScenarioGraph:
        """Build a graph after enforcing propagation ownership at the execution seam."""
        external_body_ids = {
            body.id for body in definition.bodies if isinstance(body, ExternalAsset)
        }
        propagated_external_bodies = {
            phase.body_id for phase in definition.phases
        } & external_body_ids
        if propagated_external_bodies:
            raise ValueError(
                "scenario graph cannot schedule phases for external bodies: "
                f"{sorted(propagated_external_bodies)}"
            )

        nodes: list[ScheduledScenarioNode] = []
        for index, phase in enumerate(definition.phases):
            nodes.append(
                ScheduledScenarioNode(
                    id=phase.id,
                    kind="phase",
                    predecessors=phase.predecessors,
                    declaration_index=index,
                    node=phase,
                )
            )
        phase_count = len(nodes)
        for index, transition in enumerate(definition.transitions, start=phase_count):
            nodes.append(
                ScheduledScenarioNode(
                    id=transition.id,
                    kind="transition",
                    predecessors=transition.predecessors,
                    declaration_index=index,
                    node=transition,
                )
            )
        return cls(definition=definition, nodes=tuple(nodes))

    def topological_order(self) -> tuple[ScheduledScenarioNode, ...]:
        """Return the stable order: ready nodes by declaration position, then ID.

        ``ScenarioDefinition`` has separate phase and transition declarations, so
        declaration position is phases first then transitions.  The node ID is kept
        as an explicit secondary key for future externally assembled declarations.
        """
        pending = {node.id: node for node in self.nodes}
        completed: set[str] = set()
        ordered: list[ScheduledScenarioNode] = []

        while pending:
            ready = [
                node
                for node in pending.values()
                if set(node.predecessors).issubset(completed)
            ]
            if not ready:
                unresolved = {
                    node.id: node.predecessors
                    for node in sorted(pending.values(), key=lambda item: item.id)
                }
                raise ValueError(f"scenario graph has no schedulable node: {unresolved}")
            for node in sorted(ready, key=lambda item: (item.declaration_index, item.id)):
                ordered.append(node)
                completed.add(node.id)
                del pending[node.id]
        return tuple(ordered)


@dataclass(frozen=True)
class LegacyLinearProjection:
    """The only scenario shape that can be delegated to the legacy walker."""

    key: ScenarioKey
    body_id: str
    phase_ids: tuple[str, ...]


@dataclass(frozen=True)
class LegacySegmentWalkerAdapter:
    """Strict bridge from one linear typed body to the existing segment walker.

    The adapter owns no mission conversion and never guesses how a graph should map
    to legacy segments. P3 can safely use it for today's one-node parity anchors;
    P4 multibody or transition scenarios must use native graph handlers instead.
    """

    projection: LegacyLinearProjection

    @classmethod
    def from_resolved(cls, scenario: ResolvedScenario) -> LegacySegmentWalkerAdapter:
        return cls.from_definition(scenario.definition)

    @classmethod
    def from_definition(cls, definition: ScenarioDefinition) -> LegacySegmentWalkerAdapter:
        if definition.transitions:
            raise ValueError("legacy segment walker adapter cannot project transitions")
        propagated_bodies = [
            body for body in definition.bodies if isinstance(body, PropagatedBody)
        ]
        if len(propagated_bodies) != 1:
            raise ValueError("legacy segment walker adapter requires exactly one propagated body")
        graph = ScenarioGraph.from_definition(definition)
        ordered = graph.topological_order()
        if len(ordered) != len(definition.phases):
            raise ValueError("legacy segment walker adapter cannot project non-phase nodes")
        body_id = propagated_bodies[0].id
        expected_predecessors: tuple[str, ...] = ()
        phase_ids: list[str] = []
        for node in ordered:
            phase = node.node
            if not isinstance(phase, BodyPhase) or phase.body_id != body_id:
                raise ValueError("legacy segment walker adapter requires one-body phase ownership")
            if phase.predecessors != expected_predecessors:
                raise ValueError("legacy segment walker adapter requires one linear phase chain")
            phase_ids.append(phase.id)
            expected_predecessors = (phase.id,)
        return cls(
            projection=LegacyLinearProjection(
                key=definition.key,
                body_id=body_id,
                phase_ids=tuple(phase_ids),
            )
        )

    def execute(self, legacy_walker: Callable[[], _ResultT]) -> _ResultT:
        """Run the existing walker only after lossless-projection validation."""
        return legacy_walker()


@dataclass(frozen=True)
class NodeState:
    """Immutable state emitted by one node for one propagated body."""

    body_id: str
    node_id: str
    values: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))


@dataclass(frozen=True)
class NodeHandlerResult:
    """The complete, not-yet-committed result of one node handler."""

    states: tuple[NodeState, ...]
    analysis_records: tuple[object, ...] = ()
    warnings: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()


class ScenarioNodeHandler(Protocol):
    """Typed execution seam for a phase or transition handler."""

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[StateKey, NodeState],
    ) -> NodeHandlerResult: ...


@dataclass(frozen=True)
class NodeExecutionRecord:
    """Terminal execution accounting for one scheduled scenario node."""

    node_id: str
    status: Literal["succeeded", "failed", "blocked"]
    warnings: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    analysis_records: tuple[object, ...] = ()


@dataclass(frozen=True)
class ScenarioExecutionResult:
    """Committed graph state and terminal accounting in scheduler order."""

    states: Mapping[StateKey, NodeState]
    records: tuple[NodeExecutionRecord, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "states", MappingProxyType(dict(self.states)))


class ScenarioGraphExecutor:
    """Execute a graph atomically per node without global mutable mission state."""

    def __init__(self, handlers: Mapping[Literal["phase", "transition"], ScenarioNodeHandler]) -> None:
        self._handlers = MappingProxyType(dict(handlers))

    def execute(self, graph: ScenarioGraph) -> ScenarioExecutionResult:
        states: dict[StateKey, NodeState] = {}
        records: list[NodeExecutionRecord] = []
        statuses: dict[str, Literal["succeeded", "failed", "blocked"]] = {}

        for node in graph.topological_order():
            failed_predecessors = [
                predecessor
                for predecessor in node.predecessors
                if statuses.get(predecessor) != "succeeded"
            ]
            if failed_predecessors:
                statuses[node.id] = "blocked"
                records.append(
                    NodeExecutionRecord(
                        node_id=node.id,
                        status="blocked",
                        warnings=(
                            "blocked by predecessors: " + ", ".join(failed_predecessors),
                        ),
                        provenance=tuple(failed_predecessors),
                    )
                )
                continue

            handler = self._handlers.get(node.kind)
            if handler is None:
                statuses[node.id] = "failed"
                records.append(
                    NodeExecutionRecord(
                        node_id=node.id,
                        status="failed",
                        warnings=(f"no {node.kind} handler is registered",),
                    )
                )
                continue

            predecessor_states = {
                key: state for key, state in states.items() if key[1] in node.predecessors
            }
            try:
                result = handler.evaluate(node, MappingProxyType(predecessor_states))
                self._validate_handler_result(node, result)
            except Exception as exc:  # noqa: BLE001 - records are the graph failure boundary
                statuses[node.id] = "failed"
                records.append(
                    NodeExecutionRecord(
                        node_id=node.id,
                        status="failed",
                        warnings=(f"{type(exc).__name__}: {exc}",),
                    )
                )
                continue

            for state in result.states:
                states[(state.body_id, state.node_id)] = state
            statuses[node.id] = "succeeded"
            records.append(
                NodeExecutionRecord(
                    node_id=node.id,
                    status="succeeded",
                    warnings=result.warnings,
                    provenance=result.provenance,
                    analysis_records=result.analysis_records,
                )
            )

        return ScenarioExecutionResult(states=states, records=tuple(records))

    @staticmethod
    def _validate_handler_result(
        node: ScheduledScenarioNode,
        result: NodeHandlerResult,
    ) -> None:
        if not isinstance(result, NodeHandlerResult):
            raise TypeError("scenario node handlers must return NodeHandlerResult")
        state_keys = [(state.body_id, state.node_id) for state in result.states]
        if len(state_keys) != len(set(state_keys)):
            raise ValueError(f"node {node.id!r} emitted duplicate body state")
        if any(state.node_id != node.id for state in result.states):
            raise ValueError(f"node {node.id!r} emitted state for another node")
        if node.kind == "phase":
            phase = node.node
            assert isinstance(phase, BodyPhase)
            if len(result.states) != 1 or result.states[0].body_id != phase.body_id:
                raise ValueError(
                    f"phase {node.id!r} must emit exactly one state for body {phase.body_id!r}"
                )
            return
        transition = node.node
        assert isinstance(transition, TransitionEvent)
        emitted_bodies = {state.body_id for state in result.states}
        if emitted_bodies != set(transition.participants):
            raise ValueError(
                f"transition {node.id!r} must emit one state for each participant"
            )


class SeparationTransitionHandler:
    """Apply an explicit separation handover and check its scalar conservation law.

    A separation declaration supplies two small, reviewable parameters:
    ``post_states`` maps each participant ID to its post-transfer state values;
    ``conserved_quantities`` lists scalar quantities whose predecessor total must
    equal the participant total.  The handler does not infer a mass split or hide a
    covariance transform: a P4 scenario must state either value explicitly.
    """

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[StateKey, NodeState],
    ) -> NodeHandlerResult:
        transition = node.node
        if not isinstance(transition, TransitionEvent) or transition.kind != "separation":
            raise ValueError("SeparationTransitionHandler only handles separation transitions")
        post_states = _state_mapping(transition.parameters.get("post_states"), "post_states")
        expected_bodies = set(transition.participants)
        if set(post_states) != expected_bodies:
            raise ValueError(
                "separation post_states must name exactly the transition participants"
            )
        quantities = _quantity_names(transition.parameters.get("conserved_quantities", ()))
        continuity_quantities = _optional_quantity_names(
            transition.parameters.get("continuity_quantities", ())
        )
        emitted = tuple(
            NodeState(body_id=body_id, node_id=node.id, values=values)
            for body_id in transition.participants
            for values in (post_states[body_id],)
        )
        provided_states = _provided_predecessor_states(
            transition.parameters.get("provided_predecessor_states"), node_id=node.id
        )
        _assert_scalar_conservation(
            (*predecessor_states.values(), *provided_states), emitted, quantities=quantities
        )
        _assert_participant_continuity(
            predecessor_states, emitted, quantities=continuity_quantities
        )
        return NodeHandlerResult(
            states=emitted,
            provenance=(
                "transition:separation",
                *quantities,
                *(f"continuity:{quantity}" for quantity in continuity_quantities),
            ),
        )


def _state_mapping(value: object, parameter_name: str) -> dict[str, Mapping[str, object]]:
    if not isinstance(value, Mapping) or not value:
        raise ValueError(f"separation {parameter_name} must be a non-empty mapping")
    resolved: dict[str, Mapping[str, object]] = {}
    for body_id, state in value.items():
        if not isinstance(body_id, str) or not isinstance(state, Mapping):
            raise ValueError(f"separation {parameter_name} must map body IDs to state mappings")
        resolved[body_id] = state
    return resolved


def _provided_predecessor_states(value: object, *, node_id: str) -> tuple[NodeState, ...]:
    """Materialise declared external interface state for transition conservation."""
    if value is None:
        return ()
    states = _state_mapping(value, "provided_predecessor_states")
    return tuple(
        NodeState(body_id=body_id, node_id=f"{node_id}:provided", values=values)
        for body_id, values in states.items()
    )


def _quantity_names(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("separation conserved_quantities must be a non-empty sequence")
    quantities = tuple(value)
    if not all(isinstance(quantity, str) and quantity for quantity in quantities):
        raise ValueError("separation conserved_quantities must contain non-empty strings")
    if len(quantities) != len(set(quantities)):
        raise ValueError("separation conserved_quantities contains duplicate names")
    return quantities


def _optional_quantity_names(value: object) -> tuple[str, ...]:
    if value in (None, (), []):
        return ()
    return _quantity_names(value)


def _assert_scalar_conservation(
    predecessor_states: Any,
    emitted_states: tuple[NodeState, ...],
    *,
    quantities: tuple[str, ...],
) -> None:
    if not predecessor_states:
        raise ValueError("separation requires predecessor state")
    for quantity in quantities:
        before = _sum_quantity(predecessor_states, quantity, side="pre-separation")
        after = _sum_quantity(emitted_states, quantity, side="post-separation")
        if not math.isclose(before, after, rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError(
                f"separation does not conserve {quantity!r}: before={before}, after={after}"
            )


def _sum_quantity(states: Any, quantity: str, *, side: str) -> float:
    values = [_finite_scalar(state, quantity, side=side) for state in states]
    return math.fsum(values)


def _assert_participant_continuity(
    predecessor_states: Mapping[StateKey, NodeState],
    emitted_states: tuple[NodeState, ...],
    *,
    quantities: tuple[str, ...],
) -> None:
    """Check declared per-body state continuity across a separation boundary."""
    if not quantities:
        return
    pre_by_body = {state.body_id: state for state in predecessor_states.values()}
    post_by_body = {state.body_id: state for state in emitted_states}
    for body_id, post_state in post_by_body.items():
        pre_state = pre_by_body.get(body_id)
        if pre_state is None:
            raise ValueError(
                f"separation continuity requires predecessor state for body {body_id!r}"
            )
        for quantity in quantities:
            before = _finite_scalar(pre_state, quantity, side="pre-separation")
            after = _finite_scalar(post_state, quantity, side="post-separation")
            if not math.isclose(before, after, rel_tol=1e-9, abs_tol=1e-12):
                raise ValueError(
                    "separation does not preserve "
                    f"{quantity!r} for body {body_id!r}: before={before}, after={after}"
                )


def _finite_scalar(state: NodeState, quantity: str, *, side: str) -> float:
    value = state.values.get(quantity)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{side} state lacks finite scalar {quantity!r}")
    return float(value)
