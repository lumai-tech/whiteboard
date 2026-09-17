"""Build the descriptor-bound controlled-return decision evidence group."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from process.platform.native_outputs import resolve_native_output
from process.platform.result_store import ResultStore
from process.platform.run_context import canonical_context_digest
from process.platform.terminal_disposition import terminal_disposition_result_id
from schema.controlled_return import (
    ControlledReturnDecisionEvidence,
    ControlledReturnEvidenceReference,
    ControlledReturnPopulations,
    ControlledReturnRecovery,
)
from schema.scenario_context import ScenarioRunContext
from schema.scenario_model import (
    ScenarioDefinition,
    TerminalDispositionKind,
    TerminalDispositionProfile,
)

_REQUIRED_OUTPUTS = (
    "mission.orbit_access",
    "mission.burn_execution",
    "mission.entry_interface",
    "mission.entry_descent",
    "safety.landing_containment",
    "mission.coupled_dispersion",
)
_LEGACY_ADAPTER_ID = "controlled_return_v1"


class ControlledReturnProjectionMode(StrEnum):
    native = "native"
    legacy_adapter = "legacy_adapter"
    not_applicable = "not_applicable"


@dataclass(frozen=True)
class ControlledReturnProjectionSelection:
    mode: ControlledReturnProjectionMode
    legacy_adapter_id: str | None = None


def resolve_controlled_return_projection(
    definition: ScenarioDefinition,
) -> ControlledReturnProjectionSelection:
    """Select one explicit projection authority and reject hidden fallback."""

    native = has_native_controlled_return_contract(definition)
    legacy = definition.legacy_adapter_contract.permits(_LEGACY_ADAPTER_ID)
    controlled_profiles = tuple(
        profile
        for profile in definition.terminal_dispositions
        if profile.kind is TerminalDispositionKind.controlled_recovery
    )
    if native and legacy:
        raise ValueError(
            "controlled-return projection declares both native authority and the legacy adapter"
        )
    if native:
        if len(controlled_profiles) != 1:
            raise ValueError(
                "native controlled-return projection requires exactly one controlled-recovery body"
            )
        return ControlledReturnProjectionSelection(
            mode=ControlledReturnProjectionMode.native
        )
    if legacy:
        if len(controlled_profiles) != 1:
            raise ValueError(
                "controlled_return_v1 adapter requires exactly one controlled-recovery body"
            )
        return ControlledReturnProjectionSelection(
            mode=ControlledReturnProjectionMode.legacy_adapter,
            legacy_adapter_id=_LEGACY_ADAPTER_ID,
        )
    if controlled_profiles:
        raise ValueError(
            "controlled-return scenario has neither a complete native contract nor an explicit legacy adapter"
        )
    return ControlledReturnProjectionSelection(
        mode=ControlledReturnProjectionMode.not_applicable
    )


def has_native_controlled_return_contract(definition: ScenarioDefinition) -> bool:
    """Return whether the descriptor owns a complete native decision chain.

    An entirely absent contract is an explicit legacy-adapter scenario. A partial
    contract is an invalid migration state and must not silently fall back.
    """

    bound = {
        output_id
        for output_id in _REQUIRED_OUTPUTS
        if definition.native_output_contract.evidence_ids_for(output_id) is not None
    }
    if not bound:
        return False
    missing = set(_REQUIRED_OUTPUTS) - bound
    if missing:
        raise ValueError(
            "controlled-return native output contract is incomplete; missing "
            f"{sorted(missing)}"
        )
    return True


def build_controlled_return_decision_evidence(
    definition: ScenarioDefinition,
    store: ResultStore,
) -> ControlledReturnDecisionEvidence:
    """Project one complete native P2–P6 chain for the active workspace."""

    profile = _controlled_recovery_profile(definition)
    run_context = ScenarioRunContext.model_validate(store.run_metadata.get("run_context"))
    if run_context.kind != "active_workspace":
        raise ValueError("controlled-return decision evidence requires active_workspace context")
    if (
        run_context.scenario_key != definition.key.slug
        or run_context.scenario_configuration != definition.key.configuration
    ):
        raise ValueError("controlled-return run context does not match the scenario definition")

    resolved = {
        output_id: resolve_native_output(
            definition,
            store,
            output_id,
            expected_body_id=profile.body_id,
        )
        for output_id in _REQUIRED_OUTPUTS
    }
    evidence = tuple(
        ControlledReturnEvidenceReference(
            logical_output_id=output_id,
            record_ids=item.evidence_ids,
            statuses=tuple(record.status for record in item.records),
        )
        for output_id, item in resolved.items()
    )

    entry_interface = resolved["mission.entry_interface"].records[0]
    entry = resolved["mission.entry_descent"].records[0]
    descent = resolved["safety.landing_containment"].records[0]
    dispersion = resolved["mission.coupled_dispersion"].records[0]
    lineage_counts = {
        _required_int(entry_interface.values, "accepted_eip_count"),
        _required_int(entry.values, "attempted_sample_count"),
        _required_int(descent.values, "attempted_sample_count"),
        _required_int(dispersion.values, "parent_population_count"),
    }
    if len(lineage_counts) != 1:
        raise ValueError(
            "controlled-return entry/descent parent lineage counts disagree: "
            f"{sorted(lineage_counts)}"
        )
    lineage_count = next(iter(lineage_counts))

    recovery_area = _required_mapping(descent.values, "recovery_area")
    recovery_area_id = _required_str(recovery_area, "area_id")
    if recovery_area_id != profile.recovery_zone_ref:
        raise ValueError(
            f"recovery area {recovery_area_id!r} does not match terminal disposition "
            f"{profile.recovery_zone_ref!r}"
        )
    opportunity_interval = _required_mapping(dispersion.values, "opportunity_interval")

    disposition_id = terminal_disposition_result_id(
        profile.body_id,
        profile.terminal_node_id,
    )
    disposition = store.require(disposition_id)
    if disposition.values.get("body_id") != profile.body_id:
        raise ValueError("terminal disposition body does not match controlled-return body")

    limitations = tuple(
        dict.fromkeys(
            limitation
            for output in resolved.values()
            for record in output.records
            for limitation in (*record.assumptions, *record.warnings)
        )
    )
    digest_payload = {
        "run_context": run_context.model_dump(mode="json"),
        "body_id": profile.body_id,
        "records": [
            record.model_dump(mode="json")
            for output in resolved.values()
            for record in output.records
        ],
        "terminal_disposition": disposition.model_dump(mode="json"),
    }
    return ControlledReturnDecisionEvidence(
        run_context=run_context,
        body_id=profile.body_id,
        terminal_disposition_result_id=disposition_id,
        recovery_zone_ref=profile.recovery_zone_ref,
        evidence=evidence,
        populations=ControlledReturnPopulations(
            entry_descent_lineage_count=lineage_count,
            coupled_parent_lineage_count=lineage_count,
            coupled_sample_count=_required_int(
                dispersion.values,
                "attempted_sample_count",
            ),
        ),
        recovery=ControlledReturnRecovery(
            area_id=recovery_area_id,
            geometry_status=_required_str(recovery_area, "status"),
            authority=recovery_area.get("authority")
            if isinstance(recovery_area.get("authority"), str)
            else None,
            containment_status=_required_str(dispersion.values, "containment_status"),
            confidence_level=float(_required_number(opportunity_interval, "confidence_level")),
        ),
        group_digest=canonical_context_digest(digest_payload),
        limitations=limitations,
    )


def _controlled_recovery_profile(
    definition: ScenarioDefinition,
) -> TerminalDispositionProfile:
    profiles = [
        profile
        for profile in definition.terminal_dispositions
        if profile.kind is TerminalDispositionKind.controlled_recovery
    ]
    if len(profiles) != 1:
        raise ValueError(
            "controlled-return decision projection requires exactly one controlled-recovery body"
        )
    return profiles[0]


def _required_mapping(values: dict[str, Any], key: str) -> dict[str, Any]:
    value = values.get(key)
    if not isinstance(value, dict):
        raise ValueError(f"controlled-return evidence field {key!r} must be a mapping")
    return value


def _required_str(values: dict[str, Any], key: str) -> str:
    value = values.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"controlled-return evidence field {key!r} must be a string")
    return value


def _required_int(values: dict[str, Any], key: str) -> int:
    value = values.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"controlled-return evidence field {key!r} must be an integer")
    return value


def _required_number(values: dict[str, Any], key: str) -> int | float:
    value = values.get(key)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"controlled-return evidence field {key!r} must be numeric")
    return value
