"""Scenario compiler and temporary projections to frozen legacy selections."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from schema.scenario_model import (
    ResolvedScenario,
    ScenarioDefinition,
    ScenarioInstance,
    ScenarioStackOverlay,
)


@dataclass(frozen=True)
class CompiledLegacyScenario:
    """Resolved scenario content with its explicitly temporary legacy projection."""

    resolved: ResolvedScenario
    legacy_architecture: str
    selection: dict[str, str | None]
    legacy_block: dict[str, Any]
    analysis_overlay: ScenarioStackOverlay


def compile_legacy_scenarios(path: Path | str = "MISSION.yaml") -> tuple[CompiledLegacyScenario, ...]:
    """Compile declared scenario content and verify each frozen legacy projection.

    Scenario family, key, definition, and wiring are canonical. The compiler also
    validates each instance against the ordinary ``missions`` source data needed by
    the temporary batch adapter; authored scenario instances are mandatory.
    """
    mission_path = Path(path)
    raw = _mapping(yaml.safe_load(mission_path.read_text()) or {}, "MISSION.yaml")
    raw_instances = raw.get("scenario_instances")
    if raw_instances is None:
        raise ValueError("MISSION.yaml: scenario_instances is required")
    if not isinstance(raw_instances, list) or not raw_instances:
        raise ValueError("MISSION.yaml: scenario_instances must be a non-empty list")
    mission_concepts = _mission_concepts(raw.get("missions"))

    compiled: list[CompiledLegacyScenario] = []
    seen_keys: set[tuple[str, str]] = set()
    for index, raw_instance in enumerate(raw_instances):
        instance = ScenarioInstance.model_validate(raw_instance)
        key = (instance.key.slug, instance.key.configuration)
        if key in seen_keys:
            raise ValueError(f"MISSION.yaml: scenario_instances[{index}] duplicates key {key!r}")
        seen_keys.add(key)

        definition_path = _definition_path(mission_path, instance.definition_path)
        definition = ScenarioDefinition.model_validate(
            _mapping(yaml.safe_load(definition_path.read_text()) or {}, instance.definition_path)
        )
        if definition.key != instance.key:
            raise ValueError(
                f"{instance.definition_path}: definition key {definition.key!r} "
                f"does not match instance key {instance.key!r}"
            )
        if definition.wiring is None:
            raise ValueError(
                f"{instance.definition_path}: wiring is required as the canonical "
                "scenario analysis-selection contract"
            )
        if instance.stack_overlay.removed_module_ids or instance.stack_overlay.replaced_module_ids:
            raise ValueError(
                f"MISSION.yaml: scenario {instance.key!r} duplicates analysis selection in "
                "stack_overlay; declare inactive_modules in the scenario wiring manifest only"
            )
        analysis_overlay = ScenarioStackOverlay(
            removed_module_ids=definition.wiring.inactive_modules,
        )

        factory = instance.factory_projection
        mission_concept = mission_concepts.get(instance.mission_concept)
        if mission_concept is None:
            raise ValueError(
                f"MISSION.yaml: scenario {instance.key.slug!r} references unknown "
                f"mission_concept {instance.mission_concept!r}"
            )
        if mission_concept.get("architecture") != factory.architecture:
            raise ValueError(
                f"MISSION.yaml: scenario {instance.key.slug!r} expects architecture "
                f"{factory.architecture!r}, but mission_concept "
                f"{instance.mission_concept!r} declares {mission_concept.get('architecture')!r}"
            )
        configuration_sources = _dedupe_sources(
            _portable_path(mission_path),
            instance.definition_path,
            *instance.catalogue_sources,
        )
        canonical = {
            "definition": _canonical_definition_payload(definition),
            "instance": instance.model_dump(mode="json"),
        }
        content_hash = hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        compiled.append(
            CompiledLegacyScenario(
                resolved=ResolvedScenario(
                    key=instance.key,
                    definition=definition,
                    instance=instance,
                    configuration_sources=configuration_sources,
                    content_hash=content_hash,
                ),
                legacy_architecture=factory.architecture,
                selection=instance.key.model_dump(mode="json"),
                legacy_block=mission_concept,
                analysis_overlay=analysis_overlay,
            )
        )
    defaults_by_family: dict[str, int] = {}
    instances_by_family: dict[str, int] = {}
    for scenario in compiled:
        family = scenario.resolved.instance.scenario_family
        instances_by_family[family] = instances_by_family.get(family, 0) + 1
        defaults_by_family[family] = defaults_by_family.get(family, 0) + int(
            scenario.resolved.instance.family_default
        )
    invalid_defaults = {
        family: defaults_by_family.get(family, 0)
        for family in instances_by_family
        if defaults_by_family.get(family, 0) != 1
    }
    if invalid_defaults:
        raise ValueError(
            "MISSION.yaml: each scenario_family requires exactly one family_default; "
            f"invalid counts: {invalid_defaults}"
        )
    return tuple(compiled)


def _canonical_definition_payload(definition: ScenarioDefinition) -> dict[str, Any]:
    """Keep empty optional contracts out of existing scenario identities."""
    payload = definition.model_dump(mode="json")
    legacy_adapter_contract = payload.get("legacy_adapter_contract")
    if legacy_adapter_contract == {"adapters": []}:
        payload.pop("legacy_adapter_contract", None)
    phases = payload.get("phases")
    if isinstance(phases, list):
        for phase in phases:
            if isinstance(phase, dict) and phase.get("state") == {}:
                phase.pop("state", None)
    return payload


def validate_claim_coverage(
    scenario: CompiledLegacyScenario,
    modules: Iterable[Any],
    *,
    configuration_sources: Iterable[str],
) -> None:
    """Reject unresolved current-success claims or missing compiler provenance."""
    sources = tuple(source for source in configuration_sources if source)
    if not sources:
        raise ValueError("scenario coverage requires configuration sources")
    selected_outputs = {
        output
        for module in modules
        for output in module.spec.outputs
    }
    selected_outputs.update(
        binding.output_id
        for binding in scenario.resolved.definition.native_output_contract.bindings
    )
    not_applicable_claim_ids = {
        entry.claim_id
        for entry in scenario.resolved.definition.success.not_applicable
    }
    for claim in scenario.resolved.definition.success.claims:
        if claim.id in not_applicable_claim_ids:
            continue
        missing = set(claim.required_outputs) - selected_outputs
        if missing:
            raise ValueError(
                f"scenario claim {claim.id!r} has no selected output: {sorted(missing)}"
            )


def _mission_concepts(value: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("MISSION.yaml.missions must be a list")
    concepts: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(value):
        concept = _mapping(item, f"MISSION.yaml.missions[{index}]")
        name = concept.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"MISSION.yaml.missions[{index}].name must be a non-empty string")
        if name in concepts:
            raise ValueError(f"MISSION.yaml.missions contains duplicate name {name!r}")
        concepts[name] = concept
    return concepts


def _definition_path(mission_path: Path, configured_path: str) -> Path:
    path = mission_path.parent / configured_path
    if path.is_file():
        return path
    # Tests and programme overlays commonly copy MISSION.yaml outside the project
    # while continuing to use its shared repository catalogue/descriptor registry.
    project_path = Path(configured_path)
    if project_path.is_file():
        return project_path
    raise FileNotFoundError(f"scenario definition not found: {configured_path}")


def _portable_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(path)


def _dedupe_sources(*sources: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(source for source in sources if source))


def _mapping(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be a mapping")
    return value
