from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import numpy as np
import yaml
from analyses.adcs.pointing_budget import compute_pointing_budget
from analyses.astrodynamics.deorbit import (
    compute_deorbit_authority_metrics,
    compute_deorbit_budget,
)
from analyses.astrodynamics.groundtrack import (
    descending_ground_track_azimuth_deg,
    rotate_along_cross_to_north_east,
)
from analyses.astrodynamics.reentry_control_profile import (
    derive_reentry_control_profile,
)
from analyses.astrodynamics.entry_corridor import compute_entry_corridor
from analyses.astrodynamics.destructive_entry import compute_destructive_entry
from analyses.astrodynamics.orbital_decay import (
    is_continuous_thrust,
    spiral_reentry_days,
)
from analyses.astrodynamics.orbit import orbital_period
from analyses.astrodynamics.recovery_targeting import compute_recovery_targeting
from analyses.astrodynamics.trajectory import integrate_3dof, smith_ballistic_fast
from analyses.astrodynamics.visibility import compute_contact_windows
from analyses.comms.data_budget import compute_data_budget
from analyses.cost.cost import parametric_cost
from analyses.launch_integration.burden import LaunchIntegrationAnalysis
from analyses.power.power import eclipse_fraction, size_battery, size_solar_array
from analyses.power.power_budget import compute_power_modes
from analyses.regulatory.checklist import RegulatoryAnalysis
from analyses.requirements_risk.risk import risk_score
from analyses.structures.entry_tps_fidelity import (
    TPS_METHOD_CMA_CHARRING,
    TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    TPS_METHOD_DEC_BRAUN_DECOMPOSING,
    TPS_METHOD_ENGINEERING_CORRELATION,
    TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
    estimate_tps_sizing,
    integrate_heat_load,
    resolve_tps_method,
    simulate_tps_response,
    size_decomposing_plus_recession_to_bondline_limit,
    size_insulation_plus_recession_to_bondline_limit,
    tps_method_metadata,
    selectable_tps_methods,
)
from analyses.structures.tps_decomposition import parse_decomposing_material_model
from analyses.structures.tps_l2_contract import (
    missing_l2_material_field_paths,
    required_l2_material_field_paths,
)
from analyses.structures.mass import closed_loop
from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
    THERMAL_FIDELITY_ASSERTED_PROFILE,
    resolve_thermal_fidelity,
    selectable_thermal_fidelities,
    thermal_fidelity_metadata,
)
from analyses.thermal_orbital import (
    HostBoundaryOptics,
    HostBoundaryProvider,
    HostProfile,
    StandardCase,
    compute_orbital_thermal,
    compute_thermal_margin,
    default_biology_setpoint_K,
    first_limit_crossing_time_s,
    load_coupling_params,
    load_node_params,
    standard_case_catalogue,
)
from schema.analysis_contracts import (
    AnalysisDomain,
    AnalysisFidelity,
    AnalysisModuleSpec,
    AnalysisResultRecord,
    AnalysisStatus,
)
from schema.scenario_model import ScenarioFeature, TerminalDispositionKind

from process.biology.envelopes import resolve_effective_envelope
from process.platform.context import AnalysisContext
from process.platform.types import AnalysisModule


def _blocked(
    *,
    result_id: str,
    module_id: str,
    message: str,
    dependencies: list[str] | None = None,
) -> AnalysisResultRecord:
    return AnalysisResultRecord(
        id=result_id,
        module_id=module_id,
        status=AnalysisStatus.blocked,
        warnings=[message],
        dependencies=dependencies or [],
    )


def _as_float(value: Any, default: float | None = None) -> float:
    if value is None:
        if default is None:
            raise ValueError("missing numeric value")
        return default
    if hasattr(value, "value"):
        return float(value.value)
    return float(value)


_THERMAL_GRADIENT_NUMERICAL_ZERO_K = 1e-12
_THERMAL_TIME_TIE_TOLERANCE_S = 1e-6


def _thermal_sample_gradient_k(
    dynamic_node_ids: list[int], temperatures_k: np.ndarray,
) -> float | None:
    """Return the sample-node gradient with numerical zero canonicalised.

    The gradient is a non-negative presentation value.  Equal nodes can acquire
    sub-picokelvin residue from platform-dependent floating-point solver paths;
    publish that physically-zero value as an exact zero so result-store baselines
    remain portable without broadening their comparator tolerance.
    """
    if 1 not in dynamic_node_ids or 2 not in dynamic_node_ids:
        return None
    sample_idx_1 = dynamic_node_ids.index(1)
    sample_idx_2 = dynamic_node_ids.index(2)
    gradient_k = float(
        np.max(np.abs(temperatures_k[sample_idx_1, :] - temperatures_k[sample_idx_2, :]))
    )
    return 0.0 if gradient_k < _THERMAL_GRADIENT_NUMERICAL_ZERO_K else gradient_k


def _stable_minimum_thermal_case(
    candidates: list[tuple[str, float]],
) -> tuple[str, float]:
    """Select the first case within numerical tolerance of the raw minimum.

    Symmetric hot/cold cases can produce crossing times that differ only by solver
    residue under load. Preserve canonical case order when the difference is below
    one microsecond; materially lower margins still control.
    """
    minimum_margin_s = min(margin_s for _, margin_s in candidates)
    return next(
        candidate
        for candidate in candidates
        if candidate[1] <= minimum_margin_s + _THERMAL_TIME_TIE_TOLERANCE_S
    )


def _shared_orbit_alt_km(context: AnalysisContext) -> float:
    return _as_float(context.mission.shared.orbit_alt_km)


def _shared_inclination_deg(context: AnalysisContext) -> float:
    return _as_float(context.mission.shared.inclination_deg, 97.5)


def _shared_eip_fpa_deg(context: AnalysisContext) -> float:
    return _as_float(context.mission.shared.eip_fpa_deg, -1.8)


def _recovery_target_lat_deg(context: AnalysisContext) -> float | None:
    """Return a recovery aim-point latitude only for one controlled body.

    The legacy singleton modules do not have a body identifier.  They therefore
    cannot safely use a scenario-wide recovery zone when a scenario has a
    passive/burn-dictated body or multiple terminal bodies.  Native handlers own
    the body-scoped path; until their consumer migration is complete, shared
    calculations use an untargeted equatorial reference instead.
    """
    profiles = context.terminal_dispositions
    if len(profiles) != 1 or profiles[0].kind is not TerminalDispositionKind.controlled_recovery:
        return None
    zone = context.mission.recovery_zone
    return float(zone.centre_lat_deg) if zone is not None else None


def _ground_track_coordinate_reference_lat_deg(target_lat_deg: float | None) -> float:
    """Return the latitude used to orient local dispersion axes.

    An untargeted entry has no recovery aim point, but the local north/east
    covariance rotation still needs a stable coordinate reference.  The equator
    is used solely as that neutral mathematical reference and is exported
    separately from the (absent) recovery target.
    """
    return target_lat_deg if target_lat_deg is not None else 0.0


_SAFETY_CASE_CATALOGUE_BY_SCENARIO = {
    ("hosted_reentry", "data_only"): "hosted_demonstrator",
    ("upper_stage_entry_demo", "nominal"): "upper_stage_demonstrator",
    ("bus_capsule_return", "pioneer"): "return_vehicle",
    ("bus_capsule_return", "mira"): "return_vehicle",
    ("integrated_return_vehicle", "replaceable_tps"): "return_vehicle",
    ("integrated_return_vehicle", "reusable_tps"): "return_vehicle",
}


def _safety_case_catalogue_key(context: AnalysisContext) -> str:
    """Resolve the archived safety-case source from canonical scenario identity."""
    scenario_key = (
        str(context.run_settings.get("scenario_slug") or ""),
        str(context.run_settings.get("scenario_configuration") or ""),
    )
    try:
        return _SAFETY_CASE_CATALOGUE_BY_SCENARIO[scenario_key]
    except KeyError as exc:
        raise ValueError(f"no safety-case catalogue mapping for scenario {scenario_key!r}") from exc


_ARCH_TO_FILINGS_ID = {
    "stage_ride": "stage_ride",
    "hosted_cubelab_iod": "hosted_iod",
    "free_flyer_tug": "ff_tug",
    "free_flyer_bus": "ff_bus",
    "free_flyer_inhouse": "ff_inhouse",
}

_DEFAULT_MAX_BURN_PER_MANEUVER_S = 900.0
def _platform_option_key(vendor: str | None, model: str | None) -> str:
    vendor_part = (vendor or "").strip()
    model_part = (model or "").strip()
    key = f"{vendor_part}::{model_part}".strip(":")
    key = re.sub(r"\s+", " ", key).strip()
    return key


def _candidate_block_order(features: frozenset[ScenarioFeature]) -> tuple[str, ...]:
    if ScenarioFeature.uses_host_regulated_thermal in features:
        return ("cubesat_platforms",)
    if {
        ScenarioFeature.uses_free_surface_thermal,
        ScenarioFeature.uses_onboard_power,
    }.issubset(features):
        return ("spacecraft_bus_options",)
    return ("spacecraft_bus_options", "cubesat_platforms")


def _deorbit_isp_s(
    features: frozenset[ScenarioFeature], platform_isp_s: float | None = None
) -> float | None:
    """Return active-propulsion Isp unless the declared services are provider-only."""
    if (
        ScenarioFeature.uses_provider_supplied_service in features
        and ScenarioFeature.uses_onboard_power not in features
    ):
        return None
    return platform_isp_s or 220.0


def _select_platform_candidate(context: AnalysisContext) -> tuple[Any | None, str | None]:
    preferred_key_raw = context.run_settings.get("selected_host_platform_key")
    preferred_key = str(preferred_key_raw).strip() if isinstance(preferred_key_raw, str) else ""
    if not preferred_key:
        onboard = context.run_settings.get("onboard_vehicle_capability")
        if isinstance(onboard, dict) and onboard:
            return SimpleNamespace(**onboard), None
        return None, None
    candidate_groups: list[tuple[Any, str]] = []
    for block_name in _candidate_block_order(context.scenario_features):
        entries = getattr(context.mission, block_name, None) or []
        for option in entries:
            candidate_groups.append((option, block_name))

    if preferred_key:
        for option, _block_name in candidate_groups:
            key = _platform_option_key(
                getattr(option, "vendor", None),
                getattr(option, "model", None),
            )
            if key and key == preferred_key:
                return option, key

    return None, None


def _uses_selected_platform(context: AnalysisContext) -> bool:
    """Return whether the scenario declares an external selected-platform service."""
    selected = context.run_settings.get("selected_host_platform_key")
    return isinstance(selected, str) and bool(selected.strip())


def _uses_onboard_vehicle_capability(context: AnalysisContext) -> bool:
    onboard = context.run_settings.get("onboard_vehicle_capability")
    return isinstance(onboard, dict) and bool(onboard)


def _has_native_entry_descent_evidence(context: AnalysisContext) -> bool:
    """Return whether any body supplied the native geographic-entry seam."""
    return any(record.id.startswith("mission.entry_descent.") for record in context.result_store.records)


def _platform_integration_cost_gbp(platform_option: Any | None) -> float | None:
    raw = getattr(platform_option, "integration_cost_gbp", None) if platform_option else None
    if not isinstance(raw, dict):
        return None
    total = _as_optional_float(raw.get("total_est"))
    if total is not None:
        return float(total)
    components = (
        _as_optional_float(raw.get("icd_engineering")),
        _as_optional_float(raw.get("acceptance_testing")),
        _as_optional_float(raw.get("integration_management")),
    )
    resolved = [value for value in components if value is not None]
    return float(sum(resolved)) if resolved else None


def _resolve_host_interface_temperature_range_k(
    context: AnalysisContext,
) -> tuple[float | None, float | None, str]:
    def _read_float(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    run_settings = context.run_settings if isinstance(context.run_settings, dict) else {}
    override_pairs_k = (
        ("host_interface_min_K", "host_interface_max_K"),
        ("payload_host_interface_min_K", "payload_host_interface_max_K"),
    )
    for min_key, max_key in override_pairs_k:
        min_value = _read_float(run_settings.get(min_key))
        max_value = _read_float(run_settings.get(max_key))
        if min_value is not None and max_value is not None:
            return (
                float(min(min_value, max_value)),
                float(max(min_value, max_value)),
                f"run_settings.{min_key}/{max_key}",
            )

    override_pairs_c = (
        ("host_interface_min_C", "host_interface_max_C"),
        ("payload_host_interface_min_C", "payload_host_interface_max_C"),
    )
    for min_key, max_key in override_pairs_c:
        min_value_c = _read_float(run_settings.get(min_key))
        max_value_c = _read_float(run_settings.get(max_key))
        if min_value_c is not None and max_value_c is not None:
            low_c = float(min(min_value_c, max_value_c))
            high_c = float(max(min_value_c, max_value_c))
            return low_c + 273.15, high_c + 273.15, f"run_settings.{min_key}/{max_key}"

    payload = context.concept.vehicle.payload if context.concept.vehicle is not None else None
    biology_requirements = (
        payload.biological_requirements if payload is not None else None
    )
    biology = dict(biology_requirements) if isinstance(biology_requirements, dict) else {}
    biology_pairs_k = (
        ("host_interface_min_K", "host_interface_max_K"),
        ("payload_host_interface_min_K", "payload_host_interface_max_K"),
        ("host_boundary_min_K", "host_boundary_max_K"),
    )
    for min_key, max_key in biology_pairs_k:
        min_value = _read_float(biology.get(min_key))
        max_value = _read_float(biology.get(max_key))
        if min_value is not None and max_value is not None:
            return (
                float(min(min_value, max_value)),
                float(max(min_value, max_value)),
                f"mission.payload.biological_requirements.{min_key}/{max_key}",
            )

    biology_pairs_c = (
        ("host_interface_min_C", "host_interface_max_C"),
        ("payload_host_interface_min_C", "payload_host_interface_max_C"),
        ("host_boundary_min_C", "host_boundary_max_C"),
    )
    for min_key, max_key in biology_pairs_c:
        min_value_c = _read_float(biology.get(min_key))
        max_value_c = _read_float(biology.get(max_key))
        if min_value_c is not None and max_value_c is not None:
            low_c = float(min(min_value_c, max_value_c))
            high_c = float(max(min_value_c, max_value_c))
            return (
                low_c + 273.15,
                high_c + 273.15,
                f"mission.payload.biological_requirements.{min_key}/{max_key}",
            )

    selected_platform, _selected_platform_key = _select_platform_candidate(context)
    onorbit_comms_raw = getattr(selected_platform, "onorbit_comms", None) if selected_platform else None
    onorbit_comms = dict(onorbit_comms_raw) if isinstance(onorbit_comms_raw, dict) else {}

    platform_pairs_k = (
        ("host_interface_min_K", "host_interface_max_K"),
        ("payload_interface_min_K", "payload_interface_max_K"),
        ("host_boundary_min_K", "host_boundary_max_K"),
    )
    for min_key, max_key in platform_pairs_k:
        min_value = _read_float(onorbit_comms.get(min_key))
        max_value = _read_float(onorbit_comms.get(max_key))
        if min_value is not None and max_value is not None:
            return (
                float(min(min_value, max_value)),
                float(max(min_value, max_value)),
                f"selected_platform.onorbit_comms.{min_key}/{max_key}",
            )

    platform_pairs_c = (
        ("host_interface_min_C", "host_interface_max_C"),
        ("payload_interface_min_C", "payload_interface_max_C"),
        ("host_boundary_min_C", "host_boundary_max_C"),
    )
    for min_key, max_key in platform_pairs_c:
        min_value_c = _read_float(onorbit_comms.get(min_key))
        max_value_c = _read_float(onorbit_comms.get(max_key))
        if min_value_c is not None and max_value_c is not None:
            low_c = float(min(min_value_c, max_value_c))
            high_c = float(max(min_value_c, max_value_c))
            return (
                low_c + 273.15,
                high_c + 273.15,
                f"selected_platform.onorbit_comms.{min_key}/{max_key}",
            )

    return None, None, "host interface range unsourced; asserted profile fallback"


def _resolve_host_boundary_optics(
    context: AnalysisContext,
) -> tuple[HostBoundaryOptics, str]:
    base = HostBoundaryOptics()
    values: dict[str, float] = {
        "area_m2": float(base.area_m2),
        "radiator_area_m2": float(base.radiator_area_m2),
        "absorptivity": float(base.absorptivity),
        "emissivity": float(base.emissivity),
        "albedo_fraction": float(base.albedo_fraction),
        "ir_flux_W_m2": float(base.ir_flux_W_m2),
        "nadir_projected_area_factor": float(base.nadir_projected_area_factor),
    }
    source_parts: list[str] = ["fallback HostBoundaryOptics defaults"]

    def _read_float(value: Any) -> float | None:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return parsed if math.isfinite(parsed) else None

    def _apply_block(raw: Any) -> None:
        if not isinstance(raw, dict):
            return
        for key in (
            "area_m2",
            "radiator_area_m2",
            "absorptivity",
            "emissivity",
            "albedo_fraction",
            "ir_flux_W_m2",
            "nadir_projected_area_factor",
        ):
            parsed = _read_float(raw.get(key))
            if parsed is not None:
                values[key] = float(parsed)

    try:
        payload = context.catalogue.read_yaml("data/catalogue/thermal/host_optics.yaml").data
    except (FileNotFoundError, TypeError, AttributeError, KeyError):
        payload = None
    if isinstance(payload, dict):
        defaults = payload.get("defaults")
        if isinstance(defaults, dict):
            _apply_block(defaults)
            source_parts = [
                str(defaults.get("source") or "data/catalogue/thermal/host_optics.yaml::defaults")
            ]
        architecture_overrides = payload.get("architectures")
        if isinstance(architecture_overrides, dict):
            architecture_override = architecture_overrides.get(context.architecture)
            if isinstance(architecture_override, dict):
                _apply_block(architecture_override)
                source_parts.append(
                    str(
                        architecture_override.get("source")
                        or f"data/catalogue/thermal/host_optics.yaml::architectures.{context.architecture}"
                    )
                )

    run_settings = context.run_settings if isinstance(context.run_settings, dict) else {}
    override_keys = {
        "area_m2": ("host_optics_area_m2", "payload_host_optics_area_m2"),
        "radiator_area_m2": (
            "host_optics_radiator_area_m2",
            "payload_host_optics_radiator_area_m2",
        ),
        "absorptivity": ("host_optics_absorptivity", "payload_host_optics_absorptivity"),
        "emissivity": ("host_optics_emissivity", "payload_host_optics_emissivity"),
        "albedo_fraction": (
            "host_optics_albedo_fraction",
            "payload_host_optics_albedo_fraction",
        ),
        "ir_flux_W_m2": ("host_optics_ir_flux_W_m2", "payload_host_optics_ir_flux_W_m2"),
        "nadir_projected_area_factor": (
            "host_optics_nadir_projected_area_factor",
            "payload_host_optics_nadir_projected_area_factor",
        ),
    }
    for field_name, key_options in override_keys.items():
        for key in key_options:
            parsed = _read_float(run_settings.get(key))
            if parsed is not None:
                values[field_name] = float(parsed)
                source_parts.append(f"run_settings.{key}")
                break

    optics = HostBoundaryOptics(
        area_m2=max(1e-6, float(values["area_m2"])),
        radiator_area_m2=max(0.0, float(values["radiator_area_m2"])),
        absorptivity=min(1.0, max(0.0, float(values["absorptivity"]))),
        emissivity=min(1.0, max(1e-3, float(values["emissivity"]))),
        albedo_fraction=min(1.0, max(0.0, float(values["albedo_fraction"]))),
        ir_flux_W_m2=max(0.0, float(values["ir_flux_W_m2"])),
        nadir_projected_area_factor=min(
            1.0,
            max(1e-6, float(values["nadir_projected_area_factor"])),
        ),
    )
    source = " + ".join(part.strip() for part in source_parts if part.strip())
    return optics, source


def _positive_int(value: Any, default: int = 1) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _finite_tuple(values: Any) -> list[float]:
    if not isinstance(values, (list, tuple)):
        return []
    out: list[float] = []
    for value in values:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(parsed):
            out.append(parsed)
    return out


def _normalize_tps_method(value: Any) -> str:
    return resolve_tps_method(str(value) if value is not None else None).effective_method


def _selected_tps_material(context: AnalysisContext) -> str | None:
    run_setting_material = context.run_settings.get("selected_tps_material")
    if isinstance(run_setting_material, str) and run_setting_material.strip():
        return run_setting_material.strip()
    material = getattr(context.concept, "tps_material", None)
    if isinstance(material, str) and material.strip():
        return material.strip()
    vehicle = getattr(context.concept, "vehicle", None)
    reentry_kit = getattr(vehicle, "reentry_kit", None) if vehicle is not None else None
    forebody = getattr(reentry_kit, "forebody", None) if reentry_kit is not None else None
    material = getattr(forebody, "tps_material", None) if forebody is not None else None
    if isinstance(material, str) and material.strip():
        return material.strip()
    return None


def _tps_catalogue_products(context: AnalysisContext) -> dict[str, dict[str, Any]]:
    try:
        payload = context.catalogue.read_yaml("data/catalogue/tps/ablative_materials.yaml").data
    except (FileNotFoundError, TypeError, AttributeError, KeyError):
        return {}
    products = payload.get("products", []) if isinstance(payload, dict) else []
    if not isinstance(products, list):
        return {}
    by_name: dict[str, dict[str, Any]] = {}
    for product in products:
        if not isinstance(product, dict):
            continue
        material = product.get("material")
        model = product.get("model")
        if isinstance(material, str) and material.strip():
            by_name[material.strip().upper()] = product
        if isinstance(model, str) and model.strip():
            by_name[model.strip().upper()] = product
    return by_name


def _tps_l2_kinetics_materials(context: AnalysisContext) -> tuple[dict[str, dict[str, Any]], str]:
    source_path = "data/catalogue/tps/l2_material_kinetics.yaml"
    try:
        payload = context.catalogue.read_yaml(source_path).data
    except (FileNotFoundError, TypeError, AttributeError, KeyError):
        return {}, source_path
    materials = payload.get("materials", {}) if isinstance(payload, dict) else {}
    if not isinstance(materials, dict):
        return {}, source_path
    by_name: dict[str, dict[str, Any]] = {}
    for material_name, material_payload in materials.items():
        if not isinstance(material_name, str):
            continue
        if isinstance(material_payload, dict):
            by_name[material_name.strip().upper()] = material_payload
    return by_name, source_path


def _material_field(values: dict[str, Any], key: str, default: float | None = None) -> float:
    performance = values.get("performance")
    if isinstance(performance, dict) and performance.get(key) is not None:
        return _as_float(performance.get(key))
    if values.get(key) is not None:
        return _as_float(values.get(key))
    if default is None:
        raise ValueError(f"missing material field: {key}")
    return float(default)


def _select_launch_vehicle_context(context: AnalysisContext) -> dict[str, Any]:
    selected_launch_vehicle = context.run_settings.get("selected_launch_vehicle")
    selected_launch_provider = context.run_settings.get("selected_launch_provider")
    requested_tokens: list[str] = []
    if isinstance(selected_launch_vehicle, str) and selected_launch_vehicle.strip():
        requested_tokens.append(selected_launch_vehicle.strip())
    if isinstance(selected_launch_provider, str) and selected_launch_provider.strip():
        requested_tokens.append(selected_launch_provider.strip())

    candidates: list[dict[str, Any]] = []
    try:
        launch_catalogue = context.catalogue.read_yaml("data/launch_vehicles.yaml").data
        for raw in launch_catalogue.get("launch_vehicles", []):
            if isinstance(raw, dict):
                candidates.append(raw)
    except (FileNotFoundError, TypeError, KeyError, AttributeError):
        candidates = []

    selected: dict[str, Any] | None = None
    for token in requested_tokens:
        for candidate in candidates:
            name = str(candidate.get("name") or "").strip()
            provider = str(candidate.get("provider") or "").strip()
            if token == name or token == provider:
                selected = candidate
                break
        if selected is not None:
            break
    if selected is None and candidates and not requested_tokens:
        selected = candidates[0]

    return {
        "selected_launch_vehicle": (
            str(selected.get("name"))
            if selected is not None and isinstance(selected.get("name"), str)
            else (requested_tokens[0] if requested_tokens else None)
        ),
        "selected_launch_provider": (
            str(selected.get("provider"))
            if selected is not None and isinstance(selected.get("provider"), str)
            else (requested_tokens[-1] if requested_tokens else None)
        ),
        "selected_launch_nominal_inclination_deg": (
            float(selected.get("nominal_inclination_deg"))
            if selected is not None and selected.get("nominal_inclination_deg") is not None
            else None
        ),
        "selected_launch_nominal_altitude_km": (
            float(selected.get("nominal_altitude_km"))
            if selected is not None and selected.get("nominal_altitude_km") is not None
            else None
        ),
        "selected_launch_raan_deg": (
            float(context.run_settings["selected_launch_raan_deg"])
            if context.run_settings.get("selected_launch_raan_deg") is not None
            else float(selected["nominal_raan_deg"])
            if selected is not None and selected.get("nominal_raan_deg") is not None
            else None
        ),
        "selected_launch_epoch_utc": (
            str(context.run_settings["selected_launch_epoch_utc"])
            if context.run_settings.get("selected_launch_epoch_utc")
            else str(selected["nominal_epoch_utc"])
            if selected is not None and selected.get("nominal_epoch_utc")
            else None
        ),
        "selected_launch_argument_of_latitude_deg": (
            float(context.run_settings["selected_launch_argument_of_latitude_deg"])
            if context.run_settings.get("selected_launch_argument_of_latitude_deg") is not None
            else float(selected["nominal_argument_of_latitude_deg"])
            if selected is not None
            and selected.get("nominal_argument_of_latitude_deg") is not None
            else None
        ),
    }


@dataclass(frozen=True)
class MissionVisibilityContactWindowsLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="mission.visibility_contact_windows.low",
        domain=AnalysisDomain.mission,
        discipline="visibility_contact_windows",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.shared.orbit_alt_km",
            "mission.shared.inclination_deg",
            "data/ground_stations.yaml",
        ],
        outputs=["mission.visibility_contact_windows"],
        assumptions=[
            "Circular-orbit visibility model over three orbital periods.",
            "Phase timing uses deorbit coast duration + fixed entry/descent windows.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "mission.visibility_contact_windows"
        try:
            target_lat_deg = _recovery_target_lat_deg(context)
            orbit_alt_km = _shared_orbit_alt_km(context)
            inc_deg = _shared_inclination_deg(context)
            stations_record = context.catalogue.read_yaml("data/ground_stations.yaml")
            stations = stations_record.data.get("ground_stations", [])
            if not isinstance(stations, list) or not stations:
                return _blocked(
                    result_id=result_id,
                    module_id=self.spec.id,
                    message="ground station catalogue is empty",
                )
            deorbit = compute_deorbit_budget(
                orbit_alt_km=orbit_alt_km,
                inclination_change_deg=0.0,
                eip_alt_km=120.0,
                eip_fpa_deg=_shared_eip_fpa_deg(context),
                mass_kg=float(context.concept.entry_mass_kg),
                isp_s=_deorbit_isp_s(context.scenario_features),
                incl_deg=inc_deg,
                landing_lat_deg=target_lat_deg if target_lat_deg is not None else 0.0,
            )
            coast_s = float(deorbit.coast_duration_min) * 60.0
            phases = {
                "deorbit": {"start_s": -coast_s, "end_s": 0.0},
                "entry": {"start_s": 0.0, "end_s": 1200.0},
                "descent": {"start_s": 1200.0, "end_s": 2400.0},
            }
            visibility = compute_contact_windows(
                orbit_alt_km=orbit_alt_km,
                inc_deg=inc_deg,
                stations=stations,
                phases=phases,
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"visibility inputs unavailable: {exc}",
            )

        station_summaries: dict[str, dict[str, float]] = {}
        for station_name, payload in visibility.items():
            if not isinstance(payload, dict):
                continue
            station_summaries[station_name] = {
                "total_contact_min": float(payload.get("total_contact_min", 0.0)),
                "max_elevation_deg": float(payload.get("max_elevation_deg", 0.0)),
                "window_count": float(len(payload.get("windows", []))),
            }
        with_contact = {
            name: summary
            for name, summary in station_summaries.items()
            if summary["total_contact_min"] > 0.0
        }
        best_station = max(
            with_contact.items(),
            key=lambda item: item[1]["total_contact_min"],
            default=(None, {"total_contact_min": 0.0}),
        )
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if with_contact else AnalysisStatus.warning,
            values={
                "sample_basis": "analysis_sample",
                "stations_evaluated": len(station_summaries),
                "stations_with_contact": len(with_contact),
                "best_station": best_station[0],
                "best_total_contact_min": float(best_station[1]["total_contact_min"]),
                "station_summaries": station_summaries,
            },
            units={
                "best_total_contact_min": "min/sample",
                "station_summaries.*.total_contact_min": "min/sample",
                "station_summaries.*.max_elevation_deg": "deg",
            },
            warnings=[] if with_contact else ["no stations have positive contact windows at current geometry"],
            assumptions=list(self.spec.assumptions),
            provenance={
                "ground_station_source": "data/ground_stations.yaml",
                "source_function": "analyses.astrodynamics.visibility.compute_contact_windows",
            },
        )


@dataclass(frozen=True)
class MissionEntryTrajectoryLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="mission.entry_trajectory.low",
        domain=AnalysisDomain.mission,
        discipline="entry_trajectory",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.shared.orbit_alt_km",
            "mission.concept.entry_mass_kg",
            "mission.concept.diameter_m",
            "mission.concept.cd",
        ],
        outputs=["mission.entry_trajectory"],
        assumptions=[
            "Uses Smith closed-form ballistic trajectory approximation.",
            "Entry velocity is sourced from deorbit-budget EIP speed.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "mission.entry_trajectory"
        try:
            target_lat_deg = _recovery_target_lat_deg(context)
            orbit_alt_km = _shared_orbit_alt_km(context)
            inc_deg = _shared_inclination_deg(context)
            entry_mass_kg = float(context.concept.entry_mass_kg)
            diameter_m = float(context.concept.diameter_m)
            cd = float(context.concept.cd)
            nose_ratio = context.concept.nose_radius_ratio or 0.35
            nose_radius_m = max(0.05, float(nose_ratio) * 0.5 * diameter_m)
            deorbit = compute_deorbit_budget(
                orbit_alt_km=orbit_alt_km,
                inclination_change_deg=0.0,
                eip_alt_km=120.0,
                eip_fpa_deg=_shared_eip_fpa_deg(context),
                mass_kg=entry_mass_kg,
                isp_s=_deorbit_isp_s(context.scenario_features),
                incl_deg=inc_deg,
                landing_lat_deg=target_lat_deg if target_lat_deg is not None else 0.0,
            )
            atmosphere = context.mission.shared.atmosphere
            rho0_kg_m3 = _as_float(atmosphere.rho0_kg_m3 if atmosphere else None, 1.226)
            hd_km = _as_float(atmosphere.hd_km if atmosphere else None, 7.256)
            trajectory = smith_ballistic_fast(
                mass_kg=entry_mass_kg,
                nose_radius_m=nose_radius_m,
                cd=cd,
                entry_velocity_kms=float(deorbit.eip_velocity_ms) / 1000.0,
                efpa_deg=_shared_eip_fpa_deg(context),
                rho0_kg_m3=rho0_kg_m3,
                scale_height_km=hd_km,
                guardrails={
                    "payload_decel_limit_g": _as_float(
                        context.mission.constraints.payload_decel_limit_g if context.mission.constraints else None,
                        12.0,
                    ),
                },
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"entry trajectory inputs unavailable: {exc}",
            )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if trajectory.feasible else AnalysisStatus.warning,
            values={
                "feasible": bool(trajectory.feasible),
                "peak_decel_g": float(trajectory.peak_decel_g),
                "peak_heating_alt_km": float(trajectory.peak_heating_alt_km),
                "peak_heating_vel_ms": float(trajectory.peak_heating_vel_ms),
                "heat_load_proxy_J": float(trajectory.heat_load_proxy_J),
                "constraint_violated": trajectory.constraint_violated,
            },
            units={
                "peak_decel_g": "g",
                "peak_heating_alt_km": "km",
                "peak_heating_vel_ms": "m/s",
                "heat_load_proxy_J": "J",
            },
            warnings=[] if trajectory.feasible else [str(trajectory.constraint_violated or "trajectory infeasible")],
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.astrodynamics.trajectory.smith_ballistic_fast",
            },
        )


@dataclass(frozen=True)
class MissionEntryCorridorLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="mission.entry_corridor.low",
        domain=AnalysisDomain.mission,
        discipline="entry_corridor",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.entry_trajectory",
            "mission.deorbit_disposal",
            "mission.shared.eip_fpa_deg",
            "mission.constraints",
        ],
        outputs=["mission.entry_corridor"],
        assumptions=[
            "Computes corridor boundaries from 3-DoF trajectory inversion over the EIP velocity sweep.",
            "Carries nominal and sizing trajectories for API plot/query consumers.",
            "Downrange is integrated from the nominal sizing trajectory without legacy output files.",
        ],
        capabilities={"sampling": True, "local_sensitivity": True, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "mission.entry_corridor"
        try:
            deorbit = context.result_store.get("mission.deorbit_disposal")
            if deorbit is None:
                return _blocked(
                    result_id=result_id,
                    module_id=self.spec.id,
                    message="mission.deorbit_disposal is required before corridor evaluation",
                    dependencies=["mission.deorbit_disposal"],
                )

            mass_kg = float(context.concept.entry_mass_kg)
            diameter_m = float(context.concept.diameter_m)
            cd = float(context.concept.cd)
            nominal_fpa_deg = _as_float(
                deorbit.values.get("recommended_entry_fpa_deg"),
                _shared_eip_fpa_deg(context),
            )
            eip_velocity_ms = _as_float(deorbit.values.get("eip_velocity_ms"), 7800.0)
            velocity_sigma_ms = _as_float(
                deorbit.values.get("dispersion_velocity_sigma_ms"),
                50.0,
            )
            control_regime = str(deorbit.values.get("reentry_control_regime") or "")

            constraints = {
                "payload_decel_limit_g": _as_float(
                    context.mission.constraints.payload_decel_limit_g if context.mission.constraints else None,
                    12.0,
                ),
                "peak_heat_flux_limit_W_m2": _as_float(
                    context.mission.constraints.peak_heat_flux_limit_W_m2 if context.mission.constraints else None,
                    2.0e6,
                ),
                "heat_load_limit_J": _as_float(
                    context.mission.constraints.heat_load_limit_J if context.mission.constraints else None,
                    4.0e8,
                ),
            }
            trajectory_dt_max_s = _as_float(
                context.run_settings.get("entry_corridor_dt_max_s"),
                2.0,
            )
            if control_regime == "host_constrained_natural_decay":
                velocity_low_span_ms = 1800.0
                velocity_high_span_ms = 900.0
            elif control_regime == "host_assisted":
                velocity_low_span_ms = 1400.0
                velocity_high_span_ms = 700.0
            elif control_regime == "precision_controlled":
                velocity_low_span_ms = 850.0
                velocity_high_span_ms = 450.0
            elif control_regime == "controlled":
                velocity_low_span_ms = 1050.0
                velocity_high_span_ms = 550.0
            else:
                velocity_low_span_ms = max(1200.0, velocity_sigma_ms * 6.0)
                velocity_high_span_ms = max(600.0, velocity_sigma_ms * 3.0)

            v_sweep = tuple(
                float(v)
                for v in np.linspace(
                    max(5500.0, eip_velocity_ms - velocity_low_span_ms),
                    eip_velocity_ms + velocity_high_span_ms,
                    11,
                )
            )
            corridor = compute_entry_corridor(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                constraints=constraints,
                velocity_sweep_ms=v_sweep,
                nominal_fpa_deg=nominal_fpa_deg,
                nominal_velocity_ms=eip_velocity_ms,
                trajectory_dt_max_s=trajectory_dt_max_s,
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"entry corridor inputs unavailable: {exc}",
            )

        velocity_points = _finite_tuple(corridor.velocity_sweep_ms)
        if velocity_points:
            idx_nom = min(
                range(len(velocity_points)),
                key=lambda idx: abs(velocity_points[idx] - float(corridor.nominal_velocity_ms)),
            )
        else:
            idx_nom = 0

        def _fpa_at(boundary: tuple[float, ...], fallback: float) -> float:
            points = _finite_tuple(boundary)
            if not points:
                return fallback
            safe_idx = min(idx_nom, len(points) - 1)
            return points[safe_idx]

        fpa_hf = _fpa_at(corridor.fpa_heat_flux_deg, float(corridor.nominal_fpa_deg))
        fpa_hl = _fpa_at(corridor.fpa_heat_load_deg, float(corridor.nominal_fpa_deg))
        nominal_fpa = float(corridor.nominal_fpa_deg)
        corridor_half_width = max(0.0, 0.5 * float(corridor.corridor_width_deg))
        fpa_shallow = nominal_fpa + corridor_half_width
        fpa_steep = nominal_fpa - corridor_half_width

        def _traj_payload(fpa_deg: float, velocity_ms: float) -> dict[str, list[float]]:
            traj = integrate_3dof(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                fpa_deg=fpa_deg,
                velocity_ms=velocity_ms,
                altitude_km=120.0,
                dt_max_s=trajectory_dt_max_s,
            )
            ts = traj.time_series
            if ts is None:
                return {
                    "time_s": [],
                    "altitude_km": [],
                    "heating_rate_W_m2": [],
                    "velocity_ms": [],
                    "fpa_deg": [],
                }
            return {
                "time_s": [float(v) for v in ts.time_s],
                "altitude_km": [float(v) for v in ts.alt_km],
                "heating_rate_W_m2": [float(v) for v in ts.heating_rate_W_m2],
                "velocity_ms": [float(v) for v in ts.vel_ms],
                "fpa_deg": [float(v) for v in ts.fpa_deg],
            }

        nominal_traj = _traj_payload(float(corridor.nominal_fpa_deg), float(corridor.nominal_velocity_ms))
        hf_traj = _traj_payload(fpa_hf, float(corridor.nominal_velocity_ms))
        hl_traj = _traj_payload(fpa_hl, float(corridor.nominal_velocity_ms))
        shallow_traj = _traj_payload(fpa_shallow, float(corridor.nominal_velocity_ms))
        steep_traj = _traj_payload(fpa_steep, float(corridor.nominal_velocity_ms))
        corridor_order_valid = fpa_steep <= nominal_fpa <= fpa_shallow

        time_s = nominal_traj.get("time_s", [])
        vel_ms = nominal_traj.get("velocity_ms", [])
        fpa_deg = nominal_traj.get("fpa_deg", [])
        downrange_m = 0.0
        if len(time_s) >= 2 and len(vel_ms) == len(time_s) and len(fpa_deg) == len(time_s):
            re_m = 6_371_000.0
            alt_km = nominal_traj.get("altitude_km", [])
            for i in range(1, len(time_s)):
                dt = float(time_s[i]) - float(time_s[i - 1])
                if dt <= 0.0:
                    continue
                v_avg = 0.5 * (float(vel_ms[i]) + float(vel_ms[i - 1]))
                gamma_avg = math.radians(0.5 * (float(fpa_deg[i]) + float(fpa_deg[i - 1])))
                h_avg_m = 0.5 * (float(alt_km[i]) + float(alt_km[i - 1])) * 1000.0 if len(alt_km) == len(time_s) else 0.0
                downrange_m += v_avg * math.cos(gamma_avg) * (re_m / (re_m + h_avg_m)) * dt
        downrange_km = downrange_m / 1000.0

        status = AnalysisStatus.valid if float(corridor.corridor_width_deg) > 0.0 else AnalysisStatus.warning
        warnings: list[str] = []
        if status is AnalysisStatus.warning:
            warnings.append("entry corridor width is degenerate or collapsed")
        if not corridor_order_valid:
            warnings.append(
                "corridor FPA ordering check failed (expected steep <= nominal <= shallow)"
            )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=status,
            values={
                "velocity_sweep_ms": [float(v) for v in corridor.velocity_sweep_ms],
                "fpa_decel_deg": [float(v) for v in corridor.fpa_decel_deg],
                "fpa_heat_flux_deg": [float(v) for v in corridor.fpa_heat_flux_deg],
                "fpa_heat_load_deg": [float(v) for v in corridor.fpa_heat_load_deg],
                "fpa_skip_out_deg": [float(v) for v in corridor.fpa_skip_out_deg],
                "corridor_width_deg": float(corridor.corridor_width_deg),
                "margin_decel_deg": float(corridor.margin_decel_deg),
                "margin_heat_flux_deg": float(corridor.margin_heat_flux_deg),
                "margin_heat_load_deg": float(corridor.margin_heat_load_deg),
                "margin_skip_out_deg": float(corridor.margin_skip_out_deg),
                "nominal_fpa_deg": float(corridor.nominal_fpa_deg),
                "shared_nominal_fpa_deg": float(_shared_eip_fpa_deg(context)),
                "recommended_entry_fpa_deg": float(nominal_fpa_deg),
                "fpa_shallow_deg": float(fpa_shallow),
                "fpa_steep_deg": float(fpa_steep),
                "corridor_order_valid": bool(corridor_order_valid),
                "nominal_velocity_ms": float(corridor.nominal_velocity_ms),
                "tps_design_driver": str(corridor.tps_design_driver),
                "reentry_control_regime": control_regime or None,
                "dispersion_velocity_sigma_ms": velocity_sigma_ms,
                "q_peak_W_m2": (float(corridor.q_peak_W_m2) if corridor.q_peak_W_m2 is not None else None),
                "Q_total_J_m2": (float(corridor.Q_total_J_m2) if corridor.Q_total_J_m2 is not None else None),
                "entry_downrange_km": float(downrange_km),
                "sizing_trajectories": {
                    "nominal": nominal_traj,
                    "shallow_sizing": shallow_traj,
                    "steep_sizing": steep_traj,
                    "hf_sizing": hf_traj,
                    "hl_sizing": hl_traj,
                },
            },
            units={
                "corridor_width_deg": "deg",
                "margin_decel_deg": "deg",
                "margin_heat_flux_deg": "deg",
                "margin_heat_load_deg": "deg",
                "margin_skip_out_deg": "deg",
                "nominal_fpa_deg": "deg",
                "shared_nominal_fpa_deg": "deg",
                "recommended_entry_fpa_deg": "deg",
                "fpa_shallow_deg": "deg",
                "fpa_steep_deg": "deg",
                "nominal_velocity_ms": "m/s",
                "dispersion_velocity_sigma_ms": "m/s",
                "q_peak_W_m2": "W/m^2",
                "Q_total_J_m2": "J/m^2",
                "entry_downrange_km": "km",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_functions": [
                    "analyses.astrodynamics.entry_corridor.compute_entry_corridor",
                    "analyses.astrodynamics.trajectory.integrate_3dof",
                ],
                "constraint_keys": sorted(constraints.keys()),
                "trajectory_dt_max_s": trajectory_dt_max_s,
                "nominal_fpa_source": (
                    "mission.deorbit_disposal.recommended_entry_fpa_deg"
                    if deorbit.values.get("recommended_entry_fpa_deg") is not None
                    else "mission.shared.eip_fpa_deg"
                ),
                "reentry_control_regime": control_regime or None,
                "velocity_low_span_ms": velocity_low_span_ms,
                "velocity_high_span_ms": velocity_high_span_ms,
            },
            dependencies=["mission.deorbit_disposal"],
        )


@dataclass(frozen=True)
class MissionEntryTPSLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="mission.entry_tps.low",
        domain=AnalysisDomain.mission,
        discipline="entry_tps",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.entry_corridor",
            "mission.concept.tps_material",
            "data/catalogue/tps/ablative_materials.yaml",
        ],
        outputs=["mission.entry_tps"],
        assumptions=[
            "Active fidelity method is selected from mission methods/run settings.",
            "Engineering correlation path is a sizing-only heat-load/recession method.",
            "Penetration heuristic path is interim and is not Dec/Braun material-response physics.",
            "Constant-property conduction path uses reradiating surface balance for wall/backface response.",
            "CMA-class charring fidelity is external and remains blocked until adapter configuration.",
        ],
        capabilities={"sampling": True, "local_sensitivity": True, "global_sensitivity": False},
    )

    _CMA_EXTERNAL_REQUIRED_INPUTS: ClassVar[list[str]] = [
        "trajectory.heating_profile_time_series",
        "environment.atmosphere_profile",
        "geometry.reference_shape",
        "material.stack_definition",
        "surface_chemistry.configuration",
        "sizing.bondline_limit_temperature_k",
    ]
    _CMA_EXTERNAL_EXPECTED_OUTPUTS: ClassVar[list[str]] = [
        "recession_depth_m",
        "char_depth_m",
        "peak_bondline_temperature_k",
        "peak_surface_temperature_k",
        "heat_flux_partition",
        "mass_loss_kg",
        "solver_convergence_metadata",
    ]

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "mission.entry_tps"
        corridor = context.result_store.get("mission.entry_corridor")
        if corridor is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="mission.entry_corridor is required before entry TPS evaluation",
                dependencies=["mission.entry_corridor"],
            )

        values = corridor.values
        sizing_trajectories = values.get("sizing_trajectories")
        trajectories = sizing_trajectories if isinstance(sizing_trajectories, dict) else {}
        driver = str(values.get("tps_design_driver") or "nominal")
        trajectory = trajectories.get(driver)
        if not isinstance(trajectory, dict):
            trajectory = trajectories.get("nominal")
        if not isinstance(trajectory, dict):
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="entry-corridor sizing trajectories are unavailable for TPS evaluation",
                dependencies=["mission.entry_corridor"],
            )

        time_s = _finite_tuple(trajectory.get("time_s"))
        heating_rate_w_m2 = _finite_tuple(trajectory.get("heating_rate_W_m2"))
        sample_count = min(len(time_s), len(heating_rate_w_m2))
        time_s = time_s[:sample_count]
        heating_rate_w_m2 = heating_rate_w_m2[:sample_count]
        if sample_count < 2:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="trajectory heating profile is unavailable for TPS transient evaluation",
                dependencies=["mission.entry_corridor"],
            )

        peak_heat_flux_w_m2 = _as_float(
            values.get("q_peak_W_m2"),
            max(heating_rate_w_m2),
        )
        total_heat_load_j_m2 = _as_float(
            values.get("Q_total_J_m2"),
            integrate_heat_load(
                heating_rate_w_m2=tuple(heating_rate_w_m2),
                time_s=tuple(time_s),
            ),
        )
        reference_diameter_m = _as_float(context.concept.diameter_m)
        entry_duration_s = max(1.0, float(time_s[-1] - time_s[0]))

        method_from_mission = None
        if context.mission.methods is not None and context.mission.methods.thermal is not None:
            method_from_mission = context.mission.methods.thermal.tps_sizing_method
        method_requested = (
            context.run_settings.get("entry_tps_fidelity")
            or method_from_mission
            or TPS_METHOD_ENGINEERING_CORRELATION
        )
        method_resolution = resolve_tps_method(
            str(method_requested) if method_requested is not None else None
        )
        active_method = method_resolution.effective_method
        method_profile = tps_method_metadata(active_method)
        available_methods = list(selectable_tps_methods())
        selected_material = _selected_tps_material(context)
        products = _tps_catalogue_products(context)
        l2_kinetics_materials, l2_kinetics_source = _tps_l2_kinetics_materials(context)
        warnings: list[str] = list(method_resolution.warnings)
        if active_method == TPS_METHOD_CMA_CHARRING:
            warnings.append(
                "cma_charring selected: external CMA-class solver adapter is not configured; "
                "result is blocked by design until adapter integration is provided."
            )
            return AnalysisResultRecord(
                id=result_id,
                module_id=self.spec.id,
                status=AnalysisStatus.blocked,
                values={
                    "fidelity_method_requested": method_resolution.requested_method,
                    "fidelity_method": active_method,
                    "fidelity_rung": method_profile.fidelity_rung,
                    "fidelity_label": method_profile.fidelity_label,
                    "sizing_criterion": method_profile.sizing_criterion,
                    "physics_claims": list(method_profile.physics_claims),
                    "limitations": list(method_profile.limitations),
                    "deprecation_warnings": list(method_resolution.warnings),
                    "available_fidelity_methods": available_methods,
                    "transient_thermal_response_available": False,
                    "selected_material": selected_material,
                    "selected_material_requested": selected_material,
                    "selected_material_evaluated": None,
                    "required_inputs": list(self._CMA_EXTERNAL_REQUIRED_INPUTS),
                    "missing_inputs": [],
                    "external_adapter_name": "cma_charring",
                    "external_adapter_status": "not_configured",
                    "external_required_outputs": list(
                        self._CMA_EXTERNAL_EXPECTED_OUTPUTS
                    ),
                    "material_readiness": {},
                    "peak_heat_flux_w_m2": peak_heat_flux_w_m2,
                    "total_heat_load_j_m2": total_heat_load_j_m2,
                    "reference_diameter_m": reference_diameter_m,
                    "entry_duration_s": entry_duration_s,
                    "char_depth_m": None,
                    "in_depth_temperature_profiles_k": [],
                    "in_depth_char_fraction_profiles": [],
                    "in_depth_char_final_profile": [],
                },
                warnings=warnings,
                assumptions=list(self.spec.assumptions),
                provenance={
                    "source_functions": [
                        "analyses.structures.entry_tps_fidelity.tps_method_metadata",
                    ],
                    "active_method": active_method,
                    "requested_method": method_resolution.requested_method,
                    "blocked_reason": "l3_external_adapter_not_configured",
                    "external_solver_contract": "cma_charring",
                },
                dependencies=["mission.entry_corridor"],
            )
        selected_material_requested = selected_material
        selected_material_evaluated = selected_material
        required_l2_inputs: list[str] = []
        missing_l2_inputs: list[str] = []
        material_readiness_payload: dict[str, dict[str, Any]] = {}
        l2_material_payload: dict[str, Any] | None = None
        if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING:
            primary_requested = (
                selected_material.strip().upper()
                if isinstance(selected_material, str) and selected_material.strip()
                else "HARLEM"
            )
            primary_evaluated = primary_requested
            if (
                primary_evaluated not in l2_kinetics_materials
                and "HARLEM" in l2_kinetics_materials
            ):
                primary_evaluated = "HARLEM"
                warnings.append(
                    f"Selected TPS material '{primary_requested}' has no L2 kinetics record; "
                    "falling back to HARLEM for decomposing-solid evaluation."
                )
            readiness_materials: list[str] = ["HARLEM", "ZURAM", "ASTERM", "P50"]
            if primary_requested not in readiness_materials:
                readiness_materials.append(primary_requested)
            if primary_evaluated not in readiness_materials:
                readiness_materials.append(primary_evaluated)
            material_readiness: dict[str, dict[str, Any]] = {}
            required_inputs = list(required_l2_material_field_paths())
            for material_name in readiness_materials:
                material_payload = l2_kinetics_materials.get(material_name)
                missing = list(missing_l2_material_field_paths(material_payload))
                material_readiness[material_name] = {
                    "status": "ready" if not missing else "blocked",
                    "missing_inputs": missing,
                    "required_input_count": len(required_inputs),
                    "missing_input_count": len(missing),
                    "has_kinetics_record": material_payload is not None,
                }
            selected_readiness = material_readiness.get(primary_evaluated)
            missing_inputs = (
                list(selected_readiness.get("missing_inputs", []))
                if isinstance(selected_readiness, dict)
                else list(required_inputs)
            )
            required_l2_inputs = required_inputs
            missing_l2_inputs = missing_inputs
            material_readiness_payload = material_readiness
            selected_material_requested = primary_requested
            selected_material_evaluated = primary_evaluated
            l2_material_payload = l2_kinetics_materials.get(primary_evaluated)
            if missing_inputs:
                return AnalysisResultRecord(
                    id=result_id,
                    module_id=self.spec.id,
                    status=AnalysisStatus.blocked,
                    values={
                        "fidelity_method_requested": method_resolution.requested_method,
                        "fidelity_method": active_method,
                        "fidelity_rung": method_profile.fidelity_rung,
                        "fidelity_label": method_profile.fidelity_label,
                        "sizing_criterion": method_profile.sizing_criterion,
                        "physics_claims": list(method_profile.physics_claims),
                        "limitations": list(method_profile.limitations),
                        "deprecation_warnings": list(method_resolution.warnings),
                        "available_fidelity_methods": available_methods,
                        "transient_thermal_response_available": False,
                        "selected_material": selected_material,
                        "selected_material_requested": primary_requested,
                        "selected_material_evaluated": primary_evaluated,
                        "required_inputs": list(required_inputs),
                        "missing_inputs": list(missing_inputs),
                        "material_readiness": material_readiness,
                        "char_depth_m": None,
                        "in_depth_temperature_profiles_k": [],
                    },
                    warnings=list(warnings)
                    + [
                        "dec_braun_decomposing is selected but blocked: decomposition kinetics/material-state "
                        f"inputs are incomplete for material '{primary_evaluated}'."
                    ],
                    assumptions=list(self.spec.assumptions),
                    provenance={
                        "source_functions": [
                            "analyses.structures.entry_tps_fidelity.tps_method_metadata",
                            "analyses.structures.tps_l2_contract.missing_l2_material_field_paths",
                        ],
                        "active_method": active_method,
                        "requested_method": method_resolution.requested_method,
                        "blocked_reason": "missing_l2_material_kinetics",
                        "l2_kinetics_catalogue": l2_kinetics_source,
                        "tps_catalogue": "data/catalogue/tps/ablative_materials.yaml",
                    },
                    dependencies=["mission.entry_corridor"],
                )

        requested_materials = ("HARLEM", "ZURAM", "ASTERM", "P50")

        candidate_rows: list[dict[str, Any]] = []
        selected_row: dict[str, Any] | None = None
        selected_material_props: dict[str, float] | None = None
        uq_factor = 1.0

        for material in requested_materials:
            product = products.get(material.upper())
            if not isinstance(product, dict):
                candidate_rows.append(
                    {
                        "material": material,
                        "source": "catalogue pending",
                        "state": "blocked",
                        "note": "Requested candidate is not present in TPS catalogue.",
                    }
                )
                continue
            try:
                density = _material_field(product, "density_kg_m3")
                h_abl = _material_field(product, "H_abl_J_kg")
                conductivity = _material_field(product, "k_W_mK")
                cp = _material_field(product, "cp_J_kgK", 1200.0)
                min_gauge = _material_field(product, "min_gauge_m", 0.002)
                bondline = _material_field(product, "bondline_m", 0.001)
                emissivity = _material_field(product, "emissivity", 0.85)
                bondline_allowable_k = _material_field(
                    product,
                    "bondline_allowable_temperature_k",
                    523.15,
                )
                payload_temperature_limit_k = _material_field(
                    product,
                    "payload_temperature_limit_k",
                    310.0,
                )

                engineering = estimate_tps_sizing(
                    method=TPS_METHOD_ENGINEERING_CORRELATION,
                    total_heat_load_j_m2=total_heat_load_j_m2,
                    peak_heat_flux_w_m2=peak_heat_flux_w_m2,
                    entry_duration_s=entry_duration_s,
                    reference_diameter_m=reference_diameter_m,
                    density_kg_m3=density,
                    h_abl_j_kg=h_abl,
                    k_w_mk=conductivity,
                    cp_j_kgk=cp,
                    min_gauge_m=min_gauge,
                    bondline_m=bondline,
                    uq_factor=uq_factor,
                )
                heuristic = estimate_tps_sizing(
                    method=TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
                    total_heat_load_j_m2=total_heat_load_j_m2,
                    peak_heat_flux_w_m2=peak_heat_flux_w_m2,
                    entry_duration_s=entry_duration_s,
                    reference_diameter_m=reference_diameter_m,
                    density_kg_m3=density,
                    h_abl_j_kg=h_abl,
                    k_w_mk=conductivity,
                    cp_j_kgk=cp,
                    min_gauge_m=min_gauge,
                    bondline_m=bondline,
                    uq_factor=uq_factor,
                )
                conduction = estimate_tps_sizing(
                    method=TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
                    total_heat_load_j_m2=total_heat_load_j_m2,
                    peak_heat_flux_w_m2=peak_heat_flux_w_m2,
                    entry_duration_s=entry_duration_s,
                    reference_diameter_m=reference_diameter_m,
                    density_kg_m3=density,
                    h_abl_j_kg=h_abl,
                    k_w_mk=conductivity,
                    cp_j_kgk=cp,
                    min_gauge_m=min_gauge,
                    bondline_m=bondline,
                    uq_factor=uq_factor,
                )
            except (ValueError, TypeError) as exc:
                candidate_rows.append(
                    {
                        "material": material,
                        "source": "data/catalogue/tps/ablative_materials.yaml",
                        "state": "blocked",
                        "note": f"Missing or invalid material properties: {exc}",
                    }
                )
                continue

            active_estimate = (
                engineering
                if active_method == TPS_METHOD_ENGINEERING_CORRELATION
                else conduction
                if active_method in {
                    TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
                    TPS_METHOD_DEC_BRAUN_DECOMPOSING,
                }
                else heuristic
            )
            row = {
                "material": material,
                "source": "data/catalogue/tps/ablative_materials.yaml",
                "density_kg_m3": density,
                "h_abl_j_kg": h_abl,
                "k_w_mk": conductivity,
                "emissivity": emissivity,
                "bondline_allowable_temperature_k": bondline_allowable_k,
                "payload_temperature_limit_k": payload_temperature_limit_k,
                "min_gauge_m": min_gauge,
                "engineering_correlation_thickness_mm": engineering.thickness_m * 1000.0,
                "penetration_heuristic_thickness_mm": heuristic.thickness_m * 1000.0,
                "conduction_constant_property_thickness_mm": conduction.thickness_m * 1000.0,
                "recommended_thickness_mm": active_estimate.thickness_m * 1000.0,
                "estimated_mass_kg": active_estimate.estimated_mass_kg,
                "recession_depth_mm": active_estimate.recession_depth_m * 1000.0,
                "char_depth_mm": (
                    active_estimate.char_depth_m * 1000.0
                    if (
                        active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                        and active_estimate.char_depth_m is not None
                    )
                    else None
                ),
                "state": "evidence",
                "fidelity_method": active_method,
                "fidelity_label": method_profile.fidelity_label,
                "note": "; ".join(active_estimate.notes),
            }
            candidate_rows.append(row)

            material_upper = material.upper()
            selected_source = (
                selected_material_evaluated
                if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                else selected_material
            )
            selected_upper = selected_source.upper() if isinstance(selected_source, str) else ""
            if selected_row is None and (
                (selected_upper and material_upper == selected_upper)
                or (not selected_upper and material_upper == "HARLEM")
            ):
                selected_row = row
                selected_material_props = {
                    "density": density,
                    "k": conductivity,
                    "cp": cp,
                    "h_abl": h_abl,
                    "emissivity": emissivity,
                    "bondline_allowable_temperature_k": bondline_allowable_k,
                    "payload_temperature_limit_k": payload_temperature_limit_k,
                    "recession_threshold_k": _material_field(
                        product,
                        "recession_threshold_k",
                        2000.0,
                    ),
                }

        if selected_row is None:
            for row in candidate_rows:
                if row.get("state") == "evidence":
                    selected_row = row
                    selected_material = str(row.get("material") or "HARLEM")
                    product = products.get(str(selected_material).upper(), {})
                    if isinstance(product, dict):
                        selected_material_props = {
                            "density": _material_field(product, "density_kg_m3"),
                            "k": _material_field(product, "k_W_mK"),
                            "cp": _material_field(product, "cp_J_kgK", 1200.0),
                            "h_abl": _material_field(product, "H_abl_J_kg"),
                            "emissivity": _material_field(product, "emissivity", 0.85),
                            "bondline_allowable_temperature_k": _material_field(
                                product,
                                "bondline_allowable_temperature_k",
                                523.15,
                            ),
                            "payload_temperature_limit_k": _material_field(
                                product,
                                "payload_temperature_limit_k",
                                310.0,
                            ),
                            "recession_threshold_k": _material_field(
                                product,
                                "recession_threshold_k",
                                2000.0,
                            ),
                        }
                    break

        if selected_row is None or selected_material_props is None:
            return AnalysisResultRecord(
                id=result_id,
                module_id=self.spec.id,
                status=AnalysisStatus.blocked,
                values={
                    "fidelity_method_requested": method_resolution.requested_method,
                    "fidelity_method": active_method,
                    "fidelity_rung": method_profile.fidelity_rung,
                    "fidelity_label": method_profile.fidelity_label,
                    "sizing_criterion": method_profile.sizing_criterion,
                    "physics_claims": list(method_profile.physics_claims),
                    "limitations": list(method_profile.limitations),
                    "deprecation_warnings": list(method_resolution.warnings),
                    "available_fidelity_methods": available_methods,
                    "candidate_rows": candidate_rows,
                    "peak_heat_flux_w_m2": peak_heat_flux_w_m2,
                    "total_heat_load_j_m2": total_heat_load_j_m2,
                },
                warnings=[
                    "No TPS candidate with sufficient properties is available for transient response calculation."
                ],
                assumptions=list(self.spec.assumptions),
                provenance={
                    "source_functions": [
                        "analyses.structures.entry_tps_fidelity.estimate_tps_sizing",
                    ],
                    "catalogue": "data/catalogue/tps/ablative_materials.yaml",
                },
                dependencies=["mission.entry_corridor"],
            )

        recommended_thickness_m = (
            _as_float(selected_row.get("recommended_thickness_mm")) / 1000.0
        )
        recession_depth_m = _as_float(selected_row.get("recession_depth_mm"), 0.0) / 1000.0
        recession_active_time_s: float | None = None
        recession_threshold_k: float | None = float(
            selected_material_props.get("recession_threshold_k", 2000.0)
        )
        pre_recession_peak_backface_k: float | None = None
        effective_thermal_thickness_m = recommended_thickness_m
        response = None
        sizing_convergence_payload: dict[str, Any] | None = None
        boundary_mode = "applied_flux"
        surface_emissivity_value: float | None = None
        l2_material_model = None
        bondline_temperature_limit_k = float(
            selected_material_props.get("bondline_allowable_temperature_k", 523.15)
        )
        payload_temperature_limit_k = float(
            selected_material_props.get("payload_temperature_limit_k", 310.0)
        )
        if active_method in {
            TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
            TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
            TPS_METHOD_DEC_BRAUN_DECOMPOSING,
        }:
            boundary_mode = (
                "radiative_equilibrium"
                if active_method in {
                    TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
                    TPS_METHOD_DEC_BRAUN_DECOMPOSING,
                }
                else "applied_flux"
            )
            if active_method == TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY:
                surface_emissivity_value = float(selected_material_props.get("emissivity", 0.85))
                physical_max_thickness_m = max(0.12, recommended_thickness_m + 0.05)
                max_thickness_m = max(
                    recommended_thickness_m * 3.0,
                    recommended_thickness_m + 0.01,
                    _as_float(selected_row.get("min_gauge_m"), 0.002),
                    physical_max_thickness_m,
                )
                coupled_sizing = size_insulation_plus_recession_to_bondline_limit(
                    heating_rate_w_m2=tuple(heating_rate_w_m2),
                    time_s=tuple(time_s),
                    density_kg_m3=float(selected_material_props["density"]),
                    k_w_mk=float(selected_material_props["k"]),
                    cp_j_kgk=float(selected_material_props["cp"]),
                    target_peak_backface_k=bondline_temperature_limit_k,
                    initial_thickness_m=recommended_thickness_m,
                    min_thickness_m=_as_float(selected_row.get("min_gauge_m"), 0.002),
                    max_thickness_m=max_thickness_m,
                    h_abl_j_kg=float(selected_material_props["h_abl"]),
                    recession_threshold_k=float(
                        selected_material_props.get("recession_threshold_k", 2000.0)
                    ),
                    initial_temperature_k=280.0,
                    boundary_mode=boundary_mode,
                    surface_emissivity=surface_emissivity_value,
                    surface_absorptivity=1.0,
                    max_iterations=14,
                    temperature_tolerance_k=0.5,
                    thickness_tolerance_m=5.0e-5,
                )
                response = coupled_sizing.response
                convergence = coupled_sizing.convergence
                recommended_thickness_m = coupled_sizing.total_thickness_m
                effective_thermal_thickness_m = coupled_sizing.effective_insulation_thickness_m
                recession_depth_m = coupled_sizing.recession.recession_depth_m
                recession_active_time_s = coupled_sizing.recession.active_time_s
                recession_threshold_k = coupled_sizing.recession.threshold_k
                pre_recession_peak_backface_k = float(response.peak_backface_temperature_k)
                selected_row["recommended_thickness_mm"] = recommended_thickness_m * 1000.0
                selected_row["conduction_constant_property_thickness_mm"] = (
                    recommended_thickness_m * 1000.0
                )
                selected_row["recession_depth_mm"] = recession_depth_m * 1000.0
                area_m2 = math.pi * (reference_diameter_m * 0.5) ** 2
                selected_row["estimated_mass_kg"] = (
                    recommended_thickness_m * area_m2 * float(selected_material_props["density"])
                )
                sizing_convergence_payload = {
                    "converged": convergence.converged,
                    "status": convergence.status,
                    "iterations": convergence.iterations,
                    "target_peak_backface_k": convergence.target_peak_backface_k,
                    "achieved_peak_backface_k": convergence.achieved_peak_backface_k,
                    "residual_k": convergence.residual_k,
                    "lower_bound_m": convergence.lower_bound_m,
                    "upper_bound_m": convergence.upper_bound_m,
                    "thickness_m": convergence.thickness_m,
                    "message": convergence.message,
                    "recession_coupled_sizing": True,
                    "outer_iterations": coupled_sizing.outer_iterations,
                    "recession_coupling_mode": coupled_sizing.coupling_mode,
                    "thermal_depth_basis": (
                        "Temperature histories and sensor depths are relative to the "
                        "effective surviving insulation thickness; sacrificial recession "
                        "allowance is reported separately and added to as-built thickness."
                    ),
                    "effective_thermal_thickness_m": effective_thermal_thickness_m,
                    "surviving_insulation_thickness_m": effective_thermal_thickness_m,
                    "as_built_total_thickness_m": recommended_thickness_m,
                    "recession_allowance_m": recession_depth_m,
                    "total_tps_thickness_m": recommended_thickness_m,
                    "recession_threshold_k": recession_threshold_k,
                    "recession_active_time_s": recession_active_time_s,
                    "post_recession_peak_backface_k": response.peak_backface_temperature_k,
                }
                if not convergence.converged:
                    warnings.append(
                        "L1 thickness solver did not fully converge: "
                        f"{convergence.status} ({convergence.message or 'no detail'})"
                    )
            elif active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING:
                if not isinstance(l2_material_payload, dict):
                    return _blocked(
                        result_id=result_id,
                        module_id=self.spec.id,
                        message="L2 decomposing-solid payload is unavailable for selected material",
                        dependencies=["mission.entry_corridor"],
                    )
                try:
                    l2_material_model = parse_decomposing_material_model(l2_material_payload)
                except ValueError as exc:
                    return _blocked(
                        result_id=result_id,
                        module_id=self.spec.id,
                        message=f"L2 decomposing-solid payload is invalid: {exc}",
                        dependencies=["mission.entry_corridor"],
                    )
                bondline_temperature_limit_k = float(
                    l2_material_model.bondline_allowable_temperature_k
                )
                surface_emissivity_value = float(l2_material_model.surface_emissivity)
                selected_material_props["density"] = float(
                    l2_material_model.virgin_density_kg_m3
                )
                selected_material_props["recession_threshold_k"] = float(
                    l2_material_model.recession_threshold_k
                )
                selected_material_props["bondline_allowable_temperature_k"] = (
                    bondline_temperature_limit_k
                )
                selected_material_props["emissivity"] = surface_emissivity_value
                physical_max_thickness_m = max(0.12, recommended_thickness_m + 0.05)
                max_thickness_m = max(
                    recommended_thickness_m * 3.0,
                    recommended_thickness_m + 0.015,
                    _as_float(selected_row.get("min_gauge_m"), 0.002),
                    physical_max_thickness_m,
                )
                coupled_sizing = size_decomposing_plus_recession_to_bondline_limit(
                    heating_rate_w_m2=tuple(heating_rate_w_m2),
                    time_s=tuple(time_s),
                    material=l2_material_model,
                    target_peak_backface_k=bondline_temperature_limit_k,
                    initial_thickness_m=recommended_thickness_m,
                    min_thickness_m=_as_float(selected_row.get("min_gauge_m"), 0.002),
                    max_thickness_m=max_thickness_m,
                    h_abl_j_kg=float(selected_material_props["h_abl"]),
                    initial_temperature_k=280.0,
                    max_iterations=16,
                    temperature_tolerance_k=0.5,
                    thickness_tolerance_m=5.0e-5,
                )
                response = coupled_sizing.response
                convergence = coupled_sizing.convergence
                recommended_thickness_m = coupled_sizing.total_thickness_m
                effective_thermal_thickness_m = coupled_sizing.effective_insulation_thickness_m
                recession_depth_m = coupled_sizing.recession.recession_depth_m
                recession_active_time_s = coupled_sizing.recession.active_time_s
                recession_threshold_k = coupled_sizing.recession.threshold_k
                pre_recession_peak_backface_k = float(response.peak_backface_temperature_k)
                selected_row["recommended_thickness_mm"] = recommended_thickness_m * 1000.0
                selected_row["conduction_constant_property_thickness_mm"] = (
                    recommended_thickness_m * 1000.0
                )
                selected_row["recession_depth_mm"] = recession_depth_m * 1000.0
                if response.char_depth_m is not None:
                    selected_row["char_depth_mm"] = response.char_depth_m * 1000.0
                area_m2 = math.pi * (reference_diameter_m * 0.5) ** 2
                selected_row["estimated_mass_kg"] = (
                    recommended_thickness_m * area_m2 * float(selected_material_props["density"])
                )
                sizing_convergence_payload = {
                    "converged": convergence.converged,
                    "status": convergence.status,
                    "iterations": convergence.iterations,
                    "target_peak_backface_k": convergence.target_peak_backface_k,
                    "achieved_peak_backface_k": convergence.achieved_peak_backface_k,
                    "residual_k": convergence.residual_k,
                    "lower_bound_m": convergence.lower_bound_m,
                    "upper_bound_m": convergence.upper_bound_m,
                    "thickness_m": convergence.thickness_m,
                    "message": convergence.message,
                    "solver_kind": "dec_braun_decomposing",
                    "pyrolysis_gas_energy_absorption_modeled": False,
                    "blowing_correction_modeled": False,
                    "kinetics_form": "first_order_two_component_arrhenius",
                    "recession_coupled_sizing": True,
                    "outer_iterations": coupled_sizing.outer_iterations,
                    "recession_coupling_mode": coupled_sizing.coupling_mode,
                    "thermal_depth_basis": (
                        "Temperature histories and sensor depths are relative to the "
                        "effective surviving insulation thickness; sacrificial recession "
                        "allowance is reported separately and added to as-built thickness."
                    ),
                    "effective_thermal_thickness_m": effective_thermal_thickness_m,
                    "surviving_insulation_thickness_m": effective_thermal_thickness_m,
                    "as_built_total_thickness_m": recommended_thickness_m,
                    "recession_allowance_m": recession_depth_m,
                    "total_tps_thickness_m": recommended_thickness_m,
                    "recession_threshold_k": recession_threshold_k,
                    "recession_active_time_s": recession_active_time_s,
                    "post_recession_peak_backface_k": response.peak_backface_temperature_k,
                }
                warnings.append(
                    "L2 decomposing-solid path neglects pyrolysis-gas energy absorption and blowing correction."
                )
                if not convergence.converged:
                    warnings.append(
                        "L2 thickness solver did not fully converge: "
                        f"{convergence.status} ({convergence.message or 'no detail'})"
                    )
            else:
                surface_emissivity_value = float(selected_material_props.get("emissivity", 0.85))
                response = simulate_tps_response(
                    heating_rate_w_m2=tuple(heating_rate_w_m2),
                    time_s=tuple(time_s),
                    thickness_m=recommended_thickness_m,
                    density_kg_m3=float(selected_material_props["density"]),
                    k_w_mk=float(selected_material_props["k"]),
                    cp_j_kgk=float(selected_material_props["cp"]),
                    initial_temperature_k=280.0,
                    biology_limit_k=bondline_temperature_limit_k,
                    boundary_mode=boundary_mode,
                    surface_emissivity=surface_emissivity_value,
                    surface_absorptivity=1.0,
                )
        else:
            warnings.append(
                "Transient wall/backface thermal response is unavailable for "
                "'engineering_correlation'. Select 'conduction_constant_property' "
                "for reradiating constant-property wall/backface response."
            )

        payload_temperature_limit_pass: bool | None = None
        if response is None:
            peak_backface_k = None
            status = AnalysisStatus.warning
        else:
            peak_backface_k = float(response.peak_backface_temperature_k)
            payload_temperature_limit_pass = peak_backface_k <= payload_temperature_limit_k
            status = (
                AnalysisStatus.valid
                if peak_backface_k <= bondline_temperature_limit_k
                else AnalysisStatus.warning
            )
            if not bool(response.surface_balance_converged):
                status = AnalysisStatus.warning
                warnings.append(
                    "surface energy-balance iteration did not fully converge for all timesteps; "
                    "inspect max_surface_balance_residual_k."
                )
            if not payload_temperature_limit_pass:
                status = AnalysisStatus.warning
            if (
                sizing_convergence_payload is not None
                and sizing_convergence_payload.get("status") == "unbracketed_at_max_thickness"
            ):
                status = AnalysisStatus.blocked
            if peak_backface_k > bondline_temperature_limit_k:
                warnings.append(
                    "backface temperature exceeds TPS bondline limit: "
                    f"{peak_backface_k:.1f} K > {bondline_temperature_limit_k:.1f} K"
                )
            if peak_backface_k > payload_temperature_limit_k:
                warnings.append(
                    "backface temperature exceeds payload survival limit: "
                    f"{peak_backface_k:.1f} K > {payload_temperature_limit_k:.1f} K"
                )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=status,
            values={
                "fidelity_method_requested": method_resolution.requested_method,
                "fidelity_method": active_method,
                "fidelity_rung": method_profile.fidelity_rung,
                "fidelity_label": method_profile.fidelity_label,
                "sizing_criterion": method_profile.sizing_criterion,
                "physics_claims": list(method_profile.physics_claims),
                "limitations": list(method_profile.limitations),
                "deprecation_warnings": list(method_resolution.warnings),
                "available_fidelity_methods": available_methods,
                "transient_thermal_response_available": response is not None,
                "surface_boundary_model": (
                    "radiative_equilibrium"
                    if active_method in {
                        TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
                        TPS_METHOD_DEC_BRAUN_DECOMPOSING,
                    }
                    else "applied_flux"
                    if response is not None
                    else None
                ),
                "surface_emissivity": (surface_emissivity_value if response is not None else None),
                "selected_material": (
                    selected_material_evaluated
                    if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                    else selected_material or selected_row.get("material")
                ),
                "selected_material_requested": selected_material_requested,
                "selected_material_evaluated": (
                    selected_material_evaluated
                    if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                    else selected_material or selected_row.get("material")
                ),
                "required_inputs": (
                    required_l2_inputs
                    if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                    else []
                ),
                "missing_inputs": (
                    missing_l2_inputs
                    if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                    else []
                ),
                "material_readiness": (
                    material_readiness_payload
                    if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                    else {}
                ),
                "selected_trajectory_driver": driver,
                "peak_heat_flux_w_m2": peak_heat_flux_w_m2,
                "total_heat_load_j_m2": total_heat_load_j_m2,
                "reference_diameter_m": reference_diameter_m,
                "entry_duration_s": entry_duration_s,
                "recommended_thickness_m": recommended_thickness_m,
                "estimated_tps_mass_kg": _as_float(selected_row.get("estimated_mass_kg"), 0.0),
                "bondline_temperature_limit_k": bondline_temperature_limit_k,
                "payload_temperature_limit_k": payload_temperature_limit_k,
                "payload_temperature_limit_pass": payload_temperature_limit_pass,
                "sizing_convergence": sizing_convergence_payload,
                "recession_model": "temperature_thresholded_q_over_rho_habl",
                "recession_threshold_k": recession_threshold_k,
                "recession_active_time_s": recession_active_time_s,
                "recession_depth_m": recession_depth_m,
                "recession_coupled_sizing": (
                    bool(sizing_convergence_payload.get("recession_coupled_sizing"))
                    if sizing_convergence_payload is not None
                    else False
                ),
                "recession_coupling_mode": (
                    sizing_convergence_payload.get("recession_coupling_mode")
                    if sizing_convergence_payload is not None
                    else None
                ),
                "thermal_depth_basis": (
                    sizing_convergence_payload.get("thermal_depth_basis")
                    if sizing_convergence_payload is not None
                    else None
                ),
                "char_depth_m": (
                    _as_float(selected_row.get("char_depth_mm")) / 1000.0
                    if (
                        active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                        and selected_row.get("char_depth_mm") is not None
                    )
                    else None
                ),
                "char_depth_definition": (
                    "Depth to final char fraction >= 0.5."
                    if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                    else None
                ),
                "effective_thermal_thickness_m": effective_thermal_thickness_m,
                "remaining_thickness_m": max(
                    effective_thermal_thickness_m
                    - (
                        _as_float(selected_row.get("char_depth_mm")) / 1000.0
                        if (
                            active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                            and selected_row.get("char_depth_mm") is not None
                        )
                        else 0.0
                    ),
                    0.0,
                ),
                "wall_temperature_time_s": (list(response.time_s) if response is not None else []),
                "wall_temperature_surface_k": (
                    list(response.surface_temperature_k) if response is not None else []
                ),
                "wall_temperature_backface_k": (
                    list(response.backface_temperature_k) if response is not None else []
                ),
                "in_depth_sensor_depths_m": (
                    list(response.sensor_depths_m) if response is not None else []
                ),
                "in_depth_temperature_profiles_k": (
                    [list(row) for row in response.temperature_profiles_k]
                    if response is not None
                    else []
                ),
                "in_depth_char_fraction_profiles": (
                    [list(row) for row in response.char_fraction_profiles]
                    if response is not None and response.char_fraction_profiles
                    else []
                ),
                "in_depth_char_final_profile": (
                    list(response.final_node_char_fraction)
                    if response is not None and response.final_node_char_fraction
                    else []
                ),
                "peak_surface_temperature_k": (
                    float(response.peak_surface_temperature_k) if response is not None else None
                ),
                "surface_balance_converged": (
                    bool(response.surface_balance_converged) if response is not None else None
                ),
                "max_surface_balance_residual_k": (
                    float(response.max_surface_balance_residual_k)
                    if response is not None
                    else None
                ),
                "max_surface_balance_iterations": (
                    int(response.max_surface_balance_iterations)
                    if response is not None
                    else None
                ),
                "pre_recession_peak_backface_temperature_k": pre_recession_peak_backface_k,
                "peak_backface_temperature_k": peak_backface_k,
                "time_to_biology_limit_s": (
                    response.time_to_biology_limit_s if response is not None else None
                ),
                "candidate_rows": candidate_rows,
            },
            units={
                "peak_heat_flux_w_m2": "W/m^2",
                "total_heat_load_j_m2": "J/m^2",
                "reference_diameter_m": "m",
                "entry_duration_s": "s",
                "recommended_thickness_m": "m",
                "estimated_tps_mass_kg": "kg",
                "bondline_temperature_limit_k": "K",
                "payload_temperature_limit_k": "K",
                "recession_depth_m": "m",
                "recession_threshold_k": "K",
                "recession_active_time_s": "s",
                "effective_thermal_thickness_m": "m",
                "char_depth_m": "m",
                "remaining_thickness_m": "m",
                "max_surface_balance_residual_k": "K",
                "pre_recession_peak_backface_temperature_k": "K",
                "peak_surface_temperature_k": "K",
                "peak_backface_temperature_k": "K",
                "time_to_biology_limit_s": "s",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_functions": (
                    [
                        "analyses.structures.entry_tps_fidelity.estimate_tps_sizing",
                        "analyses.structures.entry_tps_fidelity.size_decomposing_plus_recession_to_bondline_limit",
                    ]
                    if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                    else [
                        "analyses.structures.entry_tps_fidelity.estimate_tps_sizing",
                        "analyses.structures.entry_tps_fidelity.size_insulation_plus_recession_to_bondline_limit",
                    ]
                    if sizing_convergence_payload is not None
                    else [
                        "analyses.structures.entry_tps_fidelity.estimate_tps_sizing",
                        "analyses.structures.entry_tps_fidelity.simulate_tps_response",
                    ]
                    if response is not None
                    else [
                        "analyses.structures.entry_tps_fidelity.estimate_tps_sizing",
                    ]
                ),
                "active_method": active_method,
                "requested_method": method_resolution.requested_method,
                "catalogue": "data/catalogue/tps/ablative_materials.yaml",
                "l2_kinetics_catalogue": (
                    l2_kinetics_source
                    if active_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
                    else None
                ),
            },
            dependencies=["mission.entry_corridor"],
        )


@dataclass(frozen=True)
class MissionDeorbitDisposalLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="mission.deorbit_disposal.low",
        domain=AnalysisDomain.mission,
        discipline="deorbit_disposal",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.shared.orbit_alt_km",
            "mission.concept.entry_mass_kg",
            "mission.cubesat_platforms",
            "mission.spacecraft_bus_options",
        ],
        outputs=["mission.deorbit_disposal"],
        assumptions=[
            "Uses deorbit-budget low-fidelity Hohmann + margins model.",
            "Inclination-change delta-v is held at zero for first-pass architecture comparisons.",
            "Propulsion capability is evaluated from a declared external platform or scenario-native onboard capability where available.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "mission.deorbit_disposal"
        try:
            target_lat_deg = _recovery_target_lat_deg(context)
            mission_orbit_alt_km = _shared_orbit_alt_km(context)
            mission_inclination_deg = _shared_inclination_deg(context)
            mass_kg = float(context.concept.entry_mass_kg)
            payload_mass_kg = float(context.concept.payload_mass_kg)
            architecture = context.architecture
            platform_option, selected_platform_key = _select_platform_candidate(context)
            uses_external_platform = _uses_selected_platform(context)
            launch_context = _select_launch_vehicle_context(context)
            platform_vendor = (
                str(getattr(platform_option, "vendor"))
                if platform_option is not None and getattr(platform_option, "vendor", None)
                else None
            )
            platform_model = (
                str(getattr(platform_option, "model"))
                if platform_option is not None and getattr(platform_option, "model", None)
                else None
            )
            platform_dry_mass_kg = (
                float(getattr(platform_option, "dry_mass_kg"))
                if platform_option is not None and getattr(platform_option, "dry_mass_kg", None) is not None
                else None
            )
            platform_prop_system = (
                str(getattr(platform_option, "prop_system"))
                if platform_option is not None and getattr(platform_option, "prop_system", None)
                else None
            )
            platform_isp_s = (
                float(getattr(platform_option, "isp_s"))
                if platform_option is not None and getattr(platform_option, "isp_s", None) is not None
                else None
            )
            platform_thrust_n = (
                float(getattr(platform_option, "thrust_N"))
                if platform_option is not None and getattr(platform_option, "thrust_N", None) is not None
                else None
            )
            platform_burn_power_w = (
                float(getattr(platform_option, "burn_power_W"))
                if platform_option is not None and getattr(platform_option, "burn_power_W", None) is not None
                else 0.0
            )
            platform_max_prop_kg = (
                float(getattr(platform_option, "max_prop_kg"))
                if platform_option is not None and getattr(platform_option, "max_prop_kg", None) is not None
                else None
            )
            platform_total_impulse_capacity_ns = (
                float(getattr(platform_option, "total_impulse_capacity_Ns"))
                if platform_option is not None
                and getattr(platform_option, "total_impulse_capacity_Ns", None) is not None
                else None
            )
            selected_propulsion_system_key = (
                str(getattr(platform_option, "selected_propulsion_system_key"))
                if platform_option is not None
                and getattr(platform_option, "selected_propulsion_system_key", None)
                else None
            )
            platform_orbit_alt_km = (
                float(getattr(platform_option, "orbit_alt_km"))
                if platform_option is not None and getattr(platform_option, "orbit_alt_km", None) is not None
                else None
            )

            selected_launch_vehicle = (
                str(launch_context.get("selected_launch_vehicle"))
                if isinstance(launch_context.get("selected_launch_vehicle"), str)
                else None
            )
            selected_launch_provider = (
                str(launch_context.get("selected_launch_provider"))
                if isinstance(launch_context.get("selected_launch_provider"), str)
                else None
            )
            selected_launch_nominal_altitude_km = _as_float(
                launch_context.get("selected_launch_nominal_altitude_km"),
                mission_orbit_alt_km,
            )
            selected_launch_nominal_inclination_deg = _as_float(
                launch_context.get("selected_launch_nominal_inclination_deg"),
                mission_inclination_deg,
            )
            # A selected external carrier can own the mission orbit.  The IRV's
            # onboard-capability record cannot: its orbit is the launch injection.
            orbit_alt_km = (
                platform_orbit_alt_km if uses_external_platform else None
            ) or selected_launch_nominal_altitude_km
            inc_deg = selected_launch_nominal_inclination_deg

            isp_s = _deorbit_isp_s(context.scenario_features, platform_isp_s)
            base_entry_fpa_deg = _shared_eip_fpa_deg(context)
            result = compute_deorbit_budget(
                orbit_alt_km=orbit_alt_km,
                inclination_change_deg=0.0,
                eip_alt_km=120.0,
                eip_fpa_deg=base_entry_fpa_deg,
                mass_kg=mass_kg,
                isp_s=isp_s,
                incl_deg=inc_deg,
                landing_lat_deg=target_lat_deg if target_lat_deg is not None else 0.0,
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"deorbit/disposal inputs unavailable: {exc}",
            )

        maneuver_count = _positive_int(
            context.run_settings.get("deorbit_maneuver_count"),
            default=1,
        )
        def _authority_for(deorbit_result: Any) -> dict[str, float | int | None]:
            delta_v_total_ms_local = float(deorbit_result.delta_v_total_ms)
            propellant_mass_kg_local = float(deorbit_result.propellant_mass_kg)
            return compute_deorbit_authority_metrics(
                required_delta_v_ms=delta_v_total_ms_local,
                required_propellant_mass_kg=propellant_mass_kg_local,
                mass_kg=mass_kg,
                maneuver_count=maneuver_count,
                thrust_n=platform_thrust_n,
                burn_power_w=platform_burn_power_w,
                isp_s=isp_s,
                max_prop_kg=platform_max_prop_kg,
                dry_mass_kg=platform_dry_mass_kg if platform_dry_mass_kg is not None else mass_kg,
                payload_mass_kg=payload_mass_kg,
                total_impulse_capacity_ns=platform_total_impulse_capacity_ns,
            )

        authority = _authority_for(result)
        burn_duration_per_maneuver_s = authority.get("burn_duration_per_maneuver_s")
        host_delta_v_capacity_ms = authority.get("host_platform_delta_v_capacity_ms")
        host_total_impulse_capacity_ns = authority.get("host_platform_total_impulse_capacity_Ns")
        total_impulse_required_ns = authority.get("total_impulse_Ns")
        uses_continuous_spiral = bool(
            platform_prop_system and is_continuous_thrust(platform_prop_system)
        )
        spiral_duration_days: float | None = None
        spiral_duration_years: float | None = None
        if (
            uses_continuous_spiral
            and platform_thrust_n is not None
            and platform_thrust_n > 0.0
        ):
            stack_dry_mass_kg = (
                platform_dry_mass_kg + max(payload_mass_kg, 0.0)
                if platform_dry_mass_kg is not None and platform_dry_mass_kg > 0.0
                else mass_kg
            )
            stack_wet_mass_kg = stack_dry_mass_kg + max(platform_max_prop_kg or 0.0, 0.0)
            spiral_duration_days = float(
                spiral_reentry_days(
                    platform_thrust_n,
                    stack_wet_mass_kg,
                    orbit_alt_km,
                )
            )
            if spiral_duration_days > 0.0:
                spiral_duration_years = spiral_duration_days / 365.25

        deorbit_execution_model = (
            "continuous_low_thrust_spiral"
            if uses_continuous_spiral
            else "impulsive_burn"
        )
        control_profile = derive_reentry_control_profile(
            features=context.scenario_features,
            base_entry_fpa_deg=base_entry_fpa_deg,
            deorbit_execution_model=deorbit_execution_model,
            required_delta_v_ms=float(result.delta_v_total_ms),
            host_delta_v_capacity_ms=(
                float(host_delta_v_capacity_ms)
                if host_delta_v_capacity_ms is not None
                else None
            ),
            burn_duration_per_maneuver_s=(
                float(burn_duration_per_maneuver_s)
                if burn_duration_per_maneuver_s is not None
                else None
            ),
            spiral_duration_days=spiral_duration_days,
        )

        # Solve final de-orbit state at the control-profile FPA so the published
        # EIP velocity and FPA come from the same transfer geometry.
        result = compute_deorbit_budget(
            orbit_alt_km=orbit_alt_km,
            inclination_change_deg=0.0,
            eip_alt_km=120.0,
            eip_fpa_deg=control_profile.nominal_entry_fpa_deg,
            mass_kg=mass_kg,
            isp_s=isp_s,
            incl_deg=inc_deg,
            landing_lat_deg=target_lat_deg if target_lat_deg is not None else 0.0,
        )
        authority = _authority_for(result)
        burn_duration_per_maneuver_s = authority.get("burn_duration_per_maneuver_s")
        host_delta_v_capacity_ms = authority.get("host_platform_delta_v_capacity_ms")
        host_total_impulse_capacity_ns = authority.get("host_platform_total_impulse_capacity_Ns")
        total_impulse_required_ns = authority.get("total_impulse_Ns")

        # One refinement pass closes the small authority-ratio feedback loop.
        refined_profile = derive_reentry_control_profile(
            features=context.scenario_features,
            base_entry_fpa_deg=base_entry_fpa_deg,
            deorbit_execution_model=deorbit_execution_model,
            required_delta_v_ms=float(result.delta_v_total_ms),
            host_delta_v_capacity_ms=(
                float(host_delta_v_capacity_ms)
                if host_delta_v_capacity_ms is not None
                else None
            ),
            burn_duration_per_maneuver_s=(
                float(burn_duration_per_maneuver_s)
                if burn_duration_per_maneuver_s is not None
                else None
            ),
            spiral_duration_days=spiral_duration_days,
        )
        if abs(refined_profile.nominal_entry_fpa_deg - control_profile.nominal_entry_fpa_deg) > 1e-6:
            control_profile = refined_profile
            result = compute_deorbit_budget(
                orbit_alt_km=orbit_alt_km,
                inclination_change_deg=0.0,
                eip_alt_km=120.0,
                eip_fpa_deg=control_profile.nominal_entry_fpa_deg,
                mass_kg=mass_kg,
                isp_s=isp_s,
                incl_deg=inc_deg,
                landing_lat_deg=target_lat_deg if target_lat_deg is not None else 0.0,
            )
            authority = _authority_for(result)
            burn_duration_per_maneuver_s = authority.get("burn_duration_per_maneuver_s")
            host_delta_v_capacity_ms = authority.get("host_platform_delta_v_capacity_ms")
            host_total_impulse_capacity_ns = authority.get("host_platform_total_impulse_capacity_Ns")
            total_impulse_required_ns = authority.get("total_impulse_Ns")
        else:
            control_profile = refined_profile

        delta_v_total_ms = float(result.delta_v_total_ms)
        propellant_mass_kg = float(result.propellant_mass_kg)
        propellant_fraction = propellant_mass_kg / mass_kg if mass_kg > 0.0 else 1.0
        warnings: list[str] = []
        feasible = delta_v_total_ms <= 250.0 and propellant_fraction <= 0.25
        if uses_continuous_spiral:
            feasible = spiral_duration_days is not None and spiral_duration_days > 0.0
        if _requires_host_platform(context.scenario_features) and platform_option is None:
            warnings.append(
                "selected host platform is unavailable; de-orbit authority is not tied to host capability evidence"
            )
            feasible = False
        if (
            _requires_host_platform(context.scenario_features)
            and platform_option is not None
            and (platform_dry_mass_kg is None or platform_dry_mass_kg <= 0.0)
        ):
            warnings.append(
                "host dry mass is unavailable; delta-v capacity uses entry-mass fallback basis"
            )
        capability_label = "host platform" if uses_external_platform else "onboard propulsion"
        if host_delta_v_capacity_ms is not None and host_delta_v_capacity_ms < delta_v_total_ms:
            warnings.append(f"{capability_label} delta-v capacity is below required de-orbit delta-v")
            feasible = False
        if (
            host_total_impulse_capacity_ns is not None
            and total_impulse_required_ns is not None
            and host_total_impulse_capacity_ns < total_impulse_required_ns
        ):
            warnings.append(f"{capability_label} total impulse capacity is below required impulse")
            feasible = False
        if platform_max_prop_kg is not None and platform_max_prop_kg < propellant_mass_kg:
            warnings.append(f"required propellant mass exceeds {capability_label} propellant capacity")
            feasible = False
        if (
            selected_propulsion_system_key
            and getattr(platform_option, "propulsion_mass_basis_complete", True) is False
        ):
            warnings.append(
                "selected propulsion complete-system dry mass is not public; vehicle mass closure remains OPEN"
            )
            feasible = False
        if selected_propulsion_system_key and getattr(platform_option, "burn_power_W", None) is None:
            warnings.append(
                "selected propulsion firing power is not public; de-orbit EPS closure remains OPEN"
            )
            feasible = False
        if (
            not uses_continuous_spiral
            and burn_duration_per_maneuver_s is not None
            and burn_duration_per_maneuver_s > _DEFAULT_MAX_BURN_PER_MANEUVER_S
        ):
            warnings.append(
                f"per-manoeuvre burn duration ({burn_duration_per_maneuver_s:.0f} s) exceeds the {int(_DEFAULT_MAX_BURN_PER_MANEUVER_S)} s planning guardrail"
            )
        if (
            uses_continuous_spiral
            and spiral_duration_days is not None
            and spiral_duration_days > 3650.0
        ):
            warnings.append(
                "continuous-thrust spiral duration exceeds 10 years; disposal timeline is weak for programme closure"
            )
        if (
            uses_continuous_spiral
            and (
                platform_thrust_n is None
                or platform_thrust_n <= 0.0
                or spiral_duration_days is None
                or spiral_duration_days <= 0.0
            )
        ):
            warnings.append(
                "continuous-thrust propulsion selected but spiral duration cannot be evaluated from thrust/mass inputs"
            )
            feasible = False
        if selected_launch_vehicle is None:
            warnings.append(
                "launch vehicle not explicitly selected; launch inclination/altitude fall back to mission defaults"
            )
        if (
            platform_orbit_alt_km is not None
            and selected_launch_nominal_altitude_km is not None
            and abs(platform_orbit_alt_km - selected_launch_nominal_altitude_km) > 30.0
        ):
            warnings.append(
                "host platform orbit altitude differs materially from selected launch nominal altitude"
            )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if feasible else AnalysisStatus.warning,
            values={
                "delta_v_total_ms": delta_v_total_ms,
                "propellant_mass_kg": propellant_mass_kg,
                "propellant_fraction": propellant_fraction,
                "deorbit_execution_model": deorbit_execution_model,
                "propulsion_type": platform_prop_system,
                "spiral_duration_days": spiral_duration_days,
                "spiral_duration_years": spiral_duration_years,
                "delta_v_per_maneuver_ms": authority.get("delta_v_per_maneuver_ms"),
                "maneuver_count": authority.get("maneuver_count"),
                "thrust_per_maneuver_mN": authority.get("thrust_per_maneuver_mN"),
                "power_per_maneuver_W": authority.get("power_per_maneuver_W"),
                "total_impulse_per_maneuver_Ns": authority.get("total_impulse_per_maneuver_Ns"),
                "total_impulse_Ns": authority.get("total_impulse_Ns"),
                "burn_duration_per_maneuver_s": authority.get("burn_duration_per_maneuver_s"),
                "burn_duration_total_s": authority.get("burn_duration_total_s"),
                "total_maneuver_energy_Wh": authority.get("total_maneuver_energy_Wh"),
                "selected_launch_vehicle": selected_launch_vehicle,
                "selected_launch_provider": selected_launch_provider,
                "selected_launch_nominal_altitude_km": selected_launch_nominal_altitude_km,
                "selected_launch_nominal_inclination_deg": selected_launch_nominal_inclination_deg,
                "selected_orbit_altitude_km": orbit_alt_km,
                "recovery_target_lat_deg": target_lat_deg,
                "terminal_geometry": (
                    "controlled_recovery_targeted"
                    if target_lat_deg is not None
                    else "non_localised"
                ),
                "propulsion_isp_s": platform_isp_s,
                "propulsion_max_prop_kg": platform_max_prop_kg,
                "propulsion_thrust_N": platform_thrust_n,
                "propulsion_burn_power_W": platform_burn_power_w,
                "propulsion_total_impulse_capacity_Ns": authority.get("host_platform_total_impulse_capacity_Ns"),
                "propulsion_delta_v_capacity_ms": authority.get("host_platform_delta_v_capacity_ms"),
                "propulsion_delta_v_margin_ms": authority.get("host_platform_delta_v_margin_ms"),
                "propulsion_impulse_margin_Ns": authority.get("host_platform_impulse_margin_Ns"),
                "propulsion_propellant_margin_kg": authority.get("host_platform_propellant_margin_kg"),
                "selected_propulsion_system_key": selected_propulsion_system_key,
                "selected_propulsion_system_label": getattr(
                    platform_option, "selected_propulsion_system_label", None
                ),
                **(
                    {
                        "selected_host_platform_key": selected_platform_key,
                        "selected_host_platform_vendor": platform_vendor,
                        "selected_host_platform_model": platform_model,
                        "host_platform_isp_s": platform_isp_s,
                        "host_platform_max_prop_kg": platform_max_prop_kg,
                        "host_platform_thrust_N": platform_thrust_n,
                        "host_platform_burn_power_W": platform_burn_power_w,
                        "host_platform_total_impulse_capacity_Ns": authority.get("host_platform_total_impulse_capacity_Ns"),
                        "host_platform_delta_v_capacity_ms": authority.get("host_platform_delta_v_capacity_ms"),
                        "host_platform_delta_v_margin_ms": authority.get("host_platform_delta_v_margin_ms"),
                        "host_platform_impulse_margin_Ns": authority.get("host_platform_impulse_margin_Ns"),
                        "host_platform_propellant_margin_kg": authority.get("host_platform_propellant_margin_kg"),
                    }
                    if uses_external_platform
                    else {}
                ),
                "reentry_control_regime": control_profile.regime,
                "reentry_authority_ratio": control_profile.authority_ratio,
                "recommended_entry_fpa_deg": control_profile.nominal_entry_fpa_deg,
                "dispersion_fpa_sigma_deg": control_profile.fpa_sigma_deg,
                "dispersion_velocity_sigma_ms": control_profile.velocity_sigma_ms,
                "dispersion_mass_sigma_pct": control_profile.mass_sigma_pct,
                "dispersion_cd_sigma_pct": control_profile.cd_sigma_pct,
                "dispersion_density_scale_sigma": control_profile.density_scale_sigma,
                "assumed_dispersion_crosstrack_sigma_m": control_profile.crosstrack_sigma_m,
                "dispersion_crosstrack_sigma_m": control_profile.crosstrack_sigma_m,
                "dispersion_profile_notes": list(control_profile.notes),
                "coast_duration_min": float(result.coast_duration_min),
                "eip_velocity_ms": float(result.eip_velocity_ms),
                "eip_velocity_relative_ms": float(result.eip_velocity_relative_ms),
                "transfer_apogee_alt_km": (
                    float(result.transfer_apogee_alt_km)
                    if result.transfer_apogee_alt_km is not None
                    else None
                ),
                "transfer_perigee_alt_km": (
                    float(result.transfer_perigee_alt_km)
                    if result.transfer_perigee_alt_km is not None
                    else None
                ),
                "entry_fpa_deg": (
                    float(result.entry_fpa_deg)
                    if result.entry_fpa_deg is not None
                    else float(control_profile.nominal_entry_fpa_deg)
                ),
                "disposal_feasible": feasible,
            },
            units={
                "delta_v_total_ms": "m/s",
                "delta_v_per_maneuver_ms": "m/s",
                "propellant_mass_kg": "kg",
                "propellant_fraction": "fraction",
                "spiral_duration_days": "days",
                "spiral_duration_years": "years",
                "thrust_per_maneuver_mN": "mN",
                "power_per_maneuver_W": "W",
                "total_impulse_per_maneuver_Ns": "N*s",
                "total_impulse_Ns": "N*s",
                "burn_duration_per_maneuver_s": "s",
                "burn_duration_total_s": "s",
                "total_maneuver_energy_Wh": "Wh",
                "propulsion_isp_s": "s",
                "propulsion_max_prop_kg": "kg",
                "propulsion_thrust_N": "N",
                "propulsion_burn_power_W": "W",
                "propulsion_total_impulse_capacity_Ns": "N*s",
                "propulsion_delta_v_capacity_ms": "m/s",
                "propulsion_delta_v_margin_ms": "m/s",
                "propulsion_impulse_margin_Ns": "N*s",
                "propulsion_propellant_margin_kg": "kg",
                "selected_launch_nominal_altitude_km": "km",
                "selected_launch_nominal_inclination_deg": "deg",
                "selected_orbit_altitude_km": "km",
                **(
                    {
                        "host_platform_isp_s": "s",
                        "host_platform_max_prop_kg": "kg",
                        "host_platform_thrust_N": "N",
                        "host_platform_burn_power_W": "W",
                        "host_platform_total_impulse_capacity_Ns": "N*s",
                        "host_platform_delta_v_capacity_ms": "m/s",
                        "host_platform_delta_v_margin_ms": "m/s",
                        "host_platform_impulse_margin_Ns": "N*s",
                        "host_platform_propellant_margin_kg": "kg",
                    }
                    if uses_external_platform
                    else {}
                ),
                "recommended_entry_fpa_deg": "deg",
                "dispersion_fpa_sigma_deg": "deg",
                "dispersion_velocity_sigma_ms": "m/s",
                "dispersion_mass_sigma_pct": "%",
                "dispersion_cd_sigma_pct": "%",
                "dispersion_density_scale_sigma": "fraction",
                "assumed_dispersion_crosstrack_sigma_m": "m",
                "dispersion_crosstrack_sigma_m": "m",
                "coast_duration_min": "min",
                "eip_velocity_ms": "m/s",
                "eip_velocity_relative_ms": "m/s",
                "transfer_apogee_alt_km": "km",
                "transfer_perigee_alt_km": "km",
                "entry_fpa_deg": "deg",
            },
            warnings=warnings if warnings else ([] if feasible else ["deorbit delta-v or propellant fraction exceeds low-fidelity envelope"]),
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.astrodynamics.deorbit.compute_deorbit_budget",
                "architecture": architecture,
                "isp_s": isp_s,
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if uses_external_platform
                    else {
                        "onboard_capability_source": getattr(platform_option, "source", None),
                        "onboard_capability_maturity": getattr(platform_option, "maturity", None),
                        "selected_propulsion_system_key": selected_propulsion_system_key,
                        "propulsion_source_url": getattr(
                            platform_option, "propulsion_source_url", None
                        ),
                        "propulsion_source_claim": getattr(
                            platform_option, "propulsion_source_claim", None
                        ),
                    }
                ),
                "selected_launch_vehicle": selected_launch_vehicle,
                "selected_launch_provider": selected_launch_provider,
                "reentry_control_profile_source": (
                    "analyses.astrodynamics.reentry_control_profile.derive_reentry_control_profile"
                ),
            },
        )


@dataclass(frozen=True)
class _PowerModeDefinition:
    mode_id: str
    duty_cycle_frac: float
    active_subsystems: tuple[str, ...]
    thermal_case_id: str
    thermal_case_provenance: str
    regime: str
    description: str


@dataclass(frozen=True)
class _KitBudgetDefinition:
    form_factor: str
    power_budget_w: float | None
    survival_energy_budget_wh: float | None
    source: str
    is_placeholder: bool


@dataclass(frozen=True)
class _ScienceReturnAssumptions:
    l0_health_kbps: float
    l1_fraction_of_science: float
    l2_fraction_of_science: float
    l3_fraction_of_science: float
    default_contact_duration_min: float
    source: str


_DEFAULT_HEATER_ELEMENTS_W = (1.5, 0.8)
_DEFAULT_BUS_POWER_W = 2.0
_DEFAULT_COMMS_POWER_W = 1.5
_DEFAULT_ADCS_POWER_W = 1.2
_DEFAULT_BATTERY_SPECIFIC_ENERGY_WH_PER_KG = 150.0
_SCIENCE_RETURN_ASSUMPTIONS_PATH = Path("data/catalogue/biology/science_return_assumptions.yaml")
_OPERATIONS_PROFILE_PATH = Path("data/operations/profiles.yaml")
_IRV_SYSTEM_CATALOGUE_PATH = Path("data/catalogue/system/integrated_return_vehicle_pbs.yaml")
_POWER_MODE_REQUIRED_IDS = {
    "launch_off",
    "deployment",
    "detumble",
    "commissioning",
    "nominal_science",
    "eclipse",
    "comms_pass",
    "safe",
}


def _as_optional_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _payload_biological_requirements(context: AnalysisContext) -> dict[str, Any]:
    payload = context.concept.vehicle.payload if context.concept.vehicle else None
    if payload is None or not isinstance(payload.biological_requirements, dict):
        return {}
    return dict(payload.biological_requirements)


def _resolve_payload_heater_spec(
    context: AnalysisContext,
) -> tuple[float, tuple[float, float], str]:
    default_total_w = float(sum(_DEFAULT_HEATER_ELEMENTS_W))
    ratio_a = float(_DEFAULT_HEATER_ELEMENTS_W[0]) / default_total_w
    ratio_b = float(_DEFAULT_HEATER_ELEMENTS_W[1]) / default_total_w
    biology = _payload_biological_requirements(context)

    override_pair = context.run_settings.get("payload_heater_max_w_per_element")
    if isinstance(override_pair, (list, tuple)) and len(override_pair) == 2:
        heater_a = _as_optional_float(override_pair[0])
        heater_b = _as_optional_float(override_pair[1])
        if heater_a is not None and heater_b is not None and heater_a > 0.0 and heater_b > 0.0:
            return (
                float(heater_a + heater_b),
                (float(heater_a), float(heater_b)),
                "run_settings.payload_heater_max_w_per_element",
            )

    override_total = _as_optional_float(context.run_settings.get("payload_heater_installed_W"))
    if override_total is not None and override_total > 0.0:
        return (
            float(override_total),
            (float(override_total * ratio_a), float(override_total * ratio_b)),
            "run_settings.payload_heater_installed_W",
        )

    installed_total = _as_optional_float(biology.get("thermal_heater_installed_W"))
    if installed_total is not None and installed_total > 0.0:
        return (
            float(installed_total),
            (float(installed_total * ratio_a), float(installed_total * ratio_b)),
            "biological_requirements.thermal_heater_installed_W",
        )

    return (
        default_total_w,
        (float(_DEFAULT_HEATER_ELEMENTS_W[0]), float(_DEFAULT_HEATER_ELEMENTS_W[1])),
        "thermal_model.default_heater_elements",
    )


def _load_power_mode_catalogue(path: Path = Path("data/power_modes.yaml")) -> list[_PowerModeDefinition]:
    if not path.exists():
        raise FileNotFoundError(path)
    payload = yaml.safe_load(path.read_text())
    if not isinstance(payload, dict):
        raise ValueError("power mode catalogue is not a mapping")
    raw_modes = payload.get("power_modes")
    if not isinstance(raw_modes, list):
        raise ValueError("power mode catalogue missing power_modes list")

    rows: list[_PowerModeDefinition] = []
    seen_ids: set[str] = set()
    total_duty = 0.0

    for raw in raw_modes:
        if not isinstance(raw, dict):
            raise ValueError("power mode entry is not a mapping")
        mode_id = str(raw.get("mode") or raw.get("name") or "").strip()
        if not mode_id:
            raise ValueError("power mode entry missing mode/name")
        if mode_id in seen_ids:
            raise ValueError(f"duplicate power mode id: {mode_id}")
        seen_ids.add(mode_id)

        duty_obj = _as_optional_float(raw.get("duty_cycle_frac"))
        if duty_obj is None or duty_obj < 0.0 or duty_obj > 1.0:
            raise ValueError(f"invalid duty_cycle_frac for mode {mode_id}")
        total_duty += float(duty_obj)

        active_raw = raw.get("active_subsystems")
        if not isinstance(active_raw, list) or len(active_raw) == 0:
            raise ValueError(f"active_subsystems missing for mode {mode_id}")
        active_subsystems = tuple(str(item).strip() for item in active_raw if str(item).strip())
        if len(active_subsystems) == 0:
            raise ValueError(f"active_subsystems empty after normalisation for mode {mode_id}")

        link = raw.get("thermal_case_link")
        if not isinstance(link, dict):
            raise ValueError(f"thermal_case_link missing for mode {mode_id}")
        case_id = str(link.get("case_id") or "").strip()
        provenance = str(link.get("provenance") or "").strip()
        if not case_id or not provenance:
            raise ValueError(f"thermal_case_link must include case_id/provenance for mode {mode_id}")

        rows.append(
            _PowerModeDefinition(
                mode_id=mode_id,
                duty_cycle_frac=float(duty_obj),
                active_subsystems=active_subsystems,
                thermal_case_id=case_id,
                thermal_case_provenance=provenance,
                regime=str(raw.get("regime") or "nominal"),
                description=str(raw.get("description") or ""),
            )
        )

    missing = sorted(_POWER_MODE_REQUIRED_IDS - {row.mode_id for row in rows})
    if missing:
        raise ValueError(f"power mode catalogue missing required modes: {missing}")
    if abs(total_duty - 1.0) > 1e-3:
        raise ValueError(f"power mode duty cycle does not sum to 1.0 (got {total_duty:.6f})")
    return rows


def _integrated_vehicle_power_modes(
    *,
    propulsion_power_w: float | None,
    propulsion_burn_duration_s: float | None,
    mission_duration_h: float,
    path: Path = _IRV_SYSTEM_CATALOGUE_PATH,
) -> tuple[list[dict[str, Any]], float, float, float, float, str]:
    """Resolve whole-vehicle IRV power modes from the PBS design allocations."""
    payload = yaml.safe_load(path.read_text()) if path.exists() else None
    power_basis = payload.get("power_basis") if isinstance(payload, dict) else None
    raw_modes = power_basis.get("modes") if isinstance(power_basis, dict) else None
    if not isinstance(raw_modes, dict):
        raise ValueError("IRV PBS catalogue is missing power_basis.modes")

    source = str(power_basis.get("source") or path.as_posix())
    rows: list[dict[str, Any]] = []
    weighted_average_w = 0.0
    peak_candidates: list[float] = []
    safe_average_w = 0.0
    for mode_id, raw in raw_modes.items():
        if not isinstance(raw, dict):
            continue
        raw_duty = raw.get("duty_cycle_frac")
        duty_cycle = (
            min(1.0, max(0.0, (propulsion_burn_duration_s or 0.0) / (mission_duration_h * 3600.0)))
            if raw_duty == "derived_from_selected_propulsion_burn"
            else float(_as_optional_float(raw_duty) or 0.0)
        )
        average_components = {
            str(key): float(value)
            for key, value in (raw.get("average_components_w") or {}).items()
            if _as_optional_float(value) is not None
        }
        peak_components = {
            str(key): float(value)
            for key, value in (raw.get("peak_components_w") or {}).items()
            if _as_optional_float(value) is not None
        }
        propulsion_is_required = raw.get("propulsion_power_w") == "selected_propulsion_catalogue"
        if propulsion_is_required and propulsion_power_w is not None:
            average_components["propulsion"] = float(propulsion_power_w)
            peak_components["propulsion"] = float(propulsion_power_w)
        average_total = (
            None if propulsion_is_required and propulsion_power_w is None else sum(average_components.values())
        )
        peak_total = (
            None if propulsion_is_required and propulsion_power_w is None else sum(peak_components.values())
        )
        if average_total is not None:
            weighted_average_w += average_total * duty_cycle
        if peak_total is not None:
            peak_candidates.append(peak_total)
        if mode_id == "safe" and average_total is not None:
            safe_average_w = average_total
        rows.append(
            {
                "mode_id": str(mode_id),
                "duty_cycle_frac": duty_cycle,
                "regime": "return" if mode_id == "deorbit_propulsion" else "on_orbit",
                "thermal_case_id": None,
                "thermal_case_source": source,
                "heater_duty_fraction": None,
                "payload_w": average_components.get("payload"),
                "heater_w": average_components.get("thermal"),
                "bus_w": average_components.get("bus"),
                "comms_w": average_components.get("comms"),
                "adcs_w": average_components.get("adcs"),
                "propulsion_w": average_components.get("propulsion"),
                "total_w": average_total,
                "average_w": average_total,
                "peak_w": peak_total,
                "peak_components_w": peak_components,
                "basis": "whole-vehicle Phase-A subsystem allocation",
                "source": source,
                "concern": (
                    "selected propulsion firing power is unsourced"
                    if propulsion_is_required and propulsion_power_w is None
                    else None
                ),
            }
        )
    peak_w = max(peak_candidates) if peak_candidates else 0.0
    energy_wh = weighted_average_w * mission_duration_h
    return rows, weighted_average_w, peak_w, safe_average_w, energy_wh, source


def _load_kit_budget_catalogue(
    path: Path = Path("data/catalogue/power/kit_budgets.yaml"),
) -> dict[str, _KitBudgetDefinition]:
    if not path.exists():
        return {}
    payload = yaml.safe_load(path.read_text())
    if not isinstance(payload, dict):
        return {}
    raw_rows = payload.get("kit_power_budgets")
    if not isinstance(raw_rows, list):
        return {}

    out: dict[str, _KitBudgetDefinition] = {}
    for raw in raw_rows:
        if not isinstance(raw, dict):
            continue
        form_factor = str(raw.get("form_factor") or "").strip().upper()
        if not form_factor:
            continue
        out[form_factor] = _KitBudgetDefinition(
            form_factor=form_factor,
            power_budget_w=_as_optional_float(raw.get("power_budget_W")),
            survival_energy_budget_wh=_as_optional_float(raw.get("survival_energy_budget_Wh")),
            source=str(raw.get("source") or ""),
            is_placeholder=bool(raw.get("is_placeholder")),
        )
    return out


def _load_science_return_assumptions(
    path: Path = _SCIENCE_RETURN_ASSUMPTIONS_PATH,
) -> _ScienceReturnAssumptions:
    defaults = _ScienceReturnAssumptions(
        l0_health_kbps=0.05,
        l1_fraction_of_science=0.15,
        l2_fraction_of_science=0.60,
        l3_fraction_of_science=0.25,
        default_contact_duration_min=12.0,
        source="science_return.defaults",
    )
    if not path.exists():
        return defaults
    payload = yaml.safe_load(path.read_text())
    if not isinstance(payload, dict):
        return defaults
    raw = payload.get("science_return")
    if not isinstance(raw, dict):
        return defaults

    l0_health_kbps = _as_optional_float(raw.get("l0_health_kbps"))
    l1_fraction = _as_optional_float(raw.get("l1_fraction_of_science"))
    l2_fraction = _as_optional_float(raw.get("l2_fraction_of_science"))
    l3_fraction = _as_optional_float(raw.get("l3_fraction_of_science"))
    contact_duration_min = _as_optional_float(raw.get("default_contact_duration_min"))
    fraction_sum = None
    if (
        l1_fraction is not None
        and l2_fraction is not None
        and l3_fraction is not None
    ):
        fraction_sum = l1_fraction + l2_fraction + l3_fraction
    if (
        l0_health_kbps is None
        or l0_health_kbps < 0.0
        or l1_fraction is None
        or l2_fraction is None
        or l3_fraction is None
        or l1_fraction < 0.0
        or l2_fraction < 0.0
        or l3_fraction < 0.0
        or fraction_sum is None
        or abs(fraction_sum - 1.0) > 1e-6
        or contact_duration_min is None
        or contact_duration_min <= 0.0
    ):
        return defaults
    return _ScienceReturnAssumptions(
        l0_health_kbps=float(l0_health_kbps),
        l1_fraction_of_science=float(l1_fraction),
        l2_fraction_of_science=float(l2_fraction),
        l3_fraction_of_science=float(l3_fraction),
        default_contact_duration_min=float(contact_duration_min),
        source=f"{path.as_posix()}#science_return",
    )


def _load_ops_profile_contact_windows_per_day(
    *,
    architecture: str,
    path: Path = _OPERATIONS_PROFILE_PATH,
) -> tuple[float | None, str]:
    if not path.exists():
        return None, ""
    payload = yaml.safe_load(path.read_text())
    if not isinstance(payload, dict):
        return None, ""
    rows = payload.get("architectures")
    if not isinstance(rows, list):
        return None, ""
    architecture_key = architecture.strip()
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("tag") or "").strip() != architecture_key:
            continue
        value = _as_optional_float(row.get("contact_windows_per_day"))
        return (
            (float(value) if value is not None and value >= 0.0 else None),
            "data/operations/profiles.yaml",
        )
    return None, ""


def _load_raw_mission_entry(context: AnalysisContext) -> dict[str, Any]:
    mission_path = Path(context.mission_path)
    if not mission_path.exists():
        return {}
    payload = yaml.safe_load(mission_path.read_text())
    if not isinstance(payload, dict):
        return {}
    missions = payload.get("missions")
    if not isinstance(missions, list):
        return {}
    selected_name = str(context.concept.name).strip()
    selected_arch = str(context.architecture).strip()
    for row in missions:
        if isinstance(row, dict) and str(row.get("name") or "").strip() == selected_name:
            return row
    for row in missions:
        if isinstance(row, dict) and str(row.get("architecture") or "").strip() == selected_arch:
            return row
    return {}


def _resolve_science_return_storage_gb(
    context: AnalysisContext,
    *,
    mission_entry: dict[str, Any],
) -> tuple[float | None, str]:
    run_setting_value = _as_optional_float(context.run_settings.get("science_storage_gb"))
    if run_setting_value is not None and run_setting_value > 0.0:
        return float(run_setting_value), "run_settings.science_storage_gb"

    selected_platform, _selected_platform_key = _select_platform_candidate(context)
    onorbit_comms = (
        getattr(selected_platform, "onorbit_comms", None)
        if selected_platform is not None
        else None
    )
    if isinstance(onorbit_comms, dict):
        platform_storage_gb = _as_optional_float(onorbit_comms.get("storage_gb"))
        if platform_storage_gb is not None and platform_storage_gb > 0.0:
            return (
                float(platform_storage_gb),
                "selected_platform.onorbit_comms.storage_gb",
            )

    biology = _payload_biological_requirements(context)
    biology_value = _as_optional_float(biology.get("storage_gb"))
    if biology_value is not None and biology_value > 0.0:
        return float(biology_value), "biological_requirements.storage_gb"

    reentry_kit = mission_entry.get("reentry_kit")
    if isinstance(reentry_kit, dict):
        survival_unit = reentry_kit.get("survival_unit")
        if isinstance(survival_unit, dict):
            raw_storage = _as_optional_float(survival_unit.get("storage_gb"))
            if raw_storage is not None and raw_storage > 0.0:
                return float(raw_storage), "mission.reentry_kit.survival_unit.storage_gb"
    return None, ""


def _resolve_contact_windows_per_day(
    *,
    architecture: str,
    onorbit_comms: dict[str, Any],
) -> tuple[float | None, str]:
    onorbit_value = _as_optional_float(onorbit_comms.get("contact_windows_per_day"))
    if onorbit_value is not None and onorbit_value >= 0.0:
        return float(onorbit_value), "selected_platform.onorbit_comms.contact_windows_per_day"
    profile_value, profile_source = _load_ops_profile_contact_windows_per_day(
        architecture=architecture,
    )
    if profile_value is not None:
        return profile_value, f"{profile_source}#architectures[{architecture}]"
    return None, profile_source


def _resolve_contact_duration_min(
    *,
    onorbit_comms: dict[str, Any],
    visibility_values: dict[str, Any],
    assumptions: _ScienceReturnAssumptions,
) -> tuple[float | None, str]:
    for key in ("contact_duration_min", "pass_duration_min"):
        value = _as_optional_float(onorbit_comms.get(key))
        if value is not None and value > 0.0:
            return float(value), f"selected_platform.onorbit_comms.{key}"

    station_summaries = visibility_values.get("station_summaries")
    if isinstance(station_summaries, dict):
        total_contact_min = 0.0
        total_windows = 0.0
        for row in station_summaries.values():
            if not isinstance(row, dict):
                continue
            total_contact_min += max(0.0, float(_as_optional_float(row.get("total_contact_min")) or 0.0))
            total_windows += max(0.0, float(_as_optional_float(row.get("window_count")) or 0.0))
        if total_contact_min > 0.0 and total_windows > 0.0:
            return (
                float(total_contact_min / total_windows),
                "mission.visibility_contact_windows.station_summaries",
            )

    return assumptions.default_contact_duration_min, (
        f"{assumptions.source}.default_contact_duration_min"
    )


def _resolve_downlink_rate_kbps(
    *,
    onorbit_comms: dict[str, Any],
    comms_values: dict[str, Any],
) -> tuple[float | None, str]:
    for key in ("allocated_downlink_kbps", "bus_downlink_rate_kbps", "host_downlink_rate_kbps"):
        value = _as_optional_float(onorbit_comms.get(key))
        if value is not None and value >= 0.0:
            return float(value), f"selected_platform.onorbit_comms.{key}"
    record_value = _as_optional_float(comms_values.get("data_rate_kbps"))
    if record_value is not None and record_value >= 0.0:
        return float(record_value), "system.comms_link_margin.data_rate_kbps"
    return None, ""


def _resolve_required_survival_hold_h(context: AnalysisContext) -> tuple[float | None, str]:
    payload = context.concept.vehicle.payload if context.concept.vehicle else None
    if (
        payload is not None
        and payload.requirement_envelope is not None
        and payload.requirement_envelope.survival.max_duration_s is not None
    ):
        return (
            float(payload.requirement_envelope.survival.max_duration_s) / 3600.0,
            "requirement_envelope.survival.max_duration_s",
        )

    biology = _payload_biological_requirements(context)
    hold_h = _as_optional_float(biology.get("required_survival_hold_h"))
    if hold_h is not None and hold_h > 0.0:
        return float(hold_h), "biological_requirements.required_survival_hold_h"
    return None, ""


def _resolve_survival_safe_mode_case(
    *,
    case_catalogue: dict[str, StandardCase],
) -> tuple[str | None, str]:
    try:
        power_modes = _load_power_mode_catalogue()
    except (FileNotFoundError, ValueError, TypeError, KeyError):
        power_modes = []
    safe_mode = next((mode for mode in power_modes if mode.mode_id == "safe"), None)
    if safe_mode is not None:
        candidate_id = str(safe_mode.thermal_case_id).strip()
        candidate = case_catalogue.get(candidate_id)
        if candidate is not None and bool(candidate.heater_enabled):
            return (
                candidate_id,
                f"power_modes.safe thermal_case_link ({candidate_id})",
            )

    for fallback_id in ("X2", "X1", "C1"):
        fallback_case = case_catalogue.get(fallback_id)
        if fallback_case is not None and bool(fallback_case.heater_enabled):
            return fallback_id, f"standard_case_catalogue.{fallback_id} fallback"

    for fallback_case in case_catalogue.values():
        if bool(fallback_case.heater_enabled):
            return fallback_case.case_id, "standard_case_catalogue first powered fallback"
    return None, "no powered survival safe-mode case available"


def _resolve_battery_capacity_wh(
    context: AnalysisContext,
    *,
    sized_capacity_wh: float | None,
) -> tuple[float | None, str]:
    biology = _payload_biological_requirements(context)
    explicit_capacity = _as_optional_float(biology.get("battery_capacity_Wh"))
    if explicit_capacity is not None and explicit_capacity > 0.0:
        return float(explicit_capacity), "biological_requirements.battery_capacity_Wh"

    if context.concept.battery_mass_kg is not None and float(context.concept.battery_mass_kg) > 0.0:
        return (
            float(context.concept.battery_mass_kg) * _DEFAULT_BATTERY_SPECIFIC_ENERGY_WH_PER_KG,
            "mission.concept.battery_mass_kg × 150 Wh/kg",
        )

    if sized_capacity_wh is not None and sized_capacity_wh > 0.0:
        return float(sized_capacity_wh), "analyses.power.power.size_battery"
    return None, ""


@dataclass(frozen=True)
class SystemPowerBudgetLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.power_budget.low",
        domain=AnalysisDomain.system,
        discipline="power_budget",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.shared.average_power_W",
            "mission.shared.orbit_alt_km",
            "mission.shared.inclination_deg",
            "system.payload_thermal_control",
        ],
        outputs=["system.power_budget"],
        assumptions=[
            "Mode-based power ledger uses data/power_modes.yaml and maps heater draw by linked thermal-case duty.",
            "Heater draw in each mode is installed_heater_W * heater_duty_fraction(linked_case).",
            "Kit-class budgets are sourced from mission overrides or explicit-placeholder catalogue values.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return context.mission.shared.average_power_W is not None

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.power_budget"
        try:
            orbit_alt_km = _shared_orbit_alt_km(context)
            inc_deg = _shared_inclination_deg(context)
            mission_duration_h = max(24.0, float(context.concept.mission_duration_days) * 24.0)
            eclipse = eclipse_fraction(orbit_alt_km, inc_deg)
            heater_installed_w, heater_split_w, heater_source = _resolve_payload_heater_spec(context)
            biology = _payload_biological_requirements(context)
            mode_catalogue = _load_power_mode_catalogue()
            kit_budget_catalogue = _load_kit_budget_catalogue()
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError, yaml.YAMLError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"power-budget inputs unavailable: {exc}",
            )

        warnings: list[str] = []
        thermal_record = context.result_store.get("system.payload_thermal_control")
        thermal_values = thermal_record.values if thermal_record is not None else {}
        raw_cases = thermal_values.get("thermal_cases")
        heater_duty_by_case: dict[str, float] = {}
        if isinstance(raw_cases, list):
            for row in raw_cases:
                if not isinstance(row, dict):
                    continue
                case_id = str(row.get("case_id") or "").strip()
                duty = _as_optional_float(row.get("heater_duty_fraction"))
                if case_id and duty is not None:
                    heater_duty_by_case[case_id] = min(1.0, max(0.0, float(duty)))

        payload_power_w = max(
            0.0,
            float(_as_optional_float(biology.get("media_pump_power_W")) or 0.0)
            + float(_as_optional_float(biology.get("co2_controller_power_W")) or 0.0),
        )
        bus_power_w = max(0.0, float(_as_optional_float(biology.get("avionics_power_W")) or _DEFAULT_BUS_POWER_W))
        comms_power_w = max(0.0, float(_as_optional_float(biology.get("comms_power_W")) or _DEFAULT_COMMS_POWER_W))
        adcs_power_w = max(0.0, float(_as_optional_float(biology.get("adcs_power_W")) or _DEFAULT_ADCS_POWER_W))

        subsystem_powers: dict[str, float] = {
            "payload": float(payload_power_w),
            "bus": float(bus_power_w),
            "comms": float(comms_power_w),
            "adcs": float(adcs_power_w),
        }
        supported_subsystems = set(subsystem_powers) | {"heater"}
        transformed_modes: list[dict[str, object]] = []
        power_mode_rows: list[dict[str, Any]] = []

        for mode in mode_catalogue:
            unknown_subsystems = sorted(set(mode.active_subsystems) - supported_subsystems)
            if unknown_subsystems:
                warnings.append(
                    f"mode {mode.mode_id} contains unsupported subsystem ids: {', '.join(unknown_subsystems)}"
                )
            heater_duty = heater_duty_by_case.get(mode.thermal_case_id)
            if heater_duty is None:
                warnings.append(
                    f"mode {mode.mode_id} linked case {mode.thermal_case_id} has no heater duty; heater draw forced to 0 W"
                )
                heater_duty = 0.0

            payload_w = subsystem_powers["payload"] if "payload" in mode.active_subsystems else 0.0
            bus_w = subsystem_powers["bus"] if "bus" in mode.active_subsystems else 0.0
            comms_w = subsystem_powers["comms"] if "comms" in mode.active_subsystems else 0.0
            adcs_w = subsystem_powers["adcs"] if "adcs" in mode.active_subsystems else 0.0
            heater_w = (
                float(heater_installed_w * heater_duty) if "heater" in mode.active_subsystems else 0.0
            )
            total_w = float(payload_w + bus_w + comms_w + adcs_w + heater_w)

            transformed_active: list[str] = []
            for subsystem in mode.active_subsystems:
                if subsystem == "heater":
                    heater_key = f"heater__{mode.mode_id}"
                    subsystem_powers[heater_key] = float(heater_w)
                    transformed_active.append(heater_key)
                elif subsystem in subsystem_powers:
                    transformed_active.append(subsystem)
            transformed_modes.append(
                {
                    "mode": mode.mode_id,
                    "duty_cycle_frac": mode.duty_cycle_frac,
                    "active_subsystems": transformed_active,
                }
            )
            power_mode_rows.append(
                {
                    "mode_id": mode.mode_id,
                    "duty_cycle_frac": float(mode.duty_cycle_frac),
                    "regime": mode.regime,
                    "thermal_case_id": mode.thermal_case_id,
                    "thermal_case_source": mode.thermal_case_provenance,
                    "heater_duty_fraction": float(heater_duty),
                    "payload_w": float(payload_w),
                    "heater_w": float(heater_w),
                    "bus_w": float(bus_w),
                    "comms_w": float(comms_w),
                    "adcs_w": float(adcs_w),
                    "total_w": float(total_w),
                    "concern": None,
                }
            )

        power_budget = compute_power_modes(transformed_modes, subsystem_powers)
        peak_w = float(power_budget.peak_W)
        average_w = float(power_budget.average_W)
        eclipse_w = float(power_budget.eclipse_W)
        energy_wh = float(power_budget.energy_Wh)

        selected_platform, selected_platform_key = _select_platform_candidate(context)
        selected_propulsion_system_key = (
            str(getattr(selected_platform, "selected_propulsion_system_key", "") or "").strip()
            if selected_platform is not None
            else ""
        )
        propulsion_power_w = (
            _as_optional_float(getattr(selected_platform, "burn_power_W", None))
            if selected_propulsion_system_key
            else None
        )
        deorbit_record = context.result_store.get("mission.deorbit_disposal")
        deorbit_values = deorbit_record.values if deorbit_record is not None else {}
        propulsion_burn_duration_s = _as_optional_float(
            deorbit_values.get("burn_duration_total_s")
        )
        integrated_power_source: str | None = None
        if selected_propulsion_system_key:
            try:
                (
                    power_mode_rows,
                    average_w,
                    peak_w,
                    eclipse_w,
                    energy_wh,
                    integrated_power_source,
                ) = _integrated_vehicle_power_modes(
                    propulsion_power_w=propulsion_power_w,
                    propulsion_burn_duration_s=propulsion_burn_duration_s,
                    mission_duration_h=mission_duration_h,
                )
                warnings.clear()
            except (FileNotFoundError, TypeError, ValueError, yaml.YAMLError) as exc:
                warnings.append(f"IRV whole-vehicle power allocation unavailable: {exc}")
        battery = size_battery(
            average_power_W=average_w,
            mission_duration_hours=mission_duration_h,
            struct_mass_budget_kg=max(1.0, float(context.concept.entry_mass_kg) * 0.20),
        )
        solar = size_solar_array(
            average_power_W=average_w,
            eclipse_fraction=eclipse,
        )
        form_factor = (
            str(getattr(selected_platform, "form_factor", "")).strip().upper()
            if selected_platform is not None
            else ""
        )
        kit_budget = kit_budget_catalogue.get(form_factor) if form_factor else None
        selected_platform_power_w = (
            _as_optional_float(getattr(selected_platform, "avg_power_W", None))
            if _uses_selected_platform(context) or _uses_onboard_vehicle_capability(context)
            else None
        )
        override_kit_power_budget_w = _as_optional_float(biology.get("kit_power_budget_W"))
        override_kit_survival_energy_budget_wh = _as_optional_float(
            biology.get("kit_survival_energy_budget_Wh")
        )

        if override_kit_power_budget_w is not None and override_kit_power_budget_w > 0.0:
            kit_power_budget_w = float(override_kit_power_budget_w)
            kit_budget_source = "biological_requirements.kit_power_budget_W"
            kit_budget_placeholder = False
        elif selected_platform_power_w is not None and selected_platform_power_w > 0.0:
            kit_power_budget_w = float(selected_platform_power_w)
            kit_budget_source = "selected_platform.avg_power_W"
            kit_budget_placeholder = False
        elif kit_budget is not None:
            kit_power_budget_w = kit_budget.power_budget_w
            kit_budget_source = kit_budget.source
            kit_budget_placeholder = bool(kit_budget.is_placeholder)
        else:
            kit_power_budget_w = None
            kit_budget_source = ""
            kit_budget_placeholder = True

        battery_capacity_wh, battery_capacity_source = _resolve_battery_capacity_wh(
            context,
            sized_capacity_wh=float(battery.capacity_Wh),
        )
        if override_kit_survival_energy_budget_wh is not None and override_kit_survival_energy_budget_wh > 0.0:
            survival_energy_available_wh = float(override_kit_survival_energy_budget_wh)
            survival_energy_source = "biological_requirements.kit_survival_energy_budget_Wh"
            survival_energy_placeholder = False
        elif battery_capacity_wh is not None:
            survival_energy_available_wh = float(battery_capacity_wh)
            survival_energy_source = battery_capacity_source
            survival_energy_placeholder = False
        elif kit_budget is not None and kit_budget.survival_energy_budget_wh is not None:
            survival_energy_available_wh = float(kit_budget.survival_energy_budget_wh)
            survival_energy_source = kit_budget.source
            survival_energy_placeholder = bool(kit_budget.is_placeholder)
        else:
            survival_energy_available_wh = None
            survival_energy_source = ""
            survival_energy_placeholder = True

        required_survival_hold_h, required_survival_hold_source = _resolve_required_survival_hold_h(context)
        safe_mode_row = next((row for row in power_mode_rows if row["mode_id"] == "safe"), None)
        if safe_mode_row is None:
            safe_mode_row = next((row for row in power_mode_rows if row["mode_id"] == "eclipse"), None)
        safe_mode_draw_w = (
            float(safe_mode_row["total_w"]) if isinstance(safe_mode_row, dict) else None
        )
        survival_energy_required_wh = (
            safe_mode_draw_w * required_survival_hold_h
            if safe_mode_draw_w is not None and required_survival_hold_h is not None
            else None
        )
        survival_energy_margin_wh = (
            survival_energy_available_wh - survival_energy_required_wh
            if survival_energy_available_wh is not None and survival_energy_required_wh is not None
            else None
        )
        survival_energy_pass = (
            survival_energy_margin_wh >= 0.0 if survival_energy_margin_wh is not None else None
        )

        kit_peak_margin_w = (
            kit_power_budget_w - peak_w if kit_power_budget_w is not None else None
        )
        if kit_power_budget_w is None:
            kit_peak_status = "OPEN"
        elif kit_peak_margin_w is not None and kit_peak_margin_w < 0.0:
            kit_peak_status = "INFEASIBLE"
        elif kit_budget_placeholder:
            kit_peak_status = "OPEN"
        else:
            kit_peak_status = "CLOSED"

        if survival_energy_required_wh is None or survival_energy_available_wh is None:
            kit_survival_status = "OPEN"
        elif survival_energy_margin_wh is not None and survival_energy_margin_wh < 0.0:
            kit_survival_status = "INFEASIBLE"
        elif survival_energy_placeholder:
            kit_survival_status = "OPEN"
        else:
            kit_survival_status = "CLOSED"

        closes_at_kit_class: bool | None
        if "INFEASIBLE" in {kit_peak_status, kit_survival_status}:
            closes_at_kit_class = False
        elif kit_peak_status == "CLOSED" and kit_survival_status == "CLOSED":
            closes_at_kit_class = True
        else:
            closes_at_kit_class = None

        for row in power_mode_rows:
            total_w = _as_optional_float(row.get("total_w"))
            peak_mode_w = _as_optional_float(row.get("peak_w")) or total_w
            row["margin_w"] = (
                float(kit_power_budget_w - peak_mode_w)
                if kit_power_budget_w is not None and peak_mode_w is not None
                else None
            )
            row["status"] = (
                "infeasible"
                if row["margin_w"] is not None and row["margin_w"] < 0.0
                else (
                    "open"
                    if peak_mode_w is None or kit_power_budget_w is None or kit_budget_placeholder
                    else "closed"
                )
            )
            if row["status"] == "infeasible":
                row["concern"] = "mode total exceeds kit power budget"
            elif _as_optional_float(row.get("heater_duty_fraction")) is not None and float(
                row["heater_duty_fraction"]
            ) >= 0.95:
                row["concern"] = "heater duty is near saturation"

        architecture = context.architecture
        hybrid = architecture.startswith("free_flyer")
        battery_sizing_feasible = bool(battery.feasible)
        solar_sizing_feasible = bool(solar.feasible) if hybrid else True
        sizing_feasible = battery_sizing_feasible and solar_sizing_feasible
        feasible = (
            sizing_feasible
            and kit_peak_status != "INFEASIBLE"
            and kit_survival_status != "INFEASIBLE"
            and not kit_budget_placeholder
            and not survival_energy_placeholder
            and not (selected_propulsion_system_key and propulsion_power_w is None)
        )
        if kit_budget_placeholder:
            warnings.append(
                "kit power budget is placeholder-sourced; kit closure remains OPEN until sourced allocation is provided"
            )
        if survival_energy_placeholder:
            warnings.append(
                "survival-energy budget is placeholder/unavailable; survivability closure remains OPEN"
            )
        if kit_peak_status == "INFEASIBLE":
            warnings.append("peak mode power exceeds the selected kit-class power budget")
        if selected_propulsion_system_key and propulsion_power_w is None:
            warnings.append(
                "selected propulsion firing power is unsourced; de-orbit power mode closure remains OPEN"
            )
        if kit_survival_status == "INFEASIBLE":
            warnings.append("survival-mode energy demand exceeds available battery/kit energy budget")
        if not sizing_feasible:
            warnings.append("power sizing infeasible for selected architecture mode")

        margin_fraction = (
            (kit_peak_margin_w / kit_power_budget_w)
            if kit_peak_margin_w is not None and kit_power_budget_w and kit_power_budget_w > 0.0
            else (0.2 if sizing_feasible else -0.1)
        )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if feasible else AnalysisStatus.warning,
            values={
                "architecture_mode": "hybrid_solar_battery" if hybrid else "battery_only",
                "average_power_W": average_w,
                "mission_duration_h": mission_duration_h,
                "eclipse_fraction": float(eclipse),
                "peak_W": peak_w,
                "eclipse_W": eclipse_w,
                "energy_Wh": energy_wh,
                "power_modes": power_mode_rows,
                "power_mode_source": integrated_power_source,
                "selected_propulsion_system_key": selected_propulsion_system_key or None,
                "propulsion_burn_power_W": propulsion_power_w,
                "propulsion_burn_duration_s": propulsion_burn_duration_s,
                "heater_installed_W": float(heater_installed_w),
                "heater_installed_w": float(heater_installed_w),
                "heater_source": heater_source,
                "heater_element_split_W": [float(heater_split_w[0]), float(heater_split_w[1])],
                "battery_capacity_Wh": float(battery.capacity_Wh),
                "battery_mass_kg": float(battery.mass_kg),
                "battery_capacity_available_Wh": survival_energy_available_wh,
                "battery_capacity_source": survival_energy_source,
                "solar_array_area_m2": float(solar.array_area_m2),
                "solar_array_mass_kg": float(solar.mass_kg),
                "power_margin_fraction": float(margin_fraction),
                "required_survival_hold_h": required_survival_hold_h,
                "required_survival_hold_source": required_survival_hold_source,
                "survival_mode_power_draw_W": safe_mode_draw_w,
                "survival_energy_required_Wh": survival_energy_required_wh,
                "survival_energy_available_Wh": survival_energy_available_wh,
                "survival_energy_margin_Wh": survival_energy_margin_wh,
                "survival_energy_pass": survival_energy_pass,
                "kit_form_factor": (form_factor or None),
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "selected_platform_power_W": selected_platform_power_w,
                "kit_power_budget_W": kit_power_budget_w,
                "kit_power_budget_source": (kit_budget_source or None),
                "kit_power_budget_placeholder": bool(kit_budget_placeholder),
                "kit_peak_margin_W": kit_peak_margin_w,
                "kit_peak_status": kit_peak_status,
                "kit_survival_status": kit_survival_status,
                "closes_at_kit_class": closes_at_kit_class,
                "closed": feasible,
            },
            units={
                "average_power_W": "W",
                "mission_duration_h": "h",
                "eclipse_fraction": "fraction",
                "peak_W": "W",
                "eclipse_W": "W",
                "energy_Wh": "Wh",
                "heater_installed_W": "W",
                "heater_installed_w": "W",
                "battery_capacity_Wh": "Wh",
                "battery_mass_kg": "kg",
                "battery_capacity_available_Wh": "Wh",
                "solar_array_area_m2": "m^2",
                "solar_array_mass_kg": "kg",
                "power_margin_fraction": "fraction",
                "required_survival_hold_h": "h",
                "survival_mode_power_draw_W": "W",
                "survival_energy_required_Wh": "Wh",
                "survival_energy_available_Wh": "Wh",
                "survival_energy_margin_Wh": "Wh",
                "kit_power_budget_W": "W",
                "selected_platform_power_W": "W",
                "kit_peak_margin_W": "W",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_functions": [
                    "analyses.power.power.eclipse_fraction",
                    "analyses.power.power.size_battery",
                    "analyses.power.power.size_solar_array",
                    "analyses.power.power_budget.compute_power_modes",
                ],
                **(
                    {"whole_vehicle_power_allocation": integrated_power_source}
                    if integrated_power_source
                    else {}
                ),
                "power_mode_catalogue": "data/power_modes.yaml",
                "kit_budget_catalogue": "data/catalogue/power/kit_budgets.yaml",
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "heater_source": heater_source,
            },
        )


@dataclass(frozen=True)
class SystemMassBudgetLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.mass_budget.low",
        domain=AnalysisDomain.system,
        discipline="mass_budget",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.concept.entry_mass_kg",
            "mission.concept.diameter_m",
            "mission.concept.cd",
            "mission.concept.payload_mass_kg",
            "mission.cubesat_platforms",
            "mission.spacecraft_bus_options",
        ],
        outputs=["system.mass_budget"],
        assumptions=[
            "TPS mass uses a first-pass fixed fraction proxy for module wrapping.",
            "Closed-loop structural/recovery iteration uses the existing structures mass closure method.",
            "Selected platform payload-mass allowance is a separate accommodation closure and is never inferred.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.mass_budget"
        try:
            entry_mass_kg = float(context.concept.entry_mass_kg)
            diameter_m = float(context.concept.diameter_m)
            cd = float(context.concept.cd)
            payload_kg = float(context.concept.payload_mass_kg)
            avionics_kg = float(context.concept.avionics_mass_kg or 5.0)
            battery_kg = float(context.concept.battery_mass_kg or 4.0)
            solar_kg = float(context.concept.solar_mass_kg or 0.0)
            tps_mass_kg = max(0.5, 0.10 * entry_mass_kg)
            area_m2 = math.pi * (diameter_m / 2.0) ** 2
            fixed_mass_kg = payload_kg + avionics_kg + battery_kg + solar_kg + tps_mass_kg
            mass = closed_loop(
                fixed_mass_kg=fixed_mass_kg,
                tps_mass_kg=tps_mass_kg,
                cd=cd,
                ref_area_m2=area_m2,
                entry_mass_kg=entry_mass_kg,
            )
            selected_platform, selected_platform_key = _select_platform_candidate(context)
            uses_external_platform = _uses_selected_platform(context)
            uses_onboard_capability = _uses_onboard_vehicle_capability(context)
            payload_mass_cap_kg = (
                _as_optional_float(getattr(selected_platform, "max_payload_mass_kg", None))
                if uses_external_platform or uses_onboard_capability
                else None
            )
            vehicle_mass_limit_kg = (
                _as_optional_float(getattr(selected_platform, "vehicle_mass_limit_kg", None))
                if uses_onboard_capability
                else None
            )
            total_mass_limit_kg = (
                _as_optional_float(getattr(selected_platform, "total_mass_limit_kg", None))
                if uses_onboard_capability
                else None
            )
            non_propulsive_mass_kg = (
                _as_optional_float(
                    getattr(selected_platform, "vehicle_non_propulsive_mass_allocation_kg", None)
                )
                if uses_onboard_capability
                else None
            )
            propulsion_wet_mass_kg = (
                _as_optional_float(
                    getattr(selected_platform, "propulsion_system_wet_mass_kg", None)
                )
                if uses_onboard_capability
                else None
            )
            selected_propulsion_system_key = (
                str(getattr(selected_platform, "selected_propulsion_system_key", "") or "").strip()
                if uses_onboard_capability
                else ""
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"mass-budget inputs unavailable: {exc}",
            )

        margin_kg = entry_mass_kg - float(mass.closed_dry_mass_kg)
        payload_mass_allocation_margin_kg = (
            payload_mass_cap_kg - payload_kg
            if payload_mass_cap_kg is not None
            else None
        )
        payload_mass_allocation_closed = (
            payload_mass_allocation_margin_kg >= 0.0
            if payload_mass_allocation_margin_kg is not None
            else (not uses_external_platform)
        )
        closed = bool(mass.mass_closure_ok) and margin_kg >= 0.0 and payload_mass_allocation_closed
        selected_vehicle_mass_kg = (
            non_propulsive_mass_kg + propulsion_wet_mass_kg
            if non_propulsive_mass_kg is not None and propulsion_wet_mass_kg is not None
            else None
        )
        selected_total_mass_kg = (
            selected_vehicle_mass_kg + payload_kg
            if selected_vehicle_mass_kg is not None
            else None
        )
        vehicle_mass_margin_kg = (
            vehicle_mass_limit_kg - selected_vehicle_mass_kg
            if vehicle_mass_limit_kg is not None and selected_vehicle_mass_kg is not None
            else None
        )
        total_mass_margin_kg = (
            total_mass_limit_kg - selected_total_mass_kg
            if total_mass_limit_kg is not None and selected_total_mass_kg is not None
            else None
        )
        if selected_propulsion_system_key:
            if selected_vehicle_mass_kg is None:
                closed = False
            if vehicle_mass_margin_kg is not None and vehicle_mass_margin_kg < 0.0:
                closed = False
            if total_mass_margin_kg is not None and total_mass_margin_kg < 0.0:
                closed = False
        warnings = [] if closed else ["mass closure failed or dry-mass exceeds entry-mass envelope"]
        if uses_external_platform and payload_mass_cap_kg is None:
            warnings.append("selected platform payload-mass allowance is unsourced; accommodation closure remains OPEN")
        elif payload_mass_allocation_margin_kg is not None and payload_mass_allocation_margin_kg < 0.0:
            warnings.append(
                "payload mass exceeds selected external-platform allowance"
                if uses_external_platform
                else "payload mass exceeds the integrated vehicle internal allocation"
            )
        if selected_propulsion_system_key and selected_vehicle_mass_kg is None:
            warnings.append(
                "selected propulsion complete-system wet mass is not public; 160 kg vehicle allocation remains OPEN"
            )
        if vehicle_mass_margin_kg is not None and vehicle_mass_margin_kg < 0.0:
            warnings.append("selected propulsion drives the IRV above the 160 kg vehicle allocation")
        if total_mass_margin_kg is not None and total_mass_margin_kg < 0.0:
            warnings.append("selected propulsion and payload drive the IRV above the 200 kg total limit")
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if closed else AnalysisStatus.warning,
            values={
                "entry_mass_kg": entry_mass_kg,
                "closed_dry_mass_kg": float(mass.closed_dry_mass_kg),
                "tps_mass_kg": float(mass.total_tps_mass_kg),
                "recovery_mass_kg": float(mass.recovery_mass_kg),
                "ballistic_coeff_kg_m2": float(mass.ballistic_coeff_kg_m2),
                "mass_margin_kg": margin_kg,
                "mass_closure_ok": bool(mass.mass_closure_ok),
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "payload_mass_allocation_kg": payload_mass_cap_kg,
                "payload_mass_allocation_margin_kg": payload_mass_allocation_margin_kg,
                "payload_mass_allocation_closed": payload_mass_allocation_closed,
                "vehicle_mass_limit_kg": vehicle_mass_limit_kg,
                "selected_vehicle_mass_kg": selected_vehicle_mass_kg,
                "vehicle_mass_margin_kg": vehicle_mass_margin_kg,
                "total_mass_limit_kg": total_mass_limit_kg,
                "selected_total_mass_kg": selected_total_mass_kg,
                "total_mass_margin_kg": total_mass_margin_kg,
                "vehicle_non_propulsive_mass_allocation_kg": non_propulsive_mass_kg,
                "selected_propulsion_system_wet_mass_kg": propulsion_wet_mass_kg,
                "selected_propulsion_system_key": selected_propulsion_system_key or None,
                **(
                    {
                        "selected_platform_max_payload_mass_kg": payload_mass_cap_kg,
                        "host_payload_mass_margin_kg": payload_mass_allocation_margin_kg,
                        "host_payload_mass_closed": payload_mass_allocation_closed,
                    }
                    if uses_external_platform
                    else {}
                ),
            },
            units={
                "entry_mass_kg": "kg",
                "closed_dry_mass_kg": "kg",
                "tps_mass_kg": "kg",
                "recovery_mass_kg": "kg",
                "ballistic_coeff_kg_m2": "kg/m^2",
                "mass_margin_kg": "kg",
                "payload_mass_allocation_kg": "kg",
                "payload_mass_allocation_margin_kg": "kg",
                "vehicle_mass_limit_kg": "kg",
                "selected_vehicle_mass_kg": "kg",
                "vehicle_mass_margin_kg": "kg",
                "total_mass_limit_kg": "kg",
                "selected_total_mass_kg": "kg",
                "total_mass_margin_kg": "kg",
                "vehicle_non_propulsive_mass_allocation_kg": "kg",
                "selected_propulsion_system_wet_mass_kg": "kg",
                **(
                    {
                        "selected_platform_max_payload_mass_kg": "kg",
                        "host_payload_mass_margin_kg": "kg",
                    }
                    if uses_external_platform
                    else {}
                ),
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.structures.mass.closed_loop",
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
            },
        )


@dataclass(frozen=True)
class SystemReturnVehicleMassFractionLow:
    """Screen the self-contained return-vehicle mass fractions without qualification claims."""

    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.return_vehicle_mass_fraction.low",
        domain=AnalysisDomain.system,
        discipline="return_vehicle_mass_fraction",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=["system.mass_budget", "mission.deorbit_disposal"],
        outputs=["system.return_vehicle_mass_fraction"],
        assumptions=[
            "A screening mass pass is not subsystem qualification or GNC/cross-range closure.",
            "Mass fractions use the selected complete propulsion-system wet mass and the declared vehicle/payload allocations.",
        ],
        capabilities={"sampling": False, "local_sensitivity": True, "global_sensitivity": False},
        requires_features={ScenarioFeature.has_recovery, ScenarioFeature.uses_onboard_power},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return (
            ScenarioFeature.has_recovery in context.scenario_features
            and ScenarioFeature.uses_onboard_power in context.scenario_features
            and _uses_onboard_vehicle_capability(context)
        )

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.return_vehicle_mass_fraction"
        mass = context.result_store.get("system.mass_budget")
        if mass is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="return-vehicle mass-fraction screen requires system.mass_budget",
                dependencies=["system.mass_budget"],
            )
        values = mass.values
        vehicle_mass = _as_optional_float(values.get("selected_vehicle_mass_kg"))
        payload_mass = _as_optional_float(values.get("payload_mass_allocation_kg"))
        total_mass = _as_optional_float(values.get("selected_total_mass_kg"))
        vehicle_limit = _as_optional_float(values.get("vehicle_mass_limit_kg"))
        total_limit = _as_optional_float(values.get("total_mass_limit_kg"))
        propulsion_wet_mass = _as_optional_float(
            values.get("selected_propulsion_system_wet_mass_kg")
        )
        payload_fraction = (
            payload_mass / total_mass
            if payload_mass is not None and total_mass is not None and total_mass > 0.0
            else None
        )
        propulsion_fraction = (
            propulsion_wet_mass / total_mass
            if propulsion_wet_mass is not None and total_mass is not None and total_mass > 0.0
            else None
        )
        vehicle_margin = (
            vehicle_limit - vehicle_mass
            if vehicle_limit is not None and vehicle_mass is not None
            else None
        )
        total_margin = (
            total_limit - total_mass
            if total_limit is not None and total_mass is not None
            else None
        )
        warnings = [
            "screening mass fractions do not qualify return subsystems or controlled-recovery guidance"
        ]
        if payload_fraction is None or vehicle_margin is None or total_margin is None:
            warnings.append("declared vehicle, payload, propulsion, or total-mass allocation is incomplete")
        elif vehicle_margin < 0.0 or total_margin < 0.0:
            warnings.append("selected configuration exceeds a declared return-vehicle mass allocation")
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.warning,
            values={
                "screening_only": True,
                "vehicle_mass_kg": vehicle_mass,
                "payload_mass_kg": payload_mass,
                "total_mass_kg": total_mass,
                "vehicle_mass_limit_kg": vehicle_limit,
                "total_mass_limit_kg": total_limit,
                "vehicle_mass_margin_kg": vehicle_margin,
                "total_mass_margin_kg": total_margin,
                "payload_mass_fraction": payload_fraction,
                "propulsion_wet_mass_kg": propulsion_wet_mass,
                "propulsion_wet_mass_fraction": propulsion_fraction,
                "selected_propulsion_system_key": values.get("selected_propulsion_system_key"),
            },
            units={
                "vehicle_mass_kg": "kg",
                "payload_mass_kg": "kg",
                "total_mass_kg": "kg",
                "vehicle_mass_limit_kg": "kg",
                "total_mass_limit_kg": "kg",
                "vehicle_mass_margin_kg": "kg",
                "total_mass_margin_kg": "kg",
                "payload_mass_fraction": "fraction",
                "propulsion_wet_mass_kg": "kg",
                "propulsion_wet_mass_fraction": "fraction",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            dependencies=["system.mass_budget", "mission.deorbit_disposal"],
            provenance={"source_catalogue": _IRV_SYSTEM_CATALOGUE_PATH.as_posix()},
        )


@dataclass(frozen=True)
class SystemReturnVehicleSubsystemSurvivabilityScreening:
    """Expose required-return subsystems as explicit entry-survivability screening."""

    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.return_vehicle_subsystem_survivability.screening",
        domain=AnalysisDomain.system,
        discipline="return_vehicle_subsystem_survivability",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=["mission.entry_tps", "system.power_budget", "system.mass_budget"],
        outputs=["system.return_vehicle_subsystem_survivability"],
        assumptions=[
            "PBS items marked required_for_return are a screening critical-subsystem set, not a qualification configuration baseline.",
            "A favourable TPS or power result does not qualify avionics, GNC, communications, descent, or recovery hardware for entry.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
        requires_features={ScenarioFeature.has_recovery, ScenarioFeature.uses_onboard_power},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return (
            ScenarioFeature.has_recovery in context.scenario_features
            and ScenarioFeature.uses_onboard_power in context.scenario_features
            and (
                _uses_onboard_vehicle_capability(context)
                or _has_native_entry_descent_evidence(context)
            )
        )

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.return_vehicle_subsystem_survivability"
        entry_tps = context.result_store.get("mission.entry_tps")
        power = context.result_store.get("system.power_budget")
        mass = context.result_store.get("system.mass_budget")
        if entry_tps is None or power is None or mass is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="subsystem survivability screening requires entry TPS, power, and mass evidence",
                dependencies=["mission.entry_tps", "system.power_budget", "system.mass_budget"],
            )
        try:
            catalogue = context.catalogue.read_yaml(_IRV_SYSTEM_CATALOGUE_PATH)
            raw_items = catalogue.data.get("items", [])
            required_items = [
                item for item in raw_items
                if isinstance(item, dict) and bool(item.get("required_for_return"))
            ]
        except (AttributeError, FileNotFoundError, TypeError, ValueError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"required-return PBS catalogue unavailable: {exc}",
            )
        rows: list[dict[str, Any]] = []
        for item in required_items:
            domain = str(item.get("domain") or "system")
            if domain == "entry":
                evidence = "mission.entry_tps"
                basis_status = entry_tps.status.value
                basis = "TPS sizing/thermal response is available; subsystem qualification remains open"
            elif domain == "power":
                evidence = "system.power_budget"
                basis_status = power.status.value
                basis = "power-mode allocation is available; entry environment qualification remains open"
            else:
                evidence = "system.mass_budget"
                basis_status = mass.status.value
                basis = "mass allocation is available; entry/descent/recovery qualification remains open"
            rows.append(
                {
                    "pbs_code": str(item.get("code") or ""),
                    "subsystem": str(item.get("name") or "required return subsystem"),
                    "domain": domain,
                    "screening_status": "warning",
                    "basis_status": basis_status,
                    "evidence": evidence,
                    "basis": basis,
                }
            )
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.warning,
            values={"screening_only": True, "required_subsystems": rows, "required_subsystem_count": len(rows)},
            warnings=[
                "required-return subsystem rows are screening evidence only; qualification remains open for every subsystem"
            ],
            assumptions=list(self.spec.assumptions),
            dependencies=["mission.entry_tps", "system.power_budget", "system.mass_budget"],
            provenance={"source_catalogue": _IRV_SYSTEM_CATALOGUE_PATH.as_posix()},
        )


@dataclass(frozen=True)
class SystemPointingBudgetLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.pointing_budget.low",
        domain=AnalysisDomain.system,
        discipline="pointing_budget",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.concept.entry_mass_kg",
            "mission.concept.vehicle.length_m",
            "mission.concept.vehicle.diameter_m",
            "data/catalogue/adcs/reaction_wheels.yaml",
        ],
        outputs=["system.pointing_budget"],
        assumptions=[
            "Uses max torque from catalogue reaction-wheel products.",
            "Uses default 1.0 deg requirement when no mission-specific pointing requirement is provided.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return bool(context.concept.vehicle)

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.pointing_budget"
        vehicle = context.concept.vehicle
        if vehicle is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="selected concept has no vehicle block",
            )
        try:
            wheel_catalogue = context.catalogue.read_yaml("data/catalogue/adcs/reaction_wheels.yaml")
            products = wheel_catalogue.data.get("products", [])
            max_torque_mnm = max(
                float(product.get("performance", {}).get("max_torque_mNm", 0.0))
                for product in products
                if isinstance(product, dict)
            )
            if max_torque_mnm <= 0.0:
                return _blocked(
                    result_id=result_id,
                    module_id=self.spec.id,
                    message="reaction-wheel catalogue has no usable torque values",
                )
            requirement_deg = 1.0
            result = compute_pointing_budget(
                mass_kg=float(context.concept.entry_mass_kg),
                length_m=float(vehicle.length_m),
                diameter_m=float(vehicle.diameter_m),
                max_torque_mNm=max_torque_mnm,
                pointing_requirement_deg=requirement_deg,
                architecture=context.architecture,
                orbit_alt_km=_shared_orbit_alt_km(context),
            )
            if result is None:
                return AnalysisResultRecord(
                    id=result_id,
                    module_id=self.spec.id,
                    status=AnalysisStatus.not_applicable,
                    values={"reason": "spin-stabilised architecture"},
                    warnings=["pointing budget not applicable for spin-stabilised architecture"],
                    assumptions=list(self.spec.assumptions),
                    provenance={
                        "source_function": "analyses.adcs.pointing_budget.compute_pointing_budget",
                        "reaction_wheels_source": wheel_catalogue.source_path,
                    },
                )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"pointing-budget inputs unavailable: {exc}",
            )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if result.within_limits else AnalysisStatus.warning,
            values={
                "pointing_accuracy_deg": float(result.pointing_accuracy_deg),
                "pointing_requirement_deg": float(result.pointing_requirement_deg),
                "margin_deg": float(result.margin_deg),
                "within_limits": bool(result.within_limits),
            },
            units={
                "pointing_accuracy_deg": "deg",
                "pointing_requirement_deg": "deg",
                "margin_deg": "deg",
            },
            warnings=[] if result.within_limits else ["pointing accuracy does not meet requirement"],
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.adcs.pointing_budget.compute_pointing_budget",
                "reaction_wheels_source": "data/catalogue/adcs/reaction_wheels.yaml",
            },
        )


def _k_to_c_value(value_k: float | None) -> float | None:
    if value_k is None:
        return None
    return float(value_k) - 273.15


def _downsample_pair(
    x_values: np.ndarray,
    y_values: np.ndarray,
    *,
    max_points: int = 100,
) -> tuple[list[float], list[float]]:
    n_points = min(len(x_values), len(y_values))
    if n_points <= 0:
        return [], []
    if n_points <= max_points:
        return (
            [float(value) for value in x_values[:n_points]],
            [float(value) for value in y_values[:n_points]],
        )
    indices = np.linspace(0, n_points - 1, num=max_points, dtype=int)
    unique_indices = np.unique(indices)
    return (
        [float(x_values[idx]) for idx in unique_indices],
        [float(y_values[idx]) for idx in unique_indices],
    )


def _thermal_case_regime(case_id: str) -> str:
    normalized = case_id.strip().upper()
    if normalized.endswith("_SAFE_HOLD"):
        normalized = normalized.removesuffix("_SAFE_HOLD")
    if normalized.startswith("H"):
        return "hot"
    if normalized.startswith("C"):
        return "cold"
    if normalized.startswith("X"):
        return "cyclic"
    if normalized.startswith("D"):
        return "dwell"
    return "other"


def _thermal_case_situation(case_id: str, *, powered: bool, case_name: str) -> str:
    normalized = case_id.strip().upper()
    descriptions = {
        "H1": "Powered hot operational case.",
        "H2": "Unpowered hot-side soak case.",
        "C1": "Powered cold operational case with heater control.",
        "C2": "Unpowered cold steady-state endpoint.",
        "X1": "Cyclic nominal orbital host profile.",
        "X2": "Cyclic cold-biased orbital host profile.",
        "X3": "Cyclic hot-biased orbital host profile.",
        "D1": "Powered dwell hold case.",
        "D2": "Unpowered dwell endpoint case.",
        "X2_SAFE_HOLD": "Powered safe-mode hold synthesis linked to X2.",
    }
    description = descriptions.get(normalized)
    if description is not None:
        return description
    power_label = "powered" if powered else "unpowered"
    return f"{power_label} thermal case: {case_name}"


def _estimate_required_heater_power_w(
    *,
    coupling_params: Any,
    host_boundary_id: int,
    setpoint_k: float,
    host_temp_k: float,
) -> float:
    total_boundary_conductance_w_per_k = 0.0
    for entry in coupling_params.entries:
        if entry.from_node != host_boundary_id and entry.to_node != host_boundary_id:
            continue
        total_boundary_conductance_w_per_k += float(entry.g_for_variant("nominal"))
    delta_k = max(0.0, float(setpoint_k) - float(host_temp_k))
    return total_boundary_conductance_w_per_k * delta_k


def _supports_free_surface_sweep(
    features: frozenset[ScenarioFeature], thermal_fidelity_method: str
) -> bool:
    return (
        thermal_fidelity_method == THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX
        and ScenarioFeature.uses_free_surface_thermal in features
    )


def _supports_host_conductance_sweep(features: frozenset[ScenarioFeature]) -> bool:
    return ScenarioFeature.uses_host_regulated_thermal in features


def _requires_host_platform(features: frozenset[ScenarioFeature]) -> bool:
    return ScenarioFeature.uses_host_regulated_thermal in features


def _compute_free_surface_flux_sensitivity(
    *,
    architecture: str,
    features: frozenset[ScenarioFeature],
    thermal_fidelity_method: str,
    case_catalogue: dict[str, StandardCase],
    node_params: Any,
    coupling_params: Any,
    heater_setpoint_k: float,
    heater_max_w_per_element: tuple[float, float],
    science_hot_limit_k: float,
    science_cold_limit_k: float,
    orbit_altitude_km: float,
    inclination_deg: float,
    beta_override_deg: float | None,
    host_interface_min_k: float | None,
    host_interface_max_k: float | None,
    host_boundary_optics: HostBoundaryOptics,
    host_optics_source: str,
) -> dict[str, Any] | None:
    if not _supports_free_surface_sweep(features, thermal_fidelity_method):
        return None

    hot_reference_case = case_catalogue.get("H1")
    if hot_reference_case is None:
        hot_reference_case = next(
            (case for case in case_catalogue.values() if bool(case.heater_enabled)),
            None,
        )
    cold_reference_case = case_catalogue.get("C1")
    if cold_reference_case is None:
        cold_reference_case = next(
            (
                case
                for case in case_catalogue.values()
                if bool(case.heater_enabled) and str(case.case_id).upper().startswith("C")
            ),
            None,
        )
    if hot_reference_case is None or cold_reference_case is None:
        return None

    nominal_radiator_area_m2 = max(0.0, float(host_boundary_optics.radiator_area_m2))
    sweep_radiator_area_m2 = sorted(
        {
            max(0.0, nominal_radiator_area_m2 * 0.7),
            nominal_radiator_area_m2,
            max(0.0, nominal_radiator_area_m2 * 1.3),
        }
    )
    sweep_attitudes = ("nadir", "sun_pointing")
    rows: list[dict[str, Any]] = []

    for attitude in sweep_attitudes:
        for radiator_area_m2 in sweep_radiator_area_m2:
            optics = HostBoundaryOptics(
                area_m2=float(host_boundary_optics.area_m2),
                radiator_area_m2=float(radiator_area_m2),
                absorptivity=float(host_boundary_optics.absorptivity),
                emissivity=float(host_boundary_optics.emissivity),
                albedo_fraction=float(host_boundary_optics.albedo_fraction),
                ir_flux_W_m2=float(host_boundary_optics.ir_flux_W_m2),
                nadir_projected_area_factor=float(
                    host_boundary_optics.nadir_projected_area_factor
                ),
            )
            provider = HostBoundaryProvider(
                THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
                optics=optics,
                beta_override_deg=beta_override_deg,
                features=features,
                host_interface_min_K=host_interface_min_k,
                host_interface_max_K=host_interface_max_k,
            )
            resolved = provider.boundary_for(
                hot_reference_case,
                orbit_altitude_km=orbit_altitude_km,
                inclination_deg=inclination_deg,
                attitude=attitude,
                phase=hot_reference_case.phase,
                provider_kind="free_surface_flux",
            )
            hot_sensitivity_case = StandardCase(
                case_id=hot_reference_case.case_id,
                name=f"{hot_reference_case.name} ({attitude}, radiator {radiator_area_m2:.3f} m2)",
                host_profile=resolved.host_profile,
                operating_mode=hot_reference_case.operating_mode,
                heater_enabled=hot_reference_case.heater_enabled,
                duration_s=hot_reference_case.duration_s,
                initial_T_K=hot_reference_case.initial_T_K,
                attitude=resolved.attitude,
                beta_deg=resolved.beta_deg,
                eclipse_fraction=resolved.eclipse_fraction,
                host_eq_sunlit_K=resolved.host_eq_sunlit_K,
                host_eq_eclipse_K=resolved.host_eq_eclipse_K,
                host_profile_source=resolved.host_profile_source,
                phase=hot_reference_case.phase,
                provider_kind=resolved.provider_kind,
                boundary_source=resolved.boundary_source,
                host_authority_state=resolved.host_authority_state,
                fidelity_method=THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
                fidelity_rung="rung 1",
            )
            hot_result = compute_orbital_thermal(
                hot_sensitivity_case,
                node_params,
                coupling_params,
                heater_setpoint_K=heater_setpoint_k,
                heater_max_W_per_element=heater_max_w_per_element,
            )
            cold_reference_case_with_attitude = replace(
                cold_reference_case,
                attitude=attitude,
            )
            cold_resolved = provider.boundary_for(
                cold_reference_case_with_attitude,
                orbit_altitude_km=orbit_altitude_km,
                inclination_deg=inclination_deg,
                attitude=attitude,
                phase=cold_reference_case.phase,
                provider_kind="free_surface_flux",
            )
            cold_sensitivity_case = StandardCase(
                case_id=cold_reference_case.case_id,
                name=f"{cold_reference_case.name} ({attitude}, radiator {radiator_area_m2:.3f} m2)",
                host_profile=cold_resolved.host_profile,
                operating_mode=cold_reference_case.operating_mode,
                heater_enabled=cold_reference_case.heater_enabled,
                duration_s=cold_reference_case.duration_s,
                initial_T_K=cold_reference_case.initial_T_K,
                attitude=cold_resolved.attitude,
                beta_deg=cold_resolved.beta_deg,
                eclipse_fraction=cold_resolved.eclipse_fraction,
                host_eq_sunlit_K=cold_resolved.host_eq_sunlit_K,
                host_eq_eclipse_K=cold_resolved.host_eq_eclipse_K,
                host_profile_source=cold_resolved.host_profile_source,
                phase=cold_reference_case.phase,
                provider_kind=cold_resolved.provider_kind,
                boundary_source=cold_resolved.boundary_source,
                host_authority_state=cold_resolved.host_authority_state,
                fidelity_method=THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
                fidelity_rung="rung 1",
            )
            cold_result = compute_orbital_thermal(
                cold_sensitivity_case,
                node_params,
                coupling_params,
                heater_setpoint_K=heater_setpoint_k,
                heater_max_W_per_element=heater_max_w_per_element,
            )
            rows.append(
                {
                    "attitude": attitude,
                    "radiator_area_m2": float(radiator_area_m2),
                    "host_mean_K": (
                        float(hot_result.host_mean_K)
                        if hot_result.host_mean_K is not None
                        else float(resolved.host_profile.mean_K)
                    ),
                    "hot_margin_K": float(
                        science_hot_limit_k - float(hot_result.t_sample_max_K)
                    ),
                    "cold_margin_K": float(
                        float(cold_result.t_sample_min_K) - science_cold_limit_k
                    ),
                }
            )

    return {
        "hot_case_id": hot_reference_case.case_id,
        "cold_case_id": cold_reference_case.case_id,
        "optics_source": host_optics_source,
        "nominal_radiator_area_m2": nominal_radiator_area_m2,
        "rows": rows,
        "note": (
            "Two-sided sweep: hot margin uses powered hot reference and cold margin uses powered cold reference. "
            "Larger radiator area or nadir hold cools hot-side but can tighten cold-side margin."
        ),
    }


def _compute_conductance_sensitivity(
    *,
    architecture: str,
    features: frozenset[ScenarioFeature],
    node_params: Any,
    coupling_params: Any,
    biology_hot_limit_k: float,
    biology_cold_limit_k: float,
    biology_limits_source: str,
    heater_setpoint_k: float,
    heater_max_w_per_element: tuple[float, float],
    thermal_fidelity_method: str,
    orbit_altitude_km: float,
    inclination_deg: float,
    beta_override_deg: float | None,
    host_boundary_provider: HostBoundaryProvider,
    nominal_margin: Any,
    cases: tuple[StandardCase, ...],
) -> dict[str, Any] | None:
    if not _supports_host_conductance_sweep(features):
        return None

    def _row_from_margin(variant: str, margin: Any) -> dict[str, Any]:
        hot_margin_k = float(margin.thermal_margin_hot_K)
        cold_margin_k = float(margin.thermal_margin_cold_K)
        binds = "hot" if hot_margin_k <= cold_margin_k else "cold"
        note = (
            "Lower conductance isolates payload from host swings (cold relief, weaker hot rejection)."
            if variant == "low"
            else "Higher conductance improves hot rejection but couples payload harder to cold host."
            if variant == "high"
            else "Nominal mounting conductance baseline."
        )
        return {
            "variant": variant,
            "hot_margin_K": hot_margin_k,
            "cold_margin_K": cold_margin_k,
            "binds": binds,
            "note": note,
        }

    rows = [_row_from_margin("nominal", nominal_margin)]
    for variant in ("low", "high"):
        variant_margin = compute_thermal_margin(
            node_params=node_params,
            coupling_params=coupling_params,
            biology_hot_limit_K=biology_hot_limit_k,
            biology_cold_limit_K=biology_cold_limit_k,
            biology_limits_source=biology_limits_source,
            conductance_variant=variant,
            heater_setpoint_K=heater_setpoint_k,
            heater_max_W_per_element=heater_max_w_per_element,
            thermal_fidelity_method=thermal_fidelity_method,
            orbit_altitude_km=orbit_altitude_km,
            inclination_deg=inclination_deg,
            beta_override_deg=beta_override_deg,
            host_boundary_provider=host_boundary_provider,
            cases=cases,
        )
        rows.append(_row_from_margin(variant, variant_margin))

    nominal_row = rows[0]
    return {
        "rows": rows,
        "binding_side": nominal_row["binds"],
        "binding_variant": str(
            min(
                rows,
                key=lambda row: min(float(row["hot_margin_K"]), float(row["cold_margin_K"])),
            )["variant"]
        ),
        "note": (
            "Hosted provider sensitivity sweeps mount conductance only; host boundary authority remains as declared."
        ),
    }


def _build_conductance_sweep_inputs(
    *,
    architecture: str,
    features: frozenset[ScenarioFeature],
    thermal_fidelity_method: str,
    orbit_altitude_km: float,
    inclination_deg: float,
    beta_override_deg: float | None,
    science_hot_limit_k: float,
    science_cold_limit_k: float,
    biology_limits_source: str,
    heater_setpoint_k: float,
    heater_max_w_per_element: tuple[float, float],
    host_interface_min_k: float | None,
    host_interface_max_k: float | None,
    host_boundary_optics: HostBoundaryOptics,
    nominal_hot_margin_k: float,
    nominal_cold_margin_k: float,
) -> dict[str, Any] | None:
    if not _supports_host_conductance_sweep(features):
        return None
    return {
        "architecture": architecture,
        "scenario_features": sorted(feature.value for feature in features),
        "thermal_fidelity_method": str(thermal_fidelity_method),
        "orbit_altitude_km": float(orbit_altitude_km),
        "inclination_deg": float(inclination_deg),
        "beta_override_deg": (float(beta_override_deg) if beta_override_deg is not None else None),
        "biology_hot_limit_k": float(science_hot_limit_k),
        "biology_cold_limit_k": float(science_cold_limit_k),
        "biology_limits_source": str(biology_limits_source),
        "heater_setpoint_k": float(heater_setpoint_k),
        "heater_max_w_per_element": [
            float(heater_max_w_per_element[0]),
            float(heater_max_w_per_element[1]),
        ],
        "host_interface_min_k": (float(host_interface_min_k) if host_interface_min_k is not None else None),
        "host_interface_max_k": (float(host_interface_max_k) if host_interface_max_k is not None else None),
        "host_boundary_optics": {
            "area_m2": float(host_boundary_optics.area_m2),
            "radiator_area_m2": float(host_boundary_optics.radiator_area_m2),
            "absorptivity": float(host_boundary_optics.absorptivity),
            "emissivity": float(host_boundary_optics.emissivity),
            "albedo_fraction": float(host_boundary_optics.albedo_fraction),
            "ir_flux_W_m2": float(host_boundary_optics.ir_flux_W_m2),
            "nadir_projected_area_factor": float(host_boundary_optics.nadir_projected_area_factor),
        },
        "nominal_hot_margin_k": float(nominal_hot_margin_k),
        "nominal_cold_margin_k": float(nominal_cold_margin_k),
        "node_catalogue_path": "data/catalogue/thermal/node_params_m1.yaml",
        "coupling_catalogue_path": "data/catalogue/thermal/coupling_params_m1.yaml",
    }


def _build_radiator_sweep_inputs(
    *,
    architecture: str,
    features: frozenset[ScenarioFeature],
    thermal_fidelity_method: str,
    orbit_altitude_km: float,
    inclination_deg: float,
    beta_override_deg: float | None,
    science_hot_limit_k: float,
    science_cold_limit_k: float,
    heater_setpoint_k: float,
    heater_max_w_per_element: tuple[float, float],
    host_interface_min_k: float | None,
    host_interface_max_k: float | None,
    host_boundary_optics: HostBoundaryOptics,
    host_optics_source: str,
) -> dict[str, Any] | None:
    if not _supports_free_surface_sweep(features, thermal_fidelity_method):
        return None
    return {
        "architecture": architecture,
        "scenario_features": sorted(feature.value for feature in features),
        "thermal_fidelity_method": str(thermal_fidelity_method),
        "orbit_altitude_km": float(orbit_altitude_km),
        "inclination_deg": float(inclination_deg),
        "beta_override_deg": (float(beta_override_deg) if beta_override_deg is not None else None),
        "science_hot_limit_k": float(science_hot_limit_k),
        "science_cold_limit_k": float(science_cold_limit_k),
        "heater_setpoint_k": float(heater_setpoint_k),
        "heater_max_w_per_element": [
            float(heater_max_w_per_element[0]),
            float(heater_max_w_per_element[1]),
        ],
        "host_interface_min_k": (float(host_interface_min_k) if host_interface_min_k is not None else None),
        "host_interface_max_k": (float(host_interface_max_k) if host_interface_max_k is not None else None),
        "host_boundary_optics": {
            "area_m2": float(host_boundary_optics.area_m2),
            "radiator_area_m2": float(host_boundary_optics.radiator_area_m2),
            "absorptivity": float(host_boundary_optics.absorptivity),
            "emissivity": float(host_boundary_optics.emissivity),
            "albedo_fraction": float(host_boundary_optics.albedo_fraction),
            "ir_flux_W_m2": float(host_boundary_optics.ir_flux_W_m2),
            "nadir_projected_area_factor": float(host_boundary_optics.nadir_projected_area_factor),
        },
        "host_optics_source": str(host_optics_source),
        "node_catalogue_path": "data/catalogue/thermal/node_params_m1.yaml",
        "coupling_catalogue_path": "data/catalogue/thermal/coupling_params_m1.yaml",
    }


@dataclass(frozen=True)
class SystemPayloadThermalControlLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.payload_thermal_control.low",
        domain=AnalysisDomain.system,
        discipline="payload_thermal_control",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.concept.vehicle.payload.requirement_envelope",
            "data/catalogue/thermal/node_params_m1.yaml",
            "data/catalogue/thermal/coupling_params_m1.yaml",
            "data/catalogue/thermal/host_optics.yaml",
        ],
        outputs=["system.payload_thermal_control"],
        assumptions=[
            "Runs canonical thermal solver with powered/science and unpowered/survival tier mapping.",
            "M1 thermal catalogue (30-node network) is used for hosted architecture closure.",
        ],
        capabilities={"sampling": False, "local_sensitivity": True, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return bool(context.concept.vehicle is not None and context.concept.vehicle.payload is not None)

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.payload_thermal_control"
        try:
            payload = context.concept.vehicle.payload if context.concept.vehicle else None
            selected_requirement_envelope = context.run_settings.get("selected_requirement_envelope")
            selected_requirement_envelope_name = (
                str(selected_requirement_envelope).strip()
                if isinstance(selected_requirement_envelope, str)
                else ""
            )
            resolved_envelope = resolve_effective_envelope(
                payload,
                selected_requirement_envelope_name,
            )
            envelope = resolved_envelope.envelope
            envelope_name = resolved_envelope.display_name
            envelope_provenance = resolved_envelope.provenance.value
            envelope_science_source = str(envelope.science_quality.source or "")
            envelope_survival_source = str(envelope.survival.source or "")
            envelope_storage_source = str(envelope.storage.source or "")
            science_cold_limit_k = float(
                min(envelope.science_quality.min_K, envelope.science_quality.max_K)
            )
            science_hot_limit_k = float(
                max(envelope.science_quality.min_K, envelope.science_quality.max_K)
            )
            survival_cold_limit_k = float(min(envelope.survival.min_K, envelope.survival.max_K))
            survival_hot_limit_k = float(max(envelope.survival.min_K, envelope.survival.max_K))
            required_survival_hold_s = (
                float(envelope.survival.max_duration_s)
                if envelope.survival.max_duration_s is not None
                else None
            )
            node_params = load_node_params("data/catalogue/thermal/node_params_m1.yaml")
            coupling_params = load_coupling_params("data/catalogue/thermal/coupling_params_m1.yaml")
            biology_limits_source = f"requirement_envelope.science_quality ({envelope_name})"
            if envelope_science_source.strip():
                biology_limits_source = (
                    f"{biology_limits_source} :: {envelope_science_source.strip()}"
                )
            setpoint_k = default_biology_setpoint_K()
            stack_defaults = (
                context.stack.selection_defaults
                if isinstance(getattr(context.stack, "selection_defaults", None), dict)
                else {}
            )
            requested_thermal_fidelity_raw = (
                context.run_settings.get("thermal_fidelity")
                or context.run_settings.get("selected_thermal_fidelity")
                or stack_defaults.get("thermal_fidelity")
            )
            thermal_fidelity_resolution = resolve_thermal_fidelity(
                str(requested_thermal_fidelity_raw)
                if requested_thermal_fidelity_raw is not None
                else None
            )
            thermal_fidelity_method = thermal_fidelity_resolution.effective_method
            thermal_fidelity_requested = thermal_fidelity_resolution.requested_method
            thermal_fidelity_meta = thermal_fidelity_metadata(thermal_fidelity_method)
            orbit_altitude_km = _shared_orbit_alt_km(context)
            inclination_deg = _shared_inclination_deg(context)
            beta_override_raw = context.run_settings.get("payload_thermal_beta_deg")
            try:
                beta_override_deg = float(beta_override_raw) if beta_override_raw is not None else None
            except (TypeError, ValueError):
                beta_override_deg = None
            (
                host_interface_min_k,
                host_interface_max_k,
                host_interface_source,
            ) = _resolve_host_interface_temperature_range_k(context)
            host_boundary_optics, host_optics_source = _resolve_host_boundary_optics(context)
            heater_installed_w, heater_max_w_per_element, heater_source = _resolve_payload_heater_spec(
                context
            )
            installed_heater_w = float(sum(heater_max_w_per_element))
            host_boundary_provider = HostBoundaryProvider(
                thermal_fidelity_method,
                optics=host_boundary_optics,
                beta_override_deg=beta_override_deg,
                features=context.scenario_features,
                host_interface_min_K=host_interface_min_k,
                host_interface_max_K=host_interface_max_k,
            )
            margin = compute_thermal_margin(
                node_params=node_params,
                coupling_params=coupling_params,
                biology_hot_limit_K=science_hot_limit_k,
                biology_cold_limit_K=science_cold_limit_k,
                biology_limits_source=biology_limits_source,
                conductance_variant="nominal",
                heater_setpoint_K=setpoint_k,
                heater_max_W_per_element=heater_max_w_per_element,
                thermal_fidelity_method=thermal_fidelity_method,
                orbit_altitude_km=orbit_altitude_km,
                inclination_deg=inclination_deg,
                beta_override_deg=beta_override_deg,
                host_boundary_provider=host_boundary_provider,
            )
            case_catalogue = standard_case_catalogue()
            case_rows: list[dict[str, Any]] = []
            per_case_duty: list[dict[str, Any]] = []
            case_rows_by_id: dict[str, dict[str, Any]] = {}
            case_result_by_id = {str(case.case_id): case for case in margin.case_results}

            science_hot_candidates: list[tuple[str, float]] = []
            science_cold_candidates: list[tuple[str, float]] = []
            unpowered_case_ids: list[str] = []
            powered_case_ids: list[str] = []

            for case_result in margin.case_results:
                case_id = str(case_result.case_id)
                canonical_case = case_catalogue.get(case_id)
                powered = bool(canonical_case.heater_enabled) if canonical_case is not None else True
                if powered:
                    tier_applied = "science_quality"
                    tier_min_k = science_cold_limit_k
                    tier_max_k = science_hot_limit_k
                    powered_case_ids.append(case_id)
                else:
                    tier_applied = "survival"
                    tier_min_k = survival_cold_limit_k
                    tier_max_k = survival_hot_limit_k
                    unpowered_case_ids.append(case_id)

                sample_min_k = float(case_result.t_sample_min_K)
                sample_max_k = float(case_result.t_sample_max_K)
                final_mean_k = float(case_result.t_sample_mean_final_K)
                sample_gradient_k = _thermal_sample_gradient_k(
                    case_result.dynamic_node_ids,
                    case_result.T_K,
                )
                hot_margin_k = float(tier_max_k - sample_max_k)
                cold_margin_k = float(sample_min_k - tier_min_k)
                case_margin_k = float(min(hot_margin_k, cold_margin_k))
                binds: str | None = None
                if case_margin_k < 0.0:
                    binds = "hot" if hot_margin_k <= cold_margin_k else "cold"
                time_to_limit_s = first_limit_crossing_time_s(
                    case_result.t_s,
                    case_result.t_sample_mean_K_history,
                    tier_min_k,
                    tier_max_k,
                )

                crossing_side: str | None = None
                crossing_temp_k: float | None = None
                n_points = min(len(case_result.t_s), len(case_result.t_sample_mean_K_history))
                for idx in range(1, n_points):
                    curr = float(case_result.t_sample_mean_K_history[idx])
                    if curr < tier_min_k:
                        crossing_side = "cold"
                        crossing_temp_k = float(tier_min_k)
                        break
                    if curr > tier_max_k:
                        crossing_side = "hot"
                        crossing_temp_k = float(tier_max_k)
                        break

                t_h, sample_c = _downsample_pair(
                    case_result.t_s / 3600.0,
                    case_result.t_sample_mean_K_history - 273.15,
                    max_points=100,
                )
                host_mean_k = (
                    float(case_result.host_mean_K)
                    if case_result.host_mean_K is not None
                    else (
                        float(canonical_case.host_profile.mean_K)
                        if canonical_case is not None
                        else None
                    )
                )
                host_amplitude_k = (
                    float(case_result.host_amplitude_K)
                    if case_result.host_amplitude_K is not None
                    else (
                        float(canonical_case.host_profile.amplitude_K)
                        if canonical_case is not None
                        else None
                    )
                )
                host_period_s = (
                    float(case_result.host_period_s)
                    if case_result.host_period_s is not None
                    else (
                        float(canonical_case.host_profile.period_s)
                        if canonical_case is not None
                        else None
                    )
                )
                host_eq_sunlit_k = (
                    float(case_result.host_eq_sunlit_K)
                    if case_result.host_eq_sunlit_K is not None
                    else (
                        float(host_mean_k + abs(host_amplitude_k))
                        if (
                            thermal_fidelity_method == THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX
                            and host_mean_k is not None
                            and host_amplitude_k is not None
                        )
                        else None
                    )
                )
                host_eq_eclipse_k = (
                    float(case_result.host_eq_eclipse_K)
                    if case_result.host_eq_eclipse_K is not None
                    else (
                        float(host_mean_k - abs(host_amplitude_k))
                        if (
                            thermal_fidelity_method == THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX
                            and host_mean_k is not None
                            and host_amplitude_k is not None
                        )
                        else None
                    )
                )
                operating_mode = str(canonical_case.operating_mode) if canonical_case is not None else None
                heater_enabled = (
                    bool(canonical_case.heater_enabled)
                    if canonical_case is not None
                    else bool(powered)
                )
                case_row = {
                    "case_id": case_id,
                    "name": str(case_result.case_name),
                    "powered": bool(powered),
                    "operating_mode": operating_mode,
                    "heater_enabled": heater_enabled,
                    "host_env_mean_K": host_mean_k,
                    "host_env_amplitude_K": host_amplitude_k,
                    "host_env_period_s": host_period_s,
                    "host_eq_sunlit_K": host_eq_sunlit_k,
                    "host_eq_eclipse_K": host_eq_eclipse_k,
                    "orbit_altitude_km": float(orbit_altitude_km),
                    "inclination_deg": float(inclination_deg),
                    "beta_deg": (
                        float(case_result.beta_deg)
                        if case_result.beta_deg is not None
                        else None
                    ),
                    "attitude": (
                        str(case_result.attitude)
                        if isinstance(case_result.attitude, str)
                        else None
                    ),
                    "eclipse_fraction": (
                        float(case_result.eclipse_fraction)
                        if case_result.eclipse_fraction is not None
                        else None
                    ),
                    "host_profile_source": str(case_result.host_profile_source),
                    "source": (
                        str(case_result.boundary_source)
                        if isinstance(case_result.boundary_source, str)
                        and case_result.boundary_source.strip()
                        else str(case_result.host_profile_source)
                    ),
                    "assumption_class": str(case_result.assumption_class),
                    "provider_kind": (
                        str(case_result.provider_kind)
                        if isinstance(case_result.provider_kind, str)
                        and case_result.provider_kind.strip()
                        else None
                    ),
                    "boundary_source": (
                        str(case_result.boundary_source)
                        if isinstance(case_result.boundary_source, str)
                        and case_result.boundary_source.strip()
                        else None
                    ),
                    "host_authority_state": (
                        str(case_result.host_authority_state)
                        if isinstance(case_result.host_authority_state, str)
                        and case_result.host_authority_state.strip()
                        else None
                    ),
                    "fidelity_method": str(case_result.fidelity_method),
                    "fidelity_rung": str(case_result.fidelity_rung),
                    "regime": _thermal_case_regime(case_id),
                    "situation": _thermal_case_situation(
                        case_id,
                        powered=bool(powered),
                        case_name=str(case_result.case_name),
                    ),
                    "tier_applied": tier_applied,
                    "sample_min_K": sample_min_k,
                    "sample_max_K": sample_max_k,
                    "final_mean_K": final_mean_k,
                    "sample_gradient_K": sample_gradient_k,
                    "heater_duty_fraction": float(case_result.heater_duty_fraction),
                    "tier_min_K": float(tier_min_k),
                    "tier_max_K": float(tier_max_k),
                    "hot_margin_K": hot_margin_k,
                    "cold_margin_K": cold_margin_k,
                    "margin_K": case_margin_k,
                    "binds": binds,
                    "time_to_limit_s": (float(time_to_limit_s) if time_to_limit_s is not None else None),
                    "simulated_duration_s": float(case_result.t_s[-1]) if len(case_result.t_s) > 0 else 0.0,
                    "crossing_side": crossing_side,
                    "crossing_temp_K": crossing_temp_k,
                    "transient_t_h": t_h,
                    "transient_sample_c": sample_c,
                }
                case_rows.append(case_row)
                case_rows_by_id[case_id] = case_row
                per_case_duty.append(
                    {
                        "case_id": case_id,
                        "heater_duty_fraction": float(case_result.heater_duty_fraction),
                    }
                )

                if powered:
                    science_hot_candidates.append((case_id, hot_margin_k))
                    science_cold_candidates.append((case_id, cold_margin_k))

            science_worst_hot_id: str | None = None
            science_worst_cold_id: str | None = None
            science_margin_hot_k: float | None = None
            science_margin_cold_k: float | None = None
            science_margin_k: float | None = None
            science_quality_pass: bool | None = None
            if science_hot_candidates and science_cold_candidates:
                science_worst_hot_id, science_margin_hot_k = min(
                    science_hot_candidates,
                    key=lambda item: item[1],
                )
                science_worst_cold_id, science_margin_cold_k = min(
                    science_cold_candidates,
                    key=lambda item: item[1],
                )
                science_margin_k = float(min(science_margin_hot_k, science_margin_cold_k))
                science_quality_pass = bool(science_margin_k >= 0.0)

            active_control_lost_hold_margin_s: float | None = None
            active_control_lost_worst_case_id: str | None = None
            active_control_lost_compliance_pass: bool | None = None
            unpowered_hold_candidates: list[tuple[str, float]] = []
            unpowered_missing_crossing = False
            for case_id in unpowered_case_ids:
                row = case_rows_by_id.get(case_id)
                if row is None:
                    continue
                crossing = row.get("time_to_limit_s")
                if not isinstance(crossing, (int, float)):
                    unpowered_missing_crossing = True
                    continue
                if required_survival_hold_s is None:
                    continue
                unpowered_hold_candidates.append((case_id, float(crossing) - required_survival_hold_s))

            if required_survival_hold_s is not None and len(unpowered_case_ids) > 0:
                if unpowered_hold_candidates:
                    (
                        active_control_lost_worst_case_id,
                        active_control_lost_hold_margin_s,
                    ) = _stable_minimum_thermal_case(
                        unpowered_hold_candidates
                    )
                    if unpowered_missing_crossing:
                        active_control_lost_compliance_pass = None
                    else:
                        active_control_lost_compliance_pass = bool(active_control_lost_hold_margin_s >= 0.0)
                else:
                    active_control_lost_worst_case_id = unpowered_case_ids[0]
                    active_control_lost_hold_margin_s = None
                    active_control_lost_compliance_pass = None

            survival_thermal_basis = "active_control_lost_unpowered"
            survival_case_source = "unpowered standard cases (C2/D2/H2)"
            survival_hold_margin_s = active_control_lost_hold_margin_s
            survival_worst_case_id = active_control_lost_worst_case_id
            survival_compliance_pass = active_control_lost_compliance_pass

            safe_mode_case_id, safe_mode_case_source = _resolve_survival_safe_mode_case(
                case_catalogue=case_catalogue
            )
            if required_survival_hold_s is not None and safe_mode_case_id is not None:
                safe_mode_case = case_catalogue.get(safe_mode_case_id)
                if safe_mode_case is not None:
                    safe_mode_reference_result = case_result_by_id.get(safe_mode_case_id)
                    safe_mode_host_profile = safe_mode_case.host_profile
                    safe_mode_attitude = safe_mode_case.attitude
                    safe_mode_beta_deg = safe_mode_case.beta_deg
                    safe_mode_eclipse = safe_mode_case.eclipse_fraction
                    safe_mode_eq_sunlit_k = safe_mode_case.host_eq_sunlit_K
                    safe_mode_eq_eclipse_k = safe_mode_case.host_eq_eclipse_K
                    safe_mode_host_profile_source = safe_mode_case.host_profile_source
                    safe_mode_fidelity_method = safe_mode_case.fidelity_method
                    safe_mode_fidelity_rung = safe_mode_case.fidelity_rung
                    safe_mode_phase = safe_mode_case.phase
                    safe_mode_provider_kind = safe_mode_case.provider_kind
                    safe_mode_boundary_source = safe_mode_case.boundary_source
                    safe_mode_host_authority_state = safe_mode_case.host_authority_state
                    if safe_mode_reference_result is not None:
                        safe_mode_host_profile = HostProfile(
                            mean_K=float(
                                safe_mode_reference_result.host_mean_K
                                if safe_mode_reference_result.host_mean_K is not None
                                else safe_mode_case.host_profile.mean_K
                            ),
                            amplitude_K=float(
                                safe_mode_reference_result.host_amplitude_K
                                if safe_mode_reference_result.host_amplitude_K is not None
                                else safe_mode_case.host_profile.amplitude_K
                            ),
                            period_s=float(
                                safe_mode_reference_result.host_period_s
                                if safe_mode_reference_result.host_period_s is not None
                                else safe_mode_case.host_profile.period_s
                            ),
                        )
                        safe_mode_attitude = safe_mode_reference_result.attitude
                        safe_mode_beta_deg = safe_mode_reference_result.beta_deg
                        safe_mode_eclipse = safe_mode_reference_result.eclipse_fraction
                        safe_mode_eq_sunlit_k = safe_mode_reference_result.host_eq_sunlit_K
                        safe_mode_eq_eclipse_k = safe_mode_reference_result.host_eq_eclipse_K
                        safe_mode_host_profile_source = safe_mode_reference_result.host_profile_source
                        safe_mode_fidelity_method = safe_mode_reference_result.fidelity_method
                        safe_mode_fidelity_rung = safe_mode_reference_result.fidelity_rung
                        safe_mode_provider_kind = safe_mode_reference_result.provider_kind
                        safe_mode_boundary_source = safe_mode_reference_result.boundary_source
                        safe_mode_host_authority_state = safe_mode_reference_result.host_authority_state
                    hold_duration_s = float(max(required_survival_hold_s, float(safe_mode_case.duration_s)))
                    survival_case_id = f"{safe_mode_case_id}_SAFE_HOLD"
                    powered_survival_case = StandardCase(
                        case_id=survival_case_id,
                        name=f"{safe_mode_case.name} (powered safe-mode hold)",
                        host_profile=safe_mode_host_profile,
                        operating_mode="SAFE",
                        heater_enabled=True,
                        duration_s=hold_duration_s,
                        initial_T_K=safe_mode_case.initial_T_K,
                        attitude=safe_mode_attitude,
                        beta_deg=safe_mode_beta_deg,
                        eclipse_fraction=safe_mode_eclipse,
                        host_eq_sunlit_K=safe_mode_eq_sunlit_k,
                        host_eq_eclipse_K=safe_mode_eq_eclipse_k,
                        host_profile_source=str(safe_mode_host_profile_source),
                        phase=(
                            str(safe_mode_phase)
                            if isinstance(safe_mode_phase, str) and safe_mode_phase.strip()
                            else "on_orbit"
                        ),
                        provider_kind=(
                            str(safe_mode_provider_kind)
                            if isinstance(safe_mode_provider_kind, str)
                            and safe_mode_provider_kind.strip()
                            else None
                        ),
                        boundary_source=(
                            str(safe_mode_boundary_source)
                            if isinstance(safe_mode_boundary_source, str)
                            and safe_mode_boundary_source.strip()
                            else None
                        ),
                        host_authority_state=(
                            str(safe_mode_host_authority_state)
                            if isinstance(safe_mode_host_authority_state, str)
                            and safe_mode_host_authority_state.strip()
                            else None
                        ),
                        fidelity_method=str(safe_mode_fidelity_method),
                        fidelity_rung=str(safe_mode_fidelity_rung),
                    )
                    powered_survival_result = compute_orbital_thermal(
                        powered_survival_case,
                        node_params,
                        coupling_params,
                        heater_setpoint_K=setpoint_k,
                        heater_max_W_per_element=heater_max_w_per_element,
                    )
                    powered_survival_crossing_s = first_limit_crossing_time_s(
                        powered_survival_result.t_s,
                        powered_survival_result.t_sample_mean_K_history,
                        survival_cold_limit_k,
                        survival_hot_limit_k,
                    )
                    if powered_survival_crossing_s is not None:
                        powered_survival_hold_margin_s = float(
                            powered_survival_crossing_s - required_survival_hold_s
                        )
                        powered_survival_pass = bool(powered_survival_hold_margin_s >= 0.0)
                    else:
                        simulated_duration_s = (
                            float(powered_survival_result.t_s[-1])
                            if len(powered_survival_result.t_s) > 0
                            else 0.0
                        )
                        powered_survival_hold_margin_s = float(
                            simulated_duration_s - required_survival_hold_s
                        )
                        powered_survival_pass = bool(powered_survival_hold_margin_s >= 0.0)

                    powered_survival_hot_margin_k = float(
                        survival_hot_limit_k - float(powered_survival_result.t_sample_max_K)
                    )
                    powered_survival_cold_margin_k = float(
                        float(powered_survival_result.t_sample_min_K) - survival_cold_limit_k
                    )
                    powered_survival_margin_k = float(
                        min(powered_survival_hot_margin_k, powered_survival_cold_margin_k)
                    )
                    powered_survival_binds: str | None = None
                    if powered_survival_margin_k < 0.0:
                        powered_survival_binds = (
                            "hot"
                            if powered_survival_hot_margin_k <= powered_survival_cold_margin_k
                            else "cold"
                        )
                    powered_survival_crossing_side: str | None = None
                    powered_survival_crossing_temp_k: float | None = None
                    n_points = min(
                        len(powered_survival_result.t_s),
                        len(powered_survival_result.t_sample_mean_K_history),
                    )
                    for idx in range(1, n_points):
                        curr = float(powered_survival_result.t_sample_mean_K_history[idx])
                        if curr < survival_cold_limit_k:
                            powered_survival_crossing_side = "cold"
                            powered_survival_crossing_temp_k = float(survival_cold_limit_k)
                            break
                        if curr > survival_hot_limit_k:
                            powered_survival_crossing_side = "hot"
                            powered_survival_crossing_temp_k = float(survival_hot_limit_k)
                            break

                    t_h, sample_c = _downsample_pair(
                        powered_survival_result.t_s / 3600.0,
                        powered_survival_result.t_sample_mean_K_history - 273.15,
                        max_points=100,
                    )
                    powered_survival_row = {
                        "case_id": survival_case_id,
                        "name": str(powered_survival_case.name),
                        "powered": True,
                        "operating_mode": str(powered_survival_case.operating_mode),
                        "heater_enabled": bool(powered_survival_case.heater_enabled),
                        "host_env_mean_K": float(powered_survival_result.host_mean_K)
                        if powered_survival_result.host_mean_K is not None
                        else float(powered_survival_case.host_profile.mean_K),
                        "host_env_amplitude_K": float(powered_survival_result.host_amplitude_K)
                        if powered_survival_result.host_amplitude_K is not None
                        else float(powered_survival_case.host_profile.amplitude_K),
                        "host_env_period_s": float(powered_survival_result.host_period_s)
                        if powered_survival_result.host_period_s is not None
                        else float(powered_survival_case.host_profile.period_s),
                        "host_eq_sunlit_K": float(powered_survival_result.host_eq_sunlit_K)
                        if powered_survival_result.host_eq_sunlit_K is not None
                        else None,
                        "host_eq_eclipse_K": float(powered_survival_result.host_eq_eclipse_K)
                        if powered_survival_result.host_eq_eclipse_K is not None
                        else None,
                        "orbit_altitude_km": float(orbit_altitude_km),
                        "inclination_deg": float(inclination_deg),
                        "beta_deg": float(powered_survival_result.beta_deg)
                        if powered_survival_result.beta_deg is not None
                        else None,
                        "attitude": str(powered_survival_result.attitude)
                        if isinstance(powered_survival_result.attitude, str)
                        else None,
                        "eclipse_fraction": float(powered_survival_result.eclipse_fraction)
                        if powered_survival_result.eclipse_fraction is not None
                        else None,
                        "host_profile_source": str(powered_survival_result.host_profile_source),
                        "source": (
                            str(powered_survival_result.boundary_source)
                            if isinstance(powered_survival_result.boundary_source, str)
                            and powered_survival_result.boundary_source.strip()
                            else str(powered_survival_result.host_profile_source)
                        ),
                        "assumption_class": str(powered_survival_result.assumption_class),
                        "provider_kind": (
                            str(powered_survival_result.provider_kind)
                            if isinstance(powered_survival_result.provider_kind, str)
                            and powered_survival_result.provider_kind.strip()
                            else None
                        ),
                        "boundary_source": (
                            str(powered_survival_result.boundary_source)
                            if isinstance(powered_survival_result.boundary_source, str)
                            and powered_survival_result.boundary_source.strip()
                            else None
                        ),
                        "host_authority_state": (
                            str(powered_survival_result.host_authority_state)
                            if isinstance(powered_survival_result.host_authority_state, str)
                            and powered_survival_result.host_authority_state.strip()
                            else None
                        ),
                        "fidelity_method": str(powered_survival_result.fidelity_method),
                        "fidelity_rung": str(powered_survival_result.fidelity_rung),
                        "regime": _thermal_case_regime(survival_case_id),
                        "situation": _thermal_case_situation(
                            survival_case_id,
                            powered=True,
                            case_name=str(powered_survival_case.name),
                        ),
                        "tier_applied": "survival",
                        "sample_min_K": float(powered_survival_result.t_sample_min_K),
                        "sample_max_K": float(powered_survival_result.t_sample_max_K),
                        "final_mean_K": float(powered_survival_result.t_sample_mean_final_K),
                        "sample_gradient_K": _thermal_sample_gradient_k(
                            powered_survival_result.dynamic_node_ids,
                            powered_survival_result.T_K,
                        ),
                        "heater_duty_fraction": float(powered_survival_result.heater_duty_fraction),
                        "tier_min_K": float(survival_cold_limit_k),
                        "tier_max_K": float(survival_hot_limit_k),
                        "hot_margin_K": powered_survival_hot_margin_k,
                        "cold_margin_K": powered_survival_cold_margin_k,
                        "margin_K": powered_survival_margin_k,
                        "binds": powered_survival_binds,
                        "time_to_limit_s": (
                            float(powered_survival_crossing_s)
                            if powered_survival_crossing_s is not None
                            else None
                        ),
                        "simulated_duration_s": (
                            float(powered_survival_result.t_s[-1])
                            if len(powered_survival_result.t_s) > 0
                            else 0.0
                        ),
                        "crossing_side": powered_survival_crossing_side,
                        "crossing_temp_K": powered_survival_crossing_temp_k,
                        "transient_t_h": t_h,
                        "transient_sample_c": sample_c,
                    }
                    case_rows.append(powered_survival_row)
                    case_rows_by_id[survival_case_id] = powered_survival_row
                    powered_case_ids.append(survival_case_id)
                    per_case_duty.append(
                        {
                            "case_id": survival_case_id,
                            "heater_duty_fraction": float(powered_survival_result.heater_duty_fraction),
                        }
                    )

                    survival_thermal_basis = "powered_safe_mode"
                    survival_case_source = safe_mode_case_source
                    survival_hold_margin_s = powered_survival_hold_margin_s
                    survival_worst_case_id = survival_case_id
                    survival_compliance_pass = powered_survival_pass

            host_boundary_id = next(
                (int(node.id) for node in node_params.nodes if node.cp_J_per_kgK is None),
                30,
            )
            heater_reference_case_id = "C1" if "C1" in case_rows_by_id else None
            if heater_reference_case_id is None and science_cold_candidates:
                heater_reference_case_id = min(science_cold_candidates, key=lambda item: item[1])[0]
            heater_required_w: float | None = None
            heater_sufficient: bool | None = None
            heater_reference_duty = None
            if heater_reference_case_id is not None:
                reference_row = case_rows_by_id.get(heater_reference_case_id)
                reference_case = case_catalogue.get(heater_reference_case_id)
                if reference_row is not None:
                    heater_reference_duty = _as_float(reference_row.get("heater_duty_fraction"), 0.0)
                    # Use >=0.95 as a pragmatic saturation threshold so near-unity
                    # numeric jitter does not hide heater-limited behavior.
                    heater_saturated = heater_reference_duty >= 0.95
                    final_mean_k = _as_float(reference_row.get("final_mean_K"), setpoint_k)
                    below_setpoint = final_mean_k < setpoint_k - 0.05
                    steady_required_w = None
                    if reference_case is not None:
                        host_temp_k = _as_float(
                            reference_row.get("host_env_mean_K"),
                            float(reference_case.host_profile.mean_K),
                        )
                        steady_required_w = _estimate_required_heater_power_w(
                            coupling_params=coupling_params,
                            host_boundary_id=host_boundary_id,
                            setpoint_k=setpoint_k,
                            host_temp_k=host_temp_k,
                        )
                    insufficient_by_capacity = (
                        heater_saturated
                        and steady_required_w is not None
                        and steady_required_w > installed_heater_w + 1e-6
                    )
                    if insufficient_by_capacity or (heater_saturated and below_setpoint):
                        heater_required_w = (
                            float(max(steady_required_w, installed_heater_w))
                            if steady_required_w is not None
                            else installed_heater_w
                        )
                        heater_sufficient = False
                    else:
                        heater_required_w = float(
                            min(installed_heater_w, installed_heater_w * max(0.0, heater_reference_duty))
                        )
                        heater_sufficient = True

            sun_pointing_cases: list[dict[str, Any]] = []
            sun_pointing_delta_k: float | None = None
            if thermal_fidelity_method == THERMAL_FIDELITY_ASSERTED_PROFILE:
                sun_pointing_delta_k = _as_float(
                    context.run_settings.get("payload_sun_pointing_host_delta_K"),
                    8.0,
                )
                for case_id in unpowered_case_ids:
                    canonical_case = case_catalogue.get(case_id)
                    if canonical_case is None:
                        continue
                    if canonical_case.host_profile.mean_K >= setpoint_k:
                        continue
                    base_row = case_rows_by_id.get(case_id)
                    if base_row is None:
                        continue
                    warmed_case = StandardCase(
                        case_id=canonical_case.case_id,
                        name=f"{canonical_case.name} (sun-pointing proxy)",
                        host_profile=HostProfile(
                            mean_K=float(canonical_case.host_profile.mean_K + (sun_pointing_delta_k or 0.0)),
                            amplitude_K=float(canonical_case.host_profile.amplitude_K),
                            period_s=float(canonical_case.host_profile.period_s),
                        ),
                        operating_mode=canonical_case.operating_mode,
                        heater_enabled=canonical_case.heater_enabled,
                        duration_s=canonical_case.duration_s,
                        initial_T_K=canonical_case.initial_T_K,
                    )
                    warmed_result = compute_orbital_thermal(
                        warmed_case,
                        node_params,
                        coupling_params,
                        heater_setpoint_K=setpoint_k,
                        heater_max_W_per_element=heater_max_w_per_element,
                    )
                    warmed_time_to_limit_s = first_limit_crossing_time_s(
                        warmed_result.t_s,
                        warmed_result.t_sample_mean_K_history,
                        survival_cold_limit_k,
                        survival_hot_limit_k,
                    )
                    warmed_cold_margin_k = float(warmed_result.t_sample_min_K - survival_cold_limit_k)
                    base_time_to_limit_s = (
                        float(base_row["time_to_limit_s"])
                        if isinstance(base_row.get("time_to_limit_s"), (int, float))
                        else None
                    )
                    delta_time_s = None
                    if base_time_to_limit_s is not None and warmed_time_to_limit_s is not None:
                        delta_time_s = float(warmed_time_to_limit_s - base_time_to_limit_s)
                    sun_pointing_cases.append(
                        {
                            "case_id": case_id,
                            "nadir_cold_margin_K": float(base_row["cold_margin_K"]),
                            "sun_pointing_cold_margin_K": warmed_cold_margin_k,
                            "nadir_time_to_limit_s": base_time_to_limit_s,
                            "sun_pointing_time_to_limit_s": (
                                float(warmed_time_to_limit_s) if warmed_time_to_limit_s is not None else None
                            ),
                            "delta_cold_margin_K": float(warmed_cold_margin_k - float(base_row["cold_margin_K"])),
                            "delta_time_to_limit_s": delta_time_s,
                        }
                    )

            sun_pointing_focus: dict[str, Any] | None = None
            if sun_pointing_cases:
                sun_pointing_focus = min(
                    sun_pointing_cases,
                    key=lambda row: row.get("nadir_time_to_limit_s")
                    if isinstance(row.get("nadir_time_to_limit_s"), (int, float))
                    else float("inf"),
                )

            radiator_sweep_inputs = _build_radiator_sweep_inputs(
                architecture=context.architecture,
                features=context.scenario_features,
                thermal_fidelity_method=thermal_fidelity_method,
                orbit_altitude_km=orbit_altitude_km,
                inclination_deg=inclination_deg,
                beta_override_deg=beta_override_deg,
                science_hot_limit_k=science_hot_limit_k,
                science_cold_limit_k=science_cold_limit_k,
                heater_setpoint_k=setpoint_k,
                heater_max_w_per_element=heater_max_w_per_element,
                host_interface_min_k=host_interface_min_k,
                host_interface_max_k=host_interface_max_k,
                host_boundary_optics=host_boundary_optics,
                host_optics_source=host_optics_source,
            )
            conductance_sweep_inputs = _build_conductance_sweep_inputs(
                architecture=context.architecture,
                features=context.scenario_features,
                thermal_fidelity_method=thermal_fidelity_method,
                orbit_altitude_km=orbit_altitude_km,
                inclination_deg=inclination_deg,
                beta_override_deg=beta_override_deg,
                science_hot_limit_k=science_hot_limit_k,
                science_cold_limit_k=science_cold_limit_k,
                biology_limits_source=biology_limits_source,
                heater_setpoint_k=setpoint_k,
                heater_max_w_per_element=heater_max_w_per_element,
                host_interface_min_k=host_interface_min_k,
                host_interface_max_k=host_interface_max_k,
                host_boundary_optics=host_boundary_optics,
                nominal_hot_margin_k=float(margin.thermal_margin_hot_K),
                nominal_cold_margin_k=float(margin.thermal_margin_cold_K),
            )
            mount_interface_entry = next(
                (
                    entry
                    for entry in coupling_params.entries
                    if {int(entry.from_node), int(entry.to_node)} == {29, 30}
                ),
                None,
            )
            mount_interface = (
                {
                    "from_node": int(mount_interface_entry.from_node),
                    "to_node": int(mount_interface_entry.to_node),
                    "g_low_W_per_K": (
                        float(mount_interface_entry.g_low_W_per_K)
                        if mount_interface_entry.g_low_W_per_K is not None
                        else None
                    ),
                    "g_nominal_W_per_K": float(mount_interface_entry.g_nominal_W_per_K),
                    "g_high_W_per_K": (
                        float(mount_interface_entry.g_high_W_per_K)
                        if mount_interface_entry.g_high_W_per_K is not None
                        else None
                    ),
                    "rationale": str(mount_interface_entry.rationale or ""),
                }
                if mount_interface_entry is not None
                else None
            )

            science_hot_for_verdict = science_margin_hot_k
            science_cold_for_verdict = science_margin_cold_k
            science_margin_for_verdict = science_margin_k
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"payload thermal-control inputs unavailable: {exc}",
            )

        status = AnalysisStatus.valid
        warnings: list[str] = []
        if science_margin_for_verdict is None or science_margin_for_verdict < 0.0:
            status = AnalysisStatus.warning
            warnings.append("payload thermal margin is negative against declared temperature limits")
        if survival_compliance_pass is False:
            status = AnalysisStatus.warning
            if survival_hold_margin_s is not None and survival_worst_case_id:
                if survival_thermal_basis == "powered_safe_mode":
                    warnings.append(
                        f"powered safe-mode survival hold is short by {abs(survival_hold_margin_s):.0f} s "
                        f"(case {survival_worst_case_id})"
                    )
                else:
                    warnings.append(
                        f"unpowered survival hold is short by {abs(survival_hold_margin_s):.1f} s "
                        f"(worst case {survival_worst_case_id})"
                    )
        if survival_compliance_pass is None and required_survival_hold_s is not None:
            status = AnalysisStatus.warning
            warnings.append(
                "safe-mode survival hold is unresolved (time-to-limit did not cross within simulation window)"
            )
        if active_control_lost_compliance_pass is False:
            status = AnalysisStatus.warning
            if (
                active_control_lost_hold_margin_s is not None
                and active_control_lost_worst_case_id is not None
            ):
                warnings.append(
                    f"active-control-lost unpowered hold is short by {abs(active_control_lost_hold_margin_s):.1f} s "
                    f"(case {active_control_lost_worst_case_id})"
                )
        if active_control_lost_compliance_pass is None and len(unpowered_case_ids) > 0:
            status = AnalysisStatus.warning
            warnings.append(
                "active-control-lost unpowered hold is unresolved (time-to-limit did not cross within simulation window)"
            )
        if heater_sufficient is False and heater_required_w is not None:
            status = AnalysisStatus.warning
            warnings.append(
                f"installed heater power ({installed_heater_w:.2f} W) is below conservative "
                f"first-order bound ({heater_required_w:.2f} W) at cold operational case"
            )

        if thermal_fidelity_method == THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX:
            sun_pointing_basis = (
                "attitude is a first-class case driver under analytic_orbital_flux fidelity"
            )
        else:
            sun_pointing_basis = "host-boundary-temperature proxy for attitude"

        sun_pointing_payload = {
            "basis": sun_pointing_basis,
            "host_boundary_delta_K": (
                float(sun_pointing_delta_k) if sun_pointing_delta_k is not None else None
            ),
            "case_summaries": sun_pointing_cases,
            "nadir": (
                {
                    "case_id": sun_pointing_focus["case_id"],
                    "cold_margin_K": sun_pointing_focus["nadir_cold_margin_K"],
                    "time_to_limit_s": sun_pointing_focus["nadir_time_to_limit_s"],
                }
                if sun_pointing_focus is not None
                else None
            ),
            "sun_pointing": (
                {
                    "case_id": sun_pointing_focus["case_id"],
                    "cold_margin_K": sun_pointing_focus["sun_pointing_cold_margin_K"],
                    "time_to_limit_s": sun_pointing_focus["sun_pointing_time_to_limit_s"],
                }
                if sun_pointing_focus is not None
                else None
            ),
            "delta": (
                {
                    "case_id": sun_pointing_focus["case_id"],
                    "cold_margin_K": sun_pointing_focus["delta_cold_margin_K"],
                    "time_to_limit_s": sun_pointing_focus["delta_time_to_limit_s"],
                }
                if sun_pointing_focus is not None
                else None
            ),
        }
        warnings.extend(list(thermal_fidelity_resolution.warnings))
        host_authority_state: str | None = None
        case_authority_states = [
            str(row.get("host_authority_state")).strip().lower()
            for row in case_rows
            if isinstance(row.get("host_authority_state"), str)
            and str(row.get("host_authority_state")).strip()
        ]
        if "open" in case_authority_states:
            host_authority_state = "open"
        elif "sourced" in case_authority_states:
            host_authority_state = "sourced"
        elif "modeled" in case_authority_states:
            host_authority_state = "modeled"
        provider_kinds = sorted(
            {
                str(row.get("provider_kind")).strip()
                for row in case_rows
                if isinstance(row.get("provider_kind"), str)
                and str(row.get("provider_kind")).strip()
            }
        )
        sample_gradient_candidates = [
            _as_optional_float(row.get("sample_gradient_K")) for row in case_rows
        ]
        sample_gradient_values = [
            float(value)
            for value in sample_gradient_candidates
            if value is not None and value >= 0.0
        ]
        sample_gradient_k = (
            float(max(sample_gradient_values)) if sample_gradient_values else None
        )
        if sample_gradient_k is not None and sample_gradient_k < 1e-12:
            sample_gradient_k = 0.0

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=status,
            values={
                "thermal_margin_K": science_margin_for_verdict,
                "thermal_margin_hot_K": science_hot_for_verdict,
                "thermal_margin_cold_K": science_cold_for_verdict,
                "worst_case_id": (
                    science_worst_hot_id
                    if (science_hot_for_verdict is not None and science_cold_for_verdict is not None and science_hot_for_verdict <= science_cold_for_verdict)
                    else science_worst_cold_id
                ),
                "worst_case_hot_id": science_worst_hot_id,
                "worst_case_cold_id": science_worst_cold_id,
                "biology_hot_limit_K": float(science_hot_limit_k),
                "biology_cold_limit_K": float(science_cold_limit_k),
                "biology_limits_source": margin.biology_limits_source,
                "biology_compliance_pass": bool(science_quality_pass) if science_quality_pass is not None else False,
                "band_low_K": (float(margin.band_low) if margin.band_low is not None else None),
                "band_high_K": (float(margin.band_high) if margin.band_high is not None else None),
                "band_status": margin.band_status,
                "stiffness_ratio": float(margin.stiffness_ratio),
                "force_radau_used": bool(margin.force_radau_used),
                "total_wall_clock_s": float(margin.total_wall_clock_s),
                "assumption_class": str(margin.assumption_class),
                "heater_setpoint_K": float(setpoint_k),
                "envelope_name": envelope_name,
                "envelope_provenance": envelope_provenance,
                "envelope_science_source": envelope_science_source,
                "envelope_survival_source": envelope_survival_source,
                "envelope_storage_source": envelope_storage_source,
                "science_hot_limit_K": float(science_hot_limit_k),
                "science_cold_limit_K": float(science_cold_limit_k),
                "science_margin_hot_K": science_hot_for_verdict,
                "science_margin_cold_K": science_cold_for_verdict,
                "science_margin_K": science_margin_for_verdict,
                "sample_gradient_K": sample_gradient_k,
                "gradient_tolerance_K": (
                    float(envelope.gradient_tolerance_K)
                    if envelope.gradient_tolerance_K is not None
                    else None
                ),
                "science_worst_case_hot_id": science_worst_hot_id,
                "science_worst_case_cold_id": science_worst_cold_id,
                "science_quality_pass": science_quality_pass,
                "thermal_fidelity_method": thermal_fidelity_method,
                "thermal_fidelity_requested": thermal_fidelity_requested,
                "thermal_fidelity_rung": thermal_fidelity_meta.fidelity_rung,
                "thermal_fidelity_available": list(selectable_thermal_fidelities()),
                "thermal_fidelity_physics_claims": list(thermal_fidelity_meta.physics_claims),
                "thermal_fidelity_limitations": list(thermal_fidelity_meta.limitations),
                "thermal_fidelity_required_inputs": list(thermal_fidelity_meta.required_inputs),
                "survival_hot_limit_K": float(survival_hot_limit_k),
                "survival_cold_limit_K": float(survival_cold_limit_k),
                "required_survival_hold_s": required_survival_hold_s,
                "survival_hold_margin_s": survival_hold_margin_s,
                "survival_worst_case_id": survival_worst_case_id,
                "survival_compliance_pass": survival_compliance_pass,
                "survival_thermal_basis": survival_thermal_basis,
                "survival_case_source": survival_case_source,
                "active_control_lost_hold_margin_s": active_control_lost_hold_margin_s,
                "active_control_lost_worst_case_id": active_control_lost_worst_case_id,
                "active_control_lost_compliance_pass": active_control_lost_compliance_pass,
                "powered_case_ids": powered_case_ids,
                "unpowered_case_ids": unpowered_case_ids,
                "thermal_cases": case_rows,
                "heater_installed_W": installed_heater_w,
                "heater_required_W": heater_required_w,
                "heater_installed_w": installed_heater_w,
                "heater_required_w": heater_required_w,
                "heater_source": heater_source,
                "heater_sufficient": heater_sufficient,
                "heater_reference_case_id": heater_reference_case_id,
                "heater_reference_duty_fraction": heater_reference_duty,
                "heater_basis": (
                    "conservative first-order bound (setpoint-host delta, "
                    "single conduction path)"
                ),
                "heater_per_case_duty": per_case_duty,
                "sun_pointing_whatif": sun_pointing_payload,
                "orbit_altitude_km": float(orbit_altitude_km),
                "inclination_deg": float(inclination_deg),
                "host_interface_min_K": host_interface_min_k,
                "host_interface_max_K": host_interface_max_k,
                "host_interface_source": host_interface_source,
                "host_optics_source": host_optics_source,
                "host_optics": {
                    "area_m2": float(host_boundary_optics.area_m2),
                    "radiator_area_m2": float(host_boundary_optics.radiator_area_m2),
                    "absorptivity": float(host_boundary_optics.absorptivity),
                    "emissivity": float(host_boundary_optics.emissivity),
                    "albedo_fraction": float(host_boundary_optics.albedo_fraction),
                    "ir_flux_W_m2": float(host_boundary_optics.ir_flux_W_m2),
                    "nadir_projected_area_factor": float(
                        host_boundary_optics.nadir_projected_area_factor
                    ),
                },
                "radiator_sweep_inputs": radiator_sweep_inputs,
                "conductance_sweep_inputs": conductance_sweep_inputs,
                "mount_interface": mount_interface,
                "host_authority_state": host_authority_state,
                "provider_kinds": provider_kinds,
            },
            units={
                "thermal_margin_K": "K",
                "thermal_margin_hot_K": "K",
                "thermal_margin_cold_K": "K",
                "biology_hot_limit_K": "K",
                "biology_cold_limit_K": "K",
                "band_low_K": "K",
                "band_high_K": "K",
                "stiffness_ratio": "ratio",
                "total_wall_clock_s": "s",
                "heater_setpoint_K": "K",
                "science_hot_limit_K": "K",
                "science_cold_limit_K": "K",
                "science_margin_hot_K": "K",
                "science_margin_cold_K": "K",
                "science_margin_K": "K",
                "sample_gradient_K": "K",
                "gradient_tolerance_K": "K",
                "orbit_altitude_km": "km",
                "inclination_deg": "deg",
                "survival_hot_limit_K": "K",
                "survival_cold_limit_K": "K",
                "required_survival_hold_s": "s",
                "survival_hold_margin_s": "s",
                "active_control_lost_hold_margin_s": "s",
                "heater_installed_W": "W",
                "heater_required_W": "W",
                "heater_installed_w": "W",
                "heater_required_w": "W",
                "host_interface_min_K": "K",
                "host_interface_max_K": "K",
                "host_optics.area_m2": "m2",
                "host_optics.radiator_area_m2": "m2",
                "host_optics.absorptivity": "ratio",
                "host_optics.emissivity": "ratio",
                "host_optics.albedo_fraction": "ratio",
                "host_optics.ir_flux_W_m2": "W/m2",
                "host_optics.nadir_projected_area_factor": "ratio",
                "mount_interface.g_low_W_per_K": "W/K",
                "mount_interface.g_nominal_W_per_K": "W/K",
                "mount_interface.g_high_W_per_K": "W/K",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.thermal_orbital.compute_thermal_margin",
                "node_catalogue": "data/catalogue/thermal/node_params_m1.yaml",
                "coupling_catalogue": "data/catalogue/thermal/coupling_params_m1.yaml",
                "sun_pointing_basis": sun_pointing_basis,
                "host_optics_source": host_optics_source,
                "thermal_fidelity_method": thermal_fidelity_method,
                "thermal_fidelity_rung": thermal_fidelity_meta.fidelity_rung,
            },
        )


@dataclass(frozen=True)
class SystemScienceReturnLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.science_return.low",
        domain=AnalysisDomain.system,
        discipline="science_return",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "system.comms_link_margin",
            "mission.visibility_contact_windows",
            "mission.shared.orbit_alt_km",
            "mission.concept.vehicle.payload.science_data_rate_kbps",
        ],
        outputs=["system.science_return"],
        assumptions=[
            "On-orbit data budget executes day-by-day with return priority L0->L3 and shedding priority L3->L0.",
            "Tier split uses declared aggregate assumptions (L0 health fixed rate + L1/L2/L3 fractions of science_data_rate_kbps).",
            "Unknown contact cadence keeps MVP verdict OPEN; no inferred pass is allowed.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return context.concept.vehicle is not None and context.concept.vehicle.payload is not None

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.science_return"
        comms_margin = context.result_store.get("system.comms_link_margin")
        if comms_margin is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="missing dependency: system.comms_link_margin",
                dependencies=["system.comms_link_margin"],
            )

        visibility = context.result_store.get("mission.visibility_contact_windows")
        visibility_values = visibility.values if visibility is not None else {}
        warnings: list[str] = []
        if visibility is None:
            warnings.append(
                "mission.visibility_contact_windows unavailable; using declared/default contact duration assumptions."
            )

        assumptions = _load_science_return_assumptions()
        selected_platform, selected_platform_key = _select_platform_candidate(context)
        onorbit_comms_raw = getattr(selected_platform, "onorbit_comms", None) if selected_platform else None
        onorbit_comms = dict(onorbit_comms_raw) if isinstance(onorbit_comms_raw, dict) else {}

        payload = context.concept.vehicle.payload if context.concept.vehicle else None
        science_rate_kbps = _as_optional_float(payload.science_data_rate_kbps if payload else None)
        science_rate_source = "mission.vehicle.payload.science_data_rate_kbps"
        if science_rate_kbps is None or science_rate_kbps <= 0.0:
            science_rate_kbps = _as_optional_float(comms_margin.values.get("data_rate_kbps"))
            science_rate_source = "system.comms_link_margin.data_rate_kbps"
        if science_rate_kbps is None or science_rate_kbps <= 0.0:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="science_data_rate_kbps is not available for science-return budget",
                dependencies=["mission.concept.vehicle.payload.science_data_rate_kbps"],
            )

        generation_by_tier_kbps = {
            "l0": assumptions.l0_health_kbps,
            "l1": science_rate_kbps * assumptions.l1_fraction_of_science,
            "l2": science_rate_kbps * assumptions.l2_fraction_of_science,
            "l3": science_rate_kbps * assumptions.l3_fraction_of_science,
        }
        total_generation_kbps = float(sum(generation_by_tier_kbps.values()))

        contact_windows_per_day, contact_windows_source = _resolve_contact_windows_per_day(
            architecture=str(context.architecture),
            onorbit_comms=onorbit_comms,
        )
        contact_duration_min, contact_duration_source = _resolve_contact_duration_min(
            onorbit_comms=onorbit_comms,
            visibility_values=visibility_values,
            assumptions=assumptions,
        )
        downlink_rate_kbps, downlink_rate_source = _resolve_downlink_rate_kbps(
            onorbit_comms=onorbit_comms,
            comms_values=comms_margin.values,
        )

        mission_entry = _load_raw_mission_entry(context)
        storage_capacity_gb, storage_source = _resolve_science_return_storage_gb(
            context,
            mission_entry=mission_entry,
        )
        if storage_capacity_gb is None:
            warnings.append("storage_gb is not sourced; storage-overflow closure remains open.")

        orbit_period_s = float(orbital_period(_shared_orbit_alt_km(context)).period_s)
        orbits_per_day = 86_400.0 / max(1.0, orbit_period_s)
        mission_duration_days = max(1.0, float(context.concept.mission_duration_days))
        budget = compute_data_budget(
            generation_kbps_by_tier=generation_by_tier_kbps,
            downlink_rate_kbps=downlink_rate_kbps,
            contact_windows_per_day=contact_windows_per_day,
            contact_duration_min=contact_duration_min,
            storage_capacity_gb=storage_capacity_gb,
            mission_duration_days=mission_duration_days,
            orbits_per_day=orbits_per_day,
        )

        tier_return_pct = {
            tier: (fraction * 100.0 if fraction is not None else None)
            for tier, fraction in budget.tier_return_fraction.items()
        }
        tier_return_state: dict[str, str] = {}
        for tier, fraction in budget.tier_return_fraction.items():
            if fraction is None:
                tier_return_state[tier] = "na"
            elif fraction >= 0.999:
                tier_return_state[tier] = "returns"
            elif tier == "l3":
                tier_return_state[tier] = "best_effort"
            else:
                tier_return_state[tier] = "partial"

        def _generation_rate_mb_per_orbit(rate_kbps: float) -> float:
            return float((max(0.0, float(rate_kbps)) * 86_400.0) / 8_000.0 / orbits_per_day)

        generation_sources = [
            {
                "name": "Health telemetry",
                "rate_mb": _generation_rate_mb_per_orbit(generation_by_tier_kbps["l0"]),
                "tier": "L0",
                "source": assumptions.source,
            },
            {
                "name": "Experiment telemetry",
                "rate_mb": _generation_rate_mb_per_orbit(generation_by_tier_kbps["l1"]),
                "tier": "L1",
                "source": science_rate_source,
            },
            {
                "name": "Sample imaging",
                "rate_mb": _generation_rate_mb_per_orbit(generation_by_tier_kbps["l2"]),
                "tier": "L2",
                "source": science_rate_source,
            },
            {
                "name": "Raw archive",
                "rate_mb": _generation_rate_mb_per_orbit(generation_by_tier_kbps["l3"]),
                "tier": "L3",
                "source": science_rate_source,
            },
        ]
        margin_db = _as_optional_float(comms_margin.values.get("margin_dB"))

        open_actions: list[str] = []
        if margin_db is not None and margin_db < 0.0:
            open_actions.append(
                f"Comms link margin is negative ({margin_db:.2f} dB); science return is infeasible until link closure is restored."
            )
        if not budget.cadence_known:
            open_actions.append(
                "Host cadence unsourced: contact_windows_per_day is null for selected architecture; science return stays OPEN."
            )
        if storage_capacity_gb is None:
            open_actions.append("Onboard storage capacity (storage_gb) is unsourced; storage closure remains OPEN.")
        if budget.mvp_returns is False:
            open_actions.append(
                "MVP dataset (L0+L1+L2) is not fully returned under current downlink and storage budget."
            )
        if budget.dropped_mb_by_tier.get("l3", 0.0) > 0.0:
            open_actions.append(
                "Storage overflow sheds L3 first under declared policy; confirm L3 backlog is acceptable."
            )
        if budget.dropped_mb_by_tier.get("l2", 0.0) > 0.0:
            open_actions.append(
                "Storage overflow now drops L2 science data; increase downlink cadence or storage."
            )

        if margin_db is not None and margin_db < 0.0:
            verdict = "INFEASIBLE"
        elif not budget.cadence_known:
            verdict = "OPEN"
        elif storage_capacity_gb is None:
            verdict = "OPEN"
        elif budget.mvp_returns is True:
            verdict = "CLOSED"
        elif budget.mvp_returns is False:
            verdict = "INFEASIBLE"
        else:
            verdict = "OPEN"

        status = AnalysisStatus.valid if verdict == "CLOSED" else AnalysisStatus.warning
        critical_blocker = (
            open_actions[0] if open_actions else "No active science-return blocker in current evidence."
        )

        sources = [
            source
            for source in (
                science_rate_source,
                downlink_rate_source,
                contact_windows_source,
                contact_duration_source,
                storage_source,
                assumptions.source,
            )
            if source
        ]

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=status,
            values={
                "science_verdict": verdict,
                "critical_blocker": critical_blocker,
                "mvp_returns": budget.mvp_returns,
                "storage_peak_pct": budget.storage_peak_pct,
                "storage_series": [
                    {
                        "day": float(point.day),
                        "fill_mb": float(point.fill_mb),
                        "fill_pct": (float(point.fill_pct) if point.fill_pct is not None else None),
                    }
                    for point in budget.storage_series
                ],
                "gen_per_orbit_mb": float(budget.gen_per_orbit_mb),
                "downlink_per_orbit_mb": budget.downlink_per_orbit_mb,
                "net_per_orbit_mb": budget.net_per_orbit_mb,
                "tiers": tier_return_pct,
                "tier_return_state": tier_return_state,
                "generation_sources": generation_sources,
                "generation_by_tier_kbps": generation_by_tier_kbps,
                "generated_mb_by_tier": budget.generated_mb_by_tier,
                "returned_mb_by_tier": budget.returned_mb_by_tier,
                "dropped_mb_by_tier": budget.dropped_mb_by_tier,
                "backlog_mb_by_tier": budget.backlog_mb_by_tier,
                "total_generation_kbps": total_generation_kbps,
                "downlink_rate_kbps": downlink_rate_kbps,
                "link_margin_dB": margin_db,
                "contact_windows_per_day": contact_windows_per_day,
                "contact_duration_min": contact_duration_min,
                "storage_capacity_gb": storage_capacity_gb,
                "orbits_per_day": float(orbits_per_day),
                "mission_duration_days": float(mission_duration_days),
                "cadence_known": budget.cadence_known,
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "sources": sources,
                "open_actions": open_actions,
                "tier_split_source": assumptions.source,
            },
            units={
                "storage_peak_pct": "%",
                "gen_per_orbit_mb": "MB/orbit (megabytes)",
                "downlink_per_orbit_mb": "MB/orbit (megabytes)",
                "net_per_orbit_mb": "MB/orbit (megabytes)",
                "downlink_rate_kbps": "kbps",
                "link_margin_dB": "dB",
                "contact_windows_per_day": "windows/day",
                "contact_duration_min": "min",
                "storage_capacity_gb": "GB",
                "orbits_per_day": "orbit/day",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.comms.data_budget.compute_data_budget",
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "tier_split_source": assumptions.source,
                "upstream_results": [
                    "system.comms_link_margin",
                    "mission.visibility_contact_windows",
                ],
            },
            dependencies=[
                "system.comms_link_margin",
                "mission.visibility_contact_windows",
            ],
        )


@dataclass(frozen=True)
class SystemCommsPayloadOpsLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.comms_payload_ops.low",
        domain=AnalysisDomain.system,
        discipline="comms_payload_ops",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "system.comms_link_margin",
            "mission.visibility_contact_windows",
            "mission.concept.vehicle.payload.science_data_rate_kbps",
        ],
        outputs=["system.comms_payload_ops"],
        assumptions=[
            "Link-margin reliability is estimated from a deterministic Monte Carlo around nominal margin.",
            "Payload-data closure compares downlink capacity against generated science data per day.",
        ],
        capabilities={"sampling": True, "local_sensitivity": True, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.comms_payload_ops"
        link = context.result_store.get("system.comms_link_margin")
        visibility = context.result_store.get("mission.visibility_contact_windows")
        missing_deps: list[str] = []
        if link is None:
            missing_deps.append("system.comms_link_margin")
        if visibility is None:
            missing_deps.append("mission.visibility_contact_windows")
        if missing_deps:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"missing dependencies: {missing_deps}",
                dependencies=missing_deps,
            )

        assert link is not None
        assert visibility is not None
        margin_db = _as_float(link.values.get("margin_dB"), 0.0)
        data_rate_kbps = _as_float(link.values.get("data_rate_kbps"), 0.0)
        station_summaries = visibility.values.get("station_summaries", {})
        best_contact_min = _as_float(visibility.values.get("best_total_contact_min"), 0.0)
        total_contact_min = 0.0
        if isinstance(station_summaries, dict):
            for summary in station_summaries.values():
                if isinstance(summary, dict):
                    total_contact_min += float(summary.get("total_contact_min", 0.0))
        contact_min_day = max(best_contact_min, total_contact_min)

        payload_rate_kbps = 0.0
        payload = context.concept.vehicle.payload if context.concept.vehicle else None
        if payload and payload.science_data_rate_kbps:
            payload_rate_kbps = float(payload.science_data_rate_kbps)
        if payload_rate_kbps <= 0.0:
            payload_rate_kbps = data_rate_kbps

        n_samples = _positive_int(context.run_settings.get("comms_mc_samples"), default=400)
        n_samples = min(n_samples, 2000)
        sigma_db = max(1.0, abs(margin_db) * 0.2)
        rng = np.random.default_rng(43)
        margin_samples = rng.normal(loc=margin_db, scale=sigma_db, size=n_samples)
        reliability = float(np.mean(margin_samples >= 0.0))
        p05 = float(np.quantile(margin_samples, 0.05))
        p50 = float(np.quantile(margin_samples, 0.50))
        p95 = float(np.quantile(margin_samples, 0.95))

        downlink_capacity_mbit_day = data_rate_kbps * contact_min_day * 60.0 / 1000.0
        generated_science_mbit_day = payload_rate_kbps * 86400.0 / 1000.0
        capacity_fraction = (
            downlink_capacity_mbit_day / generated_science_mbit_day
            if generated_science_mbit_day > 0.0
            else 0.0
        )
        closed = reliability >= 0.95 and capacity_fraction >= 0.5

        warnings: list[str] = []
        if reliability < 0.95:
            warnings.append("link-margin reliability is below 95% closure threshold")
        if capacity_fraction < 0.5:
            warnings.append("downlink capacity is below 50% of generated science data volume")

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if closed else AnalysisStatus.warning,
            values={
                "margin_nominal_dB": margin_db,
                "margin_p05_dB": p05,
                "margin_p50_dB": p50,
                "margin_p95_dB": p95,
                "reliability_p_margin_ge_0": reliability,
                "n_samples": int(n_samples),
                "contact_minutes_per_day": contact_min_day,
                "downlink_capacity_mbit_day": downlink_capacity_mbit_day,
                "generated_science_mbit_day": generated_science_mbit_day,
                "capacity_fraction": capacity_fraction,
                "closed": closed,
            },
            units={
                "margin_nominal_dB": "dB",
                "margin_p05_dB": "dB",
                "margin_p50_dB": "dB",
                "margin_p95_dB": "dB",
                "contact_minutes_per_day": "min/day",
                "downlink_capacity_mbit_day": "Mbit/day",
                "generated_science_mbit_day": "Mbit/day",
                "capacity_fraction": "fraction",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "system.comms_payload_ops.low (module Monte Carlo)",
                "upstream_results": ["system.comms_link_margin", "mission.visibility_contact_windows"],
            },
            dependencies=["system.comms_link_margin", "mission.visibility_contact_windows"],
        )


@dataclass(frozen=True)
class SafetyReentryDispersionLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="safety.reentry_dispersion.low",
        domain=AnalysisDomain.safety,
        discipline="reentry_dispersion",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.deorbit_disposal",
            "mission.entry_trajectory",
            "mission.entry_corridor",
        ],
        outputs=["safety.reentry_dispersion"],
        assumptions=[
            "Dispersion samples are generated by ballistic zero-lift 3-DoF trajectory Monte Carlo around EIP state uncertainties.",
            "Gravity follows point-mass mu/r^2 while Coriolis/rotating-frame terms are omitted at this low-fidelity level.",
            "Cross-track dispersion is sampled from a regime-table assumed sigma, not solved from lift/bank guidance.",
            "Density uncertainty uses a two-layer altitude-correlated scale perturbation (high/low atmosphere).",
            "Offsets are reported in both along/cross-track and rotated north/east local tangent-plane coordinates.",
        ],
        capabilities={"sampling": True, "local_sensitivity": True, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "safety.reentry_dispersion"
        deorbit = context.result_store.get("mission.deorbit_disposal")
        if deorbit is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="mission.deorbit_disposal is required before reentry dispersion",
                dependencies=["mission.deorbit_disposal"],
            )

        try:
            target_lat_deg = _recovery_target_lat_deg(context)
            mass_kg = float(context.concept.entry_mass_kg)
            diameter_m = float(context.concept.diameter_m)
            cd = float(context.concept.cd)
            base_fpa_deg = _as_float(
                deorbit.values.get("recommended_entry_fpa_deg"),
                _shared_eip_fpa_deg(context),
            )
            base_velocity_ms = _as_float(deorbit.values.get("eip_velocity_ms"), 7800.0)
            base_alt_km = 120.0
            control_regime = str(deorbit.values.get("reentry_control_regime") or "")
            fpa_sigma_deg = _as_float(
                deorbit.values.get("dispersion_fpa_sigma_deg"),
                0.30,
            )
            velocity_sigma_ms = _as_float(
                deorbit.values.get("dispersion_velocity_sigma_ms"),
                50.0,
            )
            mass_sigma_pct = _as_float(
                deorbit.values.get("dispersion_mass_sigma_pct"),
                3.0,
            )
            cd_sigma_pct = _as_float(
                deorbit.values.get("dispersion_cd_sigma_pct"),
                8.0,
            )
            density_sigma = _as_float(
                deorbit.values.get("dispersion_density_scale_sigma"),
                0.15,
            )
            crosstrack_sigma_m = _as_float(
                deorbit.values.get("assumed_dispersion_crosstrack_sigma_m"),
                _as_float(deorbit.values.get("dispersion_crosstrack_sigma_m"), 300.0),
            )
            inclination_deg = _as_float(
                deorbit.values.get("selected_launch_nominal_inclination_deg"),
                _shared_inclination_deg(context),
            )
            track_azimuth_deg = descending_ground_track_azimuth_deg(
                inclination_deg=inclination_deg,
                latitude_deg=_ground_track_coordinate_reference_lat_deg(target_lat_deg),
            )
            if not math.isfinite(track_azimuth_deg):
                track_azimuth_deg = 180.0
            trajectory_propagation_model = "ballistic_zero_lift_3dof"
            crosstrack_source = "assumed_gaussian_regime_table"
            crosstrack_sigma_assumed_m = _as_float(
                deorbit.values.get("assumed_dispersion_crosstrack_sigma_m"),
                300.0,
            )
            default_samples = (
                280
                if control_regime == "host_constrained_natural_decay"
                else 240
                if control_regime == "host_assisted"
                else 180
                if control_regime == "precision_controlled"
                else 200
                if control_regime == "controlled"
                else 220
            )
            n_samples = _positive_int(
                context.run_settings.get("dispersion_samples"),
                default=default_samples,
            )
            n_samples = min(n_samples, 800)
            dispersion_dt_max_s = _as_float(
                context.run_settings.get("dispersion_dt_max_s"),
                2.0,
            )

            nominal = integrate_3dof(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                fpa_deg=base_fpa_deg,
                velocity_ms=base_velocity_ms,
                altitude_km=base_alt_km,
                dt_max_s=dispersion_dt_max_s,
            )
            if nominal.time_series is None:
                return _blocked(
                    result_id=result_id,
                    module_id=self.spec.id,
                    message="nominal entry trajectory time-series is unavailable for dispersion seeding",
                )

            def _downrange_m(ts: Any) -> float:
                if ts is None or len(ts.time_s) < 2:
                    return float("nan")
                re_m = 6_371_000.0
                downrange_m = 0.0
                for i in range(1, len(ts.time_s)):
                    dt = float(ts.time_s[i]) - float(ts.time_s[i - 1])
                    if dt <= 0.0:
                        continue
                    h_avg_m = 0.5 * (float(ts.alt_km[i]) + float(ts.alt_km[i - 1])) * 1000.0
                    v_avg = 0.5 * (float(ts.vel_ms[i]) + float(ts.vel_ms[i - 1]))
                    gamma_avg = math.radians(0.5 * (float(ts.fpa_deg[i]) + float(ts.fpa_deg[i - 1])))
                    downrange_m += v_avg * math.cos(gamma_avg) * (re_m / (re_m + h_avg_m)) * dt
                return downrange_m

            nominal_downrange_m = _downrange_m(nominal.time_series)
            if not math.isfinite(nominal_downrange_m):
                nominal_downrange_m = 0.0

            rng = np.random.default_rng(44)
            crosstrack_rng = np.random.default_rng(45)
            fpa_draws = rng.normal(base_fpa_deg, fpa_sigma_deg, n_samples)
            vel_draws = rng.normal(base_velocity_ms, velocity_sigma_ms, n_samples)
            mass_draws = rng.normal(mass_kg, max(0.01, mass_kg * mass_sigma_pct / 100.0), n_samples)
            cd_draws = rng.normal(cd, max(0.01, cd * cd_sigma_pct / 100.0), n_samples)
            density_corr = 0.65
            density_transition_alt_km = 60.0
            density_perturbation_model = "two_layer_correlated_scale"
            z_common = rng.normal(0.0, 1.0, n_samples)
            z_low = rng.normal(0.0, 1.0, n_samples)
            z_high = rng.normal(0.0, 1.0, n_samples)
            density_low_draws = np.maximum(
                1.0
                + density_sigma
                * (density_corr * z_common + math.sqrt(max(1.0 - density_corr * density_corr, 0.0)) * z_low),
                0.01,
            )
            density_high_draws = np.maximum(
                1.0
                + density_sigma
                * (density_corr * z_common + math.sqrt(max(1.0 - density_corr * density_corr, 0.0)) * z_high),
                0.01,
            )
            crosstrack_draws_m = crosstrack_rng.normal(0.0, crosstrack_sigma_m, n_samples)
            tail_handling_policy = (
                "retain only surface-impact samples with finite downrange; "
                "exclude solver failures and all skip-out/duration-limit/non-impact trajectories from touchdown "
                "ellipse statistics; "
                "reported ellipse is conditional on retained impact samples"
            )

            alongtrack_offsets_m: list[float] = []
            crosstrack_offsets_out_m: list[float] = []
            north_offsets_m: list[float] = []
            east_offsets_m: list[float] = []
            peak_heating_w_m2: list[float] = []
            attempted_sample_count = n_samples
            retained_sample_count = 0
            solver_failed_excluded_count = 0
            skip_out_excluded_count = 0
            skip_out_finite_downrange_excluded_count = 0
            skip_out_nonfinite_downrange_excluded_count = 0
            duration_limit_exceeded_count = 0
            nonfinite_downrange_excluded_count = 0
            nonimpact_excluded_count = 0
            feasible_count = 0
            for i in range(n_samples):
                tr = integrate_3dof(
                    mass_kg=float(max(0.1, mass_draws[i])),
                    diameter_m=diameter_m,
                    cd=float(max(0.05, cd_draws[i])),
                    fpa_deg=float(fpa_draws[i]),
                    velocity_ms=float(max(3000.0, vel_draws[i])),
                    altitude_km=base_alt_km,
                    dt_max_s=dispersion_dt_max_s,
                    density_scale=1.0,
                    density_scale_low_alt=float(density_low_draws[i]),
                    density_scale_high_alt=float(density_high_draws[i]),
                    density_transition_alt_km=density_transition_alt_km,
                )
                ts = tr.time_series
                dr = _downrange_m(ts)
                violation = str(tr.constraint_violated or "")
                is_finite_downrange = math.isfinite(dr)

                if violation == "solver_failed":
                    solver_failed_excluded_count += 1
                    continue
                if violation == "skip_out":
                    skip_out_excluded_count += 1
                    if is_finite_downrange:
                        skip_out_finite_downrange_excluded_count += 1
                    else:
                        skip_out_nonfinite_downrange_excluded_count += 1
                    continue
                if violation == "duration_limit_exceeded":
                    duration_limit_exceeded_count += 1
                    continue
                if not is_finite_downrange:
                    nonfinite_downrange_excluded_count += 1
                    continue
                if not tr.feasible:
                    nonimpact_excluded_count += 1
                    continue

                retained_sample_count += 1
                feasible_count += 1
                along_m = float(dr - nominal_downrange_m)
                cross_m = float(crosstrack_draws_m[i])
                north_m, east_m = rotate_along_cross_to_north_east(
                    alongtrack_m=along_m,
                    crosstrack_m=cross_m,
                    track_azimuth_deg=track_azimuth_deg,
                )
                alongtrack_offsets_m.append(along_m)
                crosstrack_offsets_out_m.append(cross_m)
                north_offsets_m.append(float(north_m))
                east_offsets_m.append(float(east_m))
                if ts is None or len(ts.heating_rate_W_m2) == 0:
                    peak_heating_w_m2.append(0.0)
                else:
                    peak_heating_w_m2.append(float(max(ts.heating_rate_W_m2)))
            excluded_sample_count = (
                solver_failed_excluded_count
                + skip_out_excluded_count
                + duration_limit_exceeded_count
                + nonfinite_downrange_excluded_count
                + nonimpact_excluded_count
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"reentry-dispersion inputs unavailable: {exc}",
            )

        if len(alongtrack_offsets_m) < 20:
            return AnalysisResultRecord(
                id=result_id,
                module_id=self.spec.id,
                status=AnalysisStatus.warning,
                values={
                    "sample_count": len(alongtrack_offsets_m),
                    "feasible_count": feasible_count,
                    "attempted_sample_count": attempted_sample_count,
                    "retained_sample_count": retained_sample_count,
                    "excluded_sample_count": excluded_sample_count,
                    "solver_failed_excluded_count": solver_failed_excluded_count,
                    "skip_out_excluded_count": skip_out_excluded_count,
                    "skip_out_finite_downrange_excluded_count": skip_out_finite_downrange_excluded_count,
                    "skip_out_nonfinite_downrange_excluded_count": skip_out_nonfinite_downrange_excluded_count,
                    "duration_limit_exceeded_count": duration_limit_exceeded_count,
                    "nonfinite_downrange_excluded_count": nonfinite_downrange_excluded_count,
                    "nonimpact_excluded_count": nonimpact_excluded_count,
                    "tail_handling_policy": tail_handling_policy,
                    "alongtrack_offsets_m": alongtrack_offsets_m,
                    "crosstrack_offsets_m": crosstrack_offsets_out_m,
                    "north_offsets_m": north_offsets_m,
                    "east_offsets_m": east_offsets_m,
                    # Compatibility aliases (retire after downstream consumers migrate).
                    "lat_offsets_m": north_offsets_m,
                    "lon_offsets_m": east_offsets_m,
                    "ground_track_azimuth_deg": track_azimuth_deg,
                    "ground_track_coordinate_reference_lat_deg": (
                        _ground_track_coordinate_reference_lat_deg(target_lat_deg)
                    ),
                    "ground_track_reference_kind": (
                        "recovery_target"
                        if target_lat_deg is not None
                        else "untargeted_equatorial_coordinate"
                    ),
                    "trajectory_propagation_model": trajectory_propagation_model,
                    "crosstrack_source": crosstrack_source,
                    "density_perturbation_model": density_perturbation_model,
                    "density_scale_corr_coef": density_corr,
                    "density_transition_alt_km": density_transition_alt_km,
                    "assumed_crosstrack_sigma_m": crosstrack_sigma_assumed_m,
                    "crosstrack_sigma_m": crosstrack_sigma_assumed_m,
                },
                warnings=["insufficient dispersion sample count for stable ellipse estimation"],
                assumptions=list(self.spec.assumptions),
                provenance={
                    "source_function": "analyses.astrodynamics.trajectory.integrate_3dof",
                    "ground_track_reference_lat_deg": target_lat_deg,
                    "ground_track_coordinate_reference_lat_deg": (
                        _ground_track_coordinate_reference_lat_deg(target_lat_deg)
                    ),
                    "ground_track_reference_kind": (
                        "recovery_target"
                        if target_lat_deg is not None
                        else "untargeted_equatorial_coordinate"
                    ),
                },
                dependencies=["mission.deorbit_disposal"],
            )

        alongtrack_np = np.asarray(alongtrack_offsets_m, dtype=float)
        crosstrack_np = np.asarray(crosstrack_offsets_out_m, dtype=float)
        north_np = np.asarray(north_offsets_m, dtype=float)
        east_np = np.asarray(east_offsets_m, dtype=float)

        cov_along_cross = np.cov(np.vstack([alongtrack_np, crosstrack_np]))
        cov_north_east = np.cov(np.vstack([north_np, east_np]))
        sigma_alongtrack_m = float(np.sqrt(max(cov_along_cross[0, 0], 0.0)))
        sigma_crosstrack_m = float(np.sqrt(max(cov_along_cross[1, 1], 0.0)))
        sigma_north_m = float(np.sqrt(max(cov_north_east[0, 0], 0.0)))
        sigma_east_m = float(np.sqrt(max(cov_north_east[1, 1], 0.0)))

        eigenvalues_ne, eigenvectors_ne = np.linalg.eigh(cov_north_east)
        order = np.argsort(eigenvalues_ne)[::-1]
        eigenvalues_ne = eigenvalues_ne[order]
        eigenvectors_ne = eigenvectors_ne[:, order]
        eigenvalues_ac, eigenvectors_ac = np.linalg.eigh(cov_along_cross)
        order_ac = np.argsort(eigenvalues_ac)[::-1]
        eigenvectors_ac = eigenvectors_ac[:, order_ac]
        ellipse_major_sigma_m = float(np.sqrt(max(float(eigenvalues_ne[0]), 0.0)))
        ellipse_minor_sigma_m = float(np.sqrt(max(float(eigenvalues_ne[1]), 0.0)))
        major_axis_north = float(eigenvectors_ne[0, 0])
        major_axis_east = float(eigenvectors_ne[1, 0])
        ellipse_azimuth_deg = (
            math.degrees(math.atan2(major_axis_east, major_axis_north)) + 360.0
        ) % 360.0

        def _axis_source(assumption_fraction: float) -> str:
            if assumption_fraction >= 0.67:
                return "assumed_crosstrack"
            if assumption_fraction <= 0.33:
                return "computed_alongtrack"
            return "mixed_computed_assumed"

        ellipse_major_assumption_fraction = float(eigenvectors_ac[1, 0] ** 2)
        ellipse_minor_assumption_fraction = float(eigenvectors_ac[1, 1] ** 2)
        ellipse_major_sigma_source = _axis_source(ellipse_major_assumption_fraction)
        ellipse_minor_sigma_source = _axis_source(ellipse_minor_assumption_fraction)

        warnings: list[str] = []
        if control_regime in {"controlled", "precision_controlled"}:
            warnings.append(
                "control regime implies guided authority, but dispersion propagation remains ballistic zero-lift with assumed cross-track sigma"
            )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid,
            values={
                "sample_count": len(alongtrack_offsets_m),
                "feasible_count": feasible_count,
                "attempted_sample_count": attempted_sample_count,
                "retained_sample_count": retained_sample_count,
                "excluded_sample_count": excluded_sample_count,
                "solver_failed_excluded_count": solver_failed_excluded_count,
                "skip_out_excluded_count": skip_out_excluded_count,
                "skip_out_finite_downrange_excluded_count": skip_out_finite_downrange_excluded_count,
                "skip_out_nonfinite_downrange_excluded_count": skip_out_nonfinite_downrange_excluded_count,
                "duration_limit_exceeded_count": duration_limit_exceeded_count,
                "nonfinite_downrange_excluded_count": nonfinite_downrange_excluded_count,
                "nonimpact_excluded_count": nonimpact_excluded_count,
                "tail_handling_policy": tail_handling_policy,
                "alongtrack_offsets_m": alongtrack_offsets_m,
                "crosstrack_offsets_m": crosstrack_offsets_out_m,
                "north_offsets_m": north_offsets_m,
                "east_offsets_m": east_offsets_m,
                # Compatibility aliases (retire after downstream consumers migrate).
                "lat_offsets_m": north_offsets_m,
                "lon_offsets_m": east_offsets_m,
                "peak_heating_rate_W_m2": peak_heating_w_m2,
                "sigma_alongtrack_m": sigma_alongtrack_m,
                "sigma_crosstrack_m": sigma_crosstrack_m,
                "sigma_north_m": sigma_north_m,
                "sigma_east_m": sigma_east_m,
                "sigma_lat_m": sigma_north_m,
                "sigma_lon_m": sigma_east_m,
                "ellipse_major_sigma_m": ellipse_major_sigma_m,
                "ellipse_minor_sigma_m": ellipse_minor_sigma_m,
                "ellipse_azimuth_deg": float(ellipse_azimuth_deg),
                "ellipse_major_sigma_source": ellipse_major_sigma_source,
                "ellipse_minor_sigma_source": ellipse_minor_sigma_source,
                "ellipse_major_assumption_fraction": ellipse_major_assumption_fraction,
                "ellipse_minor_assumption_fraction": ellipse_minor_assumption_fraction,
                "ellipse_axis_source_basis": "alongtrack_crosstrack_covariance_eigenvector_crosstrack_fraction",
                "ground_track_azimuth_deg": track_azimuth_deg,
                "ground_track_coordinate_reference_lat_deg": (
                    _ground_track_coordinate_reference_lat_deg(target_lat_deg)
                ),
                "ground_track_reference_kind": (
                    "recovery_target"
                    if target_lat_deg is not None
                    else "untargeted_equatorial_coordinate"
                ),
                "base_fpa_deg": base_fpa_deg,
                "reentry_control_regime": control_regime or None,
                "trajectory_propagation_model": trajectory_propagation_model,
                "crosstrack_source": crosstrack_source,
                "fpa_sigma_deg": fpa_sigma_deg,
                "velocity_sigma_ms": velocity_sigma_ms,
                "mass_sigma_pct": mass_sigma_pct,
                "cd_sigma_pct": cd_sigma_pct,
                "density_scale_sigma": density_sigma,
                "density_perturbation_model": density_perturbation_model,
                "density_scale_corr_coef": density_corr,
                "density_transition_alt_km": density_transition_alt_km,
                "assumed_crosstrack_sigma_m": crosstrack_sigma_assumed_m,
                "crosstrack_sigma_m": crosstrack_sigma_assumed_m,
                "covariance_alongtrack_crosstrack_m2": [
                    [float(cov_along_cross[0, 0]), float(cov_along_cross[0, 1])],
                    [float(cov_along_cross[1, 0]), float(cov_along_cross[1, 1])],
                ],
                "covariance_north_east_m2": [
                    [float(cov_north_east[0, 0]), float(cov_north_east[0, 1])],
                    [float(cov_north_east[1, 0]), float(cov_north_east[1, 1])],
                ],
                "covariance_m2": [
                    [float(cov_north_east[0, 0]), float(cov_north_east[0, 1])],
                    [float(cov_north_east[1, 0]), float(cov_north_east[1, 1])],
                ],
            },
            units={
                "sigma_alongtrack_m": "m",
                "sigma_crosstrack_m": "m",
                "sigma_north_m": "m",
                "sigma_east_m": "m",
                "sigma_lat_m": "m",
                "sigma_lon_m": "m",
                "ellipse_major_sigma_m": "m",
                "ellipse_minor_sigma_m": "m",
                "ellipse_azimuth_deg": "deg",
                "ground_track_azimuth_deg": "deg",
                "base_fpa_deg": "deg",
                "fpa_sigma_deg": "deg",
                "velocity_sigma_ms": "m/s",
                "mass_sigma_pct": "%",
                "cd_sigma_pct": "%",
                "density_scale_sigma": "fraction",
                "density_scale_corr_coef": "fraction",
                "density_transition_alt_km": "km",
                "assumed_crosstrack_sigma_m": "m",
                "crosstrack_sigma_m": "m",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.astrodynamics.trajectory.integrate_3dof",
                "seed_fpa_velocity": 44,
                "seed_crosstrack": 45,
                "dispersion_dt_max_s": dispersion_dt_max_s,
                "reentry_control_regime": control_regime or None,
                "ground_track_reference_lat_deg": target_lat_deg,
                "ground_track_coordinate_reference_lat_deg": (
                    _ground_track_coordinate_reference_lat_deg(target_lat_deg)
                ),
                "ground_track_reference_kind": (
                    "recovery_target"
                    if target_lat_deg is not None
                    else "untargeted_equatorial_coordinate"
                ),
                "ground_track_azimuth_deg": track_azimuth_deg,
                "trajectory_propagation_model": trajectory_propagation_model,
                "crosstrack_source": crosstrack_source,
                "tail_handling_policy": tail_handling_policy,
                "density_perturbation_model": density_perturbation_model,
                "density_scale_corr_coef": density_corr,
                "density_transition_alt_km": density_transition_alt_km,
                "coriolis_model": "omitted_low_fidelity",
                "compatibility_aliases": {
                    "lat_offsets_m": "north_offsets_m",
                    "lon_offsets_m": "east_offsets_m",
                    "sigma_lat_m": "sigma_north_m",
                    "sigma_lon_m": "sigma_east_m",
                },
            },
            dependencies=["mission.deorbit_disposal"],
        )


@dataclass(frozen=True)
class MissionRecoveryTargetingLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="mission.recovery_targeting.low",
        domain=AnalysisDomain.mission,
        discipline="recovery_targeting",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.deorbit_disposal",
            "mission.entry_corridor",
            "safety.reentry_dispersion",
            "mission.recovery_zone",
        ],
        outputs=["mission.recovery_targeting"],
        assumptions=[
            "The selected circular launch orbit drives plane access, orbital period and the de-orbit/EIP ground-track geometry.",
            "The EIP is back-projected from the declared recovery aim point using entry-corridor atmospheric downrange.",
            "Landing containment is measured directly from retained north/east dispersion samples against the declared recovery polygon.",
            "A provider state vector (epoch, RAAN and orbital phase) is required before a UTC ignition opportunity can close.",
        ],
        capabilities={"sampling": True, "local_sensitivity": True, "global_sensitivity": False},
        requires_features={ScenarioFeature.has_recovery},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return (
            ScenarioFeature.has_recovery in context.scenario_features
            and context.mission.recovery_zone is not None
        )

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "mission.recovery_targeting"
        deorbit = context.result_store.get("mission.deorbit_disposal")
        corridor = context.result_store.get("mission.entry_corridor")
        dispersion = context.result_store.get("safety.reentry_dispersion")
        zone = context.mission.recovery_zone
        if deorbit is None or corridor is None or dispersion is None or zone is None:
            missing = [
                item
                for item, available in (
                    ("mission.deorbit_disposal", deorbit),
                    ("mission.entry_corridor", corridor),
                    ("safety.reentry_dispersion", dispersion),
                    ("mission.recovery_zone", zone),
                )
                if available is None
            ]
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"recovery-targeting inputs unavailable: {missing}",
                dependencies=missing,
            )

        try:
            launch = _select_launch_vehicle_context(context)
            orbit_alt_km = _as_float(
                deorbit.values.get("selected_orbit_altitude_km"),
                _as_float(
                    launch.get("selected_launch_nominal_altitude_km"),
                    _shared_orbit_alt_km(context),
                ),
            )
            inclination_deg = _as_float(
                deorbit.values.get("selected_launch_nominal_inclination_deg"),
                _as_float(
                    launch.get("selected_launch_nominal_inclination_deg"),
                    _shared_inclination_deg(context),
                ),
            )
            north_offsets = tuple(
                float(value)
                for value in (
                    dispersion.values.get("north_offsets_m")
                    or dispersion.values.get("lat_offsets_m")
                    or []
                )
            )
            east_offsets = tuple(
                float(value)
                for value in (
                    dispersion.values.get("east_offsets_m")
                    or dispersion.values.get("lon_offsets_m")
                    or []
                )
            )
            boundary = tuple(
                (float(point.lat_deg), float(point.lon_deg))
                for point in zone.boundary
            )
            crosstrack_source = str(
                dispersion.values.get("crosstrack_source") or ""
            )
            trajectory_model = str(
                dispersion.values.get("trajectory_propagation_model") or ""
            )
            guidance_qualified = (
                crosstrack_source not in {"", "assumed_gaussian_regime_table"}
                and "guided" in trajectory_model
            )
            delta_v_margin_ms = _as_optional_float(
                deorbit.values.get("propulsion_delta_v_margin_ms")
            )
            if delta_v_margin_ms is None:
                delta_v_margin_ms = _as_optional_float(
                    deorbit.values.get("host_platform_delta_v_margin_ms")
                )
            result = compute_recovery_targeting(
                orbit_alt_km=orbit_alt_km,
                inclination_deg=inclination_deg,
                recovery_lat_deg=float(zone.centre_lat_deg),
                recovery_lon_deg=float(zone.centre_lon_deg),
                recovery_radius_km=float(zone.max_radius_km),
                recovery_boundary=boundary,
                entry_downrange_km=_as_float(
                    corridor.values.get("entry_downrange_km"), 1050.0
                ),
                coast_duration_min=_as_float(
                    deorbit.values.get("coast_duration_min"), 47.0
                ),
                north_offsets_m=north_offsets,
                east_offsets_m=east_offsets,
                ellipse_major_sigma_m=_as_optional_float(
                    dispersion.values.get("ellipse_major_sigma_m")
                ),
                ellipse_minor_sigma_m=_as_optional_float(
                    dispersion.values.get("ellipse_minor_sigma_m")
                ),
                confidence_sigma=float(zone.confidence_sigma),
                containment_threshold=float(
                    zone.containment_probability_threshold
                ),
                delta_v_margin_ms=delta_v_margin_ms,
                launch_raan_deg=_as_optional_float(
                    launch.get("selected_launch_raan_deg")
                ),
                launch_epoch_utc=(
                    str(launch["selected_launch_epoch_utc"])
                    if launch.get("selected_launch_epoch_utc")
                    else None
                ),
                launch_argument_of_latitude_deg=_as_optional_float(
                    launch.get("selected_launch_argument_of_latitude_deg")
                ),
                recovery_zone_authority_confirmed=(
                    str(zone.maturity) == "authority_confirmed"
                ),
                guidance_dispersion_qualified=guidance_qualified,
            )
        except (AttributeError, TypeError, ValueError, KeyError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"recovery-targeting inputs unavailable: {exc}",
                dependencies=[
                    "mission.deorbit_disposal",
                    "mission.entry_corridor",
                    "safety.reentry_dispersion",
                ],
            )

        warnings: list[str] = []
        if not result.plane_access:
            warnings.append(
                "selected launch-orbit inclination does not geometrically reach the recovery-zone latitude"
            )
        if result.missing_launch_state_fields:
            warnings.append(
                "UTC ignition targeting remains open pending provider state-vector fields: "
                + ", ".join(result.missing_launch_state_fields)
            )
        if str(zone.maturity) != "authority_confirmed":
            warnings.append(
                "Azores maritime polygon is provisional screening evidence pending Portuguese maritime and Santa Maria FIR confirmation"
            )
        if not guidance_qualified:
            warnings.append(
                "landing containment uses ballistic propagation with assumed cross-track dispersion; guidance/descent qualification remains open"
            )
        if result.containment_pass is not True:
            warnings.append(
                "landing-sample containment does not meet the declared recovery-zone probability threshold"
            )
        if result.propulsion_margin_pass is not True:
            warnings.append(
                "positive de-orbit propulsion delta-v margin is not demonstrated"
            )

        status = (
            AnalysisStatus.valid
            if result.targeting_closed
            else AnalysisStatus.failed
            if not result.plane_access
            else AnalysisStatus.warning
        )
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=status,
            values={
                "zone_id": zone.id,
                "zone_label": zone.label,
                "zone_maturity": zone.maturity,
                "zone_authority": zone.authority,
                "zone_source_refs": list(zone.source_refs),
                "zone_boundary": [
                    {"lat_deg": lat_deg, "lon_deg": lon_deg}
                    for lat_deg, lon_deg in boundary
                ],
                "recovery_lat_deg": result.recovery_lat_deg,
                "recovery_lon_deg": result.recovery_lon_deg,
                "zone_radius_km": result.zone_radius_km,
                "coastal_keepout_km": zone.coastal_keepout_km,
                "selected_launch_vehicle": launch.get("selected_launch_vehicle"),
                "selected_launch_provider": launch.get("selected_launch_provider"),
                "selected_orbit_altitude_km": orbit_alt_km,
                "selected_orbit_inclination_deg": inclination_deg,
                "plane_access": result.plane_access,
                "plane_access_margin_deg": result.plane_access_margin_deg,
                "orbit_period_min": result.orbit_period_min,
                "nominal_opportunities_per_day": result.nominal_opportunities_per_day,
                "nominal_opportunity_spacing_hr": result.nominal_opportunity_spacing_hr,
                "launch_state_complete": result.launch_state_complete,
                "missing_launch_state_fields": list(
                    result.missing_launch_state_fields
                ),
                "launch_raan_deg": launch.get("selected_launch_raan_deg"),
                "launch_epoch_utc": launch.get("selected_launch_epoch_utc"),
                "launch_argument_of_latitude_deg": launch.get(
                    "selected_launch_argument_of_latitude_deg"
                ),
                "eip_lat_deg": result.eip_lat_deg,
                "eip_lon_deg": result.eip_lon_deg,
                "burn_lat_deg": result.burn_lat_deg,
                "burn_lon_deg": result.burn_lon_deg,
                "entry_downrange_km": result.entry_downrange_km,
                "containment_probability": result.containment_probability,
                "containment_threshold": result.containment_threshold,
                "containment_pass": result.containment_pass,
                "retained_landing_samples": result.retained_landing_samples,
                "confidence_sigma": result.confidence_sigma,
                "ellipse_major_radius_km": result.ellipse_major_radius_km,
                "ellipse_minor_radius_km": result.ellipse_minor_radius_km,
                "delta_v_margin_ms": result.delta_v_margin_ms,
                "propulsion_margin_pass": result.propulsion_margin_pass,
                "guidance_dispersion_qualified": guidance_qualified,
                "crosstrack_source": crosstrack_source or None,
                "trajectory_propagation_model": trajectory_model or None,
                "targeting_closed": result.targeting_closed,
            },
            units={
                "recovery_lat_deg": "deg",
                "recovery_lon_deg": "deg",
                "zone_radius_km": "km",
                "coastal_keepout_km": "km",
                "selected_orbit_altitude_km": "km",
                "selected_orbit_inclination_deg": "deg",
                "plane_access_margin_deg": "deg",
                "orbit_period_min": "min",
                "nominal_opportunity_spacing_hr": "h",
                "eip_lat_deg": "deg",
                "eip_lon_deg": "deg",
                "burn_lat_deg": "deg",
                "burn_lon_deg": "deg",
                "entry_downrange_km": "km",
                "containment_probability": "probability",
                "containment_threshold": "probability",
                "ellipse_major_radius_km": "km",
                "ellipse_minor_radius_km": "km",
                "delta_v_margin_ms": "m/s",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.astrodynamics.recovery_targeting.compute_recovery_targeting",
                "recovery_zone_source": "MISSION.yaml recovery_zone",
                "launch_vehicle_source": "data/launch_vehicles.yaml + run selection",
                "dispersion_source": "safety.reentry_dispersion",
            },
            dependencies=[
                "mission.deorbit_disposal",
                "mission.entry_corridor",
                "safety.reentry_dispersion",
            ],
        )


@dataclass(frozen=True)
class SafetyExpectedCasualtyLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="safety.expected_casualty_ec.low",
        domain=AnalysisDomain.safety,
        discipline="expected_casualty_ec",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.concept.diameter_m",
            "mission.deorbit_disposal",
        ],
        outputs=["safety.expected_casualty_ec"],
        assumptions=[
            "Uses destructive-entry Monte Carlo casualty model with orbit inclination coupling.",
            "Ec closure is tested against 1e-4 regulatory threshold.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "safety.expected_casualty_ec"
        deorbit = context.result_store.get("mission.deorbit_disposal")
        if deorbit is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="mission.deorbit_disposal is required before expected casualty evaluation",
                dependencies=["mission.deorbit_disposal"],
            )
        try:
            mass_kg = float(context.concept.entry_mass_kg)
            diameter_m = float(context.concept.diameter_m)
            cd = float(context.concept.cd)
            fpa_deg = _shared_eip_fpa_deg(context)
            eip_velocity_ms = _as_float(deorbit.values.get("eip_velocity_ms"), 7800.0)
            inclination_deg = _as_float(
                deorbit.values.get("selected_launch_nominal_inclination_deg"),
                _shared_inclination_deg(context),
            )
            destructive = compute_destructive_entry(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                fpa_deg=fpa_deg,
                velocity_ms=eip_velocity_ms,
                altitude_km=120.0,
                inclination_deg=inclination_deg,
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"expected-casualty inputs unavailable: {exc}",
            )

        ec = float(destructive.expected_casualty_Ec)
        ec_p95 = float(destructive.mc_result.ec_p95) if destructive.mc_result is not None else None
        entry_downrange_km = (
            float(destructive.mc_result.downrange_km)
            if destructive.mc_result is not None and hasattr(destructive.mc_result, "downrange_km")
            else None
        )
        threshold = 1e-4
        closed = ec < threshold
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if closed else AnalysisStatus.warning,
            values={
                "expected_casualty_ec": ec,
                "expected_casualty_ec_p95": ec_p95,
                "threshold": threshold,
                "closed": closed,
                "peak_heating_rate_W_m2": float(destructive.peak_heating_rate_W_m2),
                "surviving_mass_kg": float(destructive.surviving_mass_kg),
                "ground_impact_velocity_ms": float(destructive.ground_impact_velocity_ms),
                "entry_downrange_km": entry_downrange_km,
            },
            units={
                "expected_casualty_ec": "probability",
                "entry_downrange_km": "km",
            },
            warnings=[] if closed else ["expected casualty exceeds regulatory threshold"],
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.astrodynamics.destructive_entry.compute_destructive_entry",
                "entry_downrange_source": "trajectory-integrated via destructive entry time series",
            },
            dependencies=["mission.deorbit_disposal"],
        )


@dataclass(frozen=True)
class SafetyReturnVehicleGuidanceTargetingScreening:
    """Keep controlled-targeting authority distinct from generic ballistic dispersion."""

    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="safety.return_vehicle_guidance_targeting.screening",
        domain=AnalysisDomain.safety,
        discipline="return_vehicle_guidance_targeting",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=["mission.recovery_targeting", "safety.reentry_dispersion", "mission.entry_corridor"],
        outputs=["safety.return_vehicle_guidance_targeting"],
        assumptions=[
            "Generic ballistic dispersion is not guidance-qualified cross-range closure.",
            "The record reports the missing guidance authority rather than inferring it from a landing ellipse.",
        ],
        capabilities={"sampling": True, "local_sensitivity": False, "global_sensitivity": False},
        requires_features={ScenarioFeature.has_recovery, ScenarioFeature.uses_onboard_power},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return (
            ScenarioFeature.has_recovery in context.scenario_features
            and ScenarioFeature.uses_onboard_power in context.scenario_features
            and _uses_onboard_vehicle_capability(context)
        )

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "safety.return_vehicle_guidance_targeting"
        targeting = context.result_store.get("mission.recovery_targeting")
        dispersion = context.result_store.get("safety.reentry_dispersion")
        corridor = context.result_store.get("mission.entry_corridor")
        if targeting is None or dispersion is None or corridor is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="guidance-targeting screening requires recovery targeting, entry corridor, and dispersion evidence",
                dependencies=["mission.recovery_targeting", "safety.reentry_dispersion", "mission.entry_corridor"],
            )
        target_values = targeting.values
        dispersion_values = dispersion.values
        trajectory_model = str(dispersion_values.get("trajectory_propagation_model") or "")
        cross_track_source = str(dispersion_values.get("crosstrack_source") or "")
        guidance_qualified = bool(target_values.get("guidance_dispersion_qualified"))
        warnings = [
            "guidance authority remains open: generic ballistic dispersion is not guidance-qualified cross-range closure"
        ]
        if target_values.get("containment_pass") is not True:
            warnings.append("screening landing containment does not meet the declared recovery-zone threshold")
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if guidance_qualified else AnalysisStatus.warning,
            values={
                "screening_only": True,
                "guidance_authority_open": not guidance_qualified,
                "guidance_dispersion_qualified": guidance_qualified,
                "containment_probability": target_values.get("containment_probability"),
                "containment_threshold": target_values.get("containment_threshold"),
                "plane_access": target_values.get("plane_access"),
                "trajectory_propagation_model": trajectory_model or None,
                "crosstrack_source": cross_track_source or None,
                "boundary": "generic ballistic dispersion is not guidance-qualified cross-range closure",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            dependencies=["mission.recovery_targeting", "safety.reentry_dispersion", "mission.entry_corridor"],
            provenance={"source_records": [targeting.id, dispersion.id, corridor.id]},
        )


@dataclass(frozen=True)
class RegulatorySpectrumPostureScreening:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="regulatory.spectrum_posture.screening",
        domain=AnalysisDomain.regulatory,
        discipline="spectrum_posture",
        fidelity=AnalysisFidelity.screening,
        version="1.0",
        inputs=[
            "data/catalogue/safety_case/<scenario-profile>/spectrum.yaml",
        ],
        outputs=["regulatory.spectrum_posture"],
        assumptions=[
            "Uses mission safety-case spectrum catalogue where available.",
            "Treats unresolved host dependency flags as open posture items.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "regulatory.spectrum_posture"
        catalogue_key = _safety_case_catalogue_key(context)
        relative_path = f"data/catalogue/safety_case/{catalogue_key}/spectrum.yaml"
        try:
            spectrum = context.catalogue.read_yaml(relative_path).data
        except FileNotFoundError:
            return AnalysisResultRecord(
                id=result_id,
                module_id=self.spec.id,
                status=AnalysisStatus.not_applicable,
                values={
                    "safety_case_catalogue": catalogue_key,
                    "status": "not_available",
                },
                warnings=[f"spectrum posture catalogue missing for source {catalogue_key}"],
                assumptions=list(self.spec.assumptions),
                provenance={"spectrum_source": relative_path},
            )
        except (AttributeError, TypeError, ValueError, KeyError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"spectrum-posture inputs unavailable: {exc}",
            )

        host_flags = spectrum.get("host_dependency_flags", [])
        open_flags = [
            flag for flag in host_flags
            if isinstance(flag, dict) and str(flag.get("status", "")).lower() in {"tbd", "open", "provisional"}
        ]
        rf_phases = spectrum.get("rf_phases", [])
        closed = len(open_flags) == 0
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if closed else AnalysisStatus.warning,
            values={
                "safety_case_catalogue": catalogue_key,
                "rf_phase_count": len(rf_phases) if isinstance(rf_phases, list) else 0,
                "open_dependency_count": len(open_flags),
                "closed": closed,
            },
            warnings=[] if closed else ["spectrum posture has unresolved dependency flags"],
            assumptions=list(self.spec.assumptions),
            provenance={"spectrum_source": relative_path},
        )


@dataclass(frozen=True)
class RegulatoryOperatorLicensingPostureLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="regulatory.operator_licensing_posture.low",
        domain=AnalysisDomain.regulatory,
        discipline="operator_licensing_posture",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "data/regulatory/checklist.yaml",
            "data/catalogue/programme/filings_posture.yaml",
        ],
        outputs=["regulatory.operator_licensing_posture"],
        assumptions=[
            "Uses catalogue-backed regulatory checklist and filings posture entries.",
            "Open/partial filings posture is elevated as a warning state.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "regulatory.operator_licensing_posture"
        try:
            architecture = context.architecture
            regulatory = RegulatoryAnalysis().evaluate(architecture)
            filings_catalogue = context.catalogue.read_yaml("data/catalogue/programme/filings_posture.yaml").data
            filings_rows = filings_catalogue.get("filings_posture", [])
            filings_id = _ARCH_TO_FILINGS_ID.get(architecture, architecture)
            filings_row = next(
                (
                    row for row in filings_rows
                    if isinstance(row, dict) and str(row.get("id")) == filings_id
                ),
                {},
            )
            filings_status = str(filings_row.get("status", "open"))
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"operator/licensing inputs unavailable: {exc}",
            )

        unresolved = (
            regulatory.operator_licence_lead_weeks is None and regulatory.operator_licence_required
        ) or filings_status.lower() in {"open", "partial"}
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.warning if unresolved else AnalysisStatus.valid,
            values={
                "operator_licence_required": bool(regulatory.operator_licence_required),
                "operator_licence_lead_weeks": regulatory.operator_licence_lead_weeks,
                "ofcom_filing_required": bool(regulatory.ofcom_filing_required),
                "ofcom_lead_weeks": regulatory.ofcom_lead_weeks,
                "caa_reentry_approval_required": bool(regulatory.caa_reentry_approval_required),
                "caa_lead_weeks": regulatory.caa_lead_weeks,
                "regulatory_critical_path_weeks": regulatory.regulatory_critical_path_weeks,
                "filings_posture_status": filings_status,
                "closed": not unresolved,
            },
            units={
                "operator_licence_lead_weeks": "weeks",
                "ofcom_lead_weeks": "weeks",
                "caa_lead_weeks": "weeks",
                "regulatory_critical_path_weeks": "weeks",
            },
            warnings=[] if not unresolved else ["operator/licensing posture has open or unresolved filing path"],
            assumptions=list(self.spec.assumptions),
            provenance={
                "checklist_source": "data/regulatory/checklist.yaml",
                "filings_posture_source": "data/catalogue/programme/filings_posture.yaml",
            },
        )


@dataclass(frozen=True)
class ProgrammeCostTopDownLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="programme.cost_topdown.low",
        domain=AnalysisDomain.programme,
        discipline="cost_topdown",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.programme.team_size",
            "mission.programme.schedule_months",
            "mission.programme.blended_rate_GBP",
            "mission.programme.launch_cost_GBP",
            "mission.cubesat_platforms",
            "mission.spacecraft_bus_options",
            "scenario.integrated_return_vehicle.reuse_screening",
        ],
        outputs=["programme.cost_topdown"],
        assumptions=[
            "Uses parametric top-down cost model with fixed programme margin.",
            "Selected platform integration and selected TPS operating strategy are explicit programme inputs when applicable.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        programme = context.mission.programme
        return all(
            value is not None
            for value in [
                programme.team_size,
                programme.schedule_months,
                programme.blended_rate_GBP,
                programme.launch_cost_GBP,
            ]
        )

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "programme.cost_topdown"
        programme = context.mission.programme
        if not self.applies_to(context):
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="programme cost inputs are incomplete",
            )
        try:
            result = parametric_cost(
                team_size=float(programme.team_size),
                schedule_months=float(programme.schedule_months),
                blended_rate_GBP=float(programme.blended_rate_GBP),
                launch_cost_GBP=float(programme.launch_cost_GBP),
            )
            selected_platform, selected_platform_key = _select_platform_candidate(context)
            platform_integration_cost_gbp = (
                _platform_integration_cost_gbp(selected_platform)
                if _uses_selected_platform(context)
                else None
            )
            reuse_screening = context.result_store.get(
                "scenario.integrated_return_vehicle.reuse_screening"
            )
            reuse_values = reuse_screening.values if reuse_screening is not None else {}
            tps_operations_cost_gbp = _as_optional_float(
                reuse_values.get("amortized_tps_cost_per_flight_gbp")
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"programme-cost inputs unavailable: {exc}",
            )

        direct_trade_cost_gbp = float(platform_integration_cost_gbp or 0.0) + float(
            tps_operations_cost_gbp or 0.0
        )
        programme_margin_increment_gbp = direct_trade_cost_gbp * 0.20
        programme_margin_gbp = float(result.programme_margin_GBP) + programme_margin_increment_gbp
        total_gbp = float(result.total_GBP) + direct_trade_cost_gbp + programme_margin_increment_gbp
        threshold_gbp = float(programme.funding_envelope_GBP or 2_000_000.0)
        closed = total_gbp <= threshold_gbp
        warnings = [] if closed else ["programme cost exceeds configured funding envelope"]
        if _uses_selected_platform(context) and platform_integration_cost_gbp is None:
            warnings.append("selected platform integration cost is unsourced; programme cost remains OPEN")
        if reuse_screening is not None:
            warnings.extend(list(reuse_screening.warnings or []))
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if closed else AnalysisStatus.warning,
            values={
                "team_burn_GBP": float(result.team_burn_GBP),
                "launch_cost_GBP": float(result.launch_cost_GBP),
                "test_cost_GBP": float(result.test_cost_GBP),
                "programme_margin_GBP": programme_margin_gbp,
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "selected_platform_integration_cost_GBP": platform_integration_cost_gbp,
                "tps_operations_cost_per_flight_GBP": tps_operations_cost_gbp,
                "total_GBP": total_gbp,
                "funding_envelope_GBP": threshold_gbp,
                "closed": closed,
            },
            units={
                "team_burn_GBP": "GBP",
                "launch_cost_GBP": "GBP",
                "test_cost_GBP": "GBP",
                "programme_margin_GBP": "GBP",
                "selected_platform_integration_cost_GBP": "GBP",
                "tps_operations_cost_per_flight_GBP": "GBP",
                "total_GBP": "GBP",
                "funding_envelope_GBP": "GBP",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.cost.cost.parametric_cost",
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "selected_platform_integration_cost_source": "selected_platform.integration_cost_gbp",
                "reuse_screening_result_id": reuse_screening.id if reuse_screening else None,
            },
        )


@dataclass(frozen=True)
class ProgrammeScheduleCriticalPathLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="programme.schedule_critical_path.low",
        domain=AnalysisDomain.programme,
        discipline="schedule_critical_path",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "data/launch_integration/burden.yaml",
            "mission.cubesat_platforms",
            "mission.spacecraft_bus_options",
            "scenario.integrated_return_vehicle.reuse_screening",
        ],
        outputs=["programme.schedule_critical_path"],
        assumptions=[
            "Uses launch integration burden catalogue as schedule critical path source.",
            "Selected platform integration and TPS refurbishment are explicit additive operational planning inputs.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "programme.schedule_critical_path"
        try:
            schedule = LaunchIntegrationAnalysis().evaluate(context.architecture)
            critical_path_weeks = schedule.schedule_critical_path_weeks
            selected_platform, selected_platform_key = _select_platform_candidate(context)
            platform_integration_weeks = (
                _as_optional_float(getattr(selected_platform, "integration_schedule_weeks", None))
                if _uses_selected_platform(context)
                else None
            )
            reuse_screening = context.result_store.get(
                "scenario.integrated_return_vehicle.reuse_screening"
            )
            reuse_values = reuse_screening.values if reuse_screening is not None else {}
            refurbishment_weeks = (
                _as_optional_float(reuse_values.get("refurbishment_calendar_days")) / 7.0
                if _as_optional_float(reuse_values.get("refurbishment_calendar_days")) is not None
                else None
            )
        except (AttributeError, TypeError, ValueError, KeyError, FileNotFoundError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"schedule critical-path inputs unavailable: {exc}",
            )

        if critical_path_weeks is None:
            return AnalysisResultRecord(
                id=result_id,
                module_id=self.spec.id,
                status=AnalysisStatus.warning,
                values={"critical_path_weeks": None, "closed": False},
                warnings=["schedule critical path is unresolved in launch integration catalogue"],
                assumptions=list(self.spec.assumptions),
                provenance={
                    "source_function": "analyses.launch_integration.burden.LaunchIntegrationAnalysis.evaluate",
                },
            )
        selected_platform_weeks = float(platform_integration_weeks or 0.0)
        tps_refurbishment_weeks = float(refurbishment_weeks or 0.0)
        adjusted_critical_path_weeks = float(critical_path_weeks) + selected_platform_weeks + tps_refurbishment_weeks
        closed = adjusted_critical_path_weeks <= 52.0
        warnings = [] if closed else ["schedule critical path exceeds 52-week planning threshold"]
        if _uses_selected_platform(context) and platform_integration_weeks is None:
            warnings.append("selected platform integration schedule is unsourced; programme schedule remains OPEN")
        if reuse_screening is not None:
            warnings.extend(list(reuse_screening.warnings or []))
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if closed else AnalysisStatus.warning,
            values={
                "critical_path_weeks": adjusted_critical_path_weeks,
                "launch_integration_critical_path_weeks": float(critical_path_weeks),
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "selected_platform_integration_weeks": platform_integration_weeks,
                "tps_refurbishment_weeks": refurbishment_weeks,
                "nre_cost_gbp": float(schedule.nre_cost_gbp),
                "closed": closed,
            },
            units={
                "critical_path_weeks": "weeks",
                "launch_integration_critical_path_weeks": "weeks",
                "selected_platform_integration_weeks": "weeks",
                "tps_refurbishment_weeks": "weeks",
                "nre_cost_gbp": "GBP",
            },
            warnings=warnings,
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.launch_integration.burden.LaunchIntegrationAnalysis.evaluate",
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "reuse_screening_result_id": reuse_screening.id if reuse_screening else None,
            },
        )


@dataclass(frozen=True)
class ProgrammeRiskGateReadinessScreening:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="programme.risk_gate_readiness.screening",
        domain=AnalysisDomain.programme,
        discipline="risk_gate_readiness",
        fidelity=AnalysisFidelity.screening,
        version="1.0",
        inputs=[
            "mission.risks",
        ],
        outputs=["programme.risk_gate_readiness"],
        assumptions=[
            "Uses 5x5 probability-impact risk scoring for open risks.",
            "Flags gate readiness warnings when high-severity open risks remain.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return context.mission.risks is not None

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "programme.risk_gate_readiness"
        risks = context.mission.risks or []
        if not risks:
            return AnalysisResultRecord(
                id=result_id,
                module_id=self.spec.id,
                status=AnalysisStatus.not_run,
                values={"open_risk_count": 0, "high_severity_open_count": 0, "closed": None},
                warnings=["mission model has no populated risk register entries"],
                assumptions=list(self.spec.assumptions),
            )
        scored_open: list[dict[str, Any]] = []
        high_open = 0
        for risk in risks:
            if str(risk.mitigation_status).lower() == "closed":
                continue
            score = risk_score(int(risk.probability), int(risk.impact))
            scored_open.append(
                {
                    "id": risk.id,
                    "score": score.score,
                    "colour": score.colour,
                    "action_level": score.action_level,
                }
            )
            if score.colour in {"red", "orange"}:
                high_open += 1
        closed = high_open == 0 and len(scored_open) <= 3
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if closed else AnalysisStatus.warning,
            values={
                "open_risk_count": len(scored_open),
                "high_severity_open_count": high_open,
                "top_open_risks": scored_open[:5],
                "closed": closed,
            },
            warnings=[] if closed else ["high-severity or excess open risks remain before gate readiness"],
            assumptions=list(self.spec.assumptions),
            provenance={
                "source_function": "analyses.requirements_risk.risk.risk_score",
            },
        )


def domain_modules() -> list[AnalysisModule]:
    return [
        MissionVisibilityContactWindowsLow(),
        MissionEntryTrajectoryLow(),
        MissionEntryCorridorLow(),
        MissionEntryTPSLow(),
        MissionDeorbitDisposalLow(),
        SystemPowerBudgetLow(),
        SystemMassBudgetLow(),
        SystemReturnVehicleMassFractionLow(),
        SystemPointingBudgetLow(),
        SystemPayloadThermalControlLow(),
        SystemReturnVehicleSubsystemSurvivabilityScreening(),
        SystemScienceReturnLow(),
        SafetyReentryDispersionLow(),
        MissionRecoveryTargetingLow(),
        SafetyReturnVehicleGuidanceTargetingScreening(),
        RegulatorySpectrumPostureScreening(),
        RegulatoryOperatorLicensingPostureLow(),
        SafetyExpectedCasualtyLow(),
        ProgrammeCostTopDownLow(),
        ProgrammeScheduleCriticalPathLow(),
        ProgrammeRiskGateReadinessScreening(),
    ]
