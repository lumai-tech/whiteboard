"""Scenario selection: the rerun endpoint that re-executes the stack and updates the active result store."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime

from fastapi import FastAPI, HTTPException, Query

from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ASSERTED_PROFILE,
    resolve_thermal_fidelity,
)
from process.biology.envelopes import (
    MISSION_ENVELOPE_SENTINEL,
    selectable_envelope_names,
)
from process.platform.api._run import (
    _available_tps_materials,
    _enrich_run_metadata_with_orbit_access,
    _execution_profile_summary,
    _find_mission_entry_by_concept_name,
    _normalize_entry_tps_fidelity,
    _normalize_selected_tps_material,
    _run_summary_response,
    _scenario_content_hash_for_selection,
    _scenario_native_summary,
    _stack_selection_defaults,
)
from process.platform.api._support import (
    _load_store,
    _load_yaml,
    _scenario_switch_cache_get,
    _scenario_switch_cache_put,
    _selection_cache_key,
    _store_from_payload,
)
from process.platform.api.models import (
    RunSummaryResponse,
    RunSummaryV2Response,
    ScenarioAnalysisCapabilityResponse,
    ScenarioCapabilitiesResponse,
    ScenarioCapabilityResponse,
    ScenarioDeclaredInputSetResponse,
    ScenarioIdentityResponse,
    ScenarioNativeOutputCapabilityResponse,
    ScenarioParameterControlCapabilityResponse,
    ScenarioTerminalPathCapabilityResponse,
    WorkspaceScenarioConfigurationResponse,
    WorkspaceScenarioFamilyResponse,
    WorkspaceSelectionOptionsResponse,
)
from process.platform.data_access import selection_for_scenario_family
from process.platform.scenario_capabilities import architecture_pattern, declared_input_sets
from process.platform.scenario_compiler import compile_legacy_scenarios
from process.platform.stack import apply_scenario_stack_overlay, load_stack
from process.platform.wiring import validate_execution_wiring
from process.platform.workspace_selection_catalogue import (
    WorkspaceSelectionCandidate,
    build_workspace_selection_catalogue,
)
from schema.scenario_model import ScenarioKey, TerminalDispositionKind


def register(app: FastAPI) -> None:
    """Register the scenario routes on the application instance."""

    @app.get(
        "/api/v2/workspace/selection-options",
        response_model=WorkspaceSelectionOptionsResponse,
    )
    def workspace_selection_options() -> WorkspaceSelectionOptionsResponse:
        """Project one stable-ID selector catalogue from the reviewed registry."""

        compiled = compile_legacy_scenarios(app.state.mission_path)
        catalogue = build_workspace_selection_catalogue(
            WorkspaceSelectionCandidate(
                family=scenario.resolved.instance.scenario_family,
                scenario_slug=scenario.resolved.key.slug,
                scenario_configuration=scenario.resolved.key.configuration,
                display_name=scenario.resolved.instance.active_concept,
                family_default=scenario.resolved.instance.family_default,
            )
            for scenario in compiled
        )
        return WorkspaceSelectionOptionsResponse(
            families=[
                WorkspaceScenarioFamilyResponse(
                    family=family.family,
                    default_scenario=ScenarioIdentityResponse(
                        slug=family.default_scenario_slug,
                        configuration=family.default_scenario_configuration,
                    ),
                    configurations=[
                        WorkspaceScenarioConfigurationResponse(
                            scenario=ScenarioIdentityResponse(
                                slug=configuration.scenario_slug,
                                configuration=configuration.scenario_configuration,
                            ),
                            display_name=configuration.display_name,
                        )
                        for configuration in family.configurations
                    ],
                )
                for family in catalogue
            ]
        )

    @app.get("/api/v2/scenarios", response_model=ScenarioCapabilitiesResponse)
    def scenario_capabilities() -> ScenarioCapabilitiesResponse:
        """Return the canonical scenario, terminal-path, and analysis inventory."""
        stack = load_stack(app.state.stack_path)
        module_specs = {
            module_id: app.state.platform_runner.registry.get(module_id).spec
            for module_id in stack.module_ids()
        }
        compiled = compile_legacy_scenarios(app.state.mission_path)
        rows: list[ScenarioCapabilityResponse] = []
        for scenario in compiled:
            definition = scenario.resolved.definition
            wiring = definition.wiring
            if wiring is None:  # Compiler already enforces this; keep projection fail-closed.
                raise ValueError(f"scenario {definition.key!r} has no wiring manifest")
            effective_stack = apply_scenario_stack_overlay(stack, scenario.analysis_overlay)
            validate_execution_wiring(definition, effective_stack)

            def analysis_rows(module_ids: tuple[str, ...]) -> list[ScenarioAnalysisCapabilityResponse]:
                projected: list[ScenarioAnalysisCapabilityResponse] = []
                for module_id in module_ids:
                    spec = module_specs.get(module_id)
                    if spec is None:
                        raise ValueError(f"scenario analysis module is not registered: {module_id}")
                    projected.append(
                        ScenarioAnalysisCapabilityResponse(
                            module_id=spec.id,
                            domain=spec.domain.value,
                            discipline=spec.discipline,
                            fidelity=spec.fidelity.value,
                            required_input_refs=list(spec.inputs),
                            output_ids=list(spec.outputs),
                            required_features=sorted(feature.value for feature in spec.requires_features),
                        )
                    )
                return projected

            rows.append(
                ScenarioCapabilityResponse(
                    scenario=ScenarioIdentityResponse(**definition.key.model_dump()),
                    family=scenario.resolved.instance.scenario_family,
                    family_default=scenario.resolved.instance.family_default,
                    architecture_pattern=architecture_pattern(definition),
                    return_objective=definition.policy.return_objective,
                    reuse=definition.policy.reuse,
                    body_roles={body.id: body.role for body in definition.bodies},
                    terminal_paths=[
                        ScenarioTerminalPathCapabilityResponse(
                            body_id=profile.body_id,
                            terminal_node_id=profile.terminal_node_id,
                            disposition_kind=profile.kind.value,
                            recovery_intent=(
                                "targeted_recovery"
                                if profile.kind is TerminalDispositionKind.controlled_recovery
                                else "none"
                            ),
                            recoverable=profile.kind is TerminalDispositionKind.controlled_recovery,
                            recovery_zone_ref=profile.recovery_zone_ref,
                        )
                        for profile in definition.terminal_dispositions
                    ],
                    active_analyses=analysis_rows(wiring.active_modules),
                    inactive_analyses=analysis_rows(wiring.inactive_modules),
                    native_outputs=[
                        ScenarioNativeOutputCapabilityResponse(
                            output_id=binding.output_id,
                            evidence_ids=list(binding.evidence_ids),
                        )
                        for binding in definition.native_output_contract.bindings
                    ],
                    declared_input_sets=[
                        ScenarioDeclaredInputSetResponse(
                            body_id=input_set.body_id,
                            phase_id=input_set.phase_id,
                            input_set_id=input_set.input_set_id,
                            parameter_paths=list(input_set.parameter_paths),
                        )
                        for input_set in declared_input_sets(definition)
                    ],
                    parameter_controls=[
                        ScenarioParameterControlCapabilityResponse(
                            control_id=control.id,
                            label=control.label,
                            surface=control.surface,
                            selection_field=control.selection_field,
                            option_source=control.option_source,
                            required=control.default_value is None,
                            default_value=control.default_value,
                        )
                        for control in scenario.resolved.instance.parameter_controls
                    ],
                )
            )

        selected_scenario = None
        if app.state.result_store_path.is_file():
            try:
                selected = _load_store(app.state.result_store_path).run_metadata.get("selected_scenario")
                if isinstance(selected, dict):
                    selected_scenario = ScenarioIdentityResponse.model_validate(selected)
            except (json.JSONDecodeError, ValueError):
                pass
        return ScenarioCapabilitiesResponse(
            selected_scenario=selected_scenario,
            scenarios=rows,
        )

    def scenario_select(
        concept: str = Query(..., min_length=1),
        launch_vehicle: str | None = Query(default=None),
        launch_provider: str | None = Query(default=None),
        host_platform_key: str | None = Query(default=None),
        propulsion_system_key: str | None = Query(default=None),
        requirement_envelope: str | None = Query(default=None),
        thermal_fidelity: str | None = Query(default=None),
        entry_tps_fidelity: str | None = Query(default=None),
        selected_tps_material: str | None = Query(default=None),
        tps_material: str | None = Query(default=None),
        scenario_slug: str | None = Query(default=None),
        scenario_configuration: str | None = Query(default=None),
    ) -> RunSummaryResponse:
        mission = _load_yaml(app.state.mission_path) or {}
        if not isinstance(mission, dict):
            mission = {}
        try:
            stack_spec = load_stack(app.state.stack_path)
            stack_defaults = _stack_selection_defaults(stack_spec.model_dump(mode="json"))
        except Exception:  # noqa: BLE001
            stack_defaults = {}
        scenario_slug_value = scenario_slug.strip() if isinstance(scenario_slug, str) else ""
        scenario_configuration_value = (
            scenario_configuration.strip() if isinstance(scenario_configuration, str) else ""
        )
        if bool(scenario_slug_value) != bool(scenario_configuration_value):
            raise HTTPException(
                status_code=400,
                detail="scenario_slug and scenario_configuration must be supplied together",
            )
        if scenario_slug_value:
            requested_key = ScenarioKey(
                slug=scenario_slug_value,
                configuration=scenario_configuration_value,
            )
            selected = next(
                (
                    item
                    for item in compile_legacy_scenarios(app.state.mission_path)
                    if item.resolved.key == requested_key
                ),
                None,
            )
            if selected is None:
                raise HTTPException(status_code=400, detail=f"unknown scenario {requested_key!r}")
            if concept != selected.resolved.instance.scenario_family:
                raise HTTPException(
                    status_code=400,
                    detail="selected scenario does not belong to the requested concept",
                )
            selection = {
                "scenario_slug": scenario_slug_value,
                "scenario_configuration": scenario_configuration_value,
            }
        else:
            try:
                selection = selection_for_scenario_family(
                    concept, mission_path=app.state.mission_path
                )
            except KeyError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        launch_vehicle_value = (
            launch_vehicle.strip() if isinstance(launch_vehicle, str) else ""
        )
        launch_provider_value = (
            launch_provider.strip() if isinstance(launch_provider, str) else ""
        )
        host_platform_key_value = (
            host_platform_key.strip() if isinstance(host_platform_key, str) else ""
        )
        propulsion_system_key_value = (
            propulsion_system_key.strip() if isinstance(propulsion_system_key, str) else ""
        )
        envelope_options = selectable_envelope_names()
        valid_envelope_values = {MISSION_ENVELOPE_SENTINEL, *envelope_options}
        requirement_envelope_value = (
            requirement_envelope.strip() if isinstance(requirement_envelope, str) else ""
        )
        mission_entry_for_selected_concept = _find_mission_entry_by_concept_name(
            mission=mission,
            selected_concept=concept,
        )
        if requirement_envelope_value:
            if requirement_envelope_value not in valid_envelope_values:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "unknown requirement envelope "
                        f"{requirement_envelope_value!r}; valid: {sorted(valid_envelope_values)}"
                    ),
                )
        else:
            persisted_selected = None
            try:
                persisted = _load_store(app.state.result_store_path)
                persisted_selected = persisted.run_metadata.get("selected_requirement_envelope")
            except (FileNotFoundError, json.JSONDecodeError, ValueError):
                persisted_selected = None
            if (
                isinstance(persisted_selected, str)
                and persisted_selected.strip()
            ):
                persisted_value = persisted_selected.strip()
                if persisted_value in envelope_options or persisted_value == MISSION_ENVELOPE_SENTINEL:
                    requirement_envelope_value = persisted_value
            else:
                requirement_envelope_value = MISSION_ENVELOPE_SENTINEL
        if not requirement_envelope_value:
            requirement_envelope_value = MISSION_ENVELOPE_SENTINEL
        thermal_fidelity_value = ""
        if isinstance(thermal_fidelity, str) and thermal_fidelity.strip():
            thermal_fidelity_value = resolve_thermal_fidelity(
                thermal_fidelity.strip()
            ).effective_method
        else:
            persisted_selected_thermal = None
            try:
                persisted = _load_store(app.state.result_store_path)
                persisted_selected_thermal = persisted.run_metadata.get("selected_thermal_fidelity")
            except (FileNotFoundError, json.JSONDecodeError, ValueError):
                persisted_selected_thermal = None
            if (
                isinstance(persisted_selected_thermal, str)
                and persisted_selected_thermal.strip()
            ):
                thermal_fidelity_value = resolve_thermal_fidelity(
                    persisted_selected_thermal.strip()
                ).effective_method
            else:
                thermal_fidelity_value = resolve_thermal_fidelity(
                    str(stack_defaults.get("thermal_fidelity") or "")
                ).effective_method
        if not thermal_fidelity_value:
            thermal_fidelity_value = THERMAL_FIDELITY_ASSERTED_PROFILE
        entry_tps_fidelity_value = _normalize_entry_tps_fidelity(
            entry_tps_fidelity.strip() if isinstance(entry_tps_fidelity, str) else ""
        )
        if not entry_tps_fidelity_value:
            entry_tps_fidelity_value = _normalize_entry_tps_fidelity(
                str(stack_defaults.get("entry_tps_fidelity") or "")
            )
        available_materials = _available_tps_materials(
            mission_entry_for_selected_concept
        )
        tps_material_raw = (
            selected_tps_material
            if isinstance(selected_tps_material, str) and selected_tps_material.strip()
            else tps_material
        )
        tps_material_value = _normalize_selected_tps_material(
            str(tps_material_raw or ""),
            available=available_materials,
        )
        if not tps_material_value:
            tps_material_value = _normalize_selected_tps_material(
                str(stack_defaults.get("selected_tps_material") or ""),
                available=available_materials,
            )
        if launch_vehicle_value:
            selection["selected_launch_vehicle"] = launch_vehicle_value
        if launch_provider_value:
            selection["selected_launch_provider"] = launch_provider_value
        if host_platform_key_value:
            selection["selected_host_platform_key"] = host_platform_key_value
        if propulsion_system_key_value:
            selection["selected_propulsion_system_key"] = propulsion_system_key_value
        if requirement_envelope_value:
            selection["selected_requirement_envelope"] = requirement_envelope_value
        if thermal_fidelity_value:
            selection["thermal_fidelity"] = thermal_fidelity_value
        if entry_tps_fidelity_value:
            selection["entry_tps_fidelity"] = entry_tps_fidelity_value
        if tps_material_value:
            selection["selected_tps_material"] = tps_material_value

        lock: threading.Lock = app.state.scenario_switch_lock
        scenario_content_hash = _scenario_content_hash_for_selection(
            selection=selection,
            mission_path=app.state.mission_path,
        )
        cache_key = _selection_cache_key(
            selection=selection,
            mission_path=app.state.mission_path,
            stack_path=app.state.stack_path,
            scenario_content_hash=scenario_content_hash,
        )
        with lock:
            cached_entry = _scenario_switch_cache_get(app, cache_key)
            if cached_entry is not None:
                store = _store_from_payload(
                    cached_entry.get("payload") or {},
                )
                execution_profile_summary = _execution_profile_summary(
                    dict(store.run_metadata or {})
                )
                cache_metadata = {
                    "hit": True,
                    "key": cache_key[:12],
                    "cached_at": (
                        cached_entry["cached_at"].isoformat()
                        if isinstance(cached_entry.get("cached_at"), datetime)
                        else None
                    ),
                    "ttl_seconds": int(app.state.scenario_switch_cache_ttl_seconds),
                    "scenario_content_hash": scenario_content_hash,
                    "execution_profile": execution_profile_summary,
                }
            else:
                run_start = time.perf_counter()
                store = app.state.platform_runner.run(
                    app.state.mission_path,
                    app.state.stack_path,
                    selection,
                )
                recompute_ms = int((time.perf_counter() - run_start) * 1000)
                execution_profile_summary = _execution_profile_summary(
                    dict(store.run_metadata or {})
                )
                cache_metadata = {
                    "hit": False,
                    "key": cache_key[:12],
                    "recompute_ms": recompute_ms,
                    "ttl_seconds": int(app.state.scenario_switch_cache_ttl_seconds),
                    "scenario_content_hash": scenario_content_hash,
                    "execution_profile": execution_profile_summary,
                }
                _scenario_switch_cache_put(
                    app,
                    cache_key=cache_key,
                    payload=store.payload().model_dump(mode="json"),
                )
            run_metadata = dict(store.run_metadata or {})
            if launch_vehicle_value:
                run_metadata["selected_launch_vehicle"] = launch_vehicle_value
            if launch_provider_value:
                run_metadata["selected_launch_provider"] = launch_provider_value
            if host_platform_key_value:
                run_metadata["selected_host_platform_key"] = host_platform_key_value
            if requirement_envelope_value:
                run_metadata["selected_requirement_envelope"] = requirement_envelope_value
            if thermal_fidelity_value:
                run_metadata["selected_thermal_fidelity"] = thermal_fidelity_value
            if entry_tps_fidelity_value:
                run_metadata["selected_entry_tps_fidelity"] = entry_tps_fidelity_value
            if tps_material_value:
                run_metadata["selected_tps_material"] = tps_material_value
            run_metadata["scenario_select_cache"] = cache_metadata
            store.run_metadata = _enrich_run_metadata_with_orbit_access(
                run_metadata=run_metadata,
                mission=mission,
                stack_metadata=store.stack_metadata,
            )
            store.write_json(app.state.result_store_path)
        return _run_summary_response(store, mission=mission)
    @app.post("/api/v2/scenario/select", response_model=RunSummaryV2Response)
    def scenario_select_v2(
        concept: str = Query(..., min_length=1),
        launch_vehicle: str | None = Query(default=None),
        launch_provider: str | None = Query(default=None),
        host_platform_key: str | None = Query(default=None),
        propulsion_system_key: str | None = Query(default=None),
        requirement_envelope: str | None = Query(default=None),
        thermal_fidelity: str | None = Query(default=None),
        entry_tps_fidelity: str | None = Query(default=None),
        selected_tps_material: str | None = Query(default=None),
        tps_material: str | None = Query(default=None),
        scenario_slug: str | None = Query(default=None),
        scenario_configuration: str | None = Query(default=None),
    ) -> RunSummaryV2Response:
        """Scenario-native selection contract; v1 retains the compatibility projection."""
        if not scenario_slug and not scenario_configuration:
            try:
                selection = selection_for_scenario_family(concept)
            except KeyError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=str(exc),
                ) from exc
            scenario_slug = selection["scenario_slug"]
            scenario_configuration = selection["scenario_configuration"]
        return _scenario_native_summary(
            scenario_select(
                concept=concept,
                launch_vehicle=launch_vehicle,
                launch_provider=launch_provider,
                host_platform_key=host_platform_key,
                propulsion_system_key=propulsion_system_key,
                requirement_envelope=requirement_envelope,
                thermal_fidelity=thermal_fidelity,
                entry_tps_fidelity=entry_tps_fidelity,
                selected_tps_material=selected_tps_material,
                tps_material=tps_material,
                scenario_slug=scenario_slug,
                scenario_configuration=scenario_configuration,
            )
        )
