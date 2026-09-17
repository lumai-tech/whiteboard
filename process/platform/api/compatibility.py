from __future__ import annotations

from typing import Any

from process.platform.api._constants import _VALID_COMPATIBILITY_STATES
from process.platform.api.models import (
    AccommodationBasisRow,
    AnalysisStackSummary,
    ArchitectureCompatibilityResponse,
    CompatibilityRow,
    MissionClosureEvidenceResponse,
    MissionOrbitAccessSummary,
    OpenInterfaceChallenge,
    SystemPhysicalEvidenceResponse,
)
from process.platform.api.uq import normalize_uq_mode


def build_analysis_stack_summary(
    *,
    run_metadata: dict[str, Any],
    stack_metadata: dict[str, Any],
) -> AnalysisStackSummary:
    selection_defaults = _stack_selection_defaults(stack_metadata)
    modules = stack_metadata.get("modules")
    module_methods: dict[str, str] = {}
    if isinstance(modules, dict):
        for domain, domain_modules in modules.items():
            if not isinstance(domain_modules, dict):
                continue
            for key, module_id in domain_modules.items():
                if isinstance(key, str) and isinstance(module_id, str):
                    module_methods[f"{domain}.{key}"] = module_id
    uq_default = _normalize_uq_mode(
        _string_or_none(selection_defaults.get("uq_mode"))
        or _string_or_none(run_metadata.get("uq_mode"))
        or "distribution"
    )
    return AnalysisStackSummary(
        name=_string_or_none(stack_metadata.get("name")) or "default",
        uq_mode_default=uq_default,
        entry_tps_fidelity=(
            _string_or_none(run_metadata.get("selected_entry_tps_fidelity"))
            or _string_or_none(selection_defaults.get("entry_tps_fidelity"))
        ),
        thermal_fidelity=(
            _string_or_none(run_metadata.get("selected_thermal_fidelity"))
            or _string_or_none(selection_defaults.get("thermal_fidelity"))
        ),
        selected_tps_material=(
            _string_or_none(run_metadata.get("selected_tps_material"))
            or _string_or_none(selection_defaults.get("selected_tps_material"))
        ),
        module_methods=module_methods,
    )


def build_architecture_compatibility_response(
    *,
    uq_mode: str,
    run_metadata: dict[str, Any],
    stack_metadata: dict[str, Any],
    mission_entry: dict[str, Any],
    orbit_access: MissionOrbitAccessSummary,
    mission_evidence: MissionClosureEvidenceResponse,
    system_evidence: SystemPhysicalEvidenceResponse,
) -> ArchitectureCompatibilityResponse:
    has_external_platform = _has_external_platform_control(run_metadata)
    rows = _compatibility_rows(
        mission_entry=mission_entry,
        orbit_access=orbit_access,
        mission_evidence=mission_evidence,
        system_evidence=system_evidence,
        has_external_platform=has_external_platform,
    )
    decision, reasons = _decision_rollup(rows)
    challenges = _open_interface_challenges(rows)
    return ArchitectureCompatibilityResponse(
        uq_mode=_normalize_uq_mode(uq_mode),
        selected_architecture=_string_or_none(run_metadata.get("selected_architecture")) or "unknown",
        selected_concept=_string_or_none(run_metadata.get("selected_concept")) or "unknown",
        selected_launch_vehicle=orbit_access.launch_vehicle,
        selected_host_platform_key=(
            _string_or_none(run_metadata.get("selected_host_platform_key"))
            if has_external_platform
            else None
        ),
        decision=decision,
        decision_reasons=reasons,
        analysis_stack=build_analysis_stack_summary(
            run_metadata=run_metadata,
            stack_metadata=stack_metadata,
        ),
        accommodation_basis=_accommodation_basis_rows(
            orbit_access=orbit_access,
            system_evidence=system_evidence,
            has_external_platform=has_external_platform,
        ),
        compatibility_rows=rows,
        open_interface_challenges=challenges,
    )


def _accommodation_basis_rows(
    *,
    orbit_access: MissionOrbitAccessSummary,
    system_evidence: SystemPhysicalEvidenceResponse,
    has_external_platform: bool,
) -> list[AccommodationBasisRow]:
    power_supply_w = orbit_access.selected_platform_avg_power_w
    rows = [
        AccommodationBasisRow(
            key="mass",
            interface_area="Mass envelope",
            platform_basis=(
                f"Host payload allowance { _format_number(orbit_access.selected_platform_max_payload_mass_kg, 'kg') }; "
                f"system mass margin { _format_number(_record_value(system_evidence.mass_budget, 'mass_margin_kg'), 'kg') }"
                if has_external_platform
                else (
                    f"Integrated vehicle mass margin { _format_number(_record_value(system_evidence.mass_budget, 'mass_margin_kg'), 'kg') }; "
                    f"internal payload allocation { _format_number(orbit_access.selected_platform_max_payload_mass_kg, 'kg') }"
                )
            ),
            source="mission.orbit_access + system.mass_budget",
            status=(
                "valid"
                if (
                    orbit_access.selected_platform_max_payload_mass_kg is not None
                    or not has_external_platform
                )
                else "warning"
            ),
        ),
        AccommodationBasisRow(
            key="volume",
            interface_area="Payload volume",
            platform_basis=(
                f"Available payload volume { _format_number(orbit_access.selected_platform_available_payload_volume_u, 'U') }"
                if has_external_platform
                else f"Internal payload-to-vehicle volume allocation { _format_number(orbit_access.selected_platform_available_payload_volume_u, 'U') }; no external host volume envelope applies."
            ),
            source="mission.orbit_access",
            status=(
                "valid"
                if orbit_access.selected_platform_available_payload_volume_u is not None
                else "not_run" if not has_external_platform else "warning"
            ),
        ),
        AccommodationBasisRow(
            key="power",
            interface_area="Payload power",
            platform_basis=(
                f"Host average power { _format_number(power_supply_w, 'W') }"
                if has_external_platform
                else f"Onboard vehicle power budget { _format_number(power_supply_w, 'W') } supplies payload and platform functions."
            ),
            source="mission.orbit_access + system.power_budget",
            status=("valid" if power_supply_w is not None else "not_run" if not has_external_platform else "warning"),
        ),
        AccommodationBasisRow(
            key="thermal",
            interface_area="Thermal authority",
            platform_basis=(
                "Host thermal interface authority not explicitly captured in current ICD data."
                if has_external_platform
                else "Payload-to-vehicle thermal coupling is an internal design interface."
            ),
            source="open interface",
            status="warning",
        ),
        AccommodationBasisRow(
            key="data",
            interface_area="Data allocation",
            platform_basis=(
                "Host bus/downlink data allocation not explicitly captured in current ICD data."
                if has_external_platform
                else "Onboard communications and storage budgets own the payload data path."
            ),
            source="open interface",
            status="warning",
        ),
        AccommodationBasisRow(
            key="deorbit",
            interface_area="Deorbit/propulsion",
            platform_basis=(
                f"Host propellant capacity { _format_number(orbit_access.selected_platform_max_prop_kg, 'kg') }"
                if has_external_platform
                else f"Onboard propellant capacity { _format_number(orbit_access.selected_platform_max_prop_kg, 'kg') }; no external host allocation applies."
            ),
            source="mission.deorbit_disposal + mission.orbit_access",
            status=("valid" if orbit_access.selected_platform_max_prop_kg is not None else "not_run" if not has_external_platform else "warning"),
        ),
    ]
    rows.append(
        AccommodationBasisRow(
            key="mechanical",
            interface_area="Mechanical/vibration ICD",
            platform_basis=(
                "Mechanical and vibration interface limits are not explicitly available in current host data."
                if has_external_platform
                else "Launch-vehicle mechanical, vibration, separation, and electrical limits are the external controlled interface."
            ),
            source="open interface",
            status="not_run",
        )
    )
    return rows


def _compatibility_rows(
    *,
    mission_entry: dict[str, Any],
    orbit_access: MissionOrbitAccessSummary,
    mission_evidence: MissionClosureEvidenceResponse,
    system_evidence: SystemPhysicalEvidenceResponse,
    has_external_platform: bool,
) -> list[CompatibilityRow]:
    rows: list[CompatibilityRow] = []

    mass_margin = _record_value(system_evidence.mass_budget, "mass_margin_kg")
    host_payload_margin = _record_value(
        system_evidence.mass_budget, "host_payload_mass_margin_kg"
    )
    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="mass",
                label="Payload and entry mass closure",
                criticality="critical",
                state=_record_status(system_evidence.mass_budget),
                is_backed=system_evidence.mass_budget is not None,
                has_workaround=(mass_margin is not None and mass_margin < 0.0),
                payload_demand=f"System mass margin { _format_number(mass_margin, 'kg') }",
                platform_basis=(
                    f"Selected-host payload margin { _format_number(host_payload_margin, 'kg') }"
                    if host_payload_margin is not None
                    else (
                        "Selected-host payload mass allowance is not declared."
                        if has_external_platform
                        else "Integrated vehicle mass budget; no external host payload allowance applies."
                    )
                ),
                limiting_factor=(
                    "Selected-host payload mass allowance is below payload demand"
                    if host_payload_margin is not None and host_payload_margin < 0.0
                    else "Mass margin below zero" if mass_margin is not None and mass_margin < 0.0 else None
                ),
                performance_impact=(
                    "Mass growth consumes entry and propulsion margin."
                    if mass_margin is not None and mass_margin < 0.0
                    else None
                ),
                evidence_result_id="system.mass_budget",
                route="/system/physical-closure",
                action_to_close=(
                    "Reduce payload/entry mass or adjust host/platform accommodation assumptions."
                    if has_external_platform
                    else "Close the integrated vehicle mass budget and launch-vehicle injected-mass margin."
                ),
            )
        )
    )

    required_volume = orbit_access.payload_volume_required_u
    available_volume = orbit_access.selected_platform_available_payload_volume_u
    volume_state = "warning"
    if required_volume is not None and available_volume is not None:
        volume_state = "valid" if required_volume <= available_volume else "failed"
    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="volume",
                label="Payload volume accommodation",
                criticality="critical",
                state=volume_state,
                is_backed=(required_volume is not None and available_volume is not None),
                has_workaround=False,
                payload_demand=f"Required payload volume { _format_number(required_volume, 'U') }",
                platform_basis=f"Available payload volume { _format_number(available_volume, 'U') }",
                limiting_factor=(
                    ("Required payload volume exceeds host allowance" if has_external_platform else "Required payload volume exceeds internal vehicle allocation")
                    if volume_state == "failed"
                    else None
                ),
                performance_impact=(
                    ("Payload architecture cannot fit host envelope without redesign." if has_external_platform else "Payload architecture cannot fit the integrated vehicle envelope without redesign.")
                    if volume_state == "failed"
                    else None
                ),
                evidence_result_id="mission.orbit_access",
                route="/mission/mission-closure",
                action_to_close=(
                    "Reduce payload volume, repackage, or select host with higher available payload volume."
                    if has_external_platform
                    else "Close and verify the internal payload-to-vehicle volume allocation."
                ),
            )
        )
    )

    peak_power = _record_value(system_evidence.power_budget, "peak_W")
    average_power = _record_value(system_evidence.power_budget, "average_power_W")
    available_power = orbit_access.selected_platform_avg_power_w
    kit_power_budget = system_evidence.kit_verdict.power_budget_w
    kit_peak_margin = system_evidence.kit_verdict.peak_margin_w
    if system_evidence.kit_verdict.peak_status == "CLOSED":
        power_state = "valid"
    elif system_evidence.kit_verdict.peak_status == "INFEASIBLE":
        power_state = "failed"
    elif system_evidence.kit_verdict.peak_status == "OPEN":
        power_state = "warning"
    else:
        power_state = _record_status(system_evidence.power_budget)
    if power_state == "not_run" and available_power is not None and average_power is not None:
        power_state = "valid" if average_power <= available_power else "warning"
    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="power",
                label="Payload power compatibility (mode-coupled)",
                criticality="critical",
                state=power_state,
                is_backed=system_evidence.power_budget is not None,
                has_workaround=(power_state == "warning"),
                payload_demand=(
                    f"Mode-coupled peak power { _format_number(peak_power, 'W') } "
                    "(from system.power_budget.power_modes)"
                ),
                platform_basis=(
                    f"Kit power budget { _format_number(kit_power_budget, 'W') }; "
                    f"peak margin { _format_number(kit_peak_margin, 'W') }"
                    if kit_power_budget is not None
                    else (
                        f"Host available average power { _format_number(available_power, 'W') } (kit budget unavailable)"
                        if has_external_platform
                        else "Integrated onboard power budget is not yet available."
                    )
                ),
                limiting_factor=(
                    "Mode-coupled peak demand exceeds kit power budget."
                    if kit_peak_margin is not None and kit_peak_margin < 0.0
                    else ("Average demand exceeds host average power allowance" if has_external_platform else "Average demand exceeds onboard vehicle power allowance")
                    if average_power is not None and available_power is not None and average_power > available_power
                    else None
                ),
                performance_impact=(
                    "Mode duty-cycling or heater authority reduction may be required."
                    if power_state == "warning"
                    else None
                ),
                evidence_result_id="system.power_budget",
                route="/system/physical-closure",
                action_to_close="Close mode-ledger peak margin against sourced kit power budget in System §Physical Closure.",
            )
        )
    )

    thermal_closure = system_evidence.thermal_closure
    if thermal_closure is not None and thermal_closure.summary_margin_k is not None:
        thermal_state = "valid" if thermal_closure.summary_margin_k >= 0.0 else "warning"
        if thermal_closure.catalogue_maturity == "open":
            thermal_state = "warning"
    else:
        thermal_state = _record_status(system_evidence.payload_thermal_control)
    thermal_hot_margin = (
        thermal_closure.hot_margin_k if thermal_closure is not None else None
    )
    thermal_cold_margin = (
        thermal_closure.cold_margin_k if thermal_closure is not None else None
    )
    if thermal_hot_margin is None:
        thermal_hot_margin = _record_value(system_evidence.payload_thermal_control, "science_margin_hot_K")
    if thermal_cold_margin is None:
        thermal_cold_margin = _record_value(system_evidence.payload_thermal_control, "science_margin_cold_K")
    science_hot_limit_k = _record_value(system_evidence.payload_thermal_control, "science_hot_limit_K")
    science_cold_limit_k = _record_value(system_evidence.payload_thermal_control, "science_cold_limit_K")
    if science_hot_limit_k is None:
        science_hot_limit_k = _record_value(system_evidence.payload_thermal_control, "biology_hot_limit_K")
    if science_cold_limit_k is None:
        science_cold_limit_k = _record_value(system_evidence.payload_thermal_control, "biology_cold_limit_K")
    science_band_c = None
    if science_hot_limit_k is not None and science_cold_limit_k is not None:
        science_band_c = f"{science_cold_limit_k - 273.15:.1f} to {science_hot_limit_k - 273.15:.1f} C"
    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="thermal",
                label="Live biology thermal compatibility",
                criticality="critical",
                state=thermal_state,
                is_backed=(
                    thermal_closure is not None
                    or system_evidence.payload_thermal_control is not None
                ),
                has_workaround=(thermal_state in {"warning", "blocked"}),
                payload_demand=(
                    f"Maintain science tier {science_band_c}"
                    if science_band_c is not None
                    else "Maintain declared requirement envelope science tier"
                ),
                platform_basis=(
                    f"System thermal closure: hot { _format_number(thermal_hot_margin, 'K') }, "
                    f"cold { _format_number(thermal_cold_margin, 'K') }; "
                    f"{thermal_closure.binding_response if thermal_closure is not None and thermal_closure.binding_response else 'authority and mitigations are owned by System thermal-closure evidence.'}"
                ),
                limiting_factor=(
                    "Thermal margin below zero for the science envelope."
                    if (
                        (thermal_hot_margin is not None and thermal_hot_margin < 0.0)
                        or (thermal_cold_margin is not None and thermal_cold_margin < 0.0)
                    )
                    else None
                ),
                performance_impact=(
                    "Biology operations may need constrained duty-cycle and thermal-control windows."
                    if thermal_state in {"warning", "blocked"}
                    else None
                ),
                evidence_result_id="system.payload_thermal_control",
                route="/system/physical-closure",
                action_to_close=(
                    next(
                        (
                            row.action_to_close
                            for row in (thermal_closure.interface_demand if thermal_closure is not None else [])
                            if row.action_to_close
                        ),
                        "Close thermal authority and workaround windows against the System thermal closure ledger (no independent restatement).",
                    )
                ),
            )
        )
    )

    link_state = _record_status(system_evidence.comms_link_margin)
    link_margin_db = _record_value(system_evidence.comms_link_margin, "margin_dB")
    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="link",
                label="Link and payload downlink compatibility",
                criticality="critical",
                state=link_state,
                is_backed=system_evidence.comms_link_margin is not None,
                has_workaround=(link_state == "warning"),
                payload_demand=(
                    "Maintain positive link margin for nominal science downlink."
                ),
                platform_basis=(
                    f"Link margin evidence { _format_number(link_margin_db, 'dB') } from system.comms_link_margin."
                ),
                limiting_factor=(
                    "Link margin is below zero."
                    if link_margin_db is not None and link_margin_db < 0.0
                    else None
                ),
                performance_impact=(
                    "Science downlink is not physically closed at current link margin."
                    if link_margin_db is not None and link_margin_db < 0.0
                    else None
                ),
                evidence_result_id="system.comms_link_margin",
                route="/mission/visibility",
                action_to_close="Close RF link margin before assessing data-return cadence closure.",
            )
        )
    )

    science_return_state = _record_status(system_evidence.science_return_result)
    science_verdict = None
    if system_evidence.science_return_result is not None:
        values = getattr(system_evidence.science_return_result, "values", None)
        if isinstance(values, dict):
            science_verdict = _string_or_none(values.get("science_verdict"))
    storage_peak_pct = _record_value(system_evidence.science_return_result, "storage_peak_pct")
    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="data",
                label=("Host data/bus allocation" if has_external_platform else "Onboard data and communications allocation"),
                criticality="important",
                state=science_return_state,
                is_backed=system_evidence.science_return_result is not None,
                has_workaround=(science_return_state == "warning"),
                payload_demand="Return MVP science dataset (L0+L1+L2) on the standard on-orbit comms path.",
                platform_basis=(
                    "Science-return budget from generation/downlink/storage rollup."
                    + (
                        f" Storage peak { _format_number(storage_peak_pct, '%') }."
                        if storage_peak_pct is not None
                        else ""
                    )
                ),
                limiting_factor=(
                    ("Science-return verdict remains OPEN (host cadence or storage evidence incomplete)." if has_external_platform else "Science-return verdict remains OPEN (onboard downlink cadence or storage evidence incomplete).")
                    if science_verdict == "OPEN"
                    else "Science-return verdict is INFEASIBLE under current data budget."
                    if science_verdict == "INFEASIBLE"
                    else None
                ),
                performance_impact=(
                    "Science return remains blocked until cadence and budget constraints are closed."
                    if science_verdict in {"OPEN", "INFEASIBLE"}
                    else None
                ),
                evidence_result_id="system.science_return",
                route="/payload/science-return",
                action_to_close=(
                    "Close science-return MVP verdict and host cadence evidence on Payload · Science Return."
                    if has_external_platform
                    else "Close science-return MVP verdict against onboard storage, link, and ground-contact evidence."
                ),
            )
        )
    )

    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="timing",
                label="ConOps timing and window authority",
                criticality="important",
                state="warning",
                is_backed=False,
                has_workaround=False,
                payload_demand="Mode transitions and downlink windows must align with contact availability.",
                platform_basis=(
                    "Visibility/contact windows are available; host timing authority constraints remain partial."
                    if has_external_platform
                    else "Visibility/contact windows are available; onboard operations and ground-network timing authority remain partial."
                ),
                limiting_factor=("Operational timing authority is not fully defined in host interface evidence." if has_external_platform else "Operational timing authority is not fully defined between vehicle operations and the ground network."),
                performance_impact="Mission operations timing margins may be constrained.",
                evidence_result_id="mission.visibility_contact_windows",
                route="/mission/visibility",
                action_to_close=("Define timing interface constraints and operational authority with host provider." if has_external_platform else "Define onboard operations and ground-network timing constraints."),
            )
        )
    )

    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="mechanical",
                label="Mechanical and vibration ICD",
                criticality="important",
                state="not_run",
                is_backed=False,
                has_workaround=False,
                payload_demand=("Payload mounting, vibration, and interface loads must remain within host limits." if has_external_platform else "Integrated vehicle loads and separation interfaces must remain within launch-vehicle limits."),
                platform_basis="Mechanical/vibration ICD limits are not represented in current dataset.",
                limiting_factor="No explicit mechanical ICD evidence available.",
                performance_impact="Qualification and integration risk remains open.",
                evidence_result_id=None,
                route="/programme/actions-schedule",
                action_to_close=("Obtain host mechanical ICD and map payload qualification evidence." if has_external_platform else "Obtain the launch-vehicle ICD and map integrated-vehicle qualification evidence."),
            )
        )
    )

    propellant_required = _record_value(system_evidence.deorbit_disposal, "propellant_mass_kg")
    propellant_capacity = (
        orbit_access.selected_platform_max_prop_kg
        if orbit_access.selected_platform_max_prop_kg is not None
        else (
            _record_value(system_evidence.deorbit_disposal, "propulsion_max_prop_kg")
            or _record_value(system_evidence.deorbit_disposal, "host_platform_max_prop_kg")
        )
    )
    deorbit_state = _record_status(system_evidence.deorbit_disposal)
    if propellant_required is not None and propellant_capacity is not None:
        deorbit_state = "valid" if propellant_required <= propellant_capacity else "failed"
    rows.append(
        _with_display_state(
            CompatibilityRow(
                area="deorbit",
                label="Deorbit and disposal compatibility",
                criticality="critical",
                state=deorbit_state,
                is_backed=system_evidence.deorbit_disposal is not None,
                has_workaround=False,
                payload_demand=f"Required propellant { _format_number(propellant_required, 'kg') }",
                platform_basis=(
                    f"Host propellant capacity { _format_number(propellant_capacity, 'kg') }"
                    if has_external_platform
                    else f"Integrated onboard propellant capacity { _format_number(propellant_capacity, 'kg') } from scenario capability evidence."
                ),
                limiting_factor=(
                    ("Required deorbit propellant exceeds host allocation." if has_external_platform else "Required deorbit propellant exceeds the integrated vehicle allocation.")
                    if deorbit_state == "failed"
                    else None
                ),
                performance_impact=(
                    ("Disposal authority cannot close with current host allocation." if has_external_platform else "Disposal authority cannot close with the current onboard allocation.")
                    if deorbit_state == "failed"
                    else None
                ),
                evidence_result_id="mission.deorbit_disposal",
                route="/safety/reentry-safety",
                action_to_close=("Align disposal profile and host propulsion allocation." if has_external_platform else "Align disposal profile with onboard propulsion and GNC authority."),
            )
        )
    )
    if mission_evidence.driver_rows:
        rows.append(
            _with_display_state(
                CompatibilityRow(
                    area="operations",
                    label="Mission operations ownership and authority",
                    criticality="important",
                    state="warning" if any(row.status == "warning" for row in mission_evidence.driver_rows) else "valid",
                    is_backed=True,
                    has_workaround=False,
                    payload_demand="Clear execution ownership for disposal and payload operations.",
                    platform_basis="Derived from mission closure driver ownership rows.",
                    limiting_factor=None,
                    performance_impact=None,
                    evidence_result_id=mission_evidence.driver_rows[0].evidence,
                    route="/mission/mission-closure",
                    action_to_close="Close authority and ownership actions in mission closure pack.",
                )
            )
        )

    return rows


def _has_external_platform_control(run_metadata: dict[str, Any]) -> bool:
    controls = run_metadata.get("scenario_parameter_controls")
    if not isinstance(controls, list):
        return False
    return any(
        isinstance(control, dict)
        and control.get("selection_field") == "selected_host_platform_key"
        for control in controls
    )


def _open_interface_challenges(rows: list[CompatibilityRow]) -> list[OpenInterfaceChallenge]:
    challenges: list[OpenInterfaceChallenge] = []
    for row in rows:
        if row.state not in {"warning", "blocked", "not_run"}:
            continue
        challenges.append(
            OpenInterfaceChallenge(
                key=f"open-{row.area}",
                area=row.area,
                severity="high" if row.criticality == "critical" else "medium",
                challenge=row.limiting_factor or row.label,
                action_to_close=row.action_to_close or "Close interface assumption and rerun compatibility view.",
                owner="chief engineer" if row.criticality == "critical" else "systems",
                route=row.route,
                evidence_result_id=row.evidence_result_id,
            )
        )
    return challenges


def _decision_rollup(rows: list[CompatibilityRow]) -> tuple[str, list[str]]:
    critical = [row for row in rows if row.criticality == "critical"]
    important = [
        row
        for row in rows
        if row.criticality == "important" and _is_decision_scoped(row)
    ]
    critical_failed = [row for row in critical if row.state == "failed"]
    if critical_failed:
        return "incompatible", [f"{row.label}: {row.display_state}" for row in critical_failed]
    critical_not_run = [row for row in critical if row.state == "not_run"]
    if critical_not_run:
        return "incomplete", [f"{row.label}: NO DATA" for row in critical_not_run]
    conditional_rows = [
        row
        for row in [*critical, *important]
        if row.state in {"warning", "blocked", "not_run"} or row.has_workaround
    ]
    if conditional_rows:
        return "conditional", [f"{row.label}: {row.display_state}" for row in conditional_rows]
    return "compatible", ["All critical compatibility rows are closed with current evidence."]


def _is_decision_scoped(row: CompatibilityRow) -> bool:
    if row.criticality == "critical":
        return True
    return row.is_backed


def _with_display_state(row: CompatibilityRow) -> CompatibilityRow:
    row.display_state = _display_state(row.state, has_workaround=row.has_workaround)
    return row


def _display_state(state: str, *, has_workaround: bool) -> str:
    if state == "valid":
        return "PASS"
    if state == "warning":
        return "WORKAROUND" if has_workaround else "OPEN"
    if state == "blocked":
        return "OPEN"
    if state == "failed":
        return "FAIL"
    return "NO DATA"


def _record_status(record: Any) -> str:
    if record is None:
        return "not_run"
    raw = _string_or_none(getattr(record, "status", None))
    if raw in _VALID_COMPATIBILITY_STATES:
        return raw
    return "not_run"


def _record_value(record: Any, key: str) -> float | None:
    if record is None:
        return None
    values = getattr(record, "values", None)
    if not isinstance(values, dict):
        return None
    return _as_float(values.get(key))


def _stack_selection_defaults(stack_metadata: dict[str, Any]) -> dict[str, Any]:
    raw = stack_metadata.get("selection_defaults")
    if isinstance(raw, dict):
        return raw
    return {}


def _normalize_uq_mode(raw: str) -> str:
    return normalize_uq_mode(raw)


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed != parsed:
        return None
    return parsed


def _format_number(value: float | None, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit:
        return f"{value:.2f} {unit}"
    return f"{value:.3f}"
