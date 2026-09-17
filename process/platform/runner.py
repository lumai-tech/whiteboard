from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import yaml

from process.platform.context import AnalysisContext
from process.platform.coverage import build_analysis_coverage
from process.platform.data_access import CatalogueService, load_mission
from process.platform.graph_projection import NativeGraphExecutionRequest, build_graph_coverage
from process.platform.modules import default_modules
from process.platform.native_execution import NativeScenarioExecutionRegistry, TerminalAnalysisInputs
from process.platform.registry import AnalysisRegistry
from process.platform.result_store import ResultStore
from process.platform.run_context import (
    build_active_workspace_run_context,
    canonical_workspace_selection,
)
from process.platform.scenario_compiler import compile_legacy_scenarios, validate_claim_coverage
from process.platform.stack import apply_scenario_stack_overlay, load_stack
from process.platform.wiring import validate_execution_wiring
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.scenario_model import ScenarioFeature, ScenarioKey, derive_features


def _configuration_source_reference(path: Path) -> str:
    """Return a portable project-relative configuration reference when possible."""
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(path)


def _platform_option_key(option: Any) -> str:
    vendor = str(getattr(option, "vendor", "") or "").strip()
    model = str(getattr(option, "model", "") or "").strip()
    return f"{vendor}::{model}".strip(":")


def _selected_bus_state_override(
    *,
    mission: Any,
    scenario_features: frozenset[ScenarioFeature],
    selection: dict[str, Any],
) -> tuple[dict[str, object] | None, str | None]:
    """Map the selected bus catalogue entry into native carrier state.

    The graph descriptor owns topology and capsule state.  A bus selection owns the
    carrier state, so an explicit selection cannot leave Pioneer/Mira constants in
    the separation handover.
    """
    if ScenarioFeature.has_separation not in scenario_features:
        return None, None
    requested = selection.get("selected_host_platform_key")
    requested_key = str(requested).strip() if isinstance(requested, str) else ""
    candidates = tuple(getattr(mission, "spacecraft_bus_options", None) or ())
    selected = next(
        (option for option in candidates if _platform_option_key(option) == requested_key),
        candidates[0] if candidates else None,
    )
    if selected is None:
        return None, None
    state: dict[str, object] = {}
    fields = {
        "mass_kg": "carrier_wet_mass_kg",
        "thermal_energy_j": "carrier_thermal_energy_j",
        "battery_energy_wh": "carrier_battery_energy_wh",
        "available_power_w": "avg_power_W",
        "navigation_covariance_trace_m2": "carrier_navigation_covariance_trace_m2",
        "payload_capacity_kg": "max_payload_mass_kg",
    }
    for state_key, option_field in fields.items():
        value = getattr(selected, option_field, None)
        if value is not None:
            state[state_key] = float(value)
    return (state or None), _platform_option_key(selected) or None


def _normalise_platform_selection(
    *,
    mission: Any,
    scenario_features: frozenset[ScenarioFeature],
    requested_key: object,
    default_key: str | None,
) -> str | None:
    """Resolve a scenario-local platform selection and reject stale cross-scenario keys."""
    if ScenarioFeature.uses_host_regulated_thermal in scenario_features:
        candidates = tuple(getattr(mission, "cubesat_platforms", None) or ())
    elif ScenarioFeature.uses_onboard_power in scenario_features:
        candidates = tuple(getattr(mission, "spacecraft_bus_options", None) or ())
    else:
        return None
    keys = [_platform_option_key(option) for option in candidates]
    requested = str(requested_key).strip() if isinstance(requested_key, str) else ""
    if requested in keys:
        return requested
    if default_key and default_key in keys:
        return default_key
    return keys[0] if keys else None


def _load_parameter_catalogue(
    *,
    mission_path: Path,
    option_source: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    source_path, separator, fragment = option_source.partition("#")
    if not separator or fragment != "options":
        raise ValueError("propulsion option_source must reference a catalogue '#options' list")
    catalogue_path = (mission_path.parent / source_path).resolve()
    with catalogue_path.open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}
    if not isinstance(payload, dict):
        raise ValueError(f"parameter catalogue {source_path!r} must be a mapping")
    mission_basis = payload.get("mission_basis")
    raw_options = payload.get("options")
    if not isinstance(mission_basis, dict) or not isinstance(raw_options, list):
        raise ValueError(f"parameter catalogue {source_path!r} requires mission_basis and options")
    options = [dict(item) for item in raw_options if isinstance(item, dict)]
    if not options or any(not str(item.get("key") or "").strip() for item in options):
        raise ValueError(f"parameter catalogue {source_path!r} has invalid options")
    return dict(mission_basis), options


def _normalise_propulsion_selection(
    *,
    requested_key: object,
    default_key: str | None,
    options: list[dict[str, Any]],
) -> tuple[str, dict[str, Any]]:
    by_key = {str(item["key"]).strip(): item for item in options}
    requested = str(requested_key).strip() if isinstance(requested_key, str) else ""
    selected_key = requested if requested in by_key else default_key if default_key in by_key else next(iter(by_key))
    return selected_key, by_key[selected_key]


def _apply_propulsion_capability(
    *,
    onboard_capability: dict[str, object],
    mission_basis: dict[str, Any],
    option: dict[str, Any],
) -> dict[str, object]:
    capability = dict(onboard_capability)
    non_propulsive_mass_kg = float(mission_basis.get("vehicle_non_propulsive_mass_allocation_kg") or 0.0)
    propulsion_dry_mass = option.get("system_dry_mass_kg")
    propulsion_dry_mass_kg = float(propulsion_dry_mass) if propulsion_dry_mass is not None else None
    capability.update(
        {
            "vendor": option.get("vendor"),
            "model": option.get("model"),
            "selected_propulsion_system_key": str(option["key"]),
            "selected_propulsion_system_label": option.get("label"),
            "prop_system": option.get("prop_system"),
            "deorbit_execution_model": option.get("execution_model"),
            "isp_s": option.get("isp_s"),
            "max_prop_kg": option.get("propellant_mass_kg"),
            "thrust_N": option.get("thrust_N"),
            "burn_power_W": option.get("burn_power_W"),
            "total_impulse_capacity_Ns": option.get("total_impulse_Ns"),
            "propulsion_system_dry_mass_kg": propulsion_dry_mass_kg,
            "propulsion_system_wet_mass_kg": option.get("system_wet_mass_kg"),
            "propulsion_mass_basis_complete": propulsion_dry_mass_kg is not None,
            "dry_mass_kg": non_propulsive_mass_kg + (propulsion_dry_mass_kg or 0.0),
            "vehicle_non_propulsive_mass_allocation_kg": non_propulsive_mass_kg,
            "vehicle_mass_limit_kg": mission_basis.get("vehicle_mass_limit_kg"),
            "max_payload_mass_kg": mission_basis.get("payload_mass_limit_kg"),
            "total_mass_limit_kg": mission_basis.get("total_mass_limit_kg"),
            "avg_power_W": mission_basis.get("generated_power_allocation_W"),
            "power_allocation_basis": mission_basis.get("power_allocation_basis"),
            "propulsion_power_basis": option.get("power_basis"),
            "propulsion_source_url": option.get("source_url"),
            "propulsion_source_claim": option.get("source_claim"),
            "maturity": option.get("maturity"),
        }
    )
    downlink = mission_basis.get("downlink")
    if isinstance(downlink, dict):
        capability["onorbit_comms"] = {
            **dict(capability.get("onorbit_comms") or {}),
            "bus_link_type": downlink.get("link_type"),
            "allocated_downlink_kbps": downlink.get("allocated_downlink_kbps"),
            "contact_windows_per_day": downlink.get("contact_windows_per_day"),
            "contact_duration_min": downlink.get("contact_duration_min"),
            "storage_gb": downlink.get("storage_gb"),
            "source": downlink.get("source"),
        }
    return capability


class PlatformRunner:
    def __init__(
        self,
        registry: AnalysisRegistry | None = None,
        *,
        enforce_claim_coverage: bool | None = None,
        native_execution_registry: NativeScenarioExecutionRegistry | None = None,
    ) -> None:
        self.registry = registry or AnalysisRegistry(default_modules())
        self.enforce_claim_coverage = enforce_claim_coverage
        self.native_execution_registry = native_execution_registry or NativeScenarioExecutionRegistry.default()

    def run(
        self,
        mission_path: Path | str,
        stack_path: Path | str,
        selection: dict[str, Any] | None = None,
        *,
        native_graph_execution: NativeGraphExecutionRequest | None = None,
    ) -> ResultStore:
        run_started = perf_counter()
        step_timings: list[dict[str, Any]] = []
        module_timings: list[dict[str, Any]] = []

        def _record_step(step: str, started: float) -> None:
            step_timings.append(
                {
                    "step": step,
                    "elapsed_ms": max(0, int((perf_counter() - started) * 1000)),
                }
            )

        mission_path = Path(mission_path)
        stack_path = Path(stack_path)
        selection = selection or {}
        step_started = perf_counter()
        mission = load_mission(mission_path)
        _record_step("load_mission", step_started)
        step_started = perf_counter()
        stack = load_stack(stack_path)
        _record_step("load_stack", step_started)
        step_started = perf_counter()
        compiled_scenarios = compile_legacy_scenarios(mission_path)
        requested_slug = selection.get("scenario_slug")
        requested_configuration = selection.get("scenario_configuration")
        if (requested_slug is None) != (requested_configuration is None):
            raise ValueError("scenario_slug and scenario_configuration must be supplied together")
        if requested_slug is not None:
            requested_key = ScenarioKey(slug=str(requested_slug), configuration=str(requested_configuration))
            selected_scenario = next(
                (item for item in compiled_scenarios if item.resolved.key == requested_key),
                None,
            )
            if selected_scenario is None:
                raise ValueError(f"unknown scenario selection {requested_key!r}")
        else:
            raise ValueError("scenario_slug and scenario_configuration are required; non-scenario selection is retired")
        if selected_scenario is None:
            raise ValueError("no compiled scenario matches the requested selection")
        base_stack = stack
        stack = apply_scenario_stack_overlay(
            base_stack,
            selected_scenario.analysis_overlay,
            allow_absent_removed=(base_stack.name != "platform default representative stack"),
        )
        validate_execution_wiring(
            selected_scenario.resolved.definition,
            stack,
            enforce_module_ownership=(stack.name == "platform default representative stack"),
        )
        mission_concept = selected_scenario.resolved.instance.mission_concept
        concept = next((item for item in mission.missions if item.name == mission_concept), None)
        if concept is None:
            raise ValueError(f"scenario mission_concept {mission_concept!r} is not declared")
        _record_step("resolve_scenario_concept", step_started)
        step_started = perf_counter()
        selected_requirement_envelope = (
            str(selection.get("selected_requirement_envelope")).strip()
            if isinstance(selection.get("selected_requirement_envelope"), str)
            else ""
        )
        scenario_features = derive_features(selected_scenario.resolved.definition)
        selection = dict(selection)
        platform_control = next(
            (
                control
                for control in selected_scenario.resolved.instance.parameter_controls
                if control.selection_field == "selected_host_platform_key"
            ),
            None,
        )
        selected_platform_key = (
            _normalise_platform_selection(
                mission=mission,
                scenario_features=scenario_features,
                requested_key=selection.get("selected_host_platform_key"),
                default_key=platform_control.default_value,
            )
            if platform_control is not None
            else None
        )
        if selected_platform_key:
            selection["selected_host_platform_key"] = selected_platform_key
        else:
            selection.pop("selected_host_platform_key", None)
        onboard_capability = dict(selected_scenario.resolved.definition.onboard_capability)
        propulsion_control = next(
            (
                control
                for control in selected_scenario.resolved.instance.parameter_controls
                if control.selection_field == "selected_propulsion_system_key"
            ),
            None,
        )
        selected_propulsion_system_key: str | None = None
        available_propulsion_systems: list[dict[str, Any]] = []
        parameter_catalogue: dict[str, Any] = {}
        if propulsion_control is not None:
            mission_basis, propulsion_options = _load_parameter_catalogue(
                mission_path=mission_path,
                option_source=propulsion_control.option_source,
            )
            selected_propulsion_system_key, selected_propulsion = _normalise_propulsion_selection(
                requested_key=selection.get("selected_propulsion_system_key"),
                default_key=propulsion_control.default_value,
                options=propulsion_options,
            )
            selection["selected_propulsion_system_key"] = selected_propulsion_system_key
            onboard_capability = _apply_propulsion_capability(
                onboard_capability=onboard_capability,
                mission_basis=mission_basis,
                option=selected_propulsion,
            )
            available_propulsion_systems = propulsion_options
            parameter_catalogue = {
                "mission_basis": mission_basis,
                "selected_option": selected_propulsion,
            }
        else:
            selection.pop("selected_propulsion_system_key", None)
        if onboard_capability:
            selection["onboard_vehicle_capability"] = onboard_capability
        bus_state_override, native_platform_key = _selected_bus_state_override(
            mission=mission,
            scenario_features=scenario_features,
            selection=selection,
        )
        catalogue = CatalogueService(".")
        if native_graph_execution is None:
            native_graph_execution = self.native_execution_registry.request_for(
                selected_scenario.resolved.definition,
                terminal_inputs=TerminalAnalysisInputs(
                    mission=mission,
                    concept=concept,
                    selection=selection,
                    catalogue=catalogue,
                    selected_platform_key=selected_platform_key,
                    selected_propulsion_system_key=selected_propulsion_system_key,
                    parameter_catalogue=parameter_catalogue,
                    bus_state_override=bus_state_override or {},
                    terminal_dispositions=selected_scenario.resolved.definition.terminal_dispositions,
                ),
                bus_state_override=bus_state_override,
                selected_platform_key=native_platform_key,
            )
        store = ResultStore(
            run_metadata={
                "created_at": datetime.now(UTC).isoformat(),
                "mission_path": str(mission_path),
                "selected_concept": selected_scenario.resolved.instance.active_concept,
                "available_concepts": list(
                    dict.fromkeys(item.resolved.instance.active_concept for item in compiled_scenarios)
                ),
                "selected_scenario": selected_scenario.resolved.key.model_dump(mode="json"),
                "selected_scenario_content_hash": selected_scenario.resolved.content_hash,
                "selected_scenario_features": sorted(feature.value for feature in scenario_features),
                "scenario_parameter_controls": [
                    control.model_dump(mode="json")
                    for control in selected_scenario.resolved.instance.parameter_controls
                ],
                "workspace_selection": canonical_workspace_selection(selection),
                **({"onboard_vehicle_capability": onboard_capability} if onboard_capability else {}),
                **({"selected_host_platform_key": selected_platform_key} if selected_platform_key else {}),
                **(
                    {
                        "selected_propulsion_system_key": selected_propulsion_system_key,
                        "available_propulsion_systems": available_propulsion_systems,
                    }
                    if selected_propulsion_system_key
                    else {}
                ),
                "available_scenarios": [item.resolved.key.model_dump(mode="json") for item in compiled_scenarios],
                **(
                    {"selected_requirement_envelope": selected_requirement_envelope}
                    if selected_requirement_envelope
                    else {}
                ),
            },
            stack_metadata={
                **stack.model_dump(mode="json"),
                "base_stack": base_stack.model_dump(mode="json"),
                "applied_overlay": selected_scenario.analysis_overlay.model_dump(mode="json"),
                **(
                    {"wiring_manifest": selected_scenario.resolved.definition.wiring.model_dump(mode="json")}
                    if selected_scenario.resolved.definition.wiring is not None
                    else {}
                ),
            },
        )
        run_context = build_active_workspace_run_context(
            run_metadata=store.run_metadata,
            stack_metadata=store.stack_metadata,
        )
        if run_context is None:
            raise ValueError("platform run requires an active workspace scenario context")
        store.run_metadata["run_context"] = run_context.model_dump(mode="json")
        _record_step("init_result_store", step_started)
        if native_graph_execution is not None:
            step_started = perf_counter()
            graph_coverage = native_graph_execution.execute_and_project(store)
            store.run_metadata["native_graph_execution"] = {
                "mode": native_graph_execution.mode,
                "scenario_key": native_graph_execution.graph.definition.key.model_dump(mode="json"),
                "coverage_status": graph_coverage["status"],
            }
            _record_step("execute_native_graph", step_started)
        step_started = perf_counter()
        context = AnalysisContext(
            mission=mission,
            concept=concept,
            catalogue=catalogue,
            stack=stack,
            result_store=store,
            mission_path=mission_path,
            stack_path=stack_path,
            run_settings=selection,
            scenario_features=scenario_features,
            terminal_dispositions=selected_scenario.resolved.definition.terminal_dispositions,
        )
        _record_step("build_context", step_started)
        step_started = perf_counter()
        selected = self.registry.selected(stack.module_ids())
        configuration_sources = tuple(
            dict.fromkeys(
                (
                    *selected_scenario.resolved.configuration_sources,
                    _configuration_source_reference(stack_path),
                )
            )
        )
        if self.enforce_claim_coverage is not False and (
            self.enforce_claim_coverage is True or stack.name == "default"
        ):
            validate_claim_coverage(
                selected_scenario,
                selected,
                configuration_sources=configuration_sources,
            )
        _record_step("resolve_stack_modules", step_started)
        pending = list(selected)
        executed: set[str] = set()

        while pending:
            progressed = False
            for module in list(pending):
                missing = [
                    dep
                    for dep in module.spec.inputs
                    if "." in dep
                    and dep.split(".", 1)[0] in {"mission", "system", "regulatory", "safety", "programme", "shared"}
                    and not context.result_store.has(dep)
                    and self.registry.provides(dep)
                ]
                if missing:
                    continue
                module_started = perf_counter()
                record = self._evaluate_module(module, context)
                module_elapsed_ms = max(0, int((perf_counter() - module_started) * 1000))
                store.add(record)
                module_timings.append(
                    {
                        "module_id": module.spec.id,
                        "result_id": record.id,
                        "status": record.status.value,
                        "elapsed_ms": module_elapsed_ms,
                    }
                )
                executed.add(module.spec.id)
                pending.remove(module)
                progressed = True
            if progressed:
                continue
            for module in pending:
                missing = [
                    dep
                    for dep in module.spec.inputs
                    if self.registry.provides(dep) and not context.result_store.has(dep)
                ]
                store.add(
                    AnalysisResultRecord(
                        id=f"{module.spec.outputs[0] if module.spec.outputs else module.spec.id}.blocked",
                        module_id=module.spec.id,
                        status=AnalysisStatus.blocked,
                        warnings=[f"unresolved dependencies: {missing}"],
                        dependencies=missing,
                    )
                )
            break

        store.run_metadata["executed_modules"] = sorted(executed)
        store.run_metadata["analysis_coverage"] = build_analysis_coverage(
            modules=selected,
            result_store=store,
            configuration_sources=configuration_sources,
        )
        if native_graph_execution is not None:
            graph_coverage = build_graph_coverage(native_graph_execution.graph.definition, store)
            store.run_metadata["scenario_graph_execution"] = graph_coverage
            store.run_metadata["native_graph_execution"]["coverage_status"] = graph_coverage["status"]
        if module_timings:
            top_modules = sorted(module_timings, key=lambda row: int(row["elapsed_ms"]), reverse=True)[:5]
        else:
            top_modules = []
        store.run_metadata["execution_profile"] = {
            "runner": "process.platform.runner.PlatformRunner",
            "total_ms": max(0, int((perf_counter() - run_started) * 1000)),
            "steps": step_timings,
            "module_count": len(module_timings),
            "module_timings": module_timings,
            "top_modules": top_modules,
        }
        return store

    @staticmethod
    def _evaluate_module(module: Any, context: AnalysisContext) -> AnalysisResultRecord:
        try:
            missing_features = set(module.spec.requires_features) - set(context.scenario_features)
            if missing_features:
                result_id = module.spec.outputs[0] if module.spec.outputs else module.spec.id
                return AnalysisResultRecord(
                    id=result_id,
                    module_id=module.spec.id,
                    status=AnalysisStatus.not_applicable,
                    warnings=[
                        "missing scenario features: " + ", ".join(sorted(feature.value for feature in missing_features))
                    ],
                )
            if not module.applies_to(context):
                result_id = module.spec.outputs[0] if module.spec.outputs else module.spec.id
                return AnalysisResultRecord(
                    id=result_id,
                    module_id=module.spec.id,
                    status=AnalysisStatus.not_applicable,
                    warnings=["module applicability check returned false"],
                )
            return module.evaluate(context)
        except Exception as exc:  # noqa: BLE001
            result_id = module.spec.outputs[0] if module.spec.outputs else module.spec.id
            return AnalysisResultRecord(
                id=result_id,
                module_id=module.spec.id,
                status=AnalysisStatus.failed,
                warnings=[f"{type(exc).__name__}: {exc}"],
            )
