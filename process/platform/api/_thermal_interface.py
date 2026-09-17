"""Thermal and kit-closure projections shared across boards.

Radiator sensitivity, free-surface flux, host-boundary optics, per-mode power rows
and the kit verdict. Owned by no single board: System, Payload, ConOps and the
architecture-compatibility rollup all read them."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

from typing import Any

from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ASSERTED_PROFILE,
)
from analyses.thermal_orbital import (
    HostBoundaryOptics,
    standard_case_catalogue,
)
from process.platform.api._support import (
    _as_nonempty_str,
    _k_to_c,
    _load_coupling_params_cached,
    _load_node_params_cached,
    _scenario_features_from_inputs,
    _selection_cache_dimensions,
    _sensitivity_cache_get,
    _sensitivity_cache_key,
    _sensitivity_cache_put,
    _to_bool,
    _to_float,
)
from process.platform.api.models import (
    FreeSurfaceFluxSensitivity,
    FreeSurfaceFluxSensitivityRow,
    KitVerdict,
    PowerModeRow,
    ThermalInterfaceRow,
)
from process.platform.modules.domain_modules import (
    _compute_free_surface_flux_sensitivity,
)
from schema.analysis_contracts import AnalysisResultRecord
from schema.scenario_model import ScenarioFeature


def _build_host_boundary_optics_from_inputs(raw: Any) -> HostBoundaryOptics | None:
    if not isinstance(raw, dict):
        return None
    try:
        return HostBoundaryOptics(
            area_m2=float(raw.get("area_m2")),
            radiator_area_m2=float(raw.get("radiator_area_m2")),
            absorptivity=float(raw.get("absorptivity")),
            emissivity=float(raw.get("emissivity")),
            albedo_fraction=float(raw.get("albedo_fraction")),
            ir_flux_W_m2=float(raw.get("ir_flux_W_m2")),
            nadir_projected_area_factor=float(raw.get("nadir_projected_area_factor")),
        )
    except (TypeError, ValueError):
        return None


def _build_radiator_sensitivity_payload_from_inputs(
    *,
    selected_architecture: str,
    sweep_inputs: dict[str, Any],
) -> dict[str, Any] | None:
    features = _scenario_features_from_inputs(sweep_inputs.get("scenario_features"))
    if ScenarioFeature.uses_free_surface_thermal not in features:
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
        return _compute_free_surface_flux_sensitivity(
            architecture=selected_architecture,
            features=features,
            thermal_fidelity_method=str(
                sweep_inputs.get("thermal_fidelity_method") or THERMAL_FIDELITY_ASSERTED_PROFILE
            ),
            case_catalogue=standard_case_catalogue(),
            node_params=_load_node_params_cached(node_catalogue_path),
            coupling_params=_load_coupling_params_cached(coupling_catalogue_path),
            heater_setpoint_k=float(sweep_inputs.get("heater_setpoint_k")),
            heater_max_w_per_element=heater_pair,
            science_hot_limit_k=float(sweep_inputs.get("science_hot_limit_k")),
            science_cold_limit_k=float(sweep_inputs.get("science_cold_limit_k")),
            orbit_altitude_km=float(sweep_inputs.get("orbit_altitude_km")),
            inclination_deg=float(sweep_inputs.get("inclination_deg")),
            beta_override_deg=_to_float(sweep_inputs.get("beta_override_deg")),
            host_interface_min_k=_to_float(sweep_inputs.get("host_interface_min_k")),
            host_interface_max_k=_to_float(sweep_inputs.get("host_interface_max_k")),
            host_boundary_optics=optics,
            host_optics_source=str(sweep_inputs.get("host_optics_source") or ""),
        )
    except (TypeError, ValueError, FileNotFoundError, KeyError):
        return None


def _free_surface_flux_sensitivity_from_raw(raw: Any) -> FreeSurfaceFluxSensitivity | None:
    if not isinstance(raw, dict):
        return None

    raw_rows = raw.get("rows")
    rows: list[FreeSurfaceFluxSensitivityRow] = []
    if isinstance(raw_rows, list):
        for entry in raw_rows:
            if not isinstance(entry, dict):
                continue
            attitude = _as_nonempty_str(entry.get("attitude"))
            radiator_area_m2 = _to_float(entry.get("radiator_area_m2"))
            if attitude is None or radiator_area_m2 is None:
                continue
            rows.append(
                FreeSurfaceFluxSensitivityRow(
                    attitude=attitude,
                    radiator_area_m2=float(radiator_area_m2),
                    host_mean_c=_k_to_c(_to_float(entry.get("host_mean_K"))),
                    hot_margin_k=_to_float(entry.get("hot_margin_K")),
                    cold_margin_k=_to_float(entry.get("cold_margin_K")),
                )
            )

    return FreeSurfaceFluxSensitivity(
        hot_case_id=_as_nonempty_str(raw.get("hot_case_id")),
        cold_case_id=_as_nonempty_str(raw.get("cold_case_id")),
        optics_source=_as_nonempty_str(raw.get("optics_source")),
        nominal_radiator_area_m2=_to_float(raw.get("nominal_radiator_area_m2")),
        note=_as_nonempty_str(raw.get("note")),
        rows=rows,
    )


def _build_free_surface_flux_sensitivity(
    *,
    values: dict[str, Any],
    selected_architecture: str,
    selected_concept: str,
    selected_requirement_envelope: str | None,
    thermal_fidelity_method: str | None,
) -> FreeSurfaceFluxSensitivity | None:
    raw = values.get("free_surface_flux_sensitivity")
    if isinstance(raw, dict):
        return _free_surface_flux_sensitivity_from_raw(raw)
    sweep_inputs = values.get("radiator_sweep_inputs")
    if not isinstance(sweep_inputs, dict):
        return None
    selection = _selection_cache_dimensions(
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        selected_requirement_envelope=selected_requirement_envelope,
        thermal_fidelity_method=thermal_fidelity_method,
    )
    cache_key = _sensitivity_cache_key(
        kind="radiator",
        selection=selection,
        sweep_inputs=sweep_inputs,
    )
    cache_entry = _sensitivity_cache_get(cache_key)
    if cache_entry is not None:
        return _free_surface_flux_sensitivity_from_raw(cache_entry.get("payload"))

    payload = _build_radiator_sensitivity_payload_from_inputs(
        selected_architecture=selected_architecture,
        sweep_inputs=sweep_inputs,
    )
    if not isinstance(payload, dict):
        return None
    _sensitivity_cache_put(cache_key, payload)
    return _free_surface_flux_sensitivity_from_raw(payload)


def _build_power_mode_rows(power_budget: AnalysisResultRecord | None) -> list[PowerModeRow]:
    if power_budget is None:
        return []
    raw_rows = power_budget.values.get("power_modes")
    if not isinstance(raw_rows, list):
        return []
    rows: list[PowerModeRow] = []
    for raw in raw_rows:
        if not isinstance(raw, dict):
            continue
        mode_id = _as_nonempty_str(raw.get("mode_id"))
        if mode_id is None:
            continue
        rows.append(
            PowerModeRow(
                mode_id=mode_id,
                duty_cycle_frac=float(_to_float(raw.get("duty_cycle_frac")) or 0.0),
                regime=str(raw.get("regime") or "nominal"),
                thermal_case_id=_as_nonempty_str(raw.get("thermal_case_id")),
                thermal_case_source=_as_nonempty_str(raw.get("thermal_case_source")),
                heater_duty_fraction=_to_float(raw.get("heater_duty_fraction")),
                payload_w=_to_float(raw.get("payload_w")),
                heater_w=_to_float(raw.get("heater_w")),
                bus_w=_to_float(raw.get("bus_w")),
                comms_w=_to_float(raw.get("comms_w")),
                adcs_w=_to_float(raw.get("adcs_w")),
                propulsion_w=_to_float(raw.get("propulsion_w")),
                total_w=_to_float(raw.get("total_w")),
                average_w=_to_float(raw.get("average_w")) or _to_float(raw.get("total_w")),
                peak_w=_to_float(raw.get("peak_w")) or _to_float(raw.get("total_w")),
                peak_components_w={
                    str(key): float(value)
                    for key, value in (raw.get("peak_components_w") or {}).items()
                    if _to_float(value) is not None
                },
                margin_w=_to_float(raw.get("margin_w")),
                basis=_as_nonempty_str(raw.get("basis")),
                source=_as_nonempty_str(raw.get("source")),
                concern=_as_nonempty_str(raw.get("concern")),
                status=str(raw.get("status") or "open"),
            )
        )
    return rows


def _build_kit_verdict(power_budget: AnalysisResultRecord | None) -> KitVerdict:
    if power_budget is None:
        return KitVerdict()
    values = power_budget.values

    def _status(value: Any) -> str:
        normalized = str(value or "").strip().upper()
        if normalized in {"CLOSED", "OPEN", "INFEASIBLE", "NA"}:
            return normalized
        return "NA"

    return KitVerdict(
        form_factor=_as_nonempty_str(values.get("kit_form_factor")),
        power_budget_w=_to_float(values.get("kit_power_budget_W")),
        power_budget_source=_as_nonempty_str(values.get("kit_power_budget_source")),
        power_budget_placeholder=bool(values.get("kit_power_budget_placeholder")),
        peak_margin_w=_to_float(values.get("kit_peak_margin_W")),
        peak_status=_status(values.get("kit_peak_status")),
        required_survival_energy_wh=_to_float(values.get("survival_energy_required_Wh")),
        available_survival_energy_wh=_to_float(values.get("survival_energy_available_Wh")),
        survival_energy_margin_wh=_to_float(values.get("survival_energy_margin_Wh")),
        survival_status=_status(values.get("kit_survival_status")),
        closes_at_kit_class=(
            bool(values.get("closes_at_kit_class"))
            if isinstance(values.get("closes_at_kit_class"), bool)
            else None
        ),
        battery_capacity_source=_as_nonempty_str(values.get("battery_capacity_source")),
    )


# The host/payload thermal interface rows belong with the other thermal-interface
# projections rather than with the System board's PBS and trace rows.
def _build_thermal_interface_rows(
    *,
    values: dict[str, Any],
    provider_kind: str | None,
    hot_margin_k: float | None,
    cold_margin_k: float | None,
) -> list[ThermalInterfaceRow]:
    rows: list[ThermalInterfaceRow] = []
    host_authority_state = _as_nonempty_str(values.get("host_authority_state"))
    if provider_kind == "host_regulated":
        mount_raw = values.get("mount_interface")
        if isinstance(mount_raw, dict):
            g_low = _to_float(mount_raw.get("g_low_W_per_K"))
            g_nominal = _to_float(mount_raw.get("g_nominal_W_per_K"))
            g_high = _to_float(mount_raw.get("g_high_W_per_K"))
            rows.append(
                ThermalInterfaceRow(
                    icd_item="Payload mount conductance (29→30)",
                    payload_demand="Close two-sided science thermal margins against platform coupling path.",
                    platform_basis=(
                        f"g_low/g_nominal/g_high = {g_low if g_low is not None else '—'}/"
                        f"{g_nominal if g_nominal is not None else '—'}/{g_high if g_high is not None else '—'} W/K"
                    ),
                    state="CLOSED" if g_nominal is not None else "OPEN",
                    is_backed=(g_nominal is not None),
                    action_to_close=(
                        None
                        if g_nominal is not None
                        else "Source mount conductance range for payload→host interface."
                    ),
                    evidence_result_id="system.payload_thermal_control",
                    coupling_from_node=(
                        int(_to_float(mount_raw.get("from_node")))
                        if _to_float(mount_raw.get("from_node")) is not None
                        else None
                    ),
                    coupling_to_node=(
                        int(_to_float(mount_raw.get("to_node")))
                        if _to_float(mount_raw.get("to_node")) is not None
                        else None
                    ),
                    g_low_w_k=g_low,
                    g_nominal_w_k=g_nominal,
                    g_high_w_k=g_high,
                    rationale=_as_nonempty_str(mount_raw.get("rationale")),
                )
            )
        host_min_k = _to_float(values.get("host_interface_min_K"))
        host_max_k = _to_float(values.get("host_interface_max_K"))
        host_source = _as_nonempty_str(values.get("host_interface_source"))
        host_is_backed = (
            host_authority_state is not None
            and host_authority_state != "open"
            and host_min_k is not None
            and host_max_k is not None
        )
        rows.append(
            ThermalInterfaceRow(
                icd_item="Host boundary temperature range",
                payload_demand="Sourced host ICD interface temperature range for thermal closure.",
                platform_basis=(
                    f"{_k_to_c(host_min_k):.1f} to {_k_to_c(host_max_k):.1f} C "
                    f"({host_source or 'source not declared'})"
                    if host_min_k is not None and host_max_k is not None
                    else "Host range not declared."
                ),
                state="CLOSED" if host_is_backed else "OPEN",
                is_backed=host_is_backed,
                action_to_close=(
                    None
                    if host_is_backed
                    else "Source host ICD range and close host authority from open to sourced."
                ),
                evidence_result_id="system.payload_thermal_control",
            )
        )
        heater_installed_w = _to_float(values.get("heater_installed_w", values.get("heater_installed_W")))
        heater_required_w = _to_float(values.get("heater_required_w", values.get("heater_required_W")))
        heater_sufficient = _to_bool(values.get("heater_sufficient"))
        rows.append(
            ThermalInterfaceRow(
                icd_item="Safe-mode heater authority",
                payload_demand="Installed heater must hold survival envelope in safe mode.",
                platform_basis=(
                    f"Installed {heater_installed_w:.2f} W vs required bound {heater_required_w:.2f} W."
                    if heater_installed_w is not None and heater_required_w is not None
                    else "Heater authority evidence unresolved."
                ),
                state=(
                    "CLOSED"
                    if heater_sufficient is True
                    else "INFEASIBLE"
                    if heater_sufficient is False
                    else "OPEN"
                ),
                is_backed=heater_installed_w is not None,
                action_to_close=(
                    None
                    if heater_sufficient is True
                    else "Increase heater authority or reduce thermal leakage in safe mode."
                ),
                evidence_result_id="system.payload_thermal_control",
            )
        )
    if provider_kind == "free_surface_flux":
        host_optics = values.get("host_optics")
        if isinstance(host_optics, dict):
            radiator_area = _to_float(host_optics.get("radiator_area_m2"))
            optics_source = _as_nonempty_str(values.get("host_optics_source"))
            rows.append(
                ThermalInterfaceRow(
                    icd_item="Radiator rejection authority",
                    payload_demand="Radiator area and attitude must close two-sided thermal margin.",
                    platform_basis=(
                        f"Radiator area {radiator_area:.3f} m2 "
                        f"({optics_source or 'optics source not declared'})"
                        if radiator_area is not None
                        else "Radiator area not declared."
                    ),
                    state="CLOSED" if radiator_area is not None else "OPEN",
                    is_backed=radiator_area is not None,
                    action_to_close=(
                        None
                        if radiator_area is not None
                        else "Declare radiator area and optics source for free-surface flux boundary."
                    ),
                    evidence_result_id="system.payload_thermal_control",
                )
            )
            rows.append(
                ThermalInterfaceRow(
                    icd_item="External optics parameters",
                    payload_demand="Absorptivity/emissivity/albedo and Earth-IR basis must be declared.",
                    platform_basis=(
                        f"alpha={_to_float(host_optics.get('absorptivity'))}, "
                        f"epsilon={_to_float(host_optics.get('emissivity'))}, "
                        f"albedo={_to_float(host_optics.get('albedo_fraction'))}, "
                        f"IR={_to_float(host_optics.get('ir_flux_W_m2'))} W/m2"
                    ),
                    state="CLOSED",
                    is_backed=True,
                    action_to_close=None,
                    evidence_result_id="system.payload_thermal_control",
                )
            )
            rows.append(
                ThermalInterfaceRow(
                    icd_item="Attitude thermal lever",
                    payload_demand="Maintain declared attitude envelope (nadir vs sun-pointing trade).",
                    platform_basis="Attitude enters the active provider and sensitivity sweep as a first-class driver.",
                    state="CLOSED",
                    is_backed=True,
                    action_to_close=None,
                    evidence_result_id="system.payload_thermal_control",
                )
            )
    if hot_margin_k is not None or cold_margin_k is not None:
        closed = (
            hot_margin_k is not None
            and cold_margin_k is not None
            and hot_margin_k >= 0.0
            and cold_margin_k >= 0.0
        )
        both_sides_present = hot_margin_k is not None and cold_margin_k is not None
        rows.append(
            ThermalInterfaceRow(
                icd_item="Thermal rejection closure",
                payload_demand="Close both hot and cold science-tier margins (never one-sided).",
                platform_basis=(
                    f"Hot {hot_margin_k:.2f} K, cold {cold_margin_k:.2f} K."
                    if hot_margin_k is not None and cold_margin_k is not None
                    else "Two-sided margin evidence incomplete."
                ),
                state="CLOSED" if closed else "INFEASIBLE" if both_sides_present else "OPEN",
                is_backed=both_sides_present,
                action_to_close=(
                    None
                    if closed
                    else "Close binding thermal side via provider lever and re-evaluate two-sided margin."
                ),
                evidence_result_id="system.payload_thermal_control",
            )
        )
    return rows
