"""Payload-board projections: survival envelope, thermal cases, science return."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

from typing import Any

from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ASSERTED_PROFILE,
    thermal_fidelity_metadata,
)
from process.biology.envelopes import (
    MISSION_ENVELOPE_SENTINEL,
    resolve_effective_envelope,
)
from process.platform.api._constants import (
    _THERMAL_FIDELITY_METHODS,
)
from process.platform.api._support import (
    _as_nonempty_str,
    _closure_status_rank,
    _find_mission_entry,
    _k_to_c,
    _normalize_status,
    _resolve_concept_from_mission,
    _to_bool,
    _to_float,
)
from process.platform.api._thermal_interface import (
    _build_free_surface_flux_sensitivity,
    _build_kit_verdict,
    _build_power_mode_rows,
)
from process.platform.api.models import (
    ExcursionBarRow,
    HeaterDutyRow,
    HeaterEvidence,
    PayloadSubverdictRow,
    PayloadSurvivalEvidenceResponse,
    RequirementTierRow,
    SunPointingCaseRow,
    SunPointingStateRow,
    SunPointingWhatIf,
    ThermalCaseRow,
    ThermalCaseTransientResponse,
    ThreeTierVerdictRow,
)
from process.platform.result_store import ResultStore
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.mission_model import RequirementEnvelope


def _closure_worst_status(statuses: list[str]) -> str:
    filtered = [status for status in statuses if status]
    if not filtered:
        return "not_run"
    return sorted(filtered, key=_closure_status_rank, reverse=True)[0]


def _system_closure_rollup_status_from_records(
    records: dict[str, AnalysisResultRecord],
) -> str:
    # BUS is a roll-up of active System physical closure evidence for the
    # selected architecture (mass/power/pointing/comms/deorbit).
    # Payload thermal biology compliance is intentionally excluded so BUS
    # remains independent of PAYLOAD-tier survival/science-quality outcomes.
    closure_inputs = (
        "system.mass_budget",
        "system.power_budget",
        "system.pointing_budget",
        "system.comms_link_margin",
        "mission.deorbit_disposal",
    )
    statuses = [
        _normalize_status(record.status.value)
        for record_id in closure_inputs
        for record in [records.get(record_id)]
        if record is not None
    ]
    if not statuses:
        return "not_run"
    return _closure_worst_status(statuses)


def _system_status_to_bus_verdict(system_status: str) -> str:
    normalized = _normalize_status(system_status)
    if normalized == "valid":
        return "CLOSED"
    if normalized in {"failed"}:
        return "INFEASIBLE"
    if normalized in {"warning", "blocked"}:
        return "OPEN"
    return "NA"




def _build_payload_survival_evidence(
    *,
    store: ResultStore,
    mission: dict[str, Any],
    requested_concept: str | None,
    uq_mode: str,
) -> PayloadSurvivalEvidenceResponse:
    run_metadata = store.run_metadata or {}
    selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
    selected_concept = _resolve_concept_from_mission(
        mission=mission,
        selected_architecture=selected_architecture,
        selected_concept=str(run_metadata.get("selected_concept") or ""),
        requested_concept=requested_concept,
    )
    mission_entry = _find_mission_entry(mission, selected_architecture, selected_concept) or {}
    records = {record.id: record for record in store.records}
    thermal = records.get("system.payload_thermal_control")
    power_budget = records.get("system.power_budget")
    science_return_result = records.get("system.science_return")
    system_closure_status = _system_closure_rollup_status_from_records(records)
    bus_state = _system_status_to_bus_verdict(system_closure_status)
    selected_requirement_envelope = _as_nonempty_str(
        run_metadata.get("selected_requirement_envelope")
    )
    vehicle = mission_entry.get("vehicle")
    payload = vehicle.get("payload") if isinstance(vehicle, dict) else {}
    resolved_envelope = resolve_effective_envelope(
        payload,
        (
            selected_requirement_envelope
            if selected_requirement_envelope not in {None, MISSION_ENVELOPE_SENTINEL}
            else None
        ),
    )
    envelope = resolved_envelope.envelope
    envelope_display_name = resolved_envelope.display_name
    envelope_provenance = resolved_envelope.provenance.value
    thermal_values = thermal.values if thermal is not None else {}
    thermal_fidelity_method = (
        _as_nonempty_str(thermal_values.get("thermal_fidelity_method"))
        or _as_nonempty_str(run_metadata.get("selected_thermal_fidelity"))
        or THERMAL_FIDELITY_ASSERTED_PROFILE
    )
    thermal_fidelity_rung = _as_nonempty_str(thermal_values.get("thermal_fidelity_rung")) or str(
        thermal_fidelity_metadata(thermal_fidelity_method).fidelity_rung
    )
    available_thermal_fidelities = [
        item
        for item in thermal_values.get("thermal_fidelity_available", [])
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
        for item in thermal_values.get("thermal_fidelity_physics_claims", [])
        if isinstance(item, str) and item.strip()
    ]
    thermal_limitations = [
        item
        for item in thermal_values.get("thermal_fidelity_limitations", [])
        if isinstance(item, str) and item.strip()
    ]
    thermal_required_inputs = [
        item
        for item in thermal_values.get("thermal_fidelity_required_inputs", [])
        if isinstance(item, str) and item.strip()
    ]
    if not thermal_physics_claims or not thermal_limitations:
        thermal_meta = thermal_fidelity_metadata(thermal_fidelity_method)
        if not thermal_physics_claims:
            thermal_physics_claims = list(thermal_meta.physics_claims)
        if not thermal_limitations:
            thermal_limitations = list(thermal_meta.limitations)
        if not thermal_required_inputs:
            thermal_required_inputs = list(thermal_meta.required_inputs)

    hot_margin_k = _to_float(
        thermal_values.get("science_margin_hot_K", thermal_values.get("thermal_margin_hot_K"))
    )
    cold_margin_k = _to_float(
        thermal_values.get("science_margin_cold_K", thermal_values.get("thermal_margin_cold_K"))
    )
    hot_limit_k = _to_float(
        thermal_values.get("science_hot_limit_K", thermal_values.get("biology_hot_limit_K"))
    )
    cold_limit_k = _to_float(
        thermal_values.get("science_cold_limit_K", thermal_values.get("biology_cold_limit_K"))
    )

    hot_worst_case_id = (
        _as_nonempty_str(thermal_values.get("science_worst_case_hot_id"))
        or _as_nonempty_str(thermal_values.get("worst_case_hot_id"))
        or _as_nonempty_str(thermal_values.get("worst_case_id"))
    )
    cold_worst_case_id = (
        _as_nonempty_str(thermal_values.get("science_worst_case_cold_id"))
        or _as_nonempty_str(thermal_values.get("worst_case_cold_id"))
        or _as_nonempty_str(thermal_values.get("worst_case_id"))
    )
    band_status = _as_nonempty_str(thermal_values.get("band_status"))
    biology_limits_source = _as_nonempty_str(thermal_values.get("biology_limits_source"))
    cases = _build_payload_thermal_case_rows(
        thermal_values,
        default_assumption_class=_as_nonempty_str(thermal_values.get("assumption_class")),
    )
    ladder = _build_requirement_ladder_rows(envelope, cases=cases)
    excursion = _build_payload_excursion_rows(envelope=envelope, cases=cases)
    gradient_k = _to_float(thermal_values.get("sample_gradient_K"))
    if gradient_k is None:
        raw_cases = thermal_values.get("thermal_cases")
        if isinstance(raw_cases, list):
            case_gradients = [
                _to_float(row.get("sample_gradient_K"))
                for row in raw_cases
                if isinstance(row, dict)
            ]
            gradient_values = [
                float(value)
                for value in case_gradients
                if value is not None and value >= 0.0
            ]
            if gradient_values:
                gradient_k = max(gradient_values)
    gradient_tolerance_k = _to_float(thermal_values.get("gradient_tolerance_K"))
    if gradient_tolerance_k is None:
        gradient_tolerance_k = _to_float(envelope.gradient_tolerance_K)
    power_values = power_budget.values if power_budget is not None else {}

    unsourced_tiers = [row.tier for row in ladder if not row.is_sourced]
    powered_cases = [case for case in cases if case.powered]
    unpowered_cases = [case for case in cases if not case.powered]
    survival_worst_case_id = _as_nonempty_str(thermal_values.get("survival_worst_case_id"))
    survival_thermal_basis = _as_nonempty_str(thermal_values.get("survival_thermal_basis"))
    active_control_lost_worst_case_id = _as_nonempty_str(
        thermal_values.get("active_control_lost_worst_case_id")
    )
    active_control_lost_hold_margin_s = _to_float(
        thermal_values.get("active_control_lost_hold_margin_s")
    )
    active_control_lost_pass = _to_bool(thermal_values.get("active_control_lost_compliance_pass"))
    required_survival_hold_h = (
        _to_float(thermal_values.get("required_survival_hold_s")) / 3600.0
        if _to_float(thermal_values.get("required_survival_hold_s")) is not None
        else next((row.max_duration_h for row in ladder if row.tier == "survival"), None)
    )

    survival_driver_pool = (
        [case for case in cases if case.tier_applied == "survival" and case.powered]
        if survival_thermal_basis == "powered_safe_mode"
        else unpowered_cases
    )
    survival_driver_case: ThermalCaseRow | None = None
    if survival_worst_case_id is not None:
        survival_driver_case = next(
            (case for case in cases if case.case_id == survival_worst_case_id),
            None,
        )
    if survival_driver_case is None:
        crossing_cases = [case for case in survival_driver_pool if case.time_to_limit_h is not None]
        if crossing_cases:
            survival_driver_case = min(
                crossing_cases,
                key=lambda case: float(case.time_to_limit_h or 0.0),
            )
        elif survival_driver_pool:
            survival_driver_case = max(
                survival_driver_pool,
                key=lambda case: float(case.simulated_duration_h or 0.0),
            )

    # `science_quality_state` is payload thermal science-quality compliance.
    # It is intentionally separate from the triad SCIENCE state, which comes
    # from science-return/data-budget evidence below.
    science_quality_state: str
    if len(powered_cases) == 0:
        if hot_margin_k is not None or cold_margin_k is not None:
            science_quality_state = (
                "INFEASIBLE"
                if any(margin is not None and margin < 0.0 for margin in (hot_margin_k, cold_margin_k))
                else "CLOSED"
            )
        else:
            science_quality_state = "NA"
    elif _to_bool(thermal_values.get("science_quality_pass")) is True:
        science_quality_state = "CLOSED"
    elif any(
        margin is not None and margin < 0.0
        for margin in (hot_margin_k, cold_margin_k, _to_float(thermal_values.get("science_margin_K")))
    ):
        science_quality_state = "INFEASIBLE"
    else:
        science_quality_state = "OPEN"

    science_data_return_state = "NA"
    science_return_values = science_return_result.values if science_return_result is not None else {}
    science_return_candidate = _as_nonempty_str(science_return_values.get("science_verdict"))
    if science_return_candidate is not None and science_return_candidate in {
        "CLOSED",
        "OPEN",
        "INFEASIBLE",
        "NA",
    }:
        science_data_return_state = science_return_candidate
    elif science_return_result is not None:
        science_return_mvp = _to_bool(science_return_values.get("mvp_returns"))
        if science_return_mvp is True:
            science_data_return_state = "CLOSED"
        elif science_return_mvp is False:
            science_data_return_state = "INFEASIBLE"
        else:
            science_data_return_state = (
                "OPEN"
                if science_return_result.status in {AnalysisStatus.warning, AnalysisStatus.blocked}
                else "NA"
            )

    survival_pass = _to_bool(thermal_values.get("survival_compliance_pass"))
    survival_hold_margin_s = _to_float(thermal_values.get("survival_hold_margin_s"))
    survival_energy_required_wh = _to_float(power_values.get("survival_energy_required_Wh"))
    survival_energy_available_wh = _to_float(power_values.get("survival_energy_available_Wh"))
    survival_energy_margin_wh = _to_float(power_values.get("survival_energy_margin_Wh"))
    survival_energy_pass = _to_bool(power_values.get("survival_energy_pass"))
    survival_energy_basis = _as_nonempty_str(power_values.get("battery_capacity_source"))
    thermal_survival_state: str
    if survival_pass is True:
        thermal_survival_state = "CLOSED"
    elif survival_pass is False or (survival_hold_margin_s is not None and survival_hold_margin_s < 0.0):
        thermal_survival_state = "INFEASIBLE"
    elif survival_hold_margin_s is not None:
        thermal_survival_state = "OPEN"
    elif len(survival_driver_pool) > 0:
        thermal_survival_state = "OPEN"
    else:
        thermal_survival_state = "NA"

    energy_survival_state: str
    if survival_energy_pass is True:
        energy_survival_state = "CLOSED"
    elif survival_energy_pass is False:
        energy_survival_state = "INFEASIBLE"
    else:
        energy_survival_state = "NA"

    survival_state: str
    if "INFEASIBLE" in {thermal_survival_state, energy_survival_state}:
        survival_state = "INFEASIBLE"
    elif thermal_survival_state == "CLOSED" and energy_survival_state == "CLOSED":
        # Survival closure is only valid when both thermal hold and energy close.
        survival_state = "CLOSED"
    elif thermal_survival_state == "NA" and energy_survival_state == "NA":
        survival_state = "NA"
    else:
        survival_state = "OPEN"

    def _state_rank(value: str) -> int:
        if value == "INFEASIBLE":
            return 3
        if value == "OPEN":
            return 2
        if value == "CLOSED":
            return 1
        return 0

    payload_state = (
        science_quality_state
        if _state_rank(science_quality_state) >= _state_rank(survival_state)
        else survival_state
    )
    if payload_state == "NA" and (science_quality_state != "NA" or survival_state != "NA"):
        payload_state = "OPEN"
    if unsourced_tiers and payload_state == "CLOSED":
        payload_state = "OPEN"

    heater = _build_payload_heater_evidence(thermal_values)
    sun_pointing_whatif = _build_payload_sun_pointing_whatif(thermal_values)
    free_surface_flux_sensitivity = _build_free_surface_flux_sensitivity(
        values=thermal_values,
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        selected_requirement_envelope=selected_requirement_envelope,
        thermal_fidelity_method=thermal_fidelity_method,
    )
    power_modes = _build_power_mode_rows(power_budget)
    kit_verdict = _build_kit_verdict(power_budget)

    actionable_actions: list[str] = []
    context_actions: list[str] = []
    open_actions: list[str] = []
    if thermal is None:
        actionable_actions.append("Payload thermal-control evidence is unavailable for this scenario.")
    if hot_margin_k is not None and hot_margin_k < 0.0:
        actionable_actions.append(
            f"Hot-side thermal margin is negative ({hot_margin_k:.2f} K); close rejection path."
        )
    if survival_energy_pass is False:
        if survival_energy_required_wh is not None and survival_energy_available_wh is not None:
            actionable_actions.append(
                "Safe-mode survival energy is short by "
                f"{abs(survival_energy_margin_wh or 0.0):.1f} Wh "
                f"(required {survival_energy_required_wh:.1f} Wh vs available {survival_energy_available_wh:.1f} Wh)."
            )
        else:
            actionable_actions.append(
                "Safe-mode survival energy is infeasible against required hold."
            )
    elif survival_state == "INFEASIBLE":
        if (
            survival_driver_case is not None
            and survival_driver_case.time_to_limit_h is not None
            and required_survival_hold_h is not None
        ):
            if survival_thermal_basis == "powered_safe_mode":
                actionable_actions.append(
                    "Safe-mode thermal hold first limit crossing is "
                    f"{survival_driver_case.time_to_limit_h:.2f} h (case {survival_driver_case.case_id}) "
                    f"vs required hold {required_survival_hold_h:.1f} h; close powered survival thermal hold."
                )
            else:
                actionable_actions.append(
                    "Unpowered survival first limit crossing is "
                    f"{survival_driver_case.time_to_limit_h:.2f} h (case {survival_driver_case.case_id}) "
                    f"vs required hold {required_survival_hold_h:.1f} h; close passive survival duration."
                )
        elif survival_hold_margin_s is not None:
            if survival_thermal_basis == "powered_safe_mode":
                actionable_actions.append(
                    "Safe-mode thermal hold is below required duration "
                    f"by {abs(survival_hold_margin_s) / 3600.0:.1f} h; close powered survival thermal hold."
                )
            else:
                actionable_actions.append(
                    "Unpowered survival first limit crossing is below required hold "
                    f"by {abs(survival_hold_margin_s) / 3600.0:.1f} h; close passive survival duration."
                )
        else:
            if survival_thermal_basis == "powered_safe_mode":
                actionable_actions.append(
                    "Safe-mode thermal hold is infeasible against required duration."
                )
            else:
                actionable_actions.append(
                    "Unpowered survival hold is infeasible against required duration."
                )
    elif survival_state == "OPEN" and len(survival_driver_pool) > 0:
        if survival_thermal_basis == "powered_safe_mode":
            context_actions.append(
                "Safe-mode thermal hold evidence remains open; no crossing occurred within the simulated window."
            )
        else:
            context_actions.append(
                "Unpowered survival evidence remains open; no crossing occurred within the simulated window."
            )
    if (
        survival_energy_pass is True
        and survival_energy_required_wh is not None
        and survival_energy_available_wh is not None
    ):
        context_actions.append(
            "Safe-mode survival energy closes at current battery budget "
            f"({survival_energy_available_wh:.1f} Wh available vs {survival_energy_required_wh:.1f} Wh required)."
        )
    if survival_energy_pass is True and thermal_survival_state in {"OPEN", "INFEASIBLE"}:
        context_actions.append(
            "Safe-mode energy is sufficient, but survival remains open/infeasible until thermal hold evidence closes."
        )
    if heater.sufficient is False:
        required_w = f"{heater.required_w:.2f}" if heater.required_w is not None else "unknown"
        installed_w = f"{heater.installed_w:.2f}" if heater.installed_w is not None else "unknown"
        actionable_actions.append(
            f"Installed heater ({installed_w} W) is below conservative bound ({required_w} W) "
            "at cold operational case."
        )
    if required_survival_hold_h is not None and survival_driver_case is not None:
        if (
            survival_driver_case.no_crossing_within_simulated
            and survival_driver_case.simulated_duration_h is not None
            and float(survival_driver_case.simulated_duration_h) < required_survival_hold_h
        ):
            if survival_thermal_basis == "powered_safe_mode":
                context_actions.append(
                    "Safe-mode thermal simulation window (max "
                    f"{float(survival_driver_case.simulated_duration_h):.1f} h) is shorter than required survival hold "
                    f"({required_survival_hold_h:.1f} h); survival cannot be affirmed without longer runs."
                )
            else:
                context_actions.append(
                    "Unpowered simulation window (max "
                    f"{float(survival_driver_case.simulated_duration_h):.1f} h) is shorter than required survival hold "
                    f"({required_survival_hold_h:.1f} h); survival cannot be affirmed without longer runs."
                )

    if active_control_lost_pass is False:
        if (
            active_control_lost_hold_margin_s is not None
            and active_control_lost_worst_case_id is not None
        ):
            context_actions.append(
                "Active-control-lost (heater-off) first limit crossing is below required hold "
                f"by {abs(active_control_lost_hold_margin_s) / 3600.0:.1f} h "
                f"(case {active_control_lost_worst_case_id}); keep passive-loss contingency open."
            )
        else:
            context_actions.append(
                "Active-control-lost (heater-off) survival bound is infeasible against required hold."
            )
    elif active_control_lost_pass is None and len(unpowered_cases) > 0:
        context_actions.append(
            "Active-control-lost (heater-off) survival bound remains open due to incomplete crossing evidence."
        )

    if survival_state != "NA":
        if survival_thermal_basis == "powered_safe_mode":
            context_actions.append(
                "Survival closure uses powered safe-mode thermal hold plus energy; unpowered cases remain active-control-lost bounds."
            )
        else:
            context_actions.append(
                "Unpowered cases are judged by time-to-limit against the survival tier (legacy fallback)."
            )
    science_return_blocker = _as_nonempty_str(science_return_values.get("critical_blocker"))
    if science_data_return_state == "OPEN":
        context_actions.append(
            f"Science-return verdict remains OPEN: {science_return_blocker or 'data cadence or budget evidence is incomplete.'}"
        )
    elif science_data_return_state == "INFEASIBLE":
        context_actions.append(
            f"Science-return verdict is INFEASIBLE: {science_return_blocker or 'MVP dataset does not close under current data budget.'}"
        )
    if thermal is not None:
        context_actions.extend(list(thermal.warnings))
    if band_status == "PENDING":
        context_actions.append("Thermal uncertainty band is PENDING; source thermal sigma inputs.")
    for tier in unsourced_tiers:
        context_actions.append(f"{tier.title()} tier source is {{placeholder}}; obtain sourced requirement.")
    open_actions.extend(actionable_actions)
    open_actions.extend(context_actions)
    critical_blocker = (
        open_actions[0] if open_actions else "No active payload-survival blocker in current evidence."
    )

    return PayloadSurvivalEvidenceResponse(
        uq_mode=uq_mode,
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        envelope_display_name=envelope_display_name,
        envelope_provenance=envelope_provenance,
        payload_subverdicts=PayloadSubverdictRow(
            science_quality=science_quality_state,
            survival=survival_state,
        ),
        verdict=ThreeTierVerdictRow(
            bus=bus_state,
            payload=payload_state,
            science=science_data_return_state,
            confidence="medium",
            critical_blocker=critical_blocker,
        ),
        ladder=ladder,
        excursion=excursion,
        thermal_fidelity_method=thermal_fidelity_method,
        thermal_fidelity_rung=thermal_fidelity_rung,
        available_thermal_fidelities=available_thermal_fidelities,
        thermal_physics_claims=thermal_physics_claims,
        thermal_limitations=thermal_limitations,
        thermal_required_inputs=thermal_required_inputs,
        cases=cases,
        heater=heater,
        sun_pointing_whatif=sun_pointing_whatif,
        free_surface_flux_sensitivity=free_surface_flux_sensitivity,
        hot_margin_k=hot_margin_k,
        cold_margin_k=cold_margin_k,
        gradient_k=gradient_k,
        gradient_tolerance_k=gradient_tolerance_k,
        hot_limit_c=_k_to_c(hot_limit_k),
        cold_limit_c=_k_to_c(cold_limit_k),
        hot_worst_case_id=hot_worst_case_id,
        cold_worst_case_id=cold_worst_case_id,
        band_status=band_status,
        biology_limits_source=biology_limits_source,
        survival_energy_required_wh=survival_energy_required_wh,
        survival_energy_available_wh=survival_energy_available_wh,
        survival_energy_margin_wh=survival_energy_margin_wh,
        survival_energy_pass=survival_energy_pass,
        survival_energy_basis=survival_energy_basis,
        power_modes=power_modes,
        kit_verdict=kit_verdict,
        open_actions=open_actions,
    )


def _build_payload_thermal_case_rows(
    values: dict[str, Any],
    *,
    default_assumption_class: str | None = None,
) -> list[ThermalCaseRow]:
    def _infer_case_regime(case_id: str) -> str:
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

    raw_cases = values.get("thermal_cases")
    if not isinstance(raw_cases, list):
        return []
    rows: list[ThermalCaseRow] = []
    for raw in raw_cases:
        if not isinstance(raw, dict):
            continue
        case_id = _as_nonempty_str(raw.get("case_id"))
        if case_id is None:
            continue
        simulated_duration_s = _to_float(raw.get("simulated_duration_s"))
        row = ThermalCaseRow(
            case_id=case_id,
            name=str(raw.get("name") or case_id),
            powered=bool(raw.get("powered")),
            operating_mode=_as_nonempty_str(raw.get("operating_mode")),
            heater_enabled=_to_bool(raw.get("heater_enabled")),
            host_env_c=_k_to_c(_to_float(raw.get("host_env_mean_K"))),
            host_env_amplitude_k=_to_float(raw.get("host_env_amplitude_K")),
            host_env_period_min=(
                _to_float(raw.get("host_env_period_s")) / 60.0
                if _to_float(raw.get("host_env_period_s")) is not None
                else None
            ),
            host_eq_sunlit_c=_k_to_c(_to_float(raw.get("host_eq_sunlit_K"))),
            host_eq_eclipse_c=_k_to_c(_to_float(raw.get("host_eq_eclipse_K"))),
            orbit_altitude_km=_to_float(raw.get("orbit_altitude_km")),
            inclination_deg=_to_float(raw.get("inclination_deg")),
            beta_deg=_to_float(raw.get("beta_deg")),
            attitude=_as_nonempty_str(raw.get("attitude")),
            eclipse_fraction=_to_float(raw.get("eclipse_fraction")),
            host_profile_source=_as_nonempty_str(raw.get("host_profile_source")),
            source=(
                _as_nonempty_str(raw.get("source"))
                or _as_nonempty_str(raw.get("boundary_source"))
                or _as_nonempty_str(raw.get("host_profile_source"))
            ),
            assumption_class=(
                _as_nonempty_str(raw.get("assumption_class")) or default_assumption_class
            ),
            provider_kind=_as_nonempty_str(raw.get("provider_kind")),
            boundary_source=_as_nonempty_str(raw.get("boundary_source")),
            host_authority_state=_as_nonempty_str(raw.get("host_authority_state")),
            fidelity_method=_as_nonempty_str(raw.get("fidelity_method")),
            fidelity_rung=_as_nonempty_str(raw.get("fidelity_rung")),
            regime=_as_nonempty_str(raw.get("regime")) or _infer_case_regime(case_id),
            situation=_as_nonempty_str(raw.get("situation")),
            tier_applied=str(raw.get("tier_applied") or "science_quality"),
            sample_min_c=_k_to_c(_to_float(raw.get("sample_min_K"))),
            sample_max_c=_k_to_c(_to_float(raw.get("sample_max_K"))),
            final_mean_c=_k_to_c(_to_float(raw.get("final_mean_K"))),
            heater_duty_fraction=_to_float(raw.get("heater_duty_fraction")),
            time_to_limit_h=(
                _to_float(raw.get("time_to_limit_s")) / 3600.0
                if _to_float(raw.get("time_to_limit_s")) is not None
                else None
            ),
            binds=(raw.get("binds") if raw.get("binds") in {"hot", "cold"} else None),
            tier_min_c=_k_to_c(_to_float(raw.get("tier_min_K"))),
            tier_max_c=_k_to_c(_to_float(raw.get("tier_max_K"))),
            margin_k=_to_float(raw.get("margin_K")),
            hot_margin_k=_to_float(raw.get("hot_margin_K")),
            cold_margin_k=_to_float(raw.get("cold_margin_K")),
            simulated_duration_h=(
                simulated_duration_s / 3600.0 if simulated_duration_s is not None else None
            ),
            no_crossing_within_simulated=_to_float(raw.get("time_to_limit_s")) is None,
        )
        rows.append(row)
    return rows


def _build_payload_excursion_rows(
    *,
    envelope: RequirementEnvelope,
    cases: list[ThermalCaseRow],
) -> list[ExcursionBarRow]:
    setpoint_c = _k_to_c((float(envelope.science_quality.min_K) + float(envelope.science_quality.max_K)) / 2.0)
    if setpoint_c is None:
        return []
    rows: list[ExcursionBarRow] = []
    tier_defs: list[tuple[str, Any]] = [
        ("science", envelope.science_quality),
        ("survival", envelope.survival),
        ("storage", envelope.storage),
    ]
    for tier_name, tier in tier_defs:
        min_c = _k_to_c(float(tier.min_K))
        max_c = _k_to_c(float(tier.max_K))
        if min_c is None or max_c is None:
            continue
        max_delta = max(abs(max_c - setpoint_c), abs(min_c - setpoint_c))
        max_dwell_h = float(tier.max_duration_s) / 3600.0 if tier.max_duration_s is not None else 0.0
        for delta_c in (max_delta, -max_delta):
            observed_case: ThermalCaseRow | None = None
            observed_margin: float | None = None
            for case in cases:
                if tier_name == "science" and case.tier_applied != "science_quality":
                    continue
                if tier_name == "survival" and case.tier_applied != "survival":
                    continue
                if tier_name == "storage":
                    continue
                if delta_c >= 0.0:
                    margin = case.hot_margin_k
                else:
                    margin = case.cold_margin_k
                if margin is None:
                    continue
                if observed_margin is None or margin < observed_margin:
                    observed_margin = margin
                    observed_case = case
            rows.append(
                ExcursionBarRow(
                    tier=tier_name,
                    delta_c=float(delta_c),
                    max_dwell_h=float(max_dwell_h),
                    observed_case_id=observed_case.case_id if observed_case is not None else None,
                    observed_time_to_limit_h=(
                        observed_case.time_to_limit_h if observed_case is not None else None
                    ),
                )
            )
    return rows


def _build_payload_heater_evidence(values: dict[str, Any]) -> HeaterEvidence:
    raw_per_case = values.get("heater_per_case_duty")
    per_case_duty: list[HeaterDutyRow] = []
    if isinstance(raw_per_case, list):
        for row in raw_per_case:
            if not isinstance(row, dict):
                continue
            case_id = _as_nonempty_str(row.get("case_id"))
            if case_id is None:
                continue
            per_case_duty.append(
                HeaterDutyRow(
                    case_id=case_id,
                    heater_duty_fraction=_to_float(row.get("heater_duty_fraction")),
                )
            )
    return HeaterEvidence(
        installed_w=_to_float(values.get("heater_installed_w", values.get("heater_installed_W"))),
        required_w=_to_float(values.get("heater_required_w", values.get("heater_required_W"))),
        sufficient=_to_bool(values.get("heater_sufficient")),
        reference_case_id=_as_nonempty_str(values.get("heater_reference_case_id")),
        reference_duty_fraction=_to_float(values.get("heater_reference_duty_fraction")),
        source=_as_nonempty_str(values.get("heater_source")),
        basis=(
            _as_nonempty_str(values.get("heater_basis"))
            or "conservative first-order bound (setpoint-host delta, single conduction path)"
        ),
        per_case_duty=per_case_duty,
    )


def _build_payload_sun_pointing_whatif(values: dict[str, Any]) -> SunPointingWhatIf:
    raw = values.get("sun_pointing_whatif")
    if not isinstance(raw, dict):
        return SunPointingWhatIf()

    def _state_row(entry: Any) -> SunPointingStateRow | None:
        if not isinstance(entry, dict):
            return None
        return SunPointingStateRow(
            case_id=_as_nonempty_str(entry.get("case_id")),
            cold_margin_k=_to_float(entry.get("cold_margin_K")),
            time_to_limit_h=(
                _to_float(entry.get("time_to_limit_s")) / 3600.0
                if _to_float(entry.get("time_to_limit_s")) is not None
                else None
            ),
        )

    summaries: list[SunPointingCaseRow] = []
    raw_summaries = raw.get("case_summaries")
    if isinstance(raw_summaries, list):
        for summary in raw_summaries:
            if not isinstance(summary, dict):
                continue
            case_id = _as_nonempty_str(summary.get("case_id"))
            if case_id is None:
                continue
            summaries.append(
                SunPointingCaseRow(
                    case_id=case_id,
                    nadir_cold_margin_k=_to_float(summary.get("nadir_cold_margin_K")),
                    sun_pointing_cold_margin_k=_to_float(
                        summary.get("sun_pointing_cold_margin_K")
                    ),
                    nadir_time_to_limit_h=(
                        _to_float(summary.get("nadir_time_to_limit_s")) / 3600.0
                        if _to_float(summary.get("nadir_time_to_limit_s")) is not None
                        else None
                    ),
                    sun_pointing_time_to_limit_h=(
                        _to_float(summary.get("sun_pointing_time_to_limit_s")) / 3600.0
                        if _to_float(summary.get("sun_pointing_time_to_limit_s")) is not None
                        else None
                    ),
                    delta_cold_margin_k=_to_float(summary.get("delta_cold_margin_K")),
                    delta_time_to_limit_h=(
                        _to_float(summary.get("delta_time_to_limit_s")) / 3600.0
                        if _to_float(summary.get("delta_time_to_limit_s")) is not None
                        else None
                    ),
                )
            )

    return SunPointingWhatIf(
        basis=str(raw.get("basis") or "host-boundary-temperature proxy for attitude"),
        host_boundary_delta_c=_to_float(raw.get("host_boundary_delta_K")),
        case_summaries=summaries,
        nadir=_state_row(raw.get("nadir")),
        sun_pointing=_state_row(raw.get("sun_pointing")),
        delta=_state_row(raw.get("delta")),
    )


def _build_payload_case_transient(
    *,
    case_id: str,
    case_row: ThermalCaseRow,
    thermal_record: AnalysisResultRecord | None,
) -> ThermalCaseTransientResponse:
    raw_case: dict[str, Any] | None = None
    if thermal_record is not None:
        raw_cases = thermal_record.values.get("thermal_cases")
        if isinstance(raw_cases, list):
            for candidate in raw_cases:
                if not isinstance(candidate, dict):
                    continue
                candidate_case_id = _as_nonempty_str(candidate.get("case_id"))
                if candidate_case_id is None:
                    continue
                if candidate_case_id.strip().upper() == case_id.strip().upper():
                    raw_case = candidate
                    break
    t_h = raw_case.get("transient_t_h") if isinstance(raw_case, dict) else None
    sample_c = raw_case.get("transient_sample_c") if isinstance(raw_case, dict) else None
    return ThermalCaseTransientResponse(
        case_id=case_row.case_id,
        tier_applied=case_row.tier_applied,
        tier_min_c=case_row.tier_min_c,
        tier_max_c=case_row.tier_max_c,
        time_to_limit_h=case_row.time_to_limit_h,
        simulated_duration_h=case_row.simulated_duration_h,
        crossing_side=(
            raw_case.get("crossing_side")
            if isinstance(raw_case, dict) and raw_case.get("crossing_side") in {"hot", "cold"}
            else None
        ),
        crossing_temp_c=(
            _k_to_c(_to_float(raw_case.get("crossing_temp_K")))
            if isinstance(raw_case, dict)
            else None
        ),
        t_h=[float(value) for value in t_h] if isinstance(t_h, list) else [],
        sample_c=[float(value) for value in sample_c] if isinstance(sample_c, list) else [],
    )


def _build_requirement_ladder_rows(
    envelope: RequirementEnvelope,
    *,
    cases: list[ThermalCaseRow] | None = None,
) -> list[RequirementTierRow]:
    science_case_ids = [
        row.case_id for row in (cases or []) if row.tier_applied == "science_quality"
    ]
    survival_case_ids = [
        row.case_id for row in (cases or []) if row.tier_applied == "survival"
    ]
    storage_case_ids = [
        row.case_id for row in (cases or []) if row.tier_applied == "storage"
    ]
    applied_case_ids_by_tier = {
        "science": science_case_ids,
        "survival": survival_case_ids,
        "storage": storage_case_ids,
    }

    tier_defs = (
        ("science", envelope.science_quality),
        ("survival", envelope.survival),
        ("storage", envelope.storage),
    )
    rows: list[RequirementTierRow] = []
    for tier_name, tier in tier_defs:
        rows.append(
            RequirementTierRow(
                tier=tier_name,
                min_c=_k_to_c(float(tier.min_K)),
                max_c=_k_to_c(float(tier.max_K)),
                max_duration_h=(
                    float(tier.max_duration_s) / 3600.0
                    if tier.max_duration_s is not None
                    else None
                ),
                recoverable=tier.recoverable,
                kind=tier.kind,
                source=str(tier.source or ""),
                is_sourced=bool(str(tier.source or "").strip()) and not bool(tier.is_placeholder),
                applied_case_ids=list(applied_case_ids_by_tier.get(tier_name, [])),
            )
        )
    return rows
