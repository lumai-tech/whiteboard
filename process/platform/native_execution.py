"""Structural selection of native graph execution handlers."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from process.platform.bus_capsule_return import (
    BusCapsuleReturnPhaseHandler,
    BusCapsuleSeparationHandler,
)
from process.platform.graph_projection import NativeGraphExecutionRequest
from process.platform.hosted_controlled_recovery import HostedControlledRecoveryPhaseHandler
from process.platform.hosted_data_only import HostedDataOnlyPhaseHandler
from process.platform.integrated_return_vehicle import IntegratedReturnVehiclePhaseHandler
from process.platform.scenario_graph import (
    ScenarioGraph,
    ScenarioGraphExecutor,
    SeparationTransitionHandler,
)
from process.platform.upper_stage_entry_demo import UpperStageEntryDemoPhaseHandler
from schema.oed import ControlledRecoveryPackage
from schema.scenario_model import ScenarioDefinition, TerminalDispositionProfile


@dataclass(frozen=True)
class TerminalAnalysisInputs:
    """Resolved, immutable inputs available to native terminal-path handlers."""

    mission: Any
    concept: Any
    selection: Mapping[str, Any] = field(default_factory=dict)
    catalogue: Any = None
    selected_platform_key: str | None = None
    selected_propulsion_system_key: str | None = None
    parameter_catalogue: Mapping[str, Any] = field(default_factory=dict)
    bus_state_override: Mapping[str, object] = field(default_factory=dict)
    terminal_dispositions: tuple[TerminalDispositionProfile, ...] = ()
    controlled_recovery_packages: Mapping[str, ControlledRecoveryPackage] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "selection", MappingProxyType(dict(self.selection)))
        object.__setattr__(self, "parameter_catalogue", MappingProxyType(dict(self.parameter_catalogue)))
        object.__setattr__(self, "bus_state_override", MappingProxyType(dict(self.bus_state_override)))
        packages = dict(self.controlled_recovery_packages)
        mismatched_keys = sorted(
            key for key, package in packages.items() if key != package.body_id
        )
        if mismatched_keys:
            raise ValueError(
                "controlled_recovery_packages keys must match package body_id: "
                f"{mismatched_keys}"
            )
        object.__setattr__(self, "controlled_recovery_packages", MappingProxyType(packages))

    def controlled_recovery_package_for(
        self, body_id: str
    ) -> ControlledRecoveryPackage | None:
        """Return only the recovery package owned by the requested body."""
        return self.controlled_recovery_packages.get(body_id)


@dataclass(frozen=True)
class NativeScenarioExecutionRegistry:
    """Resolve exactly one native handler from declared scenario structure."""

    phase_handlers: tuple[HostedDataOnlyPhaseHandler, ...]
    controlled_recovery_handlers: tuple[HostedControlledRecoveryPhaseHandler, ...] = ()
    bus_capsule_handlers: tuple[BusCapsuleReturnPhaseHandler, ...] = ()
    integrated_return_handlers: tuple[IntegratedReturnVehiclePhaseHandler, ...] = ()
    upper_stage_handlers: tuple[UpperStageEntryDemoPhaseHandler, ...] = ()

    @classmethod
    def default(cls) -> NativeScenarioExecutionRegistry:
        return cls(
            phase_handlers=(HostedDataOnlyPhaseHandler(),),
            controlled_recovery_handlers=(HostedControlledRecoveryPhaseHandler(),),
            bus_capsule_handlers=(BusCapsuleReturnPhaseHandler(),),
            integrated_return_handlers=(IntegratedReturnVehiclePhaseHandler(),),
            upper_stage_handlers=(UpperStageEntryDemoPhaseHandler(),),
        )

    def request_for(
        self,
        definition: ScenarioDefinition,
        *,
        terminal_inputs: TerminalAnalysisInputs | None = None,
        bus_state_override: Mapping[str, object] | None = None,
        selected_platform_key: str | None = None,
    ) -> NativeGraphExecutionRequest | None:
        matches = [handler for handler in self.phase_handlers if handler.supports(definition)]
        controlled_recovery_matches = [
            handler
            for handler in self.controlled_recovery_handlers
            if handler.supports(definition)
        ]
        bus_capsule_matches = [
            handler for handler in self.bus_capsule_handlers if handler.supports(definition)
        ]
        integrated_matches = [
            handler for handler in self.integrated_return_handlers if handler.supports(definition)
        ]
        upper_stage_matches = [
            handler for handler in self.upper_stage_handlers if handler.supports(definition)
        ]
        if integrated_matches:
            if (
                matches
                or controlled_recovery_matches
                or bus_capsule_matches
                or upper_stage_matches
                or len(integrated_matches) > 1
            ):
                raise ValueError("native scenario execution has ambiguous phase handlers")
            return NativeGraphExecutionRequest(
                graph=ScenarioGraph.from_definition(definition),
                executor=ScenarioGraphExecutor(
                    {"phase": IntegratedReturnVehiclePhaseHandler(terminal_inputs=terminal_inputs)}
                ),
                mode="selected_native_scenario",
            )
        if upper_stage_matches:
            if matches or controlled_recovery_matches or bus_capsule_matches or len(upper_stage_matches) > 1:
                raise ValueError("native scenario execution has ambiguous phase handlers")
            return NativeGraphExecutionRequest(
                graph=ScenarioGraph.from_definition(definition),
                executor=ScenarioGraphExecutor(
                    {"phase": UpperStageEntryDemoPhaseHandler(terminal_inputs=terminal_inputs)}
                ),
                mode="selected_native_scenario",
            )
        if bus_capsule_matches:
            if matches or controlled_recovery_matches or len(bus_capsule_matches) > 1:
                raise ValueError("native scenario execution has ambiguous phase handlers")
            return NativeGraphExecutionRequest(
                graph=ScenarioGraph.from_definition(definition),
                executor=ScenarioGraphExecutor(
                    {
                        "phase": BusCapsuleReturnPhaseHandler(
                            bus_state_override=bus_state_override,
                            selected_platform_key=selected_platform_key,
                            terminal_inputs=terminal_inputs,
                        ),
                        "transition": BusCapsuleSeparationHandler(
                            bus_state_override=bus_state_override,
                            selected_platform_key=selected_platform_key,
                        ),
                    }
                ),
                mode="selected_native_scenario",
            )
        if controlled_recovery_matches:
            if matches or len(controlled_recovery_matches) > 1:
                raise ValueError("native scenario execution has ambiguous phase handlers")
            return NativeGraphExecutionRequest(
                graph=ScenarioGraph.from_definition(definition),
                executor=ScenarioGraphExecutor(
                    {
                        "phase": HostedControlledRecoveryPhaseHandler(
                            terminal_inputs=terminal_inputs
                        ),
                        "transition": SeparationTransitionHandler(),
                    }
                ),
                mode="selected_native_scenario",
            )
        if not matches:
            return None
        if len(matches) > 1:
            raise ValueError("native scenario execution has ambiguous phase handlers")
        return NativeGraphExecutionRequest(
            graph=ScenarioGraph.from_definition(definition),
            executor=ScenarioGraphExecutor(
                {"phase": HostedDataOnlyPhaseHandler(terminal_inputs=terminal_inputs)}
            ),
            mode="selected_native_scenario",
        )
