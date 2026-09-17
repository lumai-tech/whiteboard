"""P4.0 bridge from graph execution records to the ordinary platform result store."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from process.platform.native_outputs import (
    NativeOutputResolutionError,
    resolve_native_output,
)
from process.platform.result_store import ResultStore
from process.platform.scenario_graph import (
    ScenarioExecutionResult,
    ScenarioGraph,
    ScenarioGraphExecutor,
)
from process.platform.terminal_disposition import terminal_disposition_result_id
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.scenario_model import ScenarioDefinition

_PREFIX = "scenario.graph."
_MODULE_ID = "scenario.graph.execution"


@dataclass(frozen=True)
class NativeGraphExecutionRequest:
    """An explicit, test-scoped native-graph invocation for ``PlatformRunner``.

    The request is a typed runner argument, deliberately not a selection field or
    API payload.  Current selectable scenarios therefore remain on the strict
    legacy adapter.  P4.1 uses this seam to prove the runner lifecycle for a
    native graph before a catalogue-backed scenario is promoted to it.
    """

    graph: ScenarioGraph
    executor: ScenarioGraphExecutor
    mode: Literal["typed_injected_test_seam", "selected_native_scenario"] = (
        "typed_injected_test_seam"
    )

    def execute_and_project(self, store: ResultStore) -> dict[str, Any]:
        execution = self.executor.execute(self.graph)
        return project_graph_execution(store, self.graph, execution)


def project_graph_execution(
    store: ResultStore, graph: ScenarioGraph, execution: ScenarioExecutionResult
) -> dict[str, Any]:
    """Add terminal graph-node evidence as normal result-store records."""
    nodes = {node.id: node for node in graph.nodes}
    records: list[AnalysisResultRecord] = []
    for execution_record in execution.records:
        node = nodes[execution_record.node_id]
        result_id = f"{_PREFIX}{node.id}"
        states = [
            {"body_id": body_id, "node_id": node_id, "values": dict(state.values)}
            for (body_id, node_id), state in execution.states.items()
            if node_id == node.id
        ]
        status = {
            "succeeded": AnalysisStatus.valid,
            "failed": AnalysisStatus.failed,
            "blocked": AnalysisStatus.blocked,
        }[execution_record.status]
        records.append(
            AnalysisResultRecord(
                id=result_id,
                module_id=_MODULE_ID,
                status=status,
                values={"node_id": node.id, "node_kind": node.kind, "states": states},
                warnings=list(execution_record.warnings),
                provenance={
                    "predecessors": list(node.predecessors),
                    "handler_provenance": list(execution_record.provenance),
                },
                dependencies=[f"{_PREFIX}{predecessor}" for predecessor in node.predecessors],
            )
        )
        for handler_record in execution_record.analysis_records:
            if not isinstance(handler_record, AnalysisResultRecord):
                raise TypeError(
                    "scenario handler analysis_records must contain AnalysisResultRecord values"
                )
            records.append(handler_record)
    record_ids = [record.id for record in records]
    duplicate_ids = sorted({record_id for record_id in record_ids if record_ids.count(record_id) > 1})
    if duplicate_ids:
        raise ValueError(f"graph projection has duplicate result IDs: {duplicate_ids}")
    occupied_ids = sorted(record.id for record in records if store.has(record.id))
    if occupied_ids:
        raise ValueError(f"graph projection would overwrite existing result IDs: {occupied_ids}")
    for record in records:
        store.add(record)
    coverage = build_graph_coverage(graph.definition, store)
    store.run_metadata["scenario_graph_execution"] = coverage
    return coverage


def build_graph_coverage(definition: ScenarioDefinition, store: ResultStore) -> dict[str, Any]:
    """Derive terminal node and claim accounting from projected graph evidence."""
    node_ids = [node.id for node in (*definition.phases, *definition.transitions)]
    entries = []
    for node_id in node_ids:
        record = store.get(f"{_PREFIX}{node_id}")
        entries.append(
            {
                "node_id": node_id,
                "result_id": f"{_PREFIX}{node_id}",
                "status": record.status.value if record else "missing",
            }
        )
    not_applicable_claims = {entry.claim_id: entry.reason for entry in definition.success.not_applicable}
    claims = []
    for claim in definition.success.claims:
        if claim.id in not_applicable_claims:
            claims.append(
                {
                    "claim_id": claim.id,
                    "missing_outputs": [],
                    "status": "not_applicable",
                    "reason": not_applicable_claims[claim.id],
                }
            )
            continue
        missing = [
            output
            for output in claim.required_outputs
            if not _native_output_is_available(definition, store, output)
        ]
        claims.append(
            {"claim_id": claim.id, "missing_outputs": missing, "status": "complete" if not missing else "incomplete"}
        )
    terminal_dispositions = []
    for profile in definition.terminal_dispositions:
        result_id = terminal_disposition_result_id(
            profile.body_id, profile.terminal_node_id
        )
        record = store.get(result_id)
        terminal_dispositions.append(
            {
                "body_id": profile.body_id,
                "terminal_node_id": profile.terminal_node_id,
                "disposition_kind": profile.kind.value,
                "result_id": result_id,
                "status": record.status.value if record else "missing",
            }
        )
    return {
        "schema_version": "1.0",
        "nodes": entries,
        "claims": claims,
        "terminal_dispositions": terminal_dispositions,
        "status": "complete"
        if all(entry["status"] != "missing" for entry in entries)
        and all(claim["status"] in {"complete", "not_applicable"} for claim in claims)
        and all(entry["status"] != "missing" for entry in terminal_dispositions)
        else "incomplete",
    }


def _native_output_is_available(
    definition: ScenarioDefinition,
    store: ResultStore,
    output_id: str,
) -> bool:
    """Resolve a legacy claim output through a declared native evidence binding."""
    if definition.native_output_contract.evidence_ids_for(output_id) is None:
        # Graph-node and ordinary module outputs do not require a native adapter.
        # Once a descriptor declares a binding, however, only that binding is
        # authoritative.
        return store.has(output_id)
    try:
        resolve_native_output(definition, store, output_id)
    except NativeOutputResolutionError:
        return False
    else:
        return True
