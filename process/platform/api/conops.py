from __future__ import annotations

import math
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

import yaml

from process.platform.api._constants import _VALID_COMPATIBILITY_STATES
from process.platform.api.compatibility import build_analysis_stack_summary
from process.platform.api.models import (
    CompatibilityRow,
    ConopsInterfaceRow,
    ConopsModeRow,
    ConopsPhaseRow,
    ConopsResponse,
    ConopsTimelineRow,
    ConopsTraceLinkRow,
    SystemPhysicalEvidenceResponse,
    VisibilityClosureResponse,
    VisibilityStationGeometryRow,
)
from process.platform.api.operational_contact import project_operational_contact_basis
from process.platform.api.uq import normalize_uq_mode
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.scenario_context import ScenarioRunContext
from schema.system_architecture_schema import OperationalMode

_SYSTEM_MODES_CATALOGUE_BY_ARCHITECTURE = {
    "hosted_cubelab_iod": Path("data/catalogue/system/M1/modes.yaml"),
}
_VALID_TIMING_BASIS = {"actual", "estimated", "duration-derived", "ordinal-only", "no-data"}
_LEGACY_CONOPS_ADAPTER_ID = "mission_phases_v1"


def build_conops_response(
    *,
    evidence_authority: Literal["scenario_definition", "legacy_adapter"],
    uq_mode: str,
    run_metadata: dict[str, Any],
    stack_metadata: dict[str, Any],
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
    system_evidence: SystemPhysicalEvidenceResponse,
    compatibility_rows: list[CompatibilityRow],
    scenario_phases: list[dict[str, Any]] | None = None,
    legacy_adapter_id: str | None = None,
    terminal_dispositions: list[dict[str, Any]] | None = None,
    declared_trace_phase_ids: dict[str, list[str]] | None = None,
    visibility_record: AnalysisResultRecord | None = None,
) -> ConopsResponse:
    selected_architecture = _string_or_none(run_metadata.get("selected_architecture")) or "unknown"
    self_contained_vehicle = _is_self_contained_vehicle(run_metadata)
    phases, phase_notes = _build_phase_rows(
        mission,
        mission_entry=mission_entry,
        system_evidence=system_evidence,
        self_contained_vehicle=self_contained_vehicle,
        evidence_authority=evidence_authority,
        scenario_phases=scenario_phases,
        legacy_adapter_id=legacy_adapter_id,
        terminal_dispositions=terminal_dispositions,
    )
    modes, mode_notes = _build_mode_rows(
        mission=mission,
        mission_entry=mission_entry,
        phases=phases,
        selected_architecture=selected_architecture,
        strict_phase_validation=evidence_authority == "legacy_adapter",
    )
    interface_rows = _build_interface_rows(phases=phases, compatibility_rows=compatibility_rows)
    trace_links = _build_trace_links(
        phases=phases,
        modes=modes,
        trace_rows=system_evidence.trace_rows,
        declared_trace_phase_ids=declared_trace_phase_ids,
    )
    timeline = _build_timeline_rows(phases=phases, interface_rows=interface_rows)
    visibility_readiness = _build_visibility_readiness(
        phases=phases,
        system_evidence=system_evidence,
        visibility_record=visibility_record,
        run_metadata=run_metadata,
    )
    open_actions = _open_actions(interface_rows)
    data_quality_notes = [
        *phase_notes,
        *mode_notes,
        *_timing_quality_notes(phases),
    ]
    return ConopsResponse(
        evidence_authority=evidence_authority,
        legacy_adapter_id=legacy_adapter_id,
        uq_mode=normalize_uq_mode(uq_mode),
        selected_architecture=selected_architecture,
        selected_concept=_string_or_none(run_metadata.get("selected_concept")) or "unknown",
        selected_launch_vehicle=_string_or_none(run_metadata.get("selected_launch_vehicle")),
        selected_host_platform_key=(
            None
            if self_contained_vehicle
            else _string_or_none(run_metadata.get("selected_host_platform_key"))
        ),
        analysis_stack=build_analysis_stack_summary(
            run_metadata=run_metadata,
            stack_metadata=stack_metadata,
        ),
        phases=phases,
        modes=modes,
        trace_links=trace_links,
        interface_rows=interface_rows,
        timeline=timeline,
        visibility_readiness=visibility_readiness,
        open_actions=open_actions,
        data_quality_notes=data_quality_notes,
    )


def _build_visibility_readiness(
    *,
    phases: list[ConopsPhaseRow],
    system_evidence: SystemPhysicalEvidenceResponse,
    visibility_record: AnalysisResultRecord | None,
    run_metadata: dict[str, Any],
) -> VisibilityClosureResponse:
    """Fail Visibility open unless geometry, cadence, ConOps, and link evidence exist."""
    open_actions: list[str] = []
    missing_inputs: list[str] = []

    def add_action(action: str) -> None:
        if action not in open_actions:
            open_actions.append(action)

    def add_missing(field: str, action: str) -> None:
        if field not in missing_inputs:
            missing_inputs.append(field)
        add_action(action)

    station_summaries = (
        visibility_record.values.get("station_summaries")
        if visibility_record is not None
        else None
    )
    station_count = len(station_summaries) if isinstance(station_summaries, dict) else 0
    geometry_sample_basis: Literal["analysis_sample", "not_available"] = (
        "analysis_sample"
        if visibility_record is not None
        and visibility_record.values.get("sample_basis") == "analysis_sample"
        else "not_available"
    )
    parsed_geometry_station_rows, station_row_missing_inputs = _visibility_station_rows(
        station_summaries
    )
    geometry_projection_complete = (
        geometry_sample_basis == "analysis_sample"
        and not station_row_missing_inputs
        and len(parsed_geometry_station_rows) == station_count
        and station_count > 0
    )
    geometry_station_rows = (
        parsed_geometry_station_rows
        if geometry_projection_complete
        else []
    )
    if visibility_record is None:
        add_missing(
            "mission.visibility_contact_windows",
            "Run mission.visibility_contact_windows for the active scenario.",
        )
    elif visibility_record.status != AnalysisStatus.valid:
        add_action(
            "Resolve mission.visibility_contact_windows before operational visibility can close."
        )
    elif station_count == 0:
        add_missing(
            "mission.visibility_contact_windows.station_summaries",
            "Provide station-level contact geometry in mission.visibility_contact_windows.",
        )
    if visibility_record is not None and geometry_sample_basis == "not_available":
        add_missing(
            "mission.visibility_contact_windows.sample_basis",
            "Publish the geometry sample basis before presenting station contact totals.",
        )
    for field in station_row_missing_inputs:
        add_missing(
            field,
            "Publish complete non-negative station geometry values for the analysis sample.",
        )

    parsed_best_sample_contact_minutes = (
        _nonnegative_float(visibility_record.values.get("best_total_contact_min"))
        if visibility_record is not None
        else None
    )
    parsed_stations_with_contact_count = (
        _nonnegative_int(visibility_record.values.get("stations_with_contact"))
        if visibility_record is not None
        else None
    )
    best_sample_contact_minutes = (
        parsed_best_sample_contact_minutes
        if geometry_projection_complete
        else None
    )
    stations_with_contact_count = (
        parsed_stations_with_contact_count
        if geometry_projection_complete
        else None
    )
    if visibility_record is not None and parsed_best_sample_contact_minutes is None:
        add_missing(
            "mission.visibility_contact_windows.best_total_contact_min",
            "Publish the best station contact total over the declared analysis sample.",
        )
    if visibility_record is not None and parsed_stations_with_contact_count is None:
        add_missing(
            "mission.visibility_contact_windows.stations_with_contact",
            "Publish the count of stations with contact over the analysis sample.",
        )

    science_return = system_evidence.science_return_result
    contact_basis = project_operational_contact_basis(science_return)
    cadence = contact_basis.contact_windows_per_day
    contact_minutes_per_window = contact_basis.contact_minutes_per_window
    operational_period_days = contact_basis.operational_period_days
    contact_minutes_per_day = contact_basis.contact_minutes_per_day
    window_population_count = _window_population_count(station_summaries)
    if visibility_record is not None and window_population_count is None:
        add_missing(
            "mission.visibility_contact_windows.station_summaries[*].window_count",
            "Publish a complete integer contact-window population for every evaluated station.",
        )
    if science_return is None:
        add_missing(
            "system.science_return",
            "Run system.science_return to source operational cadence and data-return closure.",
        )
    for field in (
        "contact_windows_per_day",
        "contact_duration_min",
        "mission_duration_days",
    ):
        if field not in contact_basis.unavailable_fields:
            continue
        action = {
            "mission_duration_days": (
                "Publish a positive mission_duration_days value in system.science_return."
            ),
            "contact_windows_per_day": (
                "Source a positive contact_windows_per_day value in system.science_return."
            ),
            "contact_duration_min": (
                "Publish a positive contact_duration_min value in system.science_return."
            ),
        }[field]
        add_missing(f"system.science_return.{field}", action)
    if cadence == 0:
        add_action("Recover a positive operational contact cadence; zero windows/day cannot close.")
    if contact_minutes_per_window == 0:
        add_action("Recover a positive contact duration; zero minutes/window cannot close.")
    if science_return is not None and science_return.status != AnalysisStatus.valid:
        add_action("Resolve system.science_return before using it for operational closure.")

    data_return_verdict_raw = (
        _string_or_none(science_return.values.get("science_verdict"))
        if science_return is not None
        else None
    )
    data_return_verdict: Literal["CLOSED", "OPEN", "INFEASIBLE", "NA"] = "NA"
    if data_return_verdict_raw is not None:
        normalized_data_return_verdict = data_return_verdict_raw.upper()
        if normalized_data_return_verdict == "CLOSED":
            data_return_verdict = "CLOSED"
        elif normalized_data_return_verdict == "OPEN":
            data_return_verdict = "OPEN"
        elif normalized_data_return_verdict == "INFEASIBLE":
            data_return_verdict = "INFEASIBLE"
    if science_return is not None and data_return_verdict == "NA":
        add_missing(
            "system.science_return.science_verdict",
            "Publish the science-return verdict before operational visibility can close.",
        )
    elif data_return_verdict != "CLOSED":
        add_action("Close system.science_return data-return evidence for the active scenario.")

    operational_phases = [
        phase
        for phase in phases
        if phase.phase_type in {"commissioning", "operations"}
    ]
    required_phases = [
        phase.phase_id
        for phase in operational_phases
        if bool({"link", "data"} & set(phase.interface_focus))
    ]
    commandability_phases = [
        phase.phase_id
        for phase in operational_phases
        if "link" in phase.interface_focus
        and phase.roles is not None
        and bool(phase.roles.operator.strip())
    ]
    payload_comms_phases = [
        phase.phase_id
        for phase in operational_phases
        if "data" in phase.interface_focus
        and phase.services is not None
        and phase.services.data.kind != "none"
    ]
    if not required_phases:
        add_missing(
            "scenario.conops.operational_link_data_phases",
            "Define an operations or commissioning ConOps phase with link/data responsibility.",
        )
    if not commandability_phases:
        add_missing(
            "scenario.conops.commandability_roles",
            "Assign an explicit operator to a link-bearing operational ConOps phase.",
        )
    if not payload_comms_phases:
        add_missing(
            "scenario.conops.payload_data_services",
            "Declare a non-none data service on an operational payload/comms phase.",
        )

    link = system_evidence.comms_link_margin
    link_margin = _as_float(link.values.get("margin_dB")) if link is not None else None
    if link is None:
        add_missing(
            "system.comms_link_margin",
            "Run system.comms_link_margin for the active command/link path.",
        )
    elif link.status != AnalysisStatus.valid:
        add_action("Resolve system.comms_link_margin before operational visibility can close.")
    elif link_margin is None:
        add_missing(
            "system.comms_link_margin.margin_dB",
            "Publish margin_dB in system.comms_link_margin.",
        )
    elif link_margin < 0:
        add_action("Recover non-negative command/link margin for the active path.")

    raw_run_context = run_metadata.get("run_context")
    run_context = (
        ScenarioRunContext.model_validate(raw_run_context)
        if raw_run_context is not None
        else None
    )
    if run_context is None:
        add_missing(
            "run_metadata.run_context",
            "Regenerate the active result store with an explicit ScenarioRunContext.",
        )

    source_result_ids = [
        *([visibility_record.id] if visibility_record is not None else []),
        *(
            [contact_basis.source_result_id]
            if contact_basis.source_result_id is not None
            else []
        ),
        *([link.id] if link is not None else []),
    ]
    assumptions = _unique_strings(
        item
        for record in (visibility_record, science_return, link)
        if record is not None
        for item in record.assumptions
    )
    limitations = _unique_strings(
        [
            *contact_basis.validation_errors,
            *(
                warning
                for record in (visibility_record, science_return, link)
                if record is not None
                for warning in record.warnings
            ),
        ]
    )

    geometry_verdict: Literal["CONTACT_AVAILABLE", "NO_CONTACT", "UNAVAILABLE"]
    if (
        visibility_record is not None
        and visibility_record.status == AnalysisStatus.valid
        and station_count > 0
        and geometry_projection_complete
    ):
        geometry_verdict = "CONTACT_AVAILABLE"
    elif (
        visibility_record is not None
        and visibility_record.status == AnalysisStatus.warning
        and station_count > 0
        and geometry_projection_complete
    ):
        geometry_verdict = "NO_CONTACT"
    else:
        geometry_verdict = "UNAVAILABLE"

    return VisibilityClosureResponse(
        run_context=run_context,
        operational_verdict="CLOSED" if not open_actions else "OPEN",
        confidence="medium" if not open_actions else "low",
        critical_blocker=open_actions[0] if open_actions else None,
        geometry_verdict=geometry_verdict,
        geometry_status=(visibility_record.status if visibility_record is not None else None),
        contact_windows_per_day=cadence,
        cadence_source=(
            "system.science_return.contact_windows_per_day"
            if cadence is not None
            else None
        ),
        required_conops_phase_ids=required_phases,
        commandability_coverage="COVERED" if commandability_phases else "OPEN",
        commandability_phase_ids=commandability_phases,
        payload_comms_coverage="COVERED" if payload_comms_phases else "OPEN",
        payload_comms_phase_ids=payload_comms_phases,
        geometry_result_id=visibility_record.id if visibility_record is not None else None,
        geometry_station_count=station_count,
        geometry_station_ids=(
            sorted(str(station_id) for station_id in station_summaries)
            if isinstance(station_summaries, dict)
            else []
        ),
        geometry_sample_basis=geometry_sample_basis,
        geometry_station_rows=geometry_station_rows,
        best_sample_contact_minutes=best_sample_contact_minutes,
        stations_with_contact_count=stations_with_contact_count,
        window_population_count=window_population_count,
        window_population_source=(
            "mission.visibility_contact_windows.station_summaries[*].window_count"
            if window_population_count is not None
            else None
        ),
        operational_period_days=operational_period_days,
        operational_period_source=(
            "system.science_return.mission_duration_days"
            if operational_period_days is not None
            else None
        ),
        time_basis=contact_basis.time_basis,
        contact_minutes_per_window=contact_minutes_per_window,
        contact_minutes_per_window_source=(
            "system.science_return.contact_duration_min"
            if contact_minutes_per_window is not None
            else None
        ),
        contact_minutes_per_day=contact_minutes_per_day,
        contact_minutes_per_day_source=(
            "system.science_return.contact_windows_per_day * "
            "system.science_return.contact_duration_min"
            if contact_minutes_per_day is not None
            else None
        ),
        link_result_id=link.id if link is not None else None,
        link_status=link.status if link is not None else None,
        link_margin_db=link_margin,
        science_return_result_id=contact_basis.source_result_id,
        data_return_result_id=contact_basis.source_result_id,
        data_return_status=science_return.status if science_return is not None else None,
        data_return_verdict=data_return_verdict,
        source_result_ids=source_result_ids,
        assumptions=assumptions,
        limitations=limitations,
        missing_inputs=missing_inputs,
        open_actions=open_actions,
    )


def _build_phase_rows(
    mission: dict[str, Any],
    *,
    mission_entry: dict[str, Any] | None = None,
    system_evidence: SystemPhysicalEvidenceResponse | None = None,
    self_contained_vehicle: bool = False,
    evidence_authority: Literal["scenario_definition", "legacy_adapter"],
    scenario_phases: list[dict[str, Any]] | None = None,
    legacy_adapter_id: str | None = None,
    terminal_dispositions: list[dict[str, Any]] | None = None,
) -> tuple[list[ConopsPhaseRow], list[str]]:
    notes: list[str] = []
    raw_phases, scenario_notes = _resolve_scenario_phase_template(
        mission=mission,
        evidence_authority=evidence_authority,
        scenario_phases=scenario_phases,
        legacy_adapter_id=legacy_adapter_id,
        terminal_dispositions=terminal_dispositions,
    )
    notes.extend(scenario_notes)
    phase_rows: list[ConopsPhaseRow] = []
    declared_phase_ids: set[str] = set()
    rolling_day: float | None = None
    for index, item in enumerate(raw_phases):
        if not isinstance(item, dict):
            continue
        phase_id = _string_or_none(item.get("id")) or f"phase-{index + 1}"
        declared_phase_ids.add(phase_id)
    for index, item in enumerate(raw_phases):
        if not isinstance(item, dict):
            continue
        item = dict(item)
        phase_id = _string_or_none(item.get("id")) or f"phase-{index + 1}"
        if system_evidence is not None:
            item.update(
                _phase_timing_values(
                    phase_id=phase_id,
                    mission_entry=mission_entry or {},
                    system_evidence=system_evidence,
                    self_contained_vehicle=self_contained_vehicle,
                )
            )
        concurrent_with = _string_or_none(item.get("concurrent_with"))
        _validate_concurrent_with_reference(
            phase_id=phase_id,
            concurrent_with=concurrent_with,
            phase_ids=declared_phase_ids,
        )
        label = _string_or_none(item.get("label")) or phase_id.replace("_", " ").title()
        phase_type = _string_or_none(item.get("phase_type"))
        timing_basis = _normalize_timing_basis(_string_or_none(item.get("timing_basis")))
        start_day = _as_float(item.get("start_day"))
        end_day = _as_float(item.get("end_day"))
        duration_days = _duration_days(item)
        if start_day is not None and end_day is not None:
            if end_day < start_day:
                notes.append(
                    f"Phase '{phase_id}' has end_day < start_day; using ordinal-only timing for this phase."
                )
                start_day = None
                end_day = None
            else:
                duration_days = end_day - start_day
                if timing_basis is None:
                    timing_basis = "actual"
                rolling_day = end_day
        elif duration_days is not None:
            concurrent_anchor = _concurrent_phase_anchor(
                phase_id=phase_id,
                concurrent_with=concurrent_with,
                phases=phase_rows,
            )
            if concurrent_anchor is not None and start_day is None and end_day is None:
                anchor_start = concurrent_anchor.start_day
                if anchor_start is not None:
                    start_day = anchor_start
                    end_day = start_day + duration_days
                    if concurrent_anchor.end_day is not None and end_day > concurrent_anchor.end_day:
                        end_day = concurrent_anchor.end_day
                    notes.append(
                        f"Phase '{phase_id}' is treated as concurrent with '{concurrent_anchor.phase_id}' and does not extend mission elapsed days."
                    )
            else:
                if rolling_day is None:
                    rolling_day = 0.0
                if start_day is None and end_day is None:
                    start_day = rolling_day
                    end_day = start_day + duration_days
                elif start_day is None and end_day is not None:
                    start_day = end_day - duration_days
                elif end_day is None and start_day is not None:
                    end_day = start_day + duration_days
                if end_day is not None:
                    rolling_day = end_day
            if timing_basis is None:
                timing_basis = "duration-derived"
        else:
            if timing_basis is None:
                timing_basis = "ordinal-only"
        if timing_basis == "ordinal-only" and start_day is None and end_day is None:
            notes.append(f"Phase '{phase_id}' has no mission-day bounds; showing phase-order timing.")
        linked_mode_ids = _string_list(item.get("linked_operational_states"))
        interface_focus = _string_list(item.get("interface_focus"))
        phase_values: dict[str, Any] = {
            "label": label,
            "owner": _string_or_none(item.get("owner")),
            "host_role": _string_or_none(item.get("host_role")),
            "payload_role": _string_or_none(item.get("payload_role")),
            "start_day": start_day,
            "end_day": end_day,
            "duration_days": duration_days,
            "duration_lower_days": _as_float(item.get("duration_lower_days")),
            "duration_upper_days": _as_float(item.get("duration_upper_days")),
            "timing_basis": timing_basis,
        }
        duration_basis = _string_or_none(item.get("duration_basis")) or "MISSION.yaml mission_phases declared duration"
        source_evidence_ids: list[str] = []
        if self_contained_vehicle:
            phase_values.update(_self_contained_phase_values(phase_id, phase_values))
        if system_evidence is not None and phase_id in {"orbit", "downlink_maintenance", "deorbit"}:
            duration_basis, source_evidence_ids = _phase_duration_basis(
                phase_id=phase_id,
                system_evidence=system_evidence,
            )
        phase_rows.append(
            ConopsPhaseRow(
                phase_id=phase_id,
                label=phase_values["label"],
                sequence_index=len(phase_rows),
                phase_type=phase_type,
                body_id=_string_or_none(item.get("body_id")),
                phase_kind=_string_or_none(item.get("phase_kind"))
                or _string_or_none(item.get("kind")),
                predecessor_ids=_string_list(
                    item.get("predecessor_ids", item.get("predecessors"))
                ),
                services=(
                    item.get("services")
                    if isinstance(item.get("services"), dict)
                    else None
                ),
                roles=(
                    item.get("roles")
                    if isinstance(item.get("roles"), dict)
                    else None
                ),
                start_day=phase_values["start_day"],
                end_day=phase_values["end_day"],
                duration_days=phase_values["duration_days"],
                duration_lower_days=phase_values["duration_lower_days"],
                duration_upper_days=phase_values["duration_upper_days"],
                timing_basis=phase_values["timing_basis"],
                owner=phase_values["owner"],
                host_role=phase_values["host_role"],
                payload_role=phase_values["payload_role"],
                entry_condition=_string_or_none(item.get("entry_condition")),
                exit_condition=_string_or_none(item.get("exit_condition")),
                linked_mode_ids=linked_mode_ids,
                interface_focus=interface_focus,
                duration_basis=duration_basis,
                source_evidence_ids=source_evidence_ids,
                recurring_activity=phase_id == "downlink_maintenance",
                source=_string_or_none(item.get("source"))
                or "mission.mission_phases",
            )
        )
    if system_evidence is not None:
        phase_rows = _apply_phase_resource_ledgers(
            phases=phase_rows,
            system_evidence=system_evidence,
        )
    if self_contained_vehicle:
        notes.append(
            "Self-contained vehicle ConOps uses the launch vehicle as the primary external interface; payload-to-platform services are internal vehicle functions."
        )
        notes.append(
            "Downlink / Vehicle Maintenance is a recurring activity across orbital operations; active contact time and data capacity are derived from the science-return evidence."
        )
    elif any(phase.recurring_activity for phase in phase_rows):
        notes.append(
            "Hosted downlink / maintenance is concurrent with science operations; its data and power evidence is derived from the selected host-service and science-return models."
        )
    return phase_rows, notes


def _resolve_scenario_phase_template(
    *,
    mission: dict[str, Any],
    evidence_authority: Literal["scenario_definition", "legacy_adapter"],
    scenario_phases: list[dict[str, Any]] | None,
    legacy_adapter_id: str | None,
    terminal_dispositions: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Resolve exactly one declared ConOps phase authority."""
    if evidence_authority == "legacy_adapter":
        if scenario_phases is not None:
            raise ValueError(
                "ConOps projection declares both scenario-definition authority "
                "and a legacy adapter"
            )
        if legacy_adapter_id != _LEGACY_CONOPS_ADAPTER_ID:
            raise ValueError(
                f"unsupported ConOps legacy adapter: {legacy_adapter_id!r}"
            )
        raw_phases = mission.get("mission_phases")
        if not isinstance(raw_phases, list) or not raw_phases:
            raise ValueError(
                "mission_phases_v1 requires a non-empty MISSION.yaml mission_phases list"
            )
        return raw_phases, [
            "MISSION.yaml mission_phases are projected through the explicit "
            "mission_phases_v1 legacy adapter.",
        ]
    if legacy_adapter_id is not None:
        raise ValueError(
            "scenario-definition ConOps authority cannot declare a legacy adapter"
        )
    if not isinstance(scenario_phases, list) or not scenario_phases:
        raise ValueError(
            "scenario-definition ConOps authority requires a non-empty compiled phase list"
        )
    decay_envelope_by_body = {
        str(row.get("body_id")): row.get("decay_envelope")
        for row in terminal_dispositions or []
        if isinstance(row, dict) and isinstance(row.get("decay_envelope"), dict)
    }
    resolved: list[dict[str, Any]] = []
    for phase in scenario_phases:
        if not isinstance(phase, dict):
            continue
        item = dict(phase)
        body_id = _string_or_none(phase.get("body_id"))
        kind = _string_or_none(phase.get("phase_kind")) or _string_or_none(
            phase.get("kind")
        )
        if kind == "natural_decay":
            envelope = decay_envelope_by_body.get(body_id) if body_id is not None else None
            lower_yr = (
                _as_float(envelope.get("duration_lower_yr"))
                if isinstance(envelope, dict)
                else None
            )
            upper_yr = (
                _as_float(envelope.get("duration_upper_yr"))
                if isinstance(envelope, dict)
                else None
            )
            item.update(
                duration_lower_days=(
                    lower_yr * 365.25 if lower_yr is not None else None
                ),
                duration_upper_days=(
                    upper_yr * 365.25 if upper_yr is not None else None
                ),
                timing_basis="no-data",
                duration_basis="mission.orbital_lifetime sensitivity range",
            )
        resolved.append(item)
    return resolved, [
        "ScenarioDefinition phases are the active ConOps authority; "
        "the global mission phase template is not projected.",
    ]


def _is_self_contained_vehicle(run_metadata: dict[str, Any]) -> bool:
    features = run_metadata.get("selected_scenario_features")
    feature_set = {str(feature) for feature in features} if isinstance(features, list) else set()
    controls = run_metadata.get("scenario_parameter_controls")
    has_external_platform_control = isinstance(controls, list) and any(
        isinstance(control, dict)
        and control.get("selection_field") == "selected_host_platform_key"
        for control in controls
    )
    return (
        not has_external_platform_control
        and "uses_onboard_power" in feature_set
        and "uses_provider_supplied_service" not in feature_set
    )


def _self_contained_phase_values(
    phase_id: str,
    current: dict[str, Any],
) -> dict[str, Any]:
    overrides: dict[str, dict[str, Any]] = {
        "integration": {
            "owner": "vehicle_systems",
            "host_role": "Launch-vehicle mechanical and electrical ICD authority",
            "payload_role": "Internal payload-to-vehicle integration and verification",
        },
        "payload_hold": {
            "owner": "vehicle_operations",
            "host_role": "Launch-site storage and handling constraints",
            "payload_role": "Integrated vehicle survival monitoring and housekeeping",
        },
        "launch_campaign": {
            "host_role": "Launch-vehicle and range readiness authority",
            "payload_role": "Integrated vehicle arming and return-safe checks",
        },
        "launch": {
            "host_role": "Launch-vehicle ascent and loads authority",
            "payload_role": "Integrated vehicle protected transit state",
        },
        "separation": {
            "owner": "launch_provider",
            "host_role": "Launch-vehicle separation and tip-off authority",
            "payload_role": "Integrated vehicle safe-state preservation and acquisition",
        },
        "host_commissioning": {
            "label": "Vehicle Commissioning",
            "owner": "vehicle_operations",
            "host_role": "Onboard bus, ADCS, power, thermal, and communications checkout",
            "payload_role": "Internal payload services handoff",
        },
        "payload_commissioning": {
            "host_role": "Onboard vehicle provides power, thermal control, and telemetry",
            "payload_role": "Payload precheck and commissioning",
        },
        "orbit": {
            "host_role": "Onboard bus provides power, thermal control, ADCS, and communications",
            "payload_role": "Payload operations and data collection",
        },
        "downlink_maintenance": {
            "label": "Downlink / Vehicle Maintenance",
            "owner": "vehicle_operations",
            "host_role": "Onboard communications, storage, and ground-contact scheduling",
            "payload_role": "Telemetry, data return, and internal maintenance actions",
        },
        "deorbit_preparation": {
            "owner": "vehicle_operations",
            "host_role": "Onboard propulsion, GNC, power, and targeting authority",
            "payload_role": "Payload safing and return preparation",
        },
    }
    return {**current, **overrides.get(phase_id, {})}


def _phase_timing_values(
    *,
    phase_id: str,
    mission_entry: dict[str, Any],
    system_evidence: SystemPhysicalEvidenceResponse | None,
    self_contained_vehicle: bool = False,
) -> dict[str, Any]:
    mission_duration_days = _as_float(mission_entry.get("mission_duration_days"))
    if phase_id in {"orbit", "downlink_maintenance"} and mission_duration_days is not None:
        return {
            "duration_days": mission_duration_days,
            "duration_hrs": None,
            "duration_min": None,
            "timing_basis": "duration-derived",
        }
    if phase_id == "downlink_maintenance" and self_contained_vehicle:
        return {
            "duration_days": None,
            "duration_hrs": None,
            "duration_min": None,
            "timing_basis": "no-data",
        }
    if phase_id != "deorbit" or system_evidence is None or system_evidence.deorbit_disposal is None:
        return {}
    values = system_evidence.deorbit_disposal.values
    execution_model = str(values.get("deorbit_execution_model") or "")
    if execution_model == "continuous_low_thrust_spiral":
        spiral_days = _as_float(values.get("spiral_duration_days"))
        if spiral_days is not None and spiral_days > 0.0:
            return {
                "duration_days": spiral_days,
                "duration_hrs": None,
                "duration_min": None,
                "timing_basis": "duration-derived",
            }
    burn_s = _as_float(values.get("burn_duration_total_s"))
    coast_min = _as_float(values.get("coast_duration_min"))
    if burn_s is None and coast_min is None:
        return {}
    return {
        "duration_days": max(0.0, (burn_s or 0.0) / 86400.0 + (coast_min or 0.0) / 1440.0),
        "duration_hrs": None,
        "duration_min": None,
        "timing_basis": "duration-derived",
    }


def _phase_duration_basis(
    *,
    phase_id: str,
    system_evidence: SystemPhysicalEvidenceResponse | None,
) -> tuple[str, list[str]]:
    if phase_id == "orbit":
        return "Selected mission's declared science-orbit duration", []
    if phase_id == "downlink_maintenance":
        return (
            "Recurring across orbital operations; contact duty derives from link cadence and mission duration",
            ["system.science_return"],
        )
    if phase_id == "deorbit" and system_evidence and system_evidence.deorbit_disposal:
        execution_model = str(
            system_evidence.deorbit_disposal.values.get("deorbit_execution_model") or ""
        )
        if execution_model == "continuous_low_thrust_spiral":
            return "Low-thrust spiral duration from selected propulsion thrust and vehicle mass", [
                "mission.deorbit_disposal"
            ]
        return "Selected-propulsion burn duration plus propagated coast to EIP", [
            "mission.deorbit_disposal"
        ]
    return "MISSION.yaml mission_phases declared screening duration", []


def _sum_numeric_mapping(value: Any) -> float | None:
    if not isinstance(value, dict):
        return None
    numbers = [float(item) for item in value.values() if isinstance(item, (int, float))]
    return float(sum(numbers)) if numbers else None


def _apply_phase_resource_ledgers(
    *,
    phases: list[ConopsPhaseRow],
    system_evidence: SystemPhysicalEvidenceResponse,
) -> list[ConopsPhaseRow]:
    power_values = system_evidence.power_budget.values if system_evidence.power_budget else {}
    science_values = (
        system_evidence.science_return_result.values
        if system_evidence.science_return_result
        else {}
    )
    available_power_w = _as_float(power_values.get("kit_power_budget_W"))
    average_power_w = _as_float(power_values.get("average_power_W"))
    raw_power_modes = power_values.get("power_modes")
    power_modes = {
        str(row.get("mode_id")): row
        for row in raw_power_modes
        if isinstance(row, dict) and row.get("mode_id")
    } if isinstance(raw_power_modes, list) else {}
    def power_mode_for_phase(phase_id: str, phase_type: str | None) -> str | None:
        candidates = (
            ["deorbit_propulsion", "safe"]
            if phase_id == "deorbit"
            else ["comms_pass", "nominal_science"]
            if phase_id == "downlink_maintenance"
            else ["nominal_science", "commissioning"]
            if phase_id in {"orbit", "payload_commissioning", "host_commissioning"}
            or phase_type in {"commissioning", "operations"}
            else ["safe"]
        )
        return next((mode_id for mode_id in candidates if mode_id in power_modes), None)
    generated_mb = _sum_numeric_mapping(science_values.get("generated_mb_by_tier"))
    mission_duration_days = _as_float(science_values.get("mission_duration_days"))
    rate_kbps = _as_float(science_values.get("downlink_rate_kbps"))
    windows_per_day = _as_float(science_values.get("contact_windows_per_day"))
    contact_duration_min = _as_float(science_values.get("contact_duration_min"))
    downlink_capacity_mb = None
    if (
        rate_kbps is not None
        and windows_per_day is not None
        and contact_duration_min is not None
        and mission_duration_days is not None
    ):
        downlink_capacity_mb = (
            rate_kbps
            * windows_per_day
            * contact_duration_min
            * 60.0
            * mission_duration_days
            / 8000.0
        )
    updated: list[ConopsPhaseRow] = []
    for phase in phases:
        focus = set(phase.interface_focus)
        has_power_focus = not focus or "power" in focus
        has_link_data_focus = not focus or bool({"link", "data"} & focus)
        power_mode_id = power_mode_for_phase(phase.phase_id, phase.phase_type)
        power_mode = power_modes.get(power_mode_id or "") or {}
        average_mode_w = _as_float(power_mode.get("average_w"))
        if average_mode_w is None:
            average_mode_w = _as_float(power_mode.get("total_w"))
        peak_mode_w = _as_float(power_mode.get("peak_w"))
        if peak_mode_w is None:
            peak_mode_w = _as_float(power_mode.get("total_w"))
        if average_mode_w is None and phase.phase_type in {"commissioning", "operations"}:
            average_mode_w = average_power_w
        demand_w = peak_mode_w if has_power_focus else None
        phase_generated_mb = generated_mb if has_link_data_focus else None
        phase_downlink_mb = (
            downlink_capacity_mb if has_link_data_focus else None
        )
        source_ids = list(phase.source_evidence_ids)
        if demand_w is not None and "system.power_budget" not in source_ids:
            source_ids.append("system.power_budget")
        if phase_generated_mb is not None and "system.science_return" not in source_ids:
            source_ids.append("system.science_return")
        updated.append(
            phase.model_copy(
                update={
                    "source_evidence_ids": source_ids,
                    "power_mode_id": power_mode_id if has_power_focus else None,
                    "power_average_w": average_mode_w if has_power_focus else None,
                    "power_peak_w": peak_mode_w if has_power_focus else None,
                    "power_demand_w": demand_w,
                    "power_available_w": available_power_w if has_power_focus else None,
                    "power_margin_w": (
                        available_power_w - demand_w
                        if available_power_w is not None and demand_w is not None
                        else None
                    ),
                    "data_generated_mb": phase_generated_mb,
                    "downlink_capacity_mb": phase_downlink_mb,
                    "data_margin_mb": (
                        phase_downlink_mb - phase_generated_mb
                        if phase_downlink_mb is not None and phase_generated_mb is not None
                        else None
                    ),
                }
            )
        )
    return updated


def _build_mode_rows(
    *,
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
    phases: list[ConopsPhaseRow],
    selected_architecture: str,
    strict_phase_validation: bool = True,
) -> tuple[list[ConopsModeRow], list[str]]:
    notes: list[str] = []
    phase_ids = [phase.phase_id for phase in phases]
    sysml_modes, sysml_mode_source = _load_sysml_modes_for_architecture(selected_architecture)
    if sysml_modes:
        if strict_phase_validation:
            _validate_active_in_phase_references(
                modes=sysml_modes,
                phase_ids=phase_ids,
                source=sysml_mode_source or "system mode catalogue",
            )
        else:
            unavailable = sorted(
                {
                    phase_id
                    for mode in sysml_modes
                    for phase_id in mode.active_in_phases
                    if phase_id not in phase_ids
                }
            )
            if unavailable:
                notes.append(
                    "Scenario-native passive-decay ConOps excludes system modes tied to unavailable "
                    f"controlled-recovery phases: {', '.join(unavailable)}."
                )
            sysml_modes = [
                mode.model_copy(
                    update={
                        "active_in_phases": [
                            phase_id for phase_id in mode.active_in_phases if phase_id in phase_ids
                        ]
                    }
                )
                for mode in sysml_modes
            ]
        unplaced_sysml = sorted(mode.id for mode in sysml_modes if len(mode.active_in_phases) == 0)
        if unplaced_sysml:
            notes.append(
                "System modes with no active_in_phases occupancy: "
                + ", ".join(unplaced_sysml)
                + "."
            )
    operational_states, used_shared_operational_states = _resolve_operational_states(
        mission=mission,
        mission_entry=mission_entry,
    )
    if not isinstance(operational_states, list):
        if any(phase.linked_mode_ids for phase in phases):
            raise ValueError(
                "MISSION operational_states block is missing while mission_phases "
                "declare linked_operational_states."
            )
        notes.append("No mission operational_states block is available for ConOps mode linking.")
        return [], notes
    if used_shared_operational_states:
        notes.append(
            "ConOps mode source uses shared operational_states from mission catalogue because "
            "the selected mission entry does not declare an operational_states block."
        )
    state_by_name: dict[str, dict[str, Any]] = {}
    for item in operational_states:
        if not isinstance(item, dict):
            continue
        name = _string_or_none(item.get("name"))
        if name:
            state_by_name[name] = item
    phase_links: dict[str, list[str]] = {}
    has_explicit_links = False
    for phase in phases:
        if not phase.linked_mode_ids:
            continue
        has_explicit_links = True
        for mode_id in phase.linked_mode_ids:
            if mode_id not in state_by_name:
                raise ValueError(
                    f"mission_phases[{phase.phase_id}].linked_operational_states "
                    f"references unknown operational state '{mode_id}'."
                )
            phase_links.setdefault(mode_id, []).append(phase.phase_id)

    if not has_explicit_links:
        notes.append(
            "No explicit linked_operational_states found; mode-to-phase linkage is inferred from mode names."
        )

    rows: list[ConopsModeRow] = []
    unplaced: list[str] = []
    for index, (mode_id, state) in enumerate(state_by_name.items(), start=1):
        active_phase_ids = phase_links.get(mode_id, [])
        if not active_phase_ids:
            active_phase_ids = _infer_mode_phase_ids(mode_id, phase_ids)
        if not active_phase_ids:
            unplaced.append(mode_id)
        exit_conditions = _exit_conditions(state.get("exit_conditions"))
        rows.append(
            ConopsModeRow(
                mode_id=mode_id,
                mode_label=_string_or_none(state.get("description")) or mode_id,
                mode_type=_mode_type(mode_id, _string_or_none(state.get("criticality"))),
                active_phase_ids=active_phase_ids,
                criticality=_string_or_none(state.get("criticality")),
                thermal_state=_mode_thermal_state(mode_id),
                power_state=_mode_power_state(mode_id),
                comms_state=_mode_comms_state(mode_id),
                actions=_string_or_none(state.get("actions")),
                entry_condition=_string_or_none(state.get("entry_condition")),
                exit_conditions=exit_conditions,
                evidence_source="MISSION operational_states",
            )
        )
    if unplaced:
        notes.append(
            "Unplaced operational states without phase linkage: "
            + ", ".join(sorted(unplaced))
            + "."
        )
    rows.sort(key=lambda row: _mode_sort_key(row, phase_ids))
    return rows, notes


def _build_interface_rows(
    *,
    phases: list[ConopsPhaseRow],
    compatibility_rows: list[CompatibilityRow],
) -> list[ConopsInterfaceRow]:
    phase_ids = [phase.phase_id for phase in phases]
    rows: list[ConopsInterfaceRow] = []
    for row in compatibility_rows:
        target_phases = _interface_phase_targets(area=row.area, phase_ids=phase_ids)
        if not target_phases and phase_ids:
            target_phases = [phase_ids[0]]
        for phase_id in target_phases:
            rows.append(
                ConopsInterfaceRow(
                    key=f"{phase_id}:{row.area}",
                    phase_id=phase_id,
                    interface_area=row.label,
                    payload_demand=row.payload_demand,
                    host_or_provider_authority=row.platform_basis,
                    compatibility_area=row.area,
                    state=row.state,
                    display_state=row.display_state,
                    is_backed=row.is_backed,
                    impact=row.performance_impact or row.limiting_factor,
                    evidence_result_id=row.evidence_result_id,
                    route=row.route,
                    action_to_close=row.action_to_close,
                )
            )
    return rows


def _build_trace_links(
    *,
    phases: list[ConopsPhaseRow],
    modes: list[ConopsModeRow],
    trace_rows: list[Any],
    declared_trace_phase_ids: dict[str, list[str]] | None = None,
) -> list[ConopsTraceLinkRow]:
    phase_ids = [phase.phase_id for phase in phases]
    if declared_trace_phase_ids is not None:
        _validate_declared_trace_phase_ids(
            declared_trace_phase_ids=declared_trace_phase_ids,
            phase_ids=phase_ids,
            trace_rows=trace_rows,
        )
    mode_by_phase: dict[str, list[str]] = {phase_id: [] for phase_id in phase_ids}
    for mode in modes:
        for phase_id in mode.active_phase_ids:
            mode_by_phase.setdefault(phase_id, []).append(mode.mode_id)
    rows: list[ConopsTraceLinkRow] = []
    for trace in trace_rows:
        key = _string_or_none(getattr(trace, "key", None))
        if key is None:
            continue
        if declared_trace_phase_ids is None:
            selected_phase_ids = _trace_phase_ids(trace=trace, phase_ids=phase_ids)
        else:
            selected_phase_ids = [
                phase_id
                for phase_id in declared_trace_phase_ids.get(key, [])
                if phase_id in phase_ids
            ]
        if not selected_phase_ids:
            if declared_trace_phase_ids is None:
                selected_phase_ids = phase_ids
            else:
                continue
        for phase_id in selected_phase_ids:
            linked_modes = mode_by_phase.get(phase_id) or []
            rows.append(
                ConopsTraceLinkRow(
                    key=f"{key}:{phase_id}",
                    phase_id=phase_id,
                    mode_id=linked_modes[0] if linked_modes else None,
                    function_label=_string_or_none(getattr(trace, "function_label", None))
                    or "function not stated",
                    logical_label=_string_or_none(getattr(trace, "logical_label", None))
                    or "logical element not stated",
                    physical_label=_string_or_none(getattr(trace, "physical_label", None))
                    or "physical element not stated",
                    requirement_ids=_string_list(getattr(trace, "requirement_ids", [])),
                    evidence_result_ids=_evidence_ids_from_trace(
                        _string_or_none(getattr(trace, "evidence", None))
                    ),
                    status=_normalize_state(_string_or_none(getattr(trace, "status", None))),
                    action_to_close=(
                        "Close function/logical/physical trace evidence for this phase."
                        if _normalize_state(_string_or_none(getattr(trace, "status", None))) != "valid"
                        else None
                    ),
                )
            )
    return rows


def _validate_declared_trace_phase_ids(
    *,
    declared_trace_phase_ids: dict[str, list[str]],
    phase_ids: list[str],
    trace_rows: list[Any],
) -> None:
    """Reject stale declared bindings in the resolved ConOps namespace.

    Descriptor bindings intentionally name generated ConOps phases (for example
    ``orbit``), not graph nodes (for example ``p_science``). This is therefore
    the first layer where both the resolved phases and real system trace keys are
    available for validation.
    """
    trace_keys = {
        key
        for trace in trace_rows
        if (key := _string_or_none(getattr(trace, "key", None))) is not None
    }
    declared_keys = set(declared_trace_phase_ids)
    unknown_trace_keys = sorted(declared_keys - trace_keys)
    if unknown_trace_keys:
        raise ValueError(
            "declared ConOps trace bindings reference unknown system trace keys: "
            f"{unknown_trace_keys}"
        )
    missing_trace_keys = sorted(trace_keys - declared_keys)
    if missing_trace_keys:
        raise ValueError(
            "declared ConOps trace bindings are missing system trace keys: "
            f"{missing_trace_keys}"
        )
    resolved_phase_ids = set(phase_ids)
    for trace_key, declared_phase_ids in declared_trace_phase_ids.items():
        unknown_phase_ids = sorted(set(declared_phase_ids) - resolved_phase_ids)
        if unknown_phase_ids:
            raise ValueError(
                f"declared ConOps trace binding {trace_key!r} references unknown "
                f"resolved phase IDs: {unknown_phase_ids}"
            )


def _build_timeline_rows(
    *,
    phases: list[ConopsPhaseRow],
    interface_rows: list[ConopsInterfaceRow],
) -> list[ConopsTimelineRow]:
    rows: list[ConopsTimelineRow] = []
    by_phase: dict[str, list[ConopsInterfaceRow]] = {}
    for row in interface_rows:
        by_phase.setdefault(row.phase_id, []).append(row)
    for phase in phases:
        phase_rows = by_phase.get(phase.phase_id, [])
        rows.append(
            ConopsTimelineRow(
                id=f"phase-{phase.phase_id}",
                label=phase.label,
                lane=_phase_lane(phase),
                phase_index_start=phase.sequence_index,
                phase_index_end=phase.sequence_index + 1,
                start_day=phase.start_day,
                end_day=phase.end_day,
                timing_basis=phase.timing_basis,
                mode=phase.label,
                state=_phase_state(phase_rows),
                related_areas=sorted({row.compatibility_area for row in phase_rows}),
                evidence_result_id=_first_evidence_id(phase_rows),
                duration_basis=phase.duration_basis,
                source_evidence_ids=phase.source_evidence_ids,
                power_demand_w=phase.power_demand_w,
                power_available_w=phase.power_available_w,
                data_generated_mb=phase.data_generated_mb,
                downlink_capacity_mb=phase.downlink_capacity_mb,
                recurring_activity=phase.recurring_activity,
            )
        )
    return rows


def _timing_quality_notes(phases: list[ConopsPhaseRow]) -> list[str]:
    if not phases:
        return ["No mission phases are available for timeline assembly."]
    bases = {phase.timing_basis for phase in phases}
    if bases == {"ordinal-only"}:
        return ["Timeline axis is phase order only; mission-day bounds are unavailable."]
    if "ordinal-only" in bases and len(bases) > 1:
        return ["Timeline uses mixed timing basis: mission-day and phase-order segments are both present."]
    return []


def _open_actions(rows: list[ConopsInterfaceRow]) -> list[str]:
    actions: list[str] = []
    for row in rows:
        if row.state not in {"warning", "blocked", "failed", "not_run"}:
            continue
        text = row.action_to_close or f"Close {row.interface_area} in phase {row.phase_id}."
        if text not in actions:
            actions.append(text)
    return actions


def _duration_days(phase: dict[str, Any]) -> float | None:
    days = _as_float(phase.get("duration_days"))
    hours = _as_float(phase.get("duration_hrs"))
    minutes = _as_float(phase.get("duration_min"))
    total = 0.0
    has_value = False
    if days is not None:
        total += days
        has_value = True
    if hours is not None:
        total += hours / 24.0
        has_value = True
    if minutes is not None:
        total += minutes / 1440.0
        has_value = True
    if not has_value:
        return None
    return total


def _normalize_timing_basis(value: str | None) -> str | None:
    if value in _VALID_TIMING_BASIS:
        return value
    return None


def _exit_conditions(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    values: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            condition = _string_or_none(item.get("condition"))
            next_state = _string_or_none(item.get("next_state"))
            if condition and next_state:
                values.append(f"{condition} -> {next_state}")
            elif condition:
                values.append(condition)
        elif isinstance(item, str) and item.strip():
            values.append(item.strip())
    return values


def _infer_mode_phase_ids(mode_id: str, phase_ids: list[str]) -> list[str]:
    token = mode_id.lower()
    if any(key in token for key in ("return", "entry", "descent", "recovery", "deorbit")):
        return [phase for phase in phase_ids if phase in {"deorbit", "entry", "descent", "recovery"}]
    if any(key in token for key in ("fault", "abort", "safe")):
        selected = [phase for phase in phase_ids if phase in {"orbit", "deorbit", "entry"}]
        return selected or ([phase_ids[-1]] if phase_ids else [])
    if "launch" in token:
        return [phase for phase in phase_ids if phase == "launch"]
    if "commission" in token:
        return [phase for phase in phase_ids if phase in {"host_commissioning", "payload_commissioning", "orbit"}]
    if "downlink" in token or "link" in token:
        return [phase for phase in phase_ids if phase in {"orbit", "downlink_maintenance", "payload_commissioning"}]
    return [phase for phase in phase_ids if phase in {"orbit", "payload_commissioning", "downlink_maintenance"}] or []


def _mode_sort_key(row: ConopsModeRow, phase_ids: list[str]) -> tuple[int, str]:
    if row.active_phase_ids:
        first = row.active_phase_ids[0]
        if first in phase_ids:
            return (phase_ids.index(first), row.mode_id)
    return (len(phase_ids) + 1, row.mode_id)


def _mode_type(mode_id: str, criticality: str | None) -> str:
    token = mode_id.lower()
    if any(key in token for key in ("fault", "abort", "safe")):
        return "safety"
    if any(key in token for key in ("downlink", "link", "telemetry")):
        return "comms"
    if criticality == "critical":
        return "safety"
    return "payload"


def _mode_thermal_state(mode_id: str) -> str:
    token = mode_id.lower()
    if any(key in token for key in ("idle", "hold", "precheck", "prime", "mix", "exchange", "postcheck")):
        return "37 C +/- 2 C control active"
    if any(key in token for key in ("fault", "abort", "safe", "return")):
        return "survival thermal hold"
    return "thermal state not declared"


def _mode_power_state(mode_id: str) -> str:
    token = mode_id.lower()
    if "exchange" in token or "prime" in token:
        return "peak payload duty-cycle"
    if any(key in token for key in ("fault", "abort", "safe", "return")):
        return "reduced-power preserve state"
    return "nominal payload power draw"


def _mode_comms_state(mode_id: str) -> str:
    token = mode_id.lower()
    if "postcheck" in token:
        return "science + summary downlink"
    if any(key in token for key in ("fault", "abort", "safe", "return")):
        return "minimum telemetry heartbeat"
    return "housekeeping telemetry"


def _interface_phase_targets(*, area: str, phase_ids: list[str]) -> list[str]:
    if not phase_ids:
        return []
    if area in {"mass", "volume"}:
        return _first_present(phase_ids, ["integration", "launch_campaign", "launch", phase_ids[0]])
    if area == "mechanical":
        return _first_present(phase_ids, ["integration", "launch", "separation", phase_ids[0]])
    if area in {"thermal", "power", "link", "data", "operations"}:
        return _first_present(
            phase_ids,
            ["payload_commissioning", "bio_ops", "orbit", phase_ids[min(1, len(phase_ids) - 1)]],
        )
    if area == "timing":
        return _first_present(phase_ids, ["orbit", "deorbit_preparation", "deorbit"])
    if area == "deorbit":
        return _first_present(phase_ids, ["deorbit_preparation", "deorbit", "entry"])
    return [phase_ids[0]]


def _first_present(phase_ids: list[str], candidates: list[str]) -> list[str]:
    for candidate in candidates:
        if candidate in phase_ids:
            return [candidate]
    return []


def _trace_phase_ids(*, trace: Any, phase_ids: list[str]) -> list[str]:
    blob = " ".join(
        part
        for part in [
            _string_or_none(getattr(trace, "function_label", None)),
            _string_or_none(getattr(trace, "logical_label", None)),
            _string_or_none(getattr(trace, "physical_label", None)),
            _string_or_none(getattr(trace, "evidence", None)),
        ]
        if part
    ).lower()
    if any(key in blob for key in ("deorbit", "entry", "descent", "recovery", "survival")):
        selected = [phase for phase in phase_ids if phase in {"deorbit", "entry", "descent", "recovery"}]
        if selected:
            return selected
    if any(key in blob for key in ("comms", "downlink", "telemetry", "link")):
        selected = [
            phase
            for phase in phase_ids
            if phase in {"orbit", "payload_commissioning", "downlink_maintenance"}
        ]
        if selected:
            return selected
    if any(key in blob for key in ("thermal", "payload", "fluid", "bio")):
        selected = [phase for phase in phase_ids if phase in {"orbit", "payload_commissioning"}]
        if selected:
            return selected
    return []


def _concurrent_phase_anchor(
    *,
    phase_id: str,
    concurrent_with: str | None,
    phases: list[ConopsPhaseRow],
) -> ConopsPhaseRow | None:
    if concurrent_with is None:
        return None
    anchor = next((phase for phase in phases if phase.phase_id == concurrent_with), None)
    if anchor is None:
        raise ValueError(
            f"mission_phases[{phase_id}].concurrent_with references phase '{concurrent_with}' "
            "before its mission-day timing is resolved."
        )
    if anchor.start_day is None or anchor.end_day is None:
        raise ValueError(
            f"mission_phases[{phase_id}].concurrent_with references phase '{concurrent_with}' "
            "without mission-day bounds."
        )
    return anchor


def _validate_concurrent_with_reference(
    *,
    phase_id: str,
    concurrent_with: str | None,
    phase_ids: set[str],
) -> None:
    if concurrent_with is None:
        return
    if concurrent_with not in phase_ids:
        raise ValueError(
            f"mission_phases[{phase_id}].concurrent_with references unknown phase '{concurrent_with}'."
        )
    if concurrent_with == phase_id:
        raise ValueError(
            f"mission_phases[{phase_id}].concurrent_with cannot reference the phase itself."
        )


def _resolve_operational_states(
    *,
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
) -> tuple[list[Any] | None, bool]:
    entry_states = mission_entry.get("operational_states")
    if isinstance(entry_states, list):
        return entry_states, False
    mission_states = mission.get("operational_states")
    if isinstance(mission_states, list):
        return mission_states, True
    mission_rows = mission.get("missions")
    if isinstance(mission_rows, list):
        for row in mission_rows:
            if not isinstance(row, dict):
                continue
            candidate = row.get("operational_states")
            if isinstance(candidate, list):
                return candidate, True
    return None, False


def _load_sysml_modes_for_architecture(
    selected_architecture: str,
) -> tuple[list[OperationalMode], str | None]:
    path = _SYSTEM_MODES_CATALOGUE_BY_ARCHITECTURE.get(selected_architecture)
    if path is None:
        return [], None
    if not path.is_file():
        return [], None
    try:
        payload = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"Unable to parse SysML modes catalogue {path.as_posix()}.") from exc
    raw_modes = payload.get("modes")
    if not isinstance(raw_modes, list):
        return [], path.as_posix()
    modes: list[OperationalMode] = []
    for index, item in enumerate(raw_modes):
        if not isinstance(item, dict):
            continue
        try:
            modes.append(OperationalMode.model_validate(item))
        except Exception as exc:
            raise ValueError(
                f"Invalid mode entry at {path.as_posix()} index {index}: {exc}"
            ) from exc
    return modes, path.as_posix()


def _validate_active_in_phase_references(
    *,
    modes: list[OperationalMode],
    phase_ids: list[str],
    source: str,
) -> None:
    invalid: list[str] = []
    for mode in modes:
        for phase_id in mode.active_in_phases:
            if phase_id not in phase_ids:
                invalid.append(f"{mode.id}->{phase_id}")
    if invalid:
        raise ValueError(
            "OperationalMode.active_in_phases references unknown mission phase ids: "
            + ", ".join(sorted(invalid))
            + f" (source: {source})"
        )


def _phase_lane(phase: ConopsPhaseRow) -> str:
    token = f"{phase.phase_id} {phase.label} {phase.phase_type or ''}".lower()
    if any(key in token for key in ("integration", "hold", "campaign")):
        return "ground"
    if any(key in token for key in ("launch", "separation")):
        return "launch"
    if any(key in token for key in ("commission", "orbit", "bio", "downlink")):
        return "operations"
    if any(key in token for key in ("deorbit", "entry", "descent", "recovery", "handover")):
        return "return"
    return "operations"


def _phase_state(rows: list[ConopsInterfaceRow]) -> str:
    if not rows:
        return "not_run"
    states = {row.state for row in rows}
    if "failed" in states:
        return "failed"
    if "blocked" in states:
        return "blocked"
    if "warning" in states:
        return "warning"
    if "valid" in states and states <= {"valid"}:
        return "valid"
    if "not_run" in states:
        return "not_run"
    return "not_run"


def _first_evidence_id(rows: list[ConopsInterfaceRow]) -> str | None:
    for row in rows:
        if row.evidence_result_id:
            return row.evidence_result_id
    return None


def _evidence_ids_from_trace(evidence: str | None) -> list[str]:
    if evidence is None:
        return []
    parts = [part.strip() for part in evidence.split("+")]
    return [part for part in parts if part]


def _normalize_state(value: str | None) -> str:
    if value in _VALID_COMPATIBILITY_STATES:
        return value
    return "not_run"


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return None


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    rows: list[str] = []
    for item in value:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped:
                rows.append(stripped)
    return rows


def _unique_strings(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in values if value.strip()))


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        parsed = float(value)
    else:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _nonnegative_float(value: Any) -> float | None:
    parsed = _as_float(value)
    return parsed if parsed is not None and parsed >= 0.0 else None


def _window_population_count(station_summaries: Any) -> int | None:
    """Return the complete geometry-sample population, never a partial sum."""
    if not isinstance(station_summaries, dict):
        return None
    population = 0
    for summary in station_summaries.values():
        if not isinstance(summary, dict):
            return None
        count = _nonnegative_float(summary.get("window_count"))
        if count is None or not count.is_integer():
            return None
        population += int(count)
    return population


def _nonnegative_int(value: Any) -> int | None:
    parsed = _nonnegative_float(value)
    if parsed is None or not parsed.is_integer():
        return None
    return int(parsed)


def _visibility_station_rows(
    station_summaries: Any,
) -> tuple[list[VisibilityStationGeometryRow], list[str]]:
    """Project station rows without fabricating missing values or daily rates."""
    if not isinstance(station_summaries, dict):
        return [], []

    rows: list[VisibilityStationGeometryRow] = []
    missing_inputs: list[str] = []
    for raw_station_id, raw_summary in station_summaries.items():
        station_id = str(raw_station_id).strip()
        if not station_id or not isinstance(raw_summary, dict):
            missing_inputs.append(
                "mission.visibility_contact_windows.station_summaries"
            )
            continue

        sample_contact_minutes = _nonnegative_float(
            raw_summary.get("total_contact_min")
        )
        sample_window_count = _nonnegative_int(raw_summary.get("window_count"))
        max_elevation_deg = _nonnegative_float(raw_summary.get("max_elevation_deg"))
        if max_elevation_deg is not None and max_elevation_deg > 90.0:
            max_elevation_deg = None
        for value, field in (
            (sample_contact_minutes, "total_contact_min"),
            (sample_window_count, "window_count"),
            (max_elevation_deg, "max_elevation_deg"),
        ):
            if value is None:
                missing_inputs.append(
                    "mission.visibility_contact_windows."
                    f"station_summaries[{station_id}].{field}"
                )
        rows.append(
            VisibilityStationGeometryRow(
                station_id=station_id,
                sample_contact_minutes=sample_contact_minutes,
                sample_window_count=sample_window_count,
                max_elevation_deg=max_elevation_deg,
            )
        )

    rows.sort(
        key=lambda row: (
            -(row.sample_contact_minutes or 0.0),
            row.station_id,
        )
    )
    return rows, missing_inputs
