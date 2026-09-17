"""Native graph handler for the Hosted data-only parity descriptor."""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from process.platform.scenario_graph import (
    NodeHandlerResult,
    NodeState,
    ScheduledScenarioNode,
)
from process.platform.terminal_disposition import record_for_terminal_node
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.scenario_model import BodyPhase, ScenarioDefinition

if TYPE_CHECKING:
    from process.platform.native_execution import TerminalAnalysisInputs


class HostedDataOnlyPhaseHandler:
    """Emit explicit host-coupled operations evidence for a Hosted terminal path.

    This handler owns only scenario-execution evidence.  The established analysis
    module DAG remains the authority for thermal, science-return, entry, safety, and
    programme results until a later tranche promotes those calculations natively.
    """

    def __init__(self, *, terminal_inputs: TerminalAnalysisInputs | None = None) -> None:
        self._terminal_inputs = terminal_inputs

    @staticmethod
    def supports(definition: ScenarioDefinition) -> bool:
        """Recognise the native shape from policy and services, never identity."""
        if (
            definition.policy.return_objective != "data"
            or len(definition.bodies) != 1
            or definition.transitions
            or {phase.kind for phase in definition.phases}
            != {"on_orbit", "deorbit_burn", "natural_decay", "disposal"}
        ):
            return False
        science_phase = next(phase for phase in definition.phases if phase.kind == "on_orbit")
        services = science_phase.services
        return (
            services.environment.kind == "on_orbit_flux"
            and services.thermal_boundary.kind == "host_regulated"
            and services.power.kind == "host_provided"
            and services.data.kind == "nominal_downlink"
        )

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
    ) -> NodeHandlerResult:
        del predecessor_states
        phase = node.node
        if not isinstance(phase, BodyPhase):
            raise ValueError("HostedDataOnlyPhaseHandler requires a phase node")
        services = phase.services
        if phase.kind not in {"on_orbit", "deorbit_burn", "natural_decay", "disposal"}:
            raise ValueError("HostedDataOnlyPhaseHandler requires the hosted data-only service contract")

        values = {
            "phase_kind": phase.kind,
            "thermal_boundary": services.thermal_boundary.kind,
            "power_service": services.power.kind,
            "data_service": services.data.kind,
        }
        records = [
            AnalysisResultRecord(
                id=f"scenario.hosted_data_only.{phase.id}",
                module_id="scenario.hosted_data_only.execution",
                status=AnalysisStatus.valid,
                values=values,
                provenance={
                    "handler": "HostedDataOnlyPhaseHandler",
                    **(
                        {"terminal_inputs_supplied": True}
                        if self._terminal_inputs is not None
                        else {}
                    ),
                },
            )
        ]
        disposition_record = record_for_terminal_node(self._terminal_inputs, node)
        if disposition_record is not None:
            records.append(disposition_record)
        return NodeHandlerResult(
            states=(NodeState(body_id=phase.body_id, node_id=phase.id, values=values),),
            analysis_records=tuple(records),
            provenance=("handler:hosted_data_only", "thermal_boundary:host_regulated"),
        )
