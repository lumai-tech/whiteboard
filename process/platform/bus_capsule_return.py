"""Native graph evidence for the two-propagated-body bus/capsule return slice."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from process.platform.hosted_controlled_recovery import HostedControlledRecoveryPhaseHandler
from process.platform.oed_consumers import capsule_entry_heat_history_evidence
from process.platform.scenario_graph import (
    NodeHandlerResult,
    NodeState,
    ScheduledScenarioNode,
    SeparationTransitionHandler,
)
from process.platform.terminal_disposition import record_for_terminal_node
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.scenario_model import BodyPhase, ScenarioDefinition, TransitionEvent

if TYPE_CHECKING:
    from process.platform.native_execution import TerminalAnalysisInputs

_CONSERVATION_QUANTITIES = ("mass_kg", "thermal_energy_j", "battery_energy_wh")
_CONTINUITY_QUANTITIES = ("available_power_w", "navigation_covariance_trace_m2")


class BusCapsuleReturnPhaseHandler:
    """Carry declared per-body screening state through the return topology."""

    def __init__(
        self,
        *,
        bus_state_override: Mapping[str, object] | None = None,
        selected_platform_key: str | None = None,
        terminal_inputs: TerminalAnalysisInputs | None = None,
    ) -> None:
        self._bus_state_override = dict(bus_state_override or {})
        self._selected_platform_key = selected_platform_key
        self._terminal_inputs = terminal_inputs
        self._coupled_oed_handler = HostedControlledRecoveryPhaseHandler(terminal_inputs=terminal_inputs)

    @staticmethod
    def supports(definition: ScenarioDefinition) -> bool:
        propagated_ids = {body.id for body in definition.bodies if body.kind == "propagated"}
        phase_kinds = {phase.kind for phase in definition.phases}
        return (
            propagated_ids == {"bus", "capsule"}
            and len(definition.transitions) == 1
            and definition.transitions[0].kind == "separation"
            and {"attached", "deorbit_burn", "entry", "descent", "recovery", "disposal"} <= phase_kinds
        )

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
    ) -> NodeHandlerResult:
        phase = node.node
        if not isinstance(phase, BodyPhase):
            raise ValueError("BusCapsuleReturnPhaseHandler requires a phase node")
        if phase.body_id == "capsule" and phase.kind == "deorbit_burn" and "finite_burn_screening" in phase.state:
            return self._evaluate_capsule_coupled_oed(node, predecessor_states, phase)
        inherited = next(iter(predecessor_states.values()), None)
        values = dict(inherited.values) if inherited is not None else {}
        values.update(phase.state)
        if phase.body_id == "bus" and self._bus_state_override:
            values.update(self._bus_state_override)
        values.update(
            {
                "phase_kind": phase.kind,
                "environment": phase.services.environment.kind,
                "thermal_boundary": phase.services.thermal_boundary.kind,
                "power": phase.services.power.kind,
                "data": phase.services.data.kind,
            }
        )
        records = [
            AnalysisResultRecord(
                id=f"scenario.bus_capsule_return.{phase.id}",
                module_id="scenario.bus_capsule_return.execution",
                status=AnalysisStatus.valid,
                values=values,
                provenance={
                    "handler": "BusCapsuleReturnPhaseHandler",
                    "selected_host_platform_key": self._selected_platform_key,
                    "terminal_inputs_supplied": self._terminal_inputs is not None,
                },
            )
        ]
        disposition_record = record_for_terminal_node(self._terminal_inputs, node)
        if disposition_record is not None:
            records.append(disposition_record)
        return NodeHandlerResult(
            states=(NodeState(body_id=phase.body_id, node_id=phase.id, values=values),),
            analysis_records=tuple(records),
            provenance=(
                "handler:bus_capsule_return",
                f"phase:{phase.kind}",
                *((f"selected_platform:{self._selected_platform_key}",) if self._selected_platform_key else ()),
            ),
        )

    def _evaluate_capsule_coupled_oed(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
        phase: BodyPhase,
    ) -> NodeHandlerResult:
        """Reuse the accepted P2–P6 seam for the capsule's declared burn path."""
        result = self._coupled_oed_handler.evaluate(node, predecessor_states)
        hosted_phase_id = f"scenario.hosted_controlled_recovery.{phase.id}"
        capsule_phase_id = f"scenario.bus_capsule_return.{phase.id}"
        records: list[AnalysisResultRecord] = []
        for record in result.analysis_records:
            if not isinstance(record, AnalysisResultRecord):
                raise TypeError("shared P2–P6 handler must return analysis result records")
            records.append(
                record.model_copy(update={"id": capsule_phase_id}) if record.id == hosted_phase_id else record
            )
        entry_record = next(record for record in records if record.id == "mission.entry_descent.capsule")
        return NodeHandlerResult(
            states=result.states,
            analysis_records=(*records, capsule_entry_heat_history_evidence(entry_record)),
            provenance=(
                *result.provenance,
                "handler:bus_capsule_shared_coupled_oed",
            ),
        )


class BusCapsuleSeparationHandler:
    """Verify and expose the declared dimensioned separation handover."""

    def __init__(
        self,
        *,
        bus_state_override: Mapping[str, object] | None = None,
        selected_platform_key: str | None = None,
    ) -> None:
        self._base = SeparationTransitionHandler()
        self._bus_state_override = dict(bus_state_override or {})
        self._selected_platform_key = selected_platform_key

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
    ) -> NodeHandlerResult:
        transition = node.node
        if not isinstance(transition, TransitionEvent) or transition.kind != "separation":
            raise ValueError("BusCapsuleSeparationHandler requires a separation transition")
        if self._bus_state_override:
            parameters = dict(transition.parameters)
            raw_post_states = parameters.get("post_states")
            transition_post_states = dict(raw_post_states) if isinstance(raw_post_states, Mapping) else {}
            raw_bus_state = transition_post_states.get("bus")
            configured_bus_state = dict(raw_bus_state) if isinstance(raw_bus_state, Mapping) else {}
            configured_bus_state.update(self._bus_state_override)
            transition_post_states["bus"] = configured_bus_state
            parameters["post_states"] = transition_post_states
            transition = transition.model_copy(update={"parameters": parameters})
            node = replace(node, node=transition)
        result = self._base.evaluate(node, predecessor_states)
        pre_states = tuple(predecessor_states.values())
        post_states = result.states
        values: dict[str, object] = {
            "conserved_quantities": list(_CONSERVATION_QUANTITIES),
            "continuity_quantities": list(_CONTINUITY_QUANTITIES),
            "screening_partition": "carrier and return-capsule mass/state; pending interface control document",
            "selected_host_platform_key": self._selected_platform_key,
        }
        units: dict[str, str] = {}
        for quantity, unit in (("mass_kg", "kg"), ("thermal_energy_j", "J"), ("battery_energy_wh", "Wh")):
            values[f"pre_separation_{quantity}"] = _sum(pre_states, quantity)
            values[f"post_separation_{quantity}"] = _sum(post_states, quantity)
            units[f"pre_separation_{quantity}"] = unit
            units[f"post_separation_{quantity}"] = unit
        for state in post_states:
            prefix = f"{state.body_id}_"
            values[f"{prefix}mass_kg"] = _scalar(state, "mass_kg")
            units[f"{prefix}mass_kg"] = "kg"
            values[f"{prefix}available_power_w"] = _scalar(state, "available_power_w")
            units[f"{prefix}available_power_w"] = "W"
            values[f"{prefix}navigation_covariance_trace_m2"] = _scalar(state, "navigation_covariance_trace_m2")
            units[f"{prefix}navigation_covariance_trace_m2"] = "m^2"
        return NodeHandlerResult(
            states=result.states,
            analysis_records=(
                AnalysisResultRecord(
                    id="scenario.bus_capsule_return.dimensioned_separation",
                    module_id="scenario.bus_capsule_return.execution",
                    status=AnalysisStatus.warning,
                    values=values,
                    units=units,
                    warnings=[
                        "screening mass/state partition is an unproven contractor interface; "
                        "a signed ICD is required before programme closure"
                    ],
                    provenance={
                        "handler": "BusCapsuleSeparationHandler",
                        "selected_host_platform_key": self._selected_platform_key,
                    },
                    dependencies=["scenario.graph.p_bus_attached", "scenario.graph.p_capsule_attached"],
                ),
            ),
            provenance=(
                *result.provenance,
                "handler:bus_capsule_dimensioned_separation",
                *((f"selected_platform:{self._selected_platform_key}",) if self._selected_platform_key else ()),
            ),
        )


def _sum(states: tuple[NodeState, ...], quantity: str) -> float:
    return math.fsum(_scalar(state, quantity) for state in states)


def _scalar(state: NodeState, quantity: str) -> float:
    value = state.values.get(quantity)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"state for {state.body_id!r} lacks numeric {quantity!r}")
    return float(value)
