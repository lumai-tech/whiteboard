"""Derived analysis-stack coverage for a single platform selection.

The report is deliberately derived from the selected stack and result store.  It does
not become a second authored registry of scenario-to-module assignments: a module is
either accounted for by a terminal result, explicitly not applicable, blocked, failed,
or reported as a defect.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from process.platform.result_store import ResultStore
from process.platform.types import AnalysisModule
from schema.analysis_contracts import AnalysisStatus


def build_analysis_coverage(
    *,
    modules: Iterable[AnalysisModule],
    result_store: ResultStore,
    configuration_sources: Iterable[str] = (),
) -> dict[str, Any]:
    """Return a JSON-safe accounting report for every configured module.

    ``not_applicable``, ``blocked``, and ``failed`` are terminal accounting states,
    not successful results.  They remain visible so callers can distinguish a valid
    exclusion from a missing execution record.
    """
    selected = list(modules)
    records_by_module: dict[str, list[Any]] = {}
    for record in result_store.records:
        records_by_module.setdefault(record.module_id, []).append(record)

    entries: list[dict[str, Any]] = []
    unaccounted_module_ids: list[str] = []
    ambiguous_module_ids: list[str] = []
    for module in selected:
        module_id = module.spec.id
        records = records_by_module.get(module_id, [])
        entry: dict[str, Any] = {
            "module_id": module_id,
            "inputs": list(module.spec.inputs),
            "outputs": list(module.spec.outputs),
            "record_ids": [record.id for record in records],
            "result_statuses": [record.status.value for record in records],
            "dependencies": sorted(
                {dependency for record in records for dependency in record.dependencies}
            ),
            "provenance_keys": sorted(
                {key for record in records for key in record.provenance}
            ),
        }
        if not records:
            entry["disposition"] = "unaccounted"
            unaccounted_module_ids.append(module_id)
        # The runner emits one terminal record per selected module today.  If a
        # future module intentionally emits multiple records, evolve this check to
        # account for its declared output contract rather than silently accepting
        # duplicates here.
        elif len(records) > 1:
            entry["disposition"] = "ambiguous"
            ambiguous_module_ids.append(module_id)
        else:
            status = records[0].status
            entry["disposition"] = _disposition_for_status(status)
            entry["warnings"] = list(records[0].warnings)
        entries.append(entry)

    configured_module_ids = [module.spec.id for module in selected]
    return {
        "schema_version": "1.0",
        "configuration_sources": sorted(set(configuration_sources)),
        "configured_module_ids": configured_module_ids,
        "entries": entries,
        "unaccounted_module_ids": sorted(unaccounted_module_ids),
        "ambiguous_module_ids": sorted(ambiguous_module_ids),
        "status": (
            "complete"
            if not unaccounted_module_ids and not ambiguous_module_ids
            else "incomplete"
        ),
    }


def coverage_is_complete(report: dict[str, Any]) -> bool:
    """Return whether every configured module has one terminal record."""
    return (
        report.get("status") == "complete"
        and not report.get("unaccounted_module_ids")
        and not report.get("ambiguous_module_ids")
    )


def _disposition_for_status(status: AnalysisStatus) -> str:
    if status is AnalysisStatus.not_applicable:
        return "not_applicable"
    if status is AnalysisStatus.blocked:
        return "blocked"
    if status is AnalysisStatus.failed:
        return "failed"
    return "executed"
