"""Native graph evidence for the P4.5 integrated return vehicle variants."""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from process.platform.scenario_graph import NodeHandlerResult, NodeState, ScheduledScenarioNode
from process.platform.terminal_disposition import record_for_terminal_node
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.scenario_model import BodyPhase, ScenarioDefinition

if TYPE_CHECKING:
    from process.platform.native_execution import TerminalAnalysisInputs


class IntegratedReturnVehiclePhaseHandler:
    """Carry the declared one-body return topology and emit reuse screening evidence."""

    def __init__(self, *, terminal_inputs: TerminalAnalysisInputs | None = None) -> None:
        self._terminal_inputs = terminal_inputs

    @staticmethod
    def supports(definition: ScenarioDefinition) -> bool:
        return (
            definition.key.slug == "integrated_return_vehicle"
            and definition.key.configuration in {"replaceable_tps", "reusable_tps"}
            and {phase.kind for phase in definition.phases}
            == {"on_orbit", "deorbit_burn", "entry", "descent", "recovery"}
        )

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
    ) -> NodeHandlerResult:
        phase = node.node
        if not isinstance(phase, BodyPhase):
            raise ValueError("IntegratedReturnVehiclePhaseHandler requires a phase node")
        inherited = next(iter(predecessor_states.values()), None)
        values = dict(inherited.values) if inherited is not None else {}
        values.update(phase.state)
        values.update({"phase_kind": phase.kind})
        records = [
            AnalysisResultRecord(
                id=f"scenario.integrated_return_vehicle.{phase.id}",
                module_id="scenario.integrated_return_vehicle.execution",
                status=AnalysisStatus.valid,
                values=values,
                provenance={
                    "handler": "IntegratedReturnVehiclePhaseHandler",
                    "terminal_inputs_supplied": self._terminal_inputs is not None,
                },
            )
        ]
        if phase.kind == "recovery":
            cycles = float(values["qualified_reflight_cycles"])
            refurbishment_cost = float(values["refurbishment_cost_gbp"])
            replacement_cost = float(values["replacement_cost_gbp"])
            amortized_tps_cost = refurbishment_cost + (replacement_cost / cycles)
            records.append(
                AnalysisResultRecord(
                    id="scenario.integrated_return_vehicle.reuse_screening",
                    module_id="scenario.integrated_return_vehicle.execution",
                    status=AnalysisStatus.warning,
                    values={
                        "screening_only": True,
                        "physical_gate": "mission.entry_trajectory + payload/recovery evidence",
                        "tps_strategy": values["tps_strategy"],
                        "qualified_reflight_cycles": cycles,
                        "refurbishment_calendar_days": float(values["refurbishment_calendar_days"]),
                        "amortized_tps_cost_per_flight_gbp": amortized_tps_cost,
                        "replaceable_tps_cost_per_flight_gbp": replacement_cost,
                        "cost_break_even": amortized_tps_cost < replacement_cost,
                    },
                    warnings=[
                        "reuse economics require configuration-specific TPS cycle-life and refurbishment qualification"
                    ],
                    provenance={
                        "handler": "IntegratedReturnVehiclePhaseHandler",
                        "terminal_inputs_supplied": self._terminal_inputs is not None,
                    },
                )
            )
        disposition_record = record_for_terminal_node(self._terminal_inputs, node)
        if disposition_record is not None:
            records.append(disposition_record)
        return NodeHandlerResult(
            states=(NodeState(body_id=phase.body_id, node_id=phase.id, values=values),),
            analysis_records=tuple(records),
            provenance=("handler:integrated_return_vehicle", f"phase:{phase.kind}"),
        )
