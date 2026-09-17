"""Native graph evidence for the upper-stage entry demonstration scenario."""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from process.platform.scenario_graph import NodeHandlerResult, NodeState, ScheduledScenarioNode
from process.platform.terminal_disposition import record_for_terminal_node
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.scenario_model import BodyPhase, ScenarioDefinition

if TYPE_CHECKING:
    from process.platform.native_execution import TerminalAnalysisInputs


class UpperStageEntryDemoPhaseHandler:
    """Carry provider-supplied upper-stage operations through the native graph."""

    def __init__(self, *, terminal_inputs: TerminalAnalysisInputs | None = None) -> None:
        self._terminal_inputs = terminal_inputs

    @staticmethod
    def supports(definition: ScenarioDefinition) -> bool:
        if definition.key.slug != "upper_stage_entry_demo" or len(definition.bodies) != 1:
            return False
        phase_kinds = {phase.kind for phase in definition.phases}
        provider_phases = [phase for phase in definition.phases if phase.kind != "entry"]
        return (
            phase_kinds == {"on_orbit", "deorbit_burn", "entry"}
            and all(
                phase.services.thermal_boundary.kind == "provider_supplied"
                and phase.services.power.kind == "provider_supplied"
                for phase in provider_phases
            )
        )

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
    ) -> NodeHandlerResult:
        phase = node.node
        if not isinstance(phase, BodyPhase):
            raise ValueError("UpperStageEntryDemoPhaseHandler requires a phase node")
        inherited = next(iter(predecessor_states.values()), None)
        values = dict(inherited.values) if inherited is not None else {}
        values.update(phase.state)
        values.update(
            {
                "phase_kind": phase.kind,
                "terminal_inputs_supplied": self._terminal_inputs is not None,
                "provider_operated": True,
            }
        )
        records = [
            AnalysisResultRecord(
                id=f"scenario.upper_stage_entry_demo.{phase.id}",
                module_id="scenario.upper_stage_entry_demo.execution",
                status=AnalysisStatus.valid,
                values=values,
                provenance={"handler": "UpperStageEntryDemoPhaseHandler"},
            )
        ]
        disposition_record = record_for_terminal_node(self._terminal_inputs, node)
        if disposition_record is not None:
            records.append(disposition_record)
        return NodeHandlerResult(
            states=(NodeState(body_id=phase.body_id, node_id=phase.id, values=values),),
            analysis_records=tuple(records),
            provenance=("handler:upper_stage_entry_demo", f"phase:{phase.kind}"),
        )
