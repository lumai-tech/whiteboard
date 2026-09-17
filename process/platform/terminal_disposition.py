"""Projection of declared per-body terminal disposition into native evidence."""
from __future__ import annotations

from typing import TYPE_CHECKING

from process.platform.scenario_graph import ScheduledScenarioNode
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.scenario_model import BodyPhase

if TYPE_CHECKING:
    from process.platform.native_execution import TerminalAnalysisInputs


def terminal_disposition_result_id(body_id: str, terminal_node_id: str) -> str:
    """Return the stable native evidence ID for one declared terminal path."""
    return f"mission.terminal_disposition.{body_id}.{terminal_node_id}"


def record_for_terminal_node(
    inputs: TerminalAnalysisInputs | None,
    node: ScheduledScenarioNode,
) -> AnalysisResultRecord | None:
    """Emit one declared-disposition record when a body reaches its terminal phase."""
    if inputs is None or not isinstance(node.node, BodyPhase):
        return None
    profile = next(
        (
            item
            for item in inputs.terminal_dispositions
            if item.body_id == node.node.body_id and item.terminal_node_id == node.id
        ),
        None,
    )
    if profile is None:
        return None
    values: dict[str, object] = {
        "body_id": profile.body_id,
        "terminal_node_id": profile.terminal_node_id,
        "disposition_kind": profile.kind.value,
        "evidence_version": profile.evidence_version,
    }
    warnings: list[str] = []
    if profile.recovery_zone_ref is not None:
        values["recovery_zone_ref"] = profile.recovery_zone_ref
    if profile.kind.value == "passive_decay":
        warnings.append("decay-duration and non-localised entry envelope are supplied by WS4 evidence")
    if profile.kind.value == "burn_dictated_reentry":
        warnings.append("burn geometry remains open until a typed burn/EIP-envelope input is supplied")
    return AnalysisResultRecord(
        id=terminal_disposition_result_id(profile.body_id, profile.terminal_node_id),
        module_id="scenario.terminal_disposition.execution",
        status=AnalysisStatus.warning if warnings else AnalysisStatus.valid,
        values=values,
        warnings=warnings,
        provenance={"source": "scenario.terminal_dispositions"},
    )
