"""Immutable services supplied to native scenario batch handlers."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from process.platform.bus_capsule_return import (
    BusCapsuleReturnPhaseHandler,
    BusCapsuleSeparationHandler,
)
from process.platform.integrated_return_vehicle import IntegratedReturnVehiclePhaseHandler
from process.platform.scenario_graph import (
    NodeHandlerResult,
    NodeState,
    ScenarioExecutionResult,
    ScenarioGraph,
    ScenarioGraphExecutor,
    ScheduledScenarioNode,
)
from schema.scenario_model import ScenarioDefinition


@dataclass(frozen=True)
class NativeBatchExecutionServices:
    """Established batch dependencies captured by a native graph handler.

    Handlers receive graph predecessor state from the graph kernel; this bundle keeps
    the validated batch construction and existing MDA physics outside that kernel.
    """

    concept: Any
    registry: Any
    build_vehicle: Callable[[Any], Any]
    build_mission: Callable[[Any], Any]
    build_analyses: Callable[[], Any]
    run_mda: Callable[[Any, Any, Any, Any], Any]


@dataclass(frozen=True)
class NativeBatchGraphOutcome:
    """Graph accounting plus the established physics result for batch consumers."""

    execution: ScenarioExecutionResult
    mission_results: Any


class BusCapsuleBatchGraphPhaseHandler:
    """Run the established legacy physics once while the graph owns branches."""

    def __init__(self, services: NativeBatchExecutionServices) -> None:
        self._services = services
        self._phase_handler = BusCapsuleReturnPhaseHandler()
        self._mission_results: Any | None = None

    @staticmethod
    def supports(definition: ScenarioDefinition) -> bool:
        return BusCapsuleReturnPhaseHandler.supports(definition)

    @property
    def mission_results(self) -> Any:
        if self._mission_results is None:
            raise RuntimeError("native bus/capsule batch graph emitted no mission result")
        return self._mission_results

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
    ) -> NodeHandlerResult:
        if self._mission_results is None:
            vehicle = self._services.build_vehicle(self._services.concept)
            mission = self._services.build_mission(self._services.concept)
            analyses = self._services.build_analyses()
            self._mission_results = self._services.run_mda(
                analyses, vehicle, mission, self._services.registry
            )
        return self._phase_handler.evaluate(node, predecessor_states)


def execute_bus_capsule_native_batch(
    graph: ScenarioGraph,
    services: NativeBatchExecutionServices,
) -> NativeBatchGraphOutcome:
    """Execute the two-propagated-body topology with established entry physics."""
    if not BusCapsuleBatchGraphPhaseHandler.supports(graph.definition):
        raise ValueError("native bus/capsule batch route does not support this definition")
    handler = BusCapsuleBatchGraphPhaseHandler(services)
    execution = ScenarioGraphExecutor(
        {"phase": handler, "transition": BusCapsuleSeparationHandler()}
    ).execute(graph)
    failed = [record for record in execution.records if record.status != "succeeded"]
    if failed:
        raise RuntimeError(
            "native bus/capsule graph failed: "
            + "; ".join(f"{record.node_id}: {record.warnings}" for record in failed)
        )
    return NativeBatchGraphOutcome(execution=execution, mission_results=handler.mission_results)


class IntegratedReturnVehicleBatchGraphPhaseHandler:
    """Run established in-house return physics once while the graph owns evidence."""

    def __init__(self, services: NativeBatchExecutionServices) -> None:
        self._services = services
        self._phase_handler = IntegratedReturnVehiclePhaseHandler()
        self._mission_results: Any | None = None

    @staticmethod
    def supports(definition: ScenarioDefinition) -> bool:
        return IntegratedReturnVehiclePhaseHandler.supports(definition)

    @property
    def mission_results(self) -> Any:
        if self._mission_results is None:
            raise RuntimeError("native integrated-return batch graph emitted no mission result")
        return self._mission_results

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
    ) -> NodeHandlerResult:
        if self._mission_results is None:
            self._mission_results = self._services.run_mda(
                self._services.build_analyses(),
                self._services.build_vehicle(self._services.concept),
                self._services.build_mission(self._services.concept),
                self._services.registry,
            )
        return self._phase_handler.evaluate(node, predecessor_states)


def execute_integrated_return_native_batch(
    graph: ScenarioGraph,
    services: NativeBatchExecutionServices,
) -> NativeBatchGraphOutcome:
    if not IntegratedReturnVehicleBatchGraphPhaseHandler.supports(graph.definition):
        raise ValueError("native integrated-return batch route does not support this definition")
    handler = IntegratedReturnVehicleBatchGraphPhaseHandler(services)
    execution = ScenarioGraphExecutor({"phase": handler}).execute(graph)
    failed = [record for record in execution.records if record.status != "succeeded"]
    if failed:
        raise RuntimeError(f"native integrated-return graph failed: {[record.node_id for record in failed]}")
    return NativeBatchGraphOutcome(execution=execution, mission_results=handler.mission_results)
