"""T8 atomic same-run record materialisation for Hosted Demonstrator Return."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from process.platform.entry_descent.propulsion_adapter import compile_propulsion_requirement
from process.platform.entry_descent.tps_adapter import compile_entry_tps_response
from process.platform.entry_descent_context import ResolvedEntryDescentContext, resolve_entry_descent_context
from process.platform.entry_descent_insertion_envelope import InsertionEnvelopeCell, compile_insertion_envelope
from process.platform.entry_descent_population import compile_entry_descent_population
from process.platform.entry_descent_recovery_requirements import compile_recovery_requirements
from process.platform.result_store import ResultStore
from process.platform.run_context import build_active_workspace_run_context
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.entry_descent import (
    EntryDescentAnalysisSummary,
    EntryDescentIdentity,
    EntryDescentRunSelection,
    RecordReference,
)
from schema.scenario_context import ScenarioRunContext

_RECORD_PREFIX = "mission.entry_descent_v2."
_SCHEMA_VERSION = "1.0"
_PrimaryRole = Literal[
    "recovery_requirements",
    "insertion_orbit_envelope",
    "entry_descent",
    "entry_tps",
    "propulsion_requirement",
]
_PRIMARY_ROLES: tuple[_PrimaryRole, ...] = (
    "recovery_requirements",
    "insertion_orbit_envelope",
    "entry_descent",
    "entry_tps",
    "propulsion_requirement",
)
_ROLE_TO_SUFFIX: dict[_PrimaryRole, str] = {
    "recovery_requirements": "recovery-requirements",
    "insertion_orbit_envelope": "insertion-orbit-envelope",
    "entry_descent": "population",
    "entry_tps": "tps",
    "propulsion_requirement": "propulsion-requirement",
}
_SectionState = Literal["available", "preliminary", "blocked", "not_derived"]


@dataclass(frozen=True)
class MaterializedEntryDescentRun:
    """Validated primary records ready for one atomic result-store replacement."""

    identity: EntryDescentIdentity
    records: tuple[AnalysisResultRecord, ...]
    summary: EntryDescentAnalysisSummary
    summary_digest: str


def materialize_entry_descent_run(
    store: ResultStore,
    selection: EntryDescentRunSelection,
    *,
    root: Path | str = ".",
) -> MaterializedEntryDescentRun:
    """Compute, validate and atomically replace the staged end-state record group.

    The `entry_descent_v2` namespace is deliberately temporary compatibility
    isolation: legacy P2–P7 record IDs and their consumers remain intact until
    T10's route and dependency inventory permits their retirement.
    """

    materialized = build_entry_descent_run(selection, root=root)
    parent_context = build_active_workspace_run_context(
        run_metadata=store.run_metadata,
        stack_metadata=store.stack_metadata,
    )
    if parent_context is not None:
        for record in materialized.records:
            child_context = ScenarioRunContext.model_validate(record.provenance["run_context"])
            record.provenance["run_context"] = child_context.model_copy(
                update={"parent_run_id": parent_context.run_id}
            ).model_dump(mode="json")
    existing_metadata = store.run_metadata.get("entry_descent_v2")
    metadata = dict(existing_metadata) if isinstance(existing_metadata, dict) else {}
    runs = dict(metadata.get("runs")) if isinstance(metadata.get("runs"), dict) else {}
    runs[materialized.identity.run_id] = {
        "selection": selection.model_dump(mode="json"),
        "summary_record_id": summary_record_id(materialized.identity),
        "summary_digest": materialized.summary_digest,
        "state": "complete",
    }
    store.replace_record_group(
        prefix=record_group_prefix(materialized.identity.run_id),
        records=list(materialized.records),
        run_metadata_updates={
            "entry_descent_v2": {
                **metadata,
                "selected_exploratory_run_id": materialized.identity.run_id,
                "runs": runs,
            }
        },
    )
    return materialized


def build_entry_descent_run(
    selection: EntryDescentRunSelection,
    *,
    root: Path | str = ".",
) -> MaterializedEntryDescentRun:
    """Build all six T8 records in memory before any result-store mutation."""

    context = resolve_entry_descent_context(selection, root=root)
    requirements = compile_recovery_requirements(context)
    insertion = compile_insertion_envelope(context, requirements)
    population = compile_entry_descent_population(context, requirements, insertion)
    tps = compile_entry_tps_response(context, population, root=root)
    propulsion = compile_propulsion_requirement(context, requirements, insertion, population)
    primary: dict[_PrimaryRole, object] = {
        "recovery_requirements": propulsion.recovery_requirements,
        "insertion_orbit_envelope": insertion.result,
        "entry_descent": population.result,
        "entry_tps": tps.result,
        "propulsion_requirement": propulsion.result,
    }
    _validate_primary_identity(context, primary)
    records = _primary_records(
        context=context,
        primary=primary,
        insertion_cells=insertion.cells,
        population_parent_count=population.q1_parent_count,
        tps_profile_id=tps.profile_id,
        propulsion_profile_id=propulsion.profile_id,
    )
    references = tuple(
        RecordReference(
            role=role,
            record_id=_primary_record_id(context.context.identity, role),
            schema_version=_SCHEMA_VERSION,
            content_digest=_record_content_digest(records[role]),
            identity=context.context.identity,
        )
        for role in _PRIMARY_ROLES
    )
    summary = EntryDescentAnalysisSummary(
        identity=context.context.identity,
        created_utc=_deterministic_created_utc(context),
        purpose_statement=(
            "Hosted Demonstrator Return architecture-screening evidence for insertion access, "
            "dispersed entry/descent, shared TPS response and candidate-independent propulsion requirements."
        ),
        insertion_orbit_envelope=_section_state(insertion.result),
        entry_landing_response=_section_state(population.result),
        entry_tps_response=_section_state(tps.result),
        propulsion_requirement=_section_state(propulsion.result),
        dependencies=references,
    )
    missing_evidence = _missing_evidence(primary, references)
    summary_record = AnalysisResultRecord(
        id=summary_record_id(context.context.identity),
        module_id="mission.entry_descent_v2.atomic_materialization",
        status=_analysis_status("preliminary"),
        values={
            "summary": summary.model_dump(mode="json"),
            "missing_evidence": missing_evidence,
        },
        warnings=_summary_warnings(missing_evidence),
        assumptions=["T8 stages end-state records beside retained legacy P2–P7 evidence until T10 cutover."],
        provenance={
            "schema_version": _SCHEMA_VERSION,
            "identity": context.context.identity.model_dump(mode="json"),
            "run_context": _exploratory_run_context(context.context.identity).model_dump(mode="json"),
            "content_digest": _content_digest(summary.model_dump(mode="json")),
        },
        dependencies=[reference.record_id for reference in references],
    )
    ordered_records = tuple(records[role] for role in _PRIMARY_ROLES) + (summary_record,)
    return MaterializedEntryDescentRun(
        identity=context.context.identity,
        records=ordered_records,
        summary=summary,
        summary_digest=_record_content_digest(summary_record),
    )


def record_group_prefix(run_id: str | None = None) -> str:
    """Return the staged namespace so API and tests share one retirement seam."""

    return _RECORD_PREFIX if run_id is None else f"{_RECORD_PREFIX}runs.{run_id}."


def _primary_records(
    *,
    context: ResolvedEntryDescentContext,
    primary: Mapping[_PrimaryRole, object],
    insertion_cells: tuple[InsertionEnvelopeCell, ...],
    population_parent_count: int,
    tps_profile_id: str,
    propulsion_profile_id: str,
) -> dict[str, AnalysisResultRecord]:
    records: dict[str, AnalysisResultRecord] = {}
    for role in _PRIMARY_ROLES:
        result = primary[role]
        payload = result.model_dump(mode="json")  # type: ignore[attr-defined]
        detail: dict[str, Any] = {}
        if role == "insertion_orbit_envelope":
            detail["cells"] = [_insertion_cell_payload(cell) for cell in insertion_cells]
        elif role == "entry_descent":
            detail["q1_parent_count"] = population_parent_count
        elif role == "entry_tps":
            detail["profile_id"] = tps_profile_id
        elif role == "propulsion_requirement":
            detail["profile_id"] = propulsion_profile_id
        records[role] = AnalysisResultRecord(
            id=_primary_record_id(context.context.identity, role),
            module_id="mission.entry_descent_v2.atomic_materialization",
            status=_analysis_status(_product_state(result)),
            values={"result": payload, "detail": detail},
            warnings=_warnings_for_result(payload),
            assumptions=_assumptions_for_role(role),
            provenance={
                "schema_version": _SCHEMA_VERSION,
                "identity": context.context.identity.model_dump(mode="json"),
                "run_context": _exploratory_run_context(context.context.identity).model_dump(mode="json"),
                "content_digest": _content_digest(payload),
            },
            dependencies=_dependencies_for_role(context.context.identity, role),
        )
    return records


def _validate_primary_identity(context: ResolvedEntryDescentContext, primary: Mapping[_PrimaryRole, object]) -> None:
    identity = context.context.identity
    if tuple(primary) != _PRIMARY_ROLES:
        raise ValueError("atomic entry/descent materialisation requires exactly five primary roles")
    if any(_identity_of(result) != identity for result in primary.values()):
        raise ValueError("atomic entry/descent materialisation rejects mixed primary identities")


def _identity_of(result: object) -> EntryDescentIdentity:
    identity = getattr(result, "identity", None)
    if not isinstance(identity, EntryDescentIdentity):
        raise ValueError("primary entry/descent result lacks a validated immutable identity")
    return identity


def _primary_record_id(identity: EntryDescentIdentity, role: _PrimaryRole) -> str:
    return f"{record_group_prefix(identity.run_id)}{_ROLE_TO_SUFFIX[role]}.{identity.body_id}"


def summary_record_id(identity: EntryDescentIdentity) -> str:
    return f"{record_group_prefix(identity.run_id)}summary.{identity.body_id}"


def _exploratory_run_context(identity: EntryDescentIdentity) -> ScenarioRunContext:
    selection_digest = _content_digest(
        {
            "scenario_key": identity.scenario_key,
            "body_id": identity.body_id,
            "launch_product_id": identity.launch_product_id,
            "recovery_package_id": identity.recovery_package_id,
        }
    )
    return ScenarioRunContext(
        kind="exploratory_child",
        run_id=identity.run_id,
        scenario_key=identity.scenario_key,
        body_id=identity.body_id,
        selection_digest=selection_digest,
        dependency_digests=tuple(item.digest for item in identity.dependency_digests),
    )


def _dependencies_for_role(identity: EntryDescentIdentity, role: _PrimaryRole) -> list[str]:
    if role == "recovery_requirements":
        return [f"recovery-package:{identity.recovery_package_id}"]
    if role == "insertion_orbit_envelope":
        return [_primary_record_id(identity, "recovery_requirements")]
    if role == "entry_descent":
        return [
            _primary_record_id(identity, "recovery_requirements"),
            _primary_record_id(identity, "insertion_orbit_envelope"),
        ]
    if role == "entry_tps":
        return [_primary_record_id(identity, "entry_descent")]
    return [
        _primary_record_id(identity, "recovery_requirements"),
        _primary_record_id(identity, "insertion_orbit_envelope"),
        _primary_record_id(identity, "entry_descent"),
    ]


def _section_state(result: object) -> _SectionState:
    state = _product_state(result)
    return "blocked" if state == "no_solution" else state  # type: ignore[return-value]


def _product_state(result: object) -> str:
    state = getattr(result, "state", None)
    if isinstance(state, str):
        return state
    levels = getattr(result, "levels", None)
    if isinstance(levels, Sequence) and not isinstance(levels, (str, bytes)):
        return "preliminary" if all(getattr(level, "state", None) == "available" for level in levels) else "blocked"
    return "blocked"


def _analysis_status(state: str) -> AnalysisStatus:
    if state == "available":
        return AnalysisStatus.valid
    if state in {"preliminary", "no_solution", "not_derived"}:
        return AnalysisStatus.warning
    return AnalysisStatus.blocked


def _warnings_for_result(payload: dict[str, Any]) -> list[str]:
    reason = payload.get("blocked_reason")
    if isinstance(reason, str) and reason:
        return [reason]
    return ["Architecture-screening evidence; not flight-qualified or recovery-authorised."]


def _assumptions_for_role(role: str) -> list[str]:
    if role == "propulsion_requirement":
        return ["Candidate propulsion hardware performance is not an input to the Q3 requirement."]
    if role == "entry_tps":
        return ["TPS response consumes only retained lossless entry histories."]
    return ["Hosted Demonstrator Return F0 architecture-screening evidence."]


def _missing_evidence(
    primary: Mapping[_PrimaryRole, object],
    references: tuple[RecordReference, ...],
) -> list[dict[str, str]]:
    missing: list[dict[str, str]] = []
    reference_by_role = {reference.role: reference.record_id for reference in references}
    for role, result in primary.items():
        state = _product_state(result)
        reason = getattr(result, "blocked_reason", None)
        if state not in {"available", "preliminary"}:
            missing.append(
                {
                    "code": f"{role}_{state}",
                    "statement": str(reason or f"{role} is {state}"),
                    "consequence": "No surrogate engineering value is projected.",
                    "affected_section": role,
                    "evidence_reference": reference_by_role[role],
                }
            )
    tps = primary["entry_tps"]
    envelope = getattr(tps, "required_tps_envelope", None)
    if getattr(envelope, "allocation_state", None) == "mass_envelope_reanalysis_required":
        missing.append(
            {
                "code": "tps_mass_envelope_reanalysis_required",
                "statement": "The required TPS mass lies outside the dispersed entry mass allocation.",
                "consequence": "The coupled mass/entry envelope requires a revised immutable run before closure.",
                "affected_section": "entry_tps",
                "evidence_reference": reference_by_role["entry_tps"],
            }
        )
    return missing


def _summary_warnings(missing_evidence: list[dict[str, str]]) -> list[str]:
    return [item["statement"] for item in missing_evidence] or [
        "Architecture-screening evidence; no overall feasibility or recovery-authorisation verdict is provided."
    ]


def _deterministic_created_utc(context: ResolvedEntryDescentContext) -> datetime:
    epoch = context.recovery_inputs.orbital_access.insertion_orbit.epoch_utc
    if epoch.tzinfo is None:
        raise ValueError("immutable entry/descent insertion epoch must be UTC")
    return epoch.astimezone(UTC)


def _record_content_digest(record: AnalysisResultRecord) -> str:
    value = record.provenance.get("content_digest")
    if not isinstance(value, str) or len(value) != 64:
        raise ValueError(f"{record.id} lacks a valid primary content digest")
    return value


def _content_digest(payload: object) -> str:
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _insertion_cell_payload(cell: InsertionEnvelopeCell) -> dict[str, Any]:
    return {
        "lineage_id": cell.lineage_id,
        "atlas_cell_id": cell.atlas_cell_id,
        "launch_altitude_state": cell.launch_altitude_state,
        "launch_inclination_state": cell.launch_inclination_state,
        "tolerance_case_id": cell.tolerance_case_id,
        "insertion_orbit": cell.insertion_orbit.model_dump(mode="json"),
        "access": cell.access.model_dump(mode="json"),
    }
