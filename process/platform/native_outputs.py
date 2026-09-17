"""Executable resolution of descriptor-owned native analysis outputs."""

from __future__ import annotations

from dataclasses import dataclass

from process.platform.result_store import ResultStore
from schema.analysis_contracts import AnalysisResultRecord
from schema.scenario_model import ScenarioDefinition


class NativeOutputResolutionError(ValueError):
    """A declared native output cannot be resolved without ambiguity."""


@dataclass(frozen=True)
class ResolvedNativeOutput:
    """One logical output and the exact records declared to provide it."""

    output_id: str
    evidence_ids: tuple[str, ...]
    records: tuple[AnalysisResultRecord, ...]


def resolve_native_output(
    definition: ScenarioDefinition,
    store: ResultStore,
    output_id: str,
    *,
    expected_body_id: str | None = None,
) -> ResolvedNativeOutput:
    """Resolve one logical output strictly through its descriptor binding.

    Resolution is deliberately fail-closed: a direct record with the logical
    output ID is not an implicit substitute for a missing binding. Every bound
    record and each of its declared dependencies must exist, and body-scoped
    consumers can require one exact controlled-return body.
    """

    _validate_selected_scenario(definition, store)
    evidence_ids = definition.native_output_contract.evidence_ids_for(output_id)
    if evidence_ids is None:
        raise NativeOutputResolutionError(
            f"scenario {definition.key.slug}/{definition.key.configuration} does not bind "
            f"native output {output_id!r}"
        )

    records: list[AnalysisResultRecord] = []
    for evidence_id in evidence_ids:
        record = store.get(evidence_id)
        if record is None:
            raise NativeOutputResolutionError(
                f"native output {output_id!r} is missing bound evidence {evidence_id!r}"
            )
        missing_dependencies = [
            dependency for dependency in record.dependencies if not store.has(dependency)
        ]
        if missing_dependencies:
            raise NativeOutputResolutionError(
                f"native evidence {evidence_id!r} has missing dependencies: "
                f"{missing_dependencies}"
            )
        if expected_body_id is not None:
            body_id = _record_body_id(record)
            if body_id is None:
                raise NativeOutputResolutionError(
                    f"native evidence {evidence_id!r} does not declare a body_id"
                )
            if body_id != expected_body_id:
                raise NativeOutputResolutionError(
                    f"native evidence {evidence_id!r} belongs to body {body_id!r}, "
                    f"expected {expected_body_id!r}"
                )
        records.append(record)

    return ResolvedNativeOutput(
        output_id=output_id,
        evidence_ids=evidence_ids,
        records=tuple(records),
    )


def _validate_selected_scenario(
    definition: ScenarioDefinition,
    store: ResultStore,
) -> None:
    selected = store.run_metadata.get("selected_scenario")
    if selected is None:
        return
    if not isinstance(selected, dict):
        raise NativeOutputResolutionError("selected_scenario metadata must be a mapping")
    actual = (selected.get("slug"), selected.get("configuration"))
    expected = (definition.key.slug, definition.key.configuration)
    if actual != expected:
        raise NativeOutputResolutionError(
            f"native output definition {expected!r} does not match selected scenario {actual!r}"
        )


def _record_body_id(record: AnalysisResultRecord) -> str | None:
    value_body = record.values.get("body_id")
    provenance_body = record.provenance.get("body_id")
    declared = [body for body in (value_body, provenance_body) if isinstance(body, str)]
    if len(set(declared)) > 1:
        raise NativeOutputResolutionError(
            f"native evidence {record.id!r} has conflicting body identities: {declared}"
        )
    return declared[0] if declared else None
