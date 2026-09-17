"""System-board projections: PBS rows, thermal closure, conductance sensitivity, trace rows."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ASSERTED_PROFILE,
    thermal_fidelity_metadata,
)
from analyses.thermal_orbital import (
    HostBoundaryProvider,
    standard_case_catalogue,
)
from process.biology.envelopes import (
    MISSION_ENVELOPE_SENTINEL,
    resolve_effective_envelope,
)
from process.platform.api._constants import (
    _THERMAL_FIDELITY_METHODS,
)
from process.platform.api._entry import (
    _uq_margin_factor,
)
from process.platform.api._support import (
    _as_nonempty_str,
    _find_mission_entry,
    _k_to_c,
    _load_coupling_params_cached,
    _load_json,
    _load_node_params_cached,
    _load_yaml,
    _resolve_concept_from_mission,
    _scenario_features_from_inputs,
    _selection_cache_dimensions,
    _sensitivity_cache_get,
    _sensitivity_cache_key,
    _sensitivity_cache_put,
    _to_bool,
    _to_float,
)
from process.platform.api._thermal_interface import (
    _build_free_surface_flux_sensitivity,
    _build_host_boundary_optics_from_inputs,
    _build_kit_verdict,
    _build_power_mode_rows,
    _build_thermal_interface_rows,
)
from process.platform.api.models import (
    ConductanceVariantRow,
    SystemPBSRow,
    SystemPhysicalEvidenceResponse,
    SystemTraceRow,
    ThermalClosureEvidence,
    ThermalModeRow,
)
from process.platform.modules.domain_modules import (
    _compute_conductance_sensitivity,
)
from process.platform.result_store import ResultStore
from schema.analysis_contracts import AnalysisResultRecord
from schema.scenario_model import ScenarioFeature


def _build_conductance_sensitivity_payload_from_inputs(
    *,
    selected_architecture: str,
    sweep_inputs: dict[str, Any],
) -> dict[str, Any] | None:
    features = _scenario_features_from_inputs(sweep_inputs.get("scenario_features"))
    if ScenarioFeature.uses_host_regulated_thermal not in features:
        return None
    optics = _build_host_boundary_optics_from_inputs(sweep_inputs.get("host_boundary_optics"))
    if optics is None:
        return None
    node_catalogue_path = str(
        sweep_inputs.get("node_catalogue_path") or "data/catalogue/thermal/node_params_m1.yaml"
    )
    coupling_catalogue_path = str(
        sweep_inputs.get("coupling_catalogue_path") or "data/catalogue/thermal/coupling_params_m1.yaml"
    )
    heater_pair_raw = sweep_inputs.get("heater_max_w_per_element")
    if not isinstance(heater_pair_raw, (list, tuple)) or len(heater_pair_raw) != 2:
        return None
    try:
        heater_pair = (float(heater_pair_raw[0]), float(heater_pair_raw[1]))
        provider = HostBoundaryProvider(
            str(
                sweep_inputs.get("thermal_fidelity_method") or THERMAL_FIDELITY_ASSERTED_PROFILE
            ),
            optics=optics,
            beta_override_deg=_to_float(sweep_inputs.get("beta_override_deg")),
            features=features,
            host_interface_min_K=_to_float(sweep_inputs.get("host_interface_min_k")),
            host_interface_max_K=_to_float(sweep_inputs.get("host_interface_max_k")),
        )
        nominal_hot = _to_float(sweep_inputs.get("nominal_hot_margin_k"))
        nominal_cold = _to_float(sweep_inputs.get("nominal_cold_margin_k"))
        if nominal_hot is None or nominal_cold is None:
            return None
        nominal_margin = SimpleNamespace(
            thermal_margin_hot_K=float(nominal_hot),
            thermal_margin_cold_K=float(nominal_cold),
        )
        return _compute_conductance_sensitivity(
            architecture=selected_architecture,
            features=features,
            node_params=_load_node_params_cached(node_catalogue_path),
            coupling_params=_load_coupling_params_cached(coupling_catalogue_path),
            biology_hot_limit_k=float(sweep_inputs.get("biology_hot_limit_k")),
            biology_cold_limit_k=float(sweep_inputs.get("biology_cold_limit_k")),
            biology_limits_source=str(sweep_inputs.get("biology_limits_source") or ""),
            heater_setpoint_k=float(sweep_inputs.get("heater_setpoint_k")),
            heater_max_w_per_element=heater_pair,
            thermal_fidelity_method=str(
                sweep_inputs.get("thermal_fidelity_method") or THERMAL_FIDELITY_ASSERTED_PROFILE
            ),
            orbit_altitude_km=float(sweep_inputs.get("orbit_altitude_km")),
            inclination_deg=float(sweep_inputs.get("inclination_deg")),
            beta_override_deg=_to_float(sweep_inputs.get("beta_override_deg")),
            host_boundary_provider=provider,
            nominal_margin=nominal_margin,
            cases=tuple(standard_case_catalogue().values()),
        )
    except (TypeError, ValueError, FileNotFoundError, KeyError):
        return None


def _build_system_physical_evidence(
    store: ResultStore,
    mission: dict[str, Any],
    trade_study: dict[str, Any],
    requested_concept: str | None,
    uq_mode: str,
    outputs_dir: Path,
) -> SystemPhysicalEvidenceResponse:
    run_metadata = store.run_metadata or {}
    selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
    selected_concept = _resolve_concept_from_mission(
        mission=mission,
        selected_architecture=selected_architecture,
        selected_concept=str(run_metadata.get("selected_concept") or ""),
        requested_concept=requested_concept,
    )
    records = {record.id: record for record in store.records}
    selected_mission = _find_mission_entry(mission, selected_architecture, selected_concept) or {}
    selected_requirement_envelope = _as_nonempty_str(
        run_metadata.get("selected_requirement_envelope")
    )
    vehicle = selected_mission.get("vehicle")
    payload = vehicle.get("payload") if isinstance(vehicle, dict) else {}
    resolved_envelope = resolve_effective_envelope(
        payload,
        (
            selected_requirement_envelope
            if selected_requirement_envelope not in {None, MISSION_ENVELOPE_SENTINEL}
            else None
        ),
    )

    mass_budget = records.get("system.mass_budget")
    return_vehicle_mass_fraction = records.get("system.return_vehicle_mass_fraction")
    return_vehicle_subsystem_survivability = records.get(
        "system.return_vehicle_subsystem_survivability"
    )
    power_budget = records.get("system.power_budget")
    comms_margin = records.get("system.comms_link_margin")
    science_return_result = records.get("system.science_return")
    payload_thermal_control = records.get("system.payload_thermal_control")
    payload_thermal_values = payload_thermal_control.values if payload_thermal_control is not None else {}
    thermal_fidelity_method = (
        _as_nonempty_str(payload_thermal_values.get("thermal_fidelity_method"))
        or _as_nonempty_str(run_metadata.get("selected_thermal_fidelity"))
        or THERMAL_FIDELITY_ASSERTED_PROFILE
    )
    thermal_fidelity_rung = _as_nonempty_str(payload_thermal_values.get("thermal_fidelity_rung")) or str(
        thermal_fidelity_metadata(thermal_fidelity_method).fidelity_rung
    )
    available_thermal_fidelities = [
        item
        for item in payload_thermal_values.get("thermal_fidelity_available", [])
        if isinstance(item, str) and item.strip()
    ]
    if not available_thermal_fidelities:
        available_thermal_fidelities = [
            str(item)
            for item in (
                run_metadata.get("available_thermal_fidelities")
                if isinstance(run_metadata.get("available_thermal_fidelities"), list)
                else _THERMAL_FIDELITY_METHODS
            )
            if isinstance(item, str) and item.strip()
        ]
    thermal_physics_claims = [
        item
        for item in payload_thermal_values.get("thermal_fidelity_physics_claims", [])
        if isinstance(item, str) and item.strip()
    ]
    thermal_limitations = [
        item
        for item in payload_thermal_values.get("thermal_fidelity_limitations", [])
        if isinstance(item, str) and item.strip()
    ]
    if not thermal_physics_claims or not thermal_limitations:
        thermal_meta = thermal_fidelity_metadata(thermal_fidelity_method)
        if not thermal_physics_claims:
            thermal_physics_claims = list(thermal_meta.physics_claims)
        if not thermal_limitations:
            thermal_limitations = list(thermal_meta.limitations)
    deorbit = records.get("mission.deorbit_disposal")
    _ = trade_study
    thermal_modes = _build_thermal_modes(
        payload_thermal_control=payload_thermal_control,
        selected_architecture=selected_architecture,
        uq_mode=uq_mode,
    )
    power_modes = _build_power_mode_rows(power_budget)
    kit_verdict = _build_kit_verdict(power_budget)
    pbs_rows = _build_system_pbs_rows(
        mission_entry=selected_mission,
        mass_budget=mass_budget,
        power_budget=power_budget,
        deorbit_disposal=deorbit,
    )
    trace_rows = _build_system_trace_rows(
        outputs_dir=outputs_dir,
        thermal_control=payload_thermal_control,
        power_budget=power_budget,
        comms_margin=comms_margin,
        science_return=science_return_result,
        deorbit=deorbit,
    )
    thermal_closure = _build_thermal_closure_evidence(
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        selected_requirement_envelope=selected_requirement_envelope,
        thermal_values=payload_thermal_values,
        thermal_fidelity_method=thermal_fidelity_method,
        thermal_fidelity_rung=thermal_fidelity_rung,
        thermal_physics_claims=thermal_physics_claims,
        thermal_limitations=thermal_limitations,
    )

    open_actions: list[str] = []
    for record in (
        mass_budget,
        power_budget,
        comms_margin,
        science_return_result,
        payload_thermal_control,
        return_vehicle_mass_fraction,
        return_vehicle_subsystem_survivability,
        deorbit,
    ):
        if record is None:
            continue
        for warning in record.warnings:
            open_actions.append(warning)
    if payload_thermal_control is None and len(thermal_modes) == 0:
        open_actions.append(
            "Thermal mode profile catalogue missing; payload thermal closure remains open."
        )
    if power_budget is not None and len(power_modes) == 0:
        open_actions.append(
            "Mode-based power ledger is unavailable in the active power record; heater-coupled power closure remains open."
        )
    if any(row.procurement_state in {"open", "blocked"} for row in pbs_rows):
        open_actions.append(
            "At least one PBS item has open procurement/cost basis and needs closure evidence."
        )

    return SystemPhysicalEvidenceResponse(
        uq_mode=uq_mode,
        uq_margin_factor=_uq_margin_factor(uq_mode),
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        envelope_display_name=resolved_envelope.display_name,
        envelope_provenance=resolved_envelope.provenance.value,
        thermal_fidelity_method=thermal_fidelity_method,
        thermal_fidelity_rung=thermal_fidelity_rung,
        available_thermal_fidelities=available_thermal_fidelities,
        thermal_physics_claims=thermal_physics_claims,
        thermal_limitations=thermal_limitations,
        mass_budget=mass_budget,
        power_budget=power_budget,
        pointing_budget=records.get("system.pointing_budget"),
        comms_link_margin=comms_margin,
        science_return_result=science_return_result,
        deorbit_disposal=deorbit,
        payload_thermal_control=payload_thermal_control,
        return_vehicle_mass_fraction=return_vehicle_mass_fraction,
        return_vehicle_subsystem_survivability=return_vehicle_subsystem_survivability,
        thermal_closure=thermal_closure,
        pbs_rows=pbs_rows,
        thermal_modes=thermal_modes,
        power_modes=power_modes,
        kit_verdict=kit_verdict,
        trace_rows=trace_rows,
        open_actions=open_actions,
    )


def _resolve_primary_provider_kind(values: dict[str, Any]) -> str | None:
    provider_kinds = values.get("provider_kinds")
    if isinstance(provider_kinds, list):
        normalized = [
            str(item).strip()
            for item in provider_kinds
            if isinstance(item, str) and str(item).strip()
        ]
        if "host_regulated" in normalized:
            return "host_regulated"
        if "free_surface_flux" in normalized:
            return "free_surface_flux"
        if normalized:
            return normalized[0]
    return None


def _conductance_sensitivity_rows_from_raw(raw: Any) -> list[ConductanceVariantRow]:
    if not isinstance(raw, dict):
        return []
    raw_rows = raw.get("rows")
    if not isinstance(raw_rows, list):
        return []
    rows: list[ConductanceVariantRow] = []
    for entry in raw_rows:
        if not isinstance(entry, dict):
            continue
        variant = _as_nonempty_str(entry.get("variant"))
        if variant not in {"low", "nominal", "high"}:
            continue
        binds = _as_nonempty_str(entry.get("binds"))
        rows.append(
            ConductanceVariantRow(
                variant=variant,
                cold_margin_k=_to_float(entry.get("cold_margin_K")),
                hot_margin_k=_to_float(entry.get("hot_margin_K")),
                binds=binds if binds in {"hot", "cold"} else None,
                note=_as_nonempty_str(entry.get("note")),
            )
        )
    return rows


def _build_conductance_sensitivity(
    *,
    values: dict[str, Any],
    selected_architecture: str,
    selected_concept: str,
    selected_requirement_envelope: str | None,
    thermal_fidelity_method: str | None,
) -> list[ConductanceVariantRow]:
    raw = values.get("conductance_sensitivity")
    if isinstance(raw, dict):
        return _conductance_sensitivity_rows_from_raw(raw)
    sweep_inputs = values.get("conductance_sweep_inputs")
    if not isinstance(sweep_inputs, dict):
        return []
    selection = _selection_cache_dimensions(
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        selected_requirement_envelope=selected_requirement_envelope,
        thermal_fidelity_method=thermal_fidelity_method,
    )
    cache_key = _sensitivity_cache_key(
        kind="conductance",
        selection=selection,
        sweep_inputs=sweep_inputs,
    )
    cache_entry = _sensitivity_cache_get(cache_key)
    if cache_entry is not None:
        return _conductance_sensitivity_rows_from_raw(cache_entry.get("payload"))
    payload = _build_conductance_sensitivity_payload_from_inputs(
        selected_architecture=selected_architecture,
        sweep_inputs=sweep_inputs,
    )
    if not isinstance(payload, dict):
        return []
    _sensitivity_cache_put(cache_key, payload)
    return _conductance_sensitivity_rows_from_raw(payload)




def _build_thermal_closure_evidence(
    *,
    selected_architecture: str,
    selected_concept: str,
    selected_requirement_envelope: str | None,
    thermal_values: dict[str, Any],
    thermal_fidelity_method: str | None,
    thermal_fidelity_rung: str | None,
    thermal_physics_claims: list[str],
    thermal_limitations: list[str],
) -> ThermalClosureEvidence | None:
    if not isinstance(thermal_values, dict) or not thermal_values:
        return None

    hot_margin_k = _thermal_margin_from_values(thermal_values, side="hot")
    cold_margin_k = _thermal_margin_from_values(thermal_values, side="cold")
    summary_margin_k = None
    if hot_margin_k is not None and cold_margin_k is not None:
        summary_margin_k = min(hot_margin_k, cold_margin_k)
    binding_side = None
    if hot_margin_k is not None and cold_margin_k is not None:
        binding_side = "hot" if hot_margin_k <= cold_margin_k else "cold"

    provider_kind = _resolve_primary_provider_kind(thermal_values)
    radiator_sensitivity = _build_free_surface_flux_sensitivity(
        values=thermal_values,
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        selected_requirement_envelope=selected_requirement_envelope,
        thermal_fidelity_method=thermal_fidelity_method,
    )
    conductance_rows = _build_conductance_sensitivity(
        values=thermal_values,
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        selected_requirement_envelope=selected_requirement_envelope,
        thermal_fidelity_method=thermal_fidelity_method,
    )
    if provider_kind == "free_surface_flux" and radiator_sensitivity is not None:
        sensitivity_kind = "radiator"
    elif len(conductance_rows) > 0:
        sensitivity_kind = "conductance"
    else:
        sensitivity_kind = None

    host_authority_state = _as_nonempty_str(thermal_values.get("host_authority_state"))
    catalogue_maturity = (
        "sourced"
        if host_authority_state == "sourced"
        else "open"
        if host_authority_state == "open"
        else "modeled"
        if host_authority_state == "modeled"
        else "unspecified"
    )
    if summary_margin_k is None:
        binding_response = "Two-sided thermal margin is unresolved."
    elif summary_margin_k >= 0.0:
        binding_response = "Two-sided thermal closure is currently closed at this fidelity."
    elif binding_side == "hot":
        binding_response = (
            f"Hot-side is binding ({hot_margin_k:.2f} K); increase rejection authority before closure."
        )
    else:
        binding_response = (
            f"Cold-side is binding ({cold_margin_k:.2f} K); increase survival hold authority before closure."
        )

    interface_rows = _build_thermal_interface_rows(
        values=thermal_values,
        provider_kind=provider_kind,
        hot_margin_k=hot_margin_k,
        cold_margin_k=cold_margin_k,
    )
    return ThermalClosureEvidence(
        fidelity_method=thermal_fidelity_method,
        fidelity_rung=thermal_fidelity_rung,
        provider_kind=provider_kind,
        catalogue_maturity=catalogue_maturity,
        stiffness_ratio=_to_float(thermal_values.get("stiffness_ratio")),
        force_radau_used=_to_bool(thermal_values.get("force_radau_used")),
        physics_claims=list(thermal_physics_claims),
        limitations=list(thermal_limitations),
        hot_margin_k=hot_margin_k,
        hot_case_id=_as_nonempty_str(
            thermal_values.get("science_worst_case_hot_id")
            or thermal_values.get("worst_case_hot_id")
        ),
        cold_margin_k=cold_margin_k,
        cold_case_id=_as_nonempty_str(
            thermal_values.get("science_worst_case_cold_id")
            or thermal_values.get("worst_case_cold_id")
        ),
        summary_margin_k=summary_margin_k,
        band_status=_as_nonempty_str(thermal_values.get("band_status")),
        binding_side=binding_side,
        binding_response=binding_response,
        sensitivity_kind=sensitivity_kind,
        conductance_sensitivity=conductance_rows,
        radiator_sensitivity=radiator_sensitivity,
        interface_demand=interface_rows,
    )


def _thermal_margin_from_values(
    values: dict[str, Any],
    *,
    side: str,
) -> float | None:
    if side == "hot":
        return _to_float(values.get("science_margin_hot_K", values.get("thermal_margin_hot_K")))
    return _to_float(values.get("science_margin_cold_K", values.get("thermal_margin_cold_K")))


def _build_thermal_modes(
    *,
    payload_thermal_control: AnalysisResultRecord | None,
    selected_architecture: str,
    uq_mode: str,
) -> list[ThermalModeRow]:
    rows: list[ThermalModeRow] = []
    if payload_thermal_control is not None:
        values = payload_thermal_control.values
        hot_limit_k = _to_float(values.get("biology_hot_limit_K"))
        cold_limit_k = _to_float(values.get("biology_cold_limit_K"))
        hot_margin_k = _to_float(values.get("thermal_margin_hot_K"))
        cold_margin_k = _to_float(values.get("thermal_margin_cold_K"))
        reliability_note = (
            f"band={values.get('band_status')} | stiffness={_to_float(values.get('stiffness_ratio')):.2f}"
            if _to_float(values.get("stiffness_ratio")) is not None
            else f"band={values.get('band_status')}"
        )
        rows.append(
            ThermalModeRow(
                mode_id="payload_thermal_solver",
                short="Payload thermal closure",
                power_peak_w=None,
                power_mean_w=None,
                thermal_min_c=_k_to_c(cold_limit_k),
                thermal_max_c=_k_to_c(hot_limit_k),
                status=payload_thermal_control.status.value,
                notes=(
                    f"hot margin={hot_margin_k:.2f} K, cold margin={cold_margin_k:.2f} K, {reliability_note}"
                    if hot_margin_k is not None and cold_margin_k is not None
                    else reliability_note
                ),
            )
        )
    rows.extend(
        _apply_uq_thermal_modes(
            _load_thermal_modes(selected_architecture),
            uq_mode,
        )
    )
    return rows


def _load_thermal_modes(selected_architecture: str) -> list[ThermalModeRow]:
    architecture_to_path = {
        "hosted_cubelab_iod": Path("data/catalogue/system/M1/mode_profiles.yaml"),
    }
    path = architecture_to_path.get(selected_architecture)
    if path is None or not path.exists():
        return []
    try:
        payload = yaml.safe_load(path.read_text())
    except yaml.YAMLError:
        return []
    if not isinstance(payload, dict):
        return []
    profiles = payload.get("profiles")
    if not isinstance(profiles, list):
        return []

    rows: list[ThermalModeRow] = []
    for item in profiles:
        if not isinstance(item, dict):
            continue
        rows.append(
            ThermalModeRow(
                mode_id=str(item.get("mode_id") or "unknown"),
                short=str(item.get("short") or "n/a"),
                power_peak_w=_to_float(item.get("power_peak_W")),
                power_mean_w=_to_float(item.get("power_mean_W")),
                thermal_min_c=_to_float(item.get("thermal_min_C")),
                thermal_max_c=_to_float(item.get("thermal_max_C")),
                status=str(item.get("status") or "open"),
                notes=str(item.get("notes") or ""),
            )
        )
    return rows


def _apply_uq_thermal_modes(
    rows: list[ThermalModeRow],
    uq_mode: str,
) -> list[ThermalModeRow]:
    if not rows:
        return rows
    factor = _uq_margin_factor(uq_mode)
    penalty = (factor - 1.0) * 3.0
    adjusted: list[ThermalModeRow] = []
    for row in rows:
        t_min = row.thermal_min_c
        t_max = row.thermal_max_c
        adjusted.append(
            row.model_copy(
                update={
                    "thermal_min_c": (t_min - penalty) if t_min is not None else None,
                    "thermal_max_c": (t_max + penalty) if t_max is not None else None,
                    "notes": f"{row.notes or ''} [UQ={uq_mode}]".strip(),
                }
            )
        )
    return adjusted


def _build_system_pbs_rows(
    mission_entry: dict[str, Any],
    mass_budget: AnalysisResultRecord | None,
    power_budget: AnalysisResultRecord | None,
    deorbit_disposal: AnalysisResultRecord | None,
) -> list[SystemPBSRow]:
    mass_values = mass_budget.values if mass_budget is not None else {}
    power_values = power_budget.values if power_budget is not None else {}
    if _as_nonempty_str(mass_values.get("selected_propulsion_system_key")) is not None:
        return _build_irv_system_pbs_rows(
            mission_entry=mission_entry,
            mass_values=mass_values,
            power_values=power_values,
            deorbit_values=(deorbit_disposal.values if deorbit_disposal else {}),
        )
    payload_mass = _to_float(mission_entry.get("payload_mass_kg"))
    tps_mass = _to_float(mass_values.get("tps_mass_kg"))
    recovery_mass = _to_float(mass_values.get("recovery_mass_kg"))
    thermal_mass = _to_float(mission_entry.get("thermal_ctrl_mass_kg"))
    avg_power = _to_float(power_values.get("average_power_W"))
    deorbit_mass = _to_float((deorbit_disposal.values if deorbit_disposal else {}).get("propellant_mass_kg"))
    deorbit_interface_mass = _to_float(
        (mission_entry.get("reentry_kit") or {}).get("entry_kit_mass_kg")
    )

    return [
        SystemPBSRow(
            item_id="pbs-payload",
            item_name="Payload Assembly",
            domain="payload",
            mass_kg=payload_mass,
            power_w=avg_power,
            thermal_role="37C +/- 2C controlled",
            comms_role="science + HK data source",
            procurement_state="open",
            cost_basis="payload BoM + qualification scope",
            closure_driver="thermal",
        ),
        SystemPBSRow(
            item_id="pbs-thermal",
            item_name="Payload Thermal Control Kit",
            domain="thermal",
            mass_kg=thermal_mass,
            power_w=_to_float(power_values.get("average_power_W")),
            thermal_role="heater / control / insulation authority",
            comms_role="state telemetry + fault reporting",
            procurement_state="open",
            cost_basis="heater/radiator/control hardware estimate",
            closure_driver="thermal",
        ),
        SystemPBSRow(
            item_id="pbs-tps",
            item_name="TPS / Aeroshell Material Set",
            domain="entry",
            mass_kg=tps_mass,
            thermal_role="entry heat-flux mitigation",
            comms_role="n/a",
            procurement_state="open",
            cost_basis="material + process + qualification",
            closure_driver="entry",
        ),
        SystemPBSRow(
            item_id="pbs-comms",
            item_name="Comms Chain",
            domain="comms",
            power_w=avg_power,
            thermal_role="link-electronics thermal load",
            comms_role="uplink/downlink + disposal command path",
            procurement_state="open",
            cost_basis="host/ground segment + RF hardware",
            closure_driver="comms",
        ),
        SystemPBSRow(
            item_id="pbs-deorbit",
            item_name="Deorbit Interface / Kit",
            domain="mission",
            mass_kg=(deorbit_mass if deorbit_mass is not None else deorbit_interface_mass),
            thermal_role="entry-state coupling",
            comms_role="disposal action trigger ownership",
            procurement_state="open",
            cost_basis="host disposal interface evidence",
            closure_driver="deorbit",
        ),
        SystemPBSRow(
            item_id="pbs-recovery",
            item_name="Recovery & Survival Unit",
            domain="recovery",
            mass_kg=recovery_mass,
            thermal_role="post-entry survival envelope",
            comms_role="beacon + evidence handoff",
            procurement_state="identified",
            cost_basis="recovery hardware + handling package",
            closure_driver="safety",
        ),
    ]


def _build_irv_system_pbs_rows(
    *,
    mission_entry: dict[str, Any],
    mass_values: dict[str, Any],
    power_values: dict[str, Any],
    deorbit_values: dict[str, Any],
) -> list[SystemPBSRow]:
    catalogue_path = Path("data/catalogue/system/integrated_return_vehicle_pbs.yaml")
    payload = _load_yaml(catalogue_path) or {}
    raw_items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        return []
    items = [dict(item) for item in raw_items if isinstance(item, dict)]
    by_code = {
        str(item.get("code")): item
        for item in items
        if _as_nonempty_str(item.get("code")) is not None
    }
    children: dict[str, list[str]] = {}
    for code, item in by_code.items():
        parent = _as_nonempty_str(item.get("parent"))
        if parent:
            children.setdefault(parent, []).append(code)

    payload_mass_kg = _to_float(mission_entry.get("payload_mass_kg"))
    propulsion_wet_mass_kg = _to_float(
        mass_values.get("selected_propulsion_system_wet_mass_kg")
    )

    def leaf_mass(item: dict[str, Any]) -> float | None:
        source = _as_nonempty_str(item.get("mass_source"))
        if source == "payload":
            return payload_mass_kg
        if source == "selected_propulsion_wet":
            return propulsion_wet_mass_kg
        return _to_float(item.get("mass_kg"))

    mass_cache: dict[str, float | None] = {}

    def rollup_mass(code: str) -> float | None:
        if code in mass_cache:
            return mass_cache[code]
        child_codes = children.get(code, [])
        if child_codes:
            child_masses = [rollup_mass(child_code) for child_code in child_codes]
            value = None if any(item is None for item in child_masses) else float(sum(child_masses))
        else:
            value = leaf_mass(by_code[code])
        mass_cache[code] = value
        return value

    raw_power_modes = power_values.get("power_modes")
    power_modes = [row for row in raw_power_modes if isinstance(row, dict)] if isinstance(raw_power_modes, list) else []

    def peak_component(field: str) -> float | None:
        values = [_to_float(row.get(field)) for row in power_modes]
        numbers = [value for value in values if value is not None]
        return max(numbers) if numbers else None

    power_by_code = {
        "4.1": _to_float(deorbit_values.get("propulsion_burn_power_W")),
        "5.2": peak_component("adcs_w"),
        "7.2": peak_component("heater_w"),
        "8.1": peak_component("bus_w"),
        "9.1": peak_component("comms_w"),
        "10.2": peak_component("payload_w"),
    }

    def level_for(code: str) -> int:
        level = 0
        parent = _as_nonempty_str(by_code[code].get("parent"))
        while parent and parent in by_code:
            level += 1
            parent = _as_nonempty_str(by_code[parent].get("parent"))
        return level

    def thermal_role(domain: str) -> str:
        return {
            "entry": "entry heat-load and backface-temperature closure",
            "thermal": "orbital and payload temperature control",
            "power": "generation/storage dissipation and survival energy",
            "payload": "payload environmental accommodation",
            "propulsion": "plume, tank, and firing thermal interface",
        }.get(domain, "thermal interface allocation")

    def comms_role(domain: str) -> str:
        return {
            "comms": "TT&C, payload downlink, and recovery link",
            "data": "storage, packetisation, and evidence retention",
            "avionics": "command, telemetry, and fault-state authority",
            "payload": "science and housekeeping data source",
            "gnc": "navigation and targeting state source",
        }.get(domain, "no direct RF function")

    rows: list[SystemPBSRow] = []
    for code, item in by_code.items():
        is_rollup = bool(item.get("rollup"))
        mass_kg = rollup_mass(code)
        mass_source = _as_nonempty_str(item.get("mass_source"))
        source = (
            "mission.payload_mass_kg"
            if mass_source == "payload"
            else "selected propulsion manufacturer data"
            if mass_source == "selected_propulsion_wet"
            else str(payload.get("source") or catalogue_path.as_posix())
        )
        rows.append(
            SystemPBSRow(
                item_id=f"pbs-{code.replace('.', '-')}",
                item_name=str(item.get("name") or code),
                pbs_code=code,
                parent_item_id=(
                    f"pbs-{str(item['parent']).replace('.', '-')}"
                    if item.get("parent") is not None
                    else None
                ),
                level=level_for(code),
                is_rollup=is_rollup,
                domain=str(item.get("domain") or "system"),
                mass_kg=mass_kg,
                power_w=power_by_code.get(code),
                thermal_role=thermal_role(str(item.get("domain") or "system")),
                comms_role=comms_role(str(item.get("domain") or "system")),
                procurement_state="identified" if mass_kg is not None else "open",
                cost_basis="engineering allocation; cost model remains separate",
                closure_driver=(
                    "deorbit"
                    if str(item.get("domain")) == "propulsion"
                    else str(item.get("domain") or "system")
                ),
                allocation_basis=(
                    "roll-up of child allocations"
                    if is_rollup
                    else "selected configuration"
                    if mass_source
                    else "Phase-A mass allocation"
                ),
                source=source,
            )
        )
    return rows


def _build_system_trace_rows(
    *,
    outputs_dir: Path,
    thermal_control: AnalysisResultRecord | None,
    power_budget: AnalysisResultRecord | None,
    comms_margin: AnalysisResultRecord | None,
    science_return: AnalysisResultRecord | None,
    deorbit: AnalysisResultRecord | None,
) -> list[SystemTraceRow]:
    requirements = _load_requirements(outputs_dir / "requirements.json")

    def matching_requirements(*keywords: str) -> list[str]:
        out: list[str] = []
        lowered = [keyword.lower() for keyword in keywords]
        for req in requirements:
            req_id = req.get("req_id")
            text = req.get("text", "").lower()
            req_type = req.get("req_type", "").lower()
            if not req_id:
                continue
            if any(keyword in text or keyword in req_type for keyword in lowered):
                out.append(str(req_id))
        return sorted(set(out))[:6]

    return [
        SystemTraceRow(
            key="payload-thermal",
            function_label="Keep payload in thermal ops envelope",
            logical_label="ConOps thermal mode controller",
            physical_label="Thermal stack + radiator + heater allocation",
            evidence="system.payload_thermal_control + system.power_budget.power_modes",
            status=(
                thermal_control.status.value
                if thermal_control
                else power_budget.status.value if power_budget else "not_run"
            ),
            requirement_ids=matching_requirements("thermal", "temperature", "payload"),
        ),
        SystemTraceRow(
            key="comms-downlink",
            function_label="Downlink payload products in window",
            logical_label="Link orchestration + contact planning",
            physical_label="RF chain / antenna / modem path",
            evidence="system.science_return + system.comms_link_margin + mission.visibility_contact_windows",
            status=(
                science_return.status.value
                if science_return
                else comms_margin.status.value if comms_margin else "not_run"
            ),
            requirement_ids=matching_requirements("comms", "link", "data", "downlink"),
        ),
        SystemTraceRow(
            key="entry-survivability",
            function_label="Survive entry and recover data capsule",
            logical_label="Entry/deorbit sequence control",
            physical_label="TPS + deorbit kit + recovery subsystem",
            evidence="mission.deorbit_disposal + system.mass_budget",
            status=(deorbit.status.value if deorbit else "not_run"),
            requirement_ids=matching_requirements("entry", "deorbit", "recovery", "heat"),
        ),
    ]


def _load_requirements(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        payload = _load_json(path)
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, list):
        return []
    out: list[dict[str, Any]] = []
    for row in payload:
        if isinstance(row, dict):
            out.append(row)
    return out
