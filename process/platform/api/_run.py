"""Run-level projections: summary response, selection defaults, plot concept.

Serves the meta routes (/, /healthz, run summary, modules, results) and the
scenario-selection rerun rather than any single evidence board."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from analyses.structures.entry_tps_fidelity import (
    TPS_METHOD_ENGINEERING_CORRELATION,
    resolve_tps_method,
)
from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ASSERTED_PROFILE,
    resolve_thermal_fidelity,
)
from process.biology.envelopes import (
    MISSION_ENVELOPE_SENTINEL,
    resolve_effective_envelope,
    selectable_envelope_names,
)
from process.platform.api._closure import (
    _status_counts,
)
from process.platform.api._constants import (
    _ENTRY_TPS_FIDELITY_METHODS,
    _THERMAL_FIDELITY_METHODS,
    _TPS_MATERIAL_CANDIDATES,
)
from process.platform.api._entry import (
    _extract_selected_tps_material,
)
from process.platform.api._selection import (
    _resolve_orbit_access_context,
)
from process.platform.api._support import (
    _arch_to_concept,
    _as_nonempty_str,
    _find_mission_entry,
    _resolve_uq_mode,
)
from process.platform.api.compatibility import (
    build_analysis_stack_summary,
)
from process.platform.api.models import (
    RunSummaryResponse,
    RunSummaryV2Response,
    ScenarioIdentityResponse,
)
from process.platform.api.plots import (
    concept_from_candidates,
)
from process.platform.result_store import ResultStore
from process.platform.run_context import build_active_workspace_run_context
from process.platform.scenario_compiler import compile_legacy_scenarios
from schema.scenario_context import ScenarioRunContext
from schema.scenario_model import ScenarioKey


def _execution_profile_summary(run_metadata: dict[str, Any]) -> dict[str, Any] | None:
    raw = run_metadata.get("execution_profile")
    if not isinstance(raw, dict):
        return None
    total_ms = raw.get("total_ms")
    top_modules = raw.get("top_modules")
    summary: dict[str, Any] = {}
    if isinstance(total_ms, int | float):
        summary["total_ms"] = int(total_ms)
    if isinstance(top_modules, list) and top_modules:
        top = top_modules[0]
        if isinstance(top, dict):
            module_id = top.get("module_id")
            elapsed_ms = top.get("elapsed_ms")
            if isinstance(module_id, str):
                summary["top_module_id"] = module_id
            if isinstance(elapsed_ms, int | float):
                summary["top_module_elapsed_ms"] = int(elapsed_ms)
    return summary or None


def _scenario_content_hash_for_selection(
    *,
    selection: dict[str, Any],
    mission_path: Path,
) -> str:
    """Resolve the selected scenario content hash from the compiled scenario inventory."""
    scenario_slug = selection.get("scenario_slug")
    scenario_configuration = selection.get("scenario_configuration")
    if bool(scenario_slug) != bool(scenario_configuration):
        raise ValueError("scenario_slug and scenario_configuration must be supplied together")
    try:
        compiled = compile_legacy_scenarios(mission_path)
    except ValueError as exc:
        if "scenario_instances is required" not in str(exc):
            raise
        # Isolated v1 API fixtures may use a stub runner without an authored
        # scenario inventory. Hashing their source retains cache invalidation;
        # production inputs remain subject to the compiler's strict contract.
        return hashlib.sha256(mission_path.read_bytes()).hexdigest()
    for scenario in compiled:
        if scenario_slug and scenario.resolved.key == ScenarioKey(
            slug=str(scenario_slug),
            configuration=str(scenario_configuration),
        ):
            return scenario.resolved.content_hash
    raise ValueError(
        "no compiled scenario matches selection "
        f"{ScenarioKey(slug=str(scenario_slug), configuration=str(scenario_configuration))!r}"
    )


def _run_summary_response(
    store: ResultStore,
    *,
    mission: dict[str, Any] | None = None,
) -> RunSummaryResponse:
    run_metadata = dict(store.run_metadata or {})
    if isinstance(mission, dict):
        run_metadata = _enrich_run_metadata_with_orbit_access(
            run_metadata=run_metadata,
            mission=mission,
            stack_metadata=store.stack_metadata,
        )
    else:
        run_metadata["analysis_stack"] = build_analysis_stack_summary(
            run_metadata=run_metadata,
            stack_metadata=store.stack_metadata or {},
        ).model_dump(mode="json")
    selected_scenario = run_metadata.get("selected_scenario")
    available_scenarios = run_metadata.get("available_scenarios")
    return RunSummaryResponse(
        run_metadata=run_metadata,
        stack_metadata=store.stack_metadata,
        result_count=len(store.records),
        status_counts=_status_counts(store.records),
        warning_count=len(store.warnings),
        error_count=len(store.errors),
        selected_scenario=selected_scenario if isinstance(selected_scenario, dict) else None,
        available_scenarios=(
            [entry for entry in available_scenarios if isinstance(entry, dict)]
            if isinstance(available_scenarios, list)
            else []
        ),
    )


def _default_entry_tps_fidelity_from_mission(mission: dict[str, Any]) -> str:
    methods = mission.get("methods")
    if isinstance(methods, dict):
        thermal = methods.get("thermal")
        if isinstance(thermal, dict):
            raw = thermal.get("tps_sizing_method")
            if isinstance(raw, str):
                normalized = _normalize_entry_tps_fidelity(raw)
                if normalized:
                    return normalized
    return TPS_METHOD_ENGINEERING_CORRELATION


def _normalize_entry_tps_fidelity(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""
    normalized = resolve_tps_method(value).effective_method
    return normalized if normalized in _ENTRY_TPS_FIDELITY_METHODS else ""


def _enrich_run_metadata_with_orbit_access(
    *,
    run_metadata: dict[str, Any],
    mission: dict[str, Any],
    stack_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    enriched = dict(run_metadata)
    stack_defaults = _stack_selection_defaults(stack_metadata or {})
    selected_architecture = str(enriched.get("selected_architecture") or "unknown")
    selected_concept = str(enriched.get("selected_concept") or "")
    mission_entry = (
        _find_mission_entry(
            mission=mission,
            selected_architecture=selected_architecture,
            selected_concept=selected_concept,
        )
        or {}
    )
    orbit_context = _resolve_orbit_access_context(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=enriched,
    )
    enriched["available_launch_vehicles"] = orbit_context["launch_vehicle_options"]
    enriched["selected_launch_vehicle"] = orbit_context["selected_launch_vehicle"]
    enriched["available_launch_providers"] = orbit_context["launch_provider_options"]
    enriched["selected_launch_provider"] = orbit_context["selected_launch_provider"]
    enriched["available_host_platforms"] = orbit_context["host_platform_options"]
    enriched["selected_host_platform_key"] = orbit_context["selected_host_platform_key"]
    enriched["available_entry_tps_fidelity_methods"] = list(_ENTRY_TPS_FIDELITY_METHODS)
    enriched["available_thermal_fidelities"] = list(_THERMAL_FIDELITY_METHODS)
    stack_default_fidelity = _normalize_entry_tps_fidelity(
        str(stack_defaults.get("entry_tps_fidelity") or "")
    )
    selected_fidelity = _normalize_entry_tps_fidelity(
        str(enriched.get("selected_entry_tps_fidelity") or "")
    )
    enriched["selected_entry_tps_fidelity"] = (
        selected_fidelity
        or stack_default_fidelity
        or _default_entry_tps_fidelity_from_mission(mission)
    )
    stack_default_thermal_fidelity = resolve_thermal_fidelity(
        str(stack_defaults.get("thermal_fidelity") or "")
    ).effective_method
    selected_thermal_fidelity = resolve_thermal_fidelity(
        str(enriched.get("selected_thermal_fidelity") or "")
    ).effective_method
    enriched["selected_thermal_fidelity"] = (
        selected_thermal_fidelity
        or stack_default_thermal_fidelity
        or THERMAL_FIDELITY_ASSERTED_PROFILE
    )
    available_tps_materials = _available_tps_materials(mission_entry)
    stack_default_material = _normalize_selected_tps_material(
        str(stack_defaults.get("selected_tps_material") or ""),
        available=available_tps_materials,
    )
    enriched["available_tps_materials"] = list(available_tps_materials)
    selected_tps_material = _normalize_selected_tps_material(
        str(enriched.get("selected_tps_material") or ""),
        available=available_tps_materials,
    )
    if not selected_tps_material:
        selected_tps_material = stack_default_material
    if not selected_tps_material:
        selected_tps_material = _normalize_selected_tps_material(
            str(_extract_selected_tps_material(mission_entry) or ""),
            available=available_tps_materials,
        )
    if not selected_tps_material and available_tps_materials:
        selected_tps_material = available_tps_materials[0]
    enriched["selected_tps_material"] = selected_tps_material
    available_envelopes = selectable_envelope_names()
    selected_requirement_envelope = _as_nonempty_str(
        enriched.get("selected_requirement_envelope")
    )
    if (
        selected_requirement_envelope not in available_envelopes
        and selected_requirement_envelope != MISSION_ENVELOPE_SENTINEL
    ):
        selected_requirement_envelope = None
    if not selected_requirement_envelope:
        selected_requirement_envelope = MISSION_ENVELOPE_SENTINEL
    vehicle = mission_entry.get("vehicle")
    payload = vehicle.get("payload") if isinstance(vehicle, dict) else {}
    resolved_envelope = resolve_effective_envelope(
        payload,
        (
            selected_requirement_envelope
            if selected_requirement_envelope != MISSION_ENVELOPE_SENTINEL
            else None
        ),
    )
    enriched["available_requirement_envelopes"] = available_envelopes
    enriched["selected_requirement_envelope"] = selected_requirement_envelope
    enriched["selected_requirement_envelope_display_name"] = resolved_envelope.display_name
    enriched["selected_requirement_envelope_provenance"] = (
        resolved_envelope.provenance.value
    )
    if "uq_mode" not in enriched:
        enriched["uq_mode"] = _resolve_uq_mode(
            raw_uq_mode=None,
            stack_metadata=stack_metadata or {},
        )
    enriched["analysis_stack"] = build_analysis_stack_summary(
        run_metadata=enriched,
        stack_metadata=stack_metadata or {},
    ).model_dump(mode="json")
    return enriched


def _resolve_plot_concept(
    *,
    store: ResultStore,
    requested: str | None,
    mission: dict[str, Any] | None = None,
) -> str:
    available: list[str] = []
    if isinstance(mission, dict):
        for item in mission.get("missions", []):
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if isinstance(name, str):
                normalized = name.strip()
                if normalized and normalized not in available:
                    available.append(normalized)
    run_metadata = store.run_metadata or {}
    for concept_name in run_metadata.get("available_concepts") or []:
        if not isinstance(concept_name, str):
            continue
        normalized = concept_name.strip()
        if normalized and normalized not in available:
            available.append(normalized)

    candidates: list[str | None] = [
        requested,
        _arch_to_concept(str(run_metadata.get("selected_architecture") or "")),
        str(run_metadata.get("selected_concept") or ""),
        *(run_metadata.get("available_concepts") or []),
    ]
    if available:
        return concept_from_candidates(candidates=candidates, available=available)
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    raise HTTPException(status_code=500, detail="unable to resolve concept for plot request")


def _stack_selection_defaults(stack_metadata: dict[str, Any]) -> dict[str, Any]:
    defaults = stack_metadata.get("selection_defaults")
    if isinstance(defaults, dict):
        return defaults
    return {}


def _find_mission_entry_by_concept_name(
    *,
    mission: dict[str, Any],
    selected_concept: str,
) -> dict[str, Any] | None:
    return _find_mission_entry(
        mission=mission,
        selected_architecture="",
        selected_concept=selected_concept,
    )


def _available_tps_materials(mission_entry: dict[str, Any] | None) -> list[str]:
    materials = list(_TPS_MATERIAL_CANDIDATES)
    selected = _extract_selected_tps_material(mission_entry)
    normalized_selected = _normalize_selected_tps_material(
        str(selected or ""),
        available=materials,
    )
    if normalized_selected and normalized_selected not in materials:
        materials.append(normalized_selected)
    return materials


def _normalize_selected_tps_material(
    raw: str,
    *,
    available: list[str] | tuple[str, ...] | None = None,
) -> str:
    value = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not value:
        return ""
    options = list(available) if available else list(_TPS_MATERIAL_CANDIDATES)
    for option in options:
        if value.casefold() == option.casefold():
            return option
    return value


# Pure v2-boundary projections, lifted out of create_app in Arc B1: neither
# touches app.state, so both are plain module-level functions.
def _scenario_native_summary(summary: RunSummaryResponse) -> RunSummaryV2Response:
    """Project a v1-compatible summary through the scenario-native v2 boundary."""
    metadata = dict(summary.run_metadata)
    metadata.pop("selected_architecture", None)
    return RunSummaryV2Response(
        run_metadata=metadata,
        stack_metadata=summary.stack_metadata,
        result_count=summary.result_count,
        status_counts=summary.status_counts,
        warning_count=summary.warning_count,
        error_count=summary.error_count,
        selected_scenario=summary.selected_scenario,
        available_scenarios=summary.available_scenarios,
        selected_concept=str(metadata.get("selected_concept") or "unknown"),
        run_context=_active_workspace_run_context(
            run_metadata=metadata,
            stack_metadata=summary.stack_metadata,
        ),
    )


def _active_workspace_run_context(
    *,
    run_metadata: dict[str, Any],
    stack_metadata: dict[str, Any],
) -> ScenarioRunContext | None:
    derived = build_active_workspace_run_context(
        run_metadata=run_metadata,
        stack_metadata=stack_metadata,
    )
    stored = run_metadata.get("run_context")
    if stored is None:
        return derived
    validated = ScenarioRunContext.model_validate(stored)
    if validated != derived:
        raise ValueError("stored active workspace run context does not match current selection")
    return validated

def _selected_scenario_identity(
    run_metadata: dict[str, Any],
) -> ScenarioIdentityResponse | None:
    """Return well-formed scenario identity from result metadata, if available."""
    raw_scenario = run_metadata.get("selected_scenario")
    if not isinstance(raw_scenario, dict):
        return None
    try:
        return ScenarioIdentityResponse.model_validate(raw_scenario)
    except ValueError:
        return None
