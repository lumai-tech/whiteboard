from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from process.platform.api.conops import build_conops_response as _build_conops_response
from process.platform.api.models import (
    CompatibilityRow,
    ConopsResponse,
    SystemPhysicalEvidenceResponse,
    SystemTraceRow,
    VisibilityClosureResponse,
)
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.system_architecture_schema import OperationalMode


def build_conops_response(**kwargs: Any) -> ConopsResponse:
    """Exercise the explicitly named MISSION.yaml compatibility adapter."""
    kwargs.setdefault("evidence_authority", "legacy_adapter")
    kwargs.setdefault("legacy_adapter_id", "mission_phases_v1")
    return _build_conops_response(**kwargs)


def _compatibility_rows() -> list[CompatibilityRow]:
    return [
        CompatibilityRow(
            area="thermal",
            label="Thermal compatibility",
            criticality="critical",
            state="warning",
            is_backed=True,
            has_workaround=True,
            display_state="WORKAROUND",
            payload_demand="Maintain 37 C +/- 2 C",
            platform_basis="Host thermal authority partial",
            evidence_result_id="system.payload_thermal_control",
            route="/system/physical-closure",
            action_to_close="Close thermal ICD authority.",
        ),
        CompatibilityRow(
            area="deorbit",
            label="Deorbit compatibility",
            criticality="critical",
            state="valid",
            is_backed=True,
            has_workaround=False,
            display_state="PASS",
            payload_demand="Disposal execution",
            platform_basis="Host deorbit authority",
            evidence_result_id="mission.deorbit_disposal",
            route="/safety/reentry-safety",
            action_to_close="Maintain deorbit authority trace.",
        ),
    ]


def _result(
    result_id: str,
    values: dict[str, object],
    *,
    status: AnalysisStatus = AnalysisStatus.valid,
    assumptions: list[str] | None = None,
    warnings: list[str] | None = None,
) -> AnalysisResultRecord:
    return AnalysisResultRecord(
        id=result_id,
        module_id=f"{result_id}.low",
        status=status,
        values=values,
        assumptions=assumptions or [],
        warnings=warnings or [],
    )


def _minimal_conops_arguments() -> dict[str, Any]:
    return {
        "uq_mode": "distribution",
        "run_metadata": {},
        "stack_metadata": {},
        "mission": {"mission_phases": [{"id": "orbit", "label": "Orbit"}]},
        "mission_entry": {"operational_states": []},
        "system_evidence": SystemPhysicalEvidenceResponse(),
        "compatibility_rows": [],
    }


def _active_run_context() -> dict[str, object]:
    digest = "a" * 64
    return {
        "kind": "active_workspace",
        "run_id": "wsr-visibility-contract",
        "scenario_key": "hosted_reentry",
        "scenario_configuration": "data_only",
        "selection_digest": digest,
        "dependency_digests": [digest],
    }


def test_visibility_closure_contract_is_strict_and_bounds_daily_quantities() -> None:
    closure = VisibilityClosureResponse(
        run_context=_active_run_context(),
        geometry_verdict="CONTACT_AVAILABLE",
        geometry_status=AnalysisStatus.valid,
        geometry_station_count=1,
        geometry_station_ids=["Svalbard"],
        geometry_sample_basis="analysis_sample",
        geometry_station_rows=[
            {
                "station_id": "Svalbard",
                "sample_contact_minutes": 12.0,
                "sample_window_count": 4,
                "max_elevation_deg": 40.0,
            }
        ],
        time_basis="explicit_daily",
        contact_windows_per_day=4.0,
        source_result_ids=["mission.visibility_contact_windows"],
    )

    assert closure.schema_version == "1.0"
    assert closure.run_context is not None
    assert closure.run_context.kind == "active_workspace"
    assert closure.contact_minutes_per_day is None
    assert closure.missing_inputs == []
    no_contact = VisibilityClosureResponse(
        geometry_verdict="NO_CONTACT",
        geometry_status=AnalysisStatus.warning,
    )
    assert no_contact.geometry_verdict == "NO_CONTACT"
    assert no_contact.operational_verdict == "OPEN"

    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        VisibilityClosureResponse(contact_windows_per_day=-1.0)
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        VisibilityClosureResponse.model_validate({"client_derived_cadence": 4.0})
    with pytest.raises(ValidationError, match="active workspace run context"):
        VisibilityClosureResponse(
            run_context={
                **_active_run_context(),
                "kind": "exploratory_child",
                "scenario_configuration": None,
                "body_id": "return-vehicle",
            }
        )
    with pytest.raises(ValidationError, match="requires valid, sample-scoped"):
        VisibilityClosureResponse(
            geometry_verdict="CONTACT_AVAILABLE",
            geometry_status=AnalysisStatus.warning,
        )
    with pytest.raises(ValidationError, match="requires complete geometry"):
        VisibilityClosureResponse(operational_verdict="CLOSED")


def test_legacy_conops_authority_is_explicit_in_the_response() -> None:
    payload = _build_conops_response(
        evidence_authority="legacy_adapter",
        legacy_adapter_id="mission_phases_v1",
        **_minimal_conops_arguments(),
    )

    assert payload.evidence_authority == "legacy_adapter"
    assert payload.legacy_adapter_id == "mission_phases_v1"
    assert any("explicit mission_phases_v1" in note for note in payload.data_quality_notes)


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        (
            {
                "evidence_authority": "legacy_adapter",
                "legacy_adapter_id": "mission_phases_v1",
                "scenario_phases": [{"id": "scenario-orbit"}],
            },
            "both scenario-definition authority and a legacy adapter",
        ),
        (
            {
                "evidence_authority": "scenario_definition",
                "legacy_adapter_id": "mission_phases_v1",
                "scenario_phases": [{"id": "scenario-orbit"}],
            },
            "cannot declare a legacy adapter",
        ),
        (
            {"evidence_authority": "scenario_definition"},
            "requires a non-empty compiled phase list",
        ),
        (
            {
                "evidence_authority": "legacy_adapter",
                "legacy_adapter_id": "unknown_adapter",
            },
            "unsupported ConOps legacy adapter",
        ),
    ],
)
def test_conops_rejects_ambiguous_or_incomplete_authority(
    overrides: dict[str, Any],
    error: str,
) -> None:
    arguments = _minimal_conops_arguments()
    arguments.update(overrides)

    with pytest.raises(ValueError, match=error):
        _build_conops_response(**arguments)


def test_legacy_conops_adapter_requires_the_global_phase_template() -> None:
    arguments = _minimal_conops_arguments()
    arguments["mission"] = {}

    with pytest.raises(ValueError, match="requires a non-empty MISSION.yaml"):
        _build_conops_response(
            evidence_authority="legacy_adapter",
            legacy_adapter_id="mission_phases_v1",
            **arguments,
        )


def test_visibility_readiness_stays_open_without_sourced_cadence() -> None:
    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission={
            "mission_phases": [
                {
                    "id": "orbit",
                    "label": "Orbit",
                    "phase_type": "operations",
                    "interface_focus": ["link", "data"],
                },
            ]
        },
        mission_entry={"operational_states": []},
        system_evidence=SystemPhysicalEvidenceResponse(
            science_return_result=_result(
                "system.science_return",
                {"contact_windows_per_day": None},
                status=AnalysisStatus.warning,
                warnings=["Cadence provider is not yet contracted."],
            ),
            comms_link_margin=_result("system.comms_link_margin", {"margin_dB": 3.0}),
        ),
        compatibility_rows=[],
        visibility_record=_result(
            "mission.visibility_contact_windows",
            {
                "sample_basis": "analysis_sample",
                "stations_with_contact": 1,
                "best_total_contact_min": 12.0,
                "station_summaries": {
                    "Svalbard": {
                        "window_count": 4,
                        "total_contact_min": 12.0,
                        "max_elevation_deg": 40.0,
                    }
                },
            },
        ),
    )

    readiness = payload.visibility_readiness
    assert readiness.operational_verdict == "OPEN"
    assert readiness.geometry_verdict == "CONTACT_AVAILABLE"
    assert readiness.geometry_status == AnalysisStatus.valid
    assert readiness.confidence == "low"
    assert readiness.contact_windows_per_day is None
    assert readiness.cadence_source is None
    assert readiness.window_population_count == 4
    assert readiness.time_basis == "not_available"
    assert readiness.contact_minutes_per_day is None
    assert readiness.contact_minutes_per_day_source is None
    assert readiness.required_conops_phase_ids == ["orbit"]
    assert "contact_windows_per_day" in (readiness.critical_blocker or "")
    assert "system.science_return.contact_windows_per_day" in readiness.missing_inputs
    assert "system.science_return.contact_duration_min" in readiness.missing_inputs
    assert "system.science_return.mission_duration_days" in readiness.missing_inputs
    assert "system.science_return.science_verdict" in readiness.missing_inputs
    assert "scenario.conops.commandability_roles" in readiness.missing_inputs
    assert "scenario.conops.payload_data_services" in readiness.missing_inputs
    assert "Cadence provider is not yet contracted." in readiness.limitations


def test_visibility_aggregation_rejects_partial_or_non_finite_inputs() -> None:
    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission={
            "mission_phases": [
                {
                    "id": "orbit",
                    "label": "Orbit",
                    "phase_type": "operations",
                    "interface_focus": ["link", "data"],
                }
            ]
        },
        mission_entry={"operational_states": []},
        system_evidence=SystemPhysicalEvidenceResponse(
            science_return_result=_result(
                "system.science_return",
                {
                    "contact_windows_per_day": float("inf"),
                    "contact_duration_min": 10.0,
                    "mission_duration_days": -1.0,
                },
                status=AnalysisStatus.warning,
            ),
            comms_link_margin=_result("system.comms_link_margin", {"margin_dB": 3.0}),
        ),
        compatibility_rows=[],
        visibility_record=_result(
            "mission.visibility_contact_windows",
            {
                "sample_basis": "analysis_sample",
                "stations_with_contact": 1,
                "best_total_contact_min": 12.0,
                "station_summaries": {
                    "Svalbard": {
                        "window_count": 4,
                        "total_contact_min": 12.0,
                        "max_elevation_deg": 40.0,
                    },
                    "Shetland": {},
                },
            },
        ),
    )

    readiness = payload.visibility_readiness
    assert readiness.operational_verdict == "OPEN"
    assert readiness.geometry_verdict == "UNAVAILABLE"
    assert readiness.geometry_station_rows == []
    assert readiness.best_sample_contact_minutes is None
    assert readiness.window_population_count is None
    assert readiness.window_population_source is None
    assert readiness.operational_period_days is None
    assert readiness.contact_windows_per_day is None
    assert readiness.time_basis == "not_available"
    assert readiness.contact_minutes_per_window == pytest.approx(10.0)
    assert readiness.contact_minutes_per_day is None


def test_visibility_readiness_requires_scenario_conops_rows() -> None:
    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={"run_context": _active_run_context()},
        stack_metadata={},
        mission={"mission_phases": [{"id": "launch", "label": "Launch"}]},
        mission_entry={"operational_states": []},
        system_evidence=SystemPhysicalEvidenceResponse(
            science_return_result=_result(
                "system.science_return",
                {
                    "science_verdict": "CLOSED",
                    "contact_windows_per_day": 4.0,
                    "contact_duration_min": 10.0,
                    "mission_duration_days": 183.0,
                },
            ),
            comms_link_margin=_result("system.comms_link_margin", {"margin_dB": 3.0}),
        ),
        compatibility_rows=[],
        visibility_record=_result(
            "mission.visibility_contact_windows",
            {
                "sample_basis": "analysis_sample",
                "stations_with_contact": 1,
                "best_total_contact_min": 12.0,
                "station_summaries": {
                    "Svalbard": {
                        "window_count": 4,
                        "total_contact_min": 12.0,
                        "max_elevation_deg": 40.0,
                    }
                },
            },
        ),
    )

    readiness = payload.visibility_readiness
    assert readiness.operational_verdict == "OPEN"
    assert readiness.required_conops_phase_ids == []
    assert readiness.commandability_coverage == "OPEN"
    assert readiness.payload_comms_coverage == "OPEN"
    assert "scenario.conops.operational_link_data_phases" in readiness.missing_inputs
    assert "scenario.conops.commandability_roles" in readiness.missing_inputs
    assert "scenario.conops.payload_data_services" in readiness.missing_inputs
    assert any("ConOps phase" in action for action in readiness.open_actions)
    assert "operations or commissioning ConOps phase" in (readiness.critical_blocker or "")


def test_visibility_readiness_closes_only_with_complete_operational_evidence() -> None:
    payload = _build_conops_response(
        evidence_authority="scenario_definition",
        uq_mode="distribution",
        run_metadata={"run_context": _active_run_context()},
        stack_metadata={},
        mission={
            "mission_phases": [
                {
                    "id": "orbit",
                    "label": "Orbit",
                    "phase_type": "operations",
                    "interface_focus": ["link", "data"],
                }
            ]
        },
        mission_entry={"operational_states": []},
        system_evidence=SystemPhysicalEvidenceResponse(
            science_return_result=_result(
                "system.science_return",
                {
                    "science_verdict": "CLOSED",
                    "contact_windows_per_day": 4.0,
                    "contact_duration_min": 10.0,
                    "mission_duration_days": 183.0,
                },
                assumptions=["Operational cadence is scenario-declared."],
            ),
            comms_link_margin=_result(
                "system.comms_link_margin",
                {"margin_dB": 3.0},
                assumptions=["Link margin is evaluated at the declared ground path."],
            ),
        ),
        compatibility_rows=[],
        scenario_phases=[
            {
                "id": "orbit",
                "label": "On-orbit operations",
                "phase_type": "operations",
                "interface_focus": ["link", "data"],
                "services": {
                    "environment": {"kind": "space"},
                    "thermal_boundary": {"kind": "self"},
                    "power": {"kind": "self"},
                    "data": {"kind": "host", "provider": "ground-segment"},
                },
                "roles": {
                    "owner": "mission-owner",
                    "operator": "mission-operator",
                    "manoeuvre_executor": "mission-operator",
                    "licence_holder": "mission-owner",
                },
            }
        ],
        visibility_record=_result(
            "mission.visibility_contact_windows",
            {
                "sample_basis": "analysis_sample",
                "stations_with_contact": 1,
                "best_total_contact_min": 12.0,
                "station_summaries": {
                    "Svalbard": {
                        "window_count": 4,
                        "total_contact_min": 12.0,
                        "max_elevation_deg": 40.0,
                    }
                },
            },
            assumptions=["Geometry is sampled over three circular orbits."],
        ),
    )

    readiness = payload.visibility_readiness
    assert readiness.operational_verdict == "CLOSED"
    assert readiness.confidence == "medium"
    assert readiness.contact_windows_per_day == pytest.approx(4.0)
    assert readiness.cadence_source == "system.science_return.contact_windows_per_day"
    assert readiness.run_context is not None
    assert readiness.run_context.scenario_key == "hosted_reentry"
    assert readiness.geometry_status == AnalysisStatus.valid
    assert readiness.geometry_station_ids == ["Svalbard"]
    assert readiness.geometry_sample_basis == "analysis_sample"
    assert readiness.best_sample_contact_minutes == pytest.approx(12.0)
    assert readiness.stations_with_contact_count == 1
    assert readiness.geometry_station_rows[0].model_dump() == {
        "station_id": "Svalbard",
        "sample_contact_minutes": 12.0,
        "sample_window_count": 4,
        "max_elevation_deg": 40.0,
    }
    assert readiness.window_population_count == 4
    assert readiness.window_population_source == (
        "mission.visibility_contact_windows.station_summaries[*].window_count"
    )
    assert readiness.operational_period_days == pytest.approx(183.0)
    assert readiness.operational_period_source == "system.science_return.mission_duration_days"
    assert readiness.time_basis == "explicit_daily"
    assert readiness.contact_minutes_per_window == pytest.approx(10.0)
    assert readiness.contact_minutes_per_window_source == (
        "system.science_return.contact_duration_min"
    )
    assert readiness.contact_minutes_per_day == pytest.approx(40.0)
    assert readiness.contact_minutes_per_day_source == (
        "system.science_return.contact_windows_per_day * "
        "system.science_return.contact_duration_min"
    )
    assert readiness.science_return_result_id == "system.science_return"
    assert readiness.data_return_result_id == "system.science_return"
    assert readiness.data_return_status == AnalysisStatus.valid
    assert readiness.data_return_verdict == "CLOSED"
    assert readiness.commandability_coverage == "COVERED"
    assert readiness.commandability_phase_ids == ["orbit"]
    assert readiness.payload_comms_coverage == "COVERED"
    assert readiness.payload_comms_phase_ids == ["orbit"]
    assert readiness.link_status == AnalysisStatus.valid
    assert readiness.source_result_ids == [
        "mission.visibility_contact_windows",
        "system.science_return",
        "system.comms_link_margin",
    ]
    assert readiness.assumptions == [
        "Geometry is sampled over three circular orbits.",
        "Operational cadence is scenario-declared.",
        "Link margin is evaluated at the declared ground path.",
    ]
    assert readiness.limitations == []
    assert readiness.missing_inputs == []
    assert readiness.open_actions == []


def test_build_conops_response_uses_explicit_linked_operational_states() -> None:
    mission = {
        "mission_phases": [
            {"id": "launch", "label": "Launch", "duration_hrs": 1.0},
            {
                "id": "orbit",
                "label": "Orbit",
                "duration_days": 2.0,
                "linked_operational_states": ["IDLE_HOLD", "PRECHECK"],
            },
            {
                "id": "deorbit",
                "label": "De-orbit",
                "duration_min": 30.0,
                "linked_operational_states": ["RETURN_SAFE"],
            },
            {"id": "entry", "label": "Entry", "duration_min": 12.0},
            {"id": "descent", "label": "Descent", "duration_min": 8.0},
        ]
    }
    mission_entry = {
        "operational_states": [
            {"name": "IDLE_HOLD", "actions": "Hold biology envelope"},
            {"name": "PRECHECK", "actions": "Check exchange constraints"},
            {"name": "RETURN_SAFE", "actions": "Latch return-safe config"},
        ]
    }
    system_evidence = SystemPhysicalEvidenceResponse(
        trace_rows=[
            SystemTraceRow(
                key="payload-thermal",
                function_label="Maintain payload thermal",
                logical_label="Thermal manager",
                physical_label="Heater/TEC",
                evidence="system.payload_thermal_control",
                status="warning",
                requirement_ids=["SYS-004"],
            )
        ]
    )

    payload = build_conops_response(
        uq_mode="range",
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
            "selected_launch_vehicle": "Falcon 9 Transporter",
        },
        stack_metadata={"name": "default", "selection_defaults": {"uq_mode": "distribution"}},
        mission=mission,
        mission_entry=mission_entry,
        system_evidence=system_evidence,
        compatibility_rows=_compatibility_rows(),
    )

    assert payload.uq_mode == "range"
    mode_map = {row.mode_id: row for row in payload.modes}
    assert mode_map["IDLE_HOLD"].active_phase_ids == ["orbit"]
    assert mode_map["PRECHECK"].active_phase_ids == ["orbit"]
    assert mode_map["RETURN_SAFE"].active_phase_ids == ["deorbit"]
    assert not any("inferred" in note.lower() for note in payload.data_quality_notes)


@pytest.mark.parametrize(
    ("declared_bindings", "error"),
    [
        (
            {"payload-thermal": ["unresolved-phase"]},
            "unknown resolved phase IDs",
        ),
        (
            {"unknown-trace": ["orbit"]},
            "unknown system trace keys",
        ),
    ],
)
def test_declared_conops_trace_bindings_fail_loudly_when_stale(
    declared_bindings: dict[str, list[str]],
    error: str,
) -> None:
    system_evidence = SystemPhysicalEvidenceResponse(
        trace_rows=[
            SystemTraceRow(
                key="payload-thermal",
                function_label="Thermal function",
                logical_label="Thermal logical element",
                physical_label="Thermal hardware",
                evidence="system.payload_thermal_control",
            )
        ]
    )

    with pytest.raises(ValueError, match=error):
        build_conops_response(
            uq_mode="range",
            run_metadata={},
            stack_metadata={},
            mission={"mission_phases": [{"id": "orbit", "label": "Orbit"}]},
            mission_entry={"operational_states": []},
            system_evidence=system_evidence,
            compatibility_rows=_compatibility_rows(),
            declared_trace_phase_ids=declared_bindings,
        )


def test_declared_conops_trace_bindings_require_a_binding_for_every_trace() -> None:
    system_evidence = SystemPhysicalEvidenceResponse(
        trace_rows=[
            SystemTraceRow(
                key="payload-thermal",
                function_label="Thermal function",
                logical_label="Thermal logical element",
                physical_label="Thermal hardware",
                evidence="system.payload_thermal_control",
            ),
            SystemTraceRow(
                key="entry-survivability",
                function_label="Entry function",
                logical_label="Entry logical element",
                physical_label="Entry hardware",
                evidence="mission.entry_trajectory",
            ),
        ]
    )

    with pytest.raises(ValueError, match="missing system trace keys"):
        build_conops_response(
            uq_mode="range",
            run_metadata={},
            stack_metadata={},
            mission={"mission_phases": [{"id": "orbit", "label": "Orbit"}]},
            mission_entry={"operational_states": []},
            system_evidence=system_evidence,
            compatibility_rows=_compatibility_rows(),
            declared_trace_phase_ids={"payload-thermal": ["orbit"]},
        )


def test_build_conops_response_normalizes_mixed_duration_units_within_a_phase() -> None:
    mission = {
        "mission_phases": [
            {
                "id": "launch",
                "label": "Launch",
                "duration_days": 0.5,
                "duration_hrs": 6.0,
                "duration_min": 30.0,
            },
            {"id": "orbit", "label": "Orbit", "duration_days": 2.0},
        ]
    }
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}
    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission=mission,
        mission_entry=mission_entry,
        system_evidence=SystemPhysicalEvidenceResponse(),
        compatibility_rows=_compatibility_rows(),
    )

    phases = {row.phase_id: row for row in payload.phases}
    assert phases["launch"].start_day == pytest.approx(0.0)
    assert phases["launch"].end_day == pytest.approx(0.7708333333, abs=1e-9)
    assert phases["orbit"].start_day == pytest.approx(0.7708333333, abs=1e-9)
    assert phases["orbit"].end_day == pytest.approx(2.7708333333, abs=1e-9)


def test_build_conops_response_reports_ordinal_only_timing_basis() -> None:
    mission = {"mission_phases": [{"id": "orbit", "label": "Orbit"}]}
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}
    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission=mission,
        mission_entry=mission_entry,
        system_evidence=SystemPhysicalEvidenceResponse(),
        compatibility_rows=_compatibility_rows(),
    )

    phases = {row.phase_id: row for row in payload.phases}
    assert phases["orbit"].timing_basis == "ordinal-only"
    assert any("phase order only" in note.lower() for note in payload.data_quality_notes)


def test_build_conops_response_reports_unplaced_modes_when_not_linked_or_inferred() -> None:
    mission = {"mission_phases": [{"id": "integration", "label": "Integration"}]}
    mission_entry = {"operational_states": [{"name": "SCIENCE_LOOP", "actions": "Run payload loop"}]}
    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission=mission,
        mission_entry=mission_entry,
        system_evidence=SystemPhysicalEvidenceResponse(),
        compatibility_rows=_compatibility_rows(),
    )

    mode_map = {row.mode_id: row for row in payload.modes}
    assert mode_map["SCIENCE_LOOP"].active_phase_ids == []
    assert any("unplaced operational states" in note.lower() for note in payload.data_quality_notes)


def test_build_conops_response_rejects_unknown_linked_operational_state() -> None:
    mission = {
        "mission_phases": [
            {
                "id": "orbit",
                "label": "Orbit",
                "linked_operational_states": ["UNKNOWN_MODE"],
            }
        ]
    }
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}

    with pytest.raises(ValueError, match="UNKNOWN_MODE"):
        build_conops_response(
            uq_mode="distribution",
            run_metadata={},
            stack_metadata={},
            mission=mission,
            mission_entry=mission_entry,
            system_evidence=SystemPhysicalEvidenceResponse(),
            compatibility_rows=_compatibility_rows(),
        )


def test_build_conops_response_rejects_linked_modes_without_operational_states() -> None:
    mission = {
        "mission_phases": [
            {
                "id": "orbit",
                "label": "Orbit",
                "linked_operational_states": ["IDLE_HOLD"],
            }
        ]
    }

    with pytest.raises(ValueError, match="operational_states"):
        build_conops_response(
            uq_mode="distribution",
            run_metadata={},
            stack_metadata={},
            mission=mission,
            mission_entry={},
            system_evidence=SystemPhysicalEvidenceResponse(),
            compatibility_rows=_compatibility_rows(),
        )


def test_build_conops_response_rejects_unknown_active_in_phase_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    mission = {"mission_phases": [{"id": "orbit", "label": "Orbit"}]}
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}

    mode = OperationalMode(
        id="mode.bio_ops",
        name="Bio Ops",
        description="payload operations",
        predecessors=[],
        successors=[],
        trigger="start",
        active_elements=[],
        active_in_phases=["UNKNOWN_PHASE"],
    )

    monkeypatch.setattr(
        "process.platform.api.conops._load_sysml_modes_for_architecture",
        lambda _selected_architecture: ([mode], "data/catalogue/system/M1/modes.yaml"),
    )

    with pytest.raises(ValueError, match="active_in_phases"):
        build_conops_response(
            uq_mode="distribution",
            run_metadata={"selected_architecture": "hosted_cubelab_iod"},
            stack_metadata={},
            mission=mission,
            mission_entry=mission_entry,
            system_evidence=SystemPhysicalEvidenceResponse(),
            compatibility_rows=_compatibility_rows(),
        )


def test_build_conops_response_keeps_elapsed_days_stable_for_concurrent_phase() -> None:
    mission = {
        "mission_phases": [
            {"id": "orbit", "label": "Orbit", "duration_days": 10.0},
            {
                "id": "downlink_maintenance",
                "label": "Downlink / Maintenance",
                "duration_days": 3.0,
                "concurrent_with": "orbit",
            },
            {"id": "deorbit", "label": "De-orbit", "duration_days": 1.0},
        ]
    }
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}

    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission=mission,
        mission_entry=mission_entry,
        system_evidence=SystemPhysicalEvidenceResponse(),
        compatibility_rows=_compatibility_rows(),
    )

    phases = {row.phase_id: row for row in payload.phases}
    assert phases["orbit"].start_day == pytest.approx(0.0)
    assert phases["orbit"].end_day == pytest.approx(10.0)
    assert phases["downlink_maintenance"].start_day == pytest.approx(0.0)
    assert phases["downlink_maintenance"].end_day == pytest.approx(3.0)
    assert phases["deorbit"].start_day == pytest.approx(10.0)
    assert phases["deorbit"].end_day == pytest.approx(11.0)
    assert any("does not extend mission elapsed days" in note for note in payload.data_quality_notes)


def test_passive_decay_scenario_uses_native_conops_without_recovery_template() -> None:
    mission = {
        "mission_phases": [
            {"id": "orbit", "label": "Historical shared orbit", "duration_days": 60.0},
            {"id": "recovery", "label": "Recovery", "duration_days": 1.0},
            {"id": "sample_handover", "label": "Sample handover", "duration_days": 1.0},
        ]
    }
    scenario_phases = [
        {
            "id": "p_science",
            "label": "On-orbit operations · primary",
            "body_id": "primary",
            "kind": "on_orbit",
            "phase_kind": "on_orbit",
            "phase_type": "operations",
            "duration_days": 30.0,
            "interface_focus": ["thermal", "power", "link", "data"],
            "state": {"science_duration_days": 30.0},
        },
        {
            "id": "p_deorbit",
            "body_id": "primary",
            "kind": "deorbit_burn",
        },
        {
            "id": "p_decay",
            "body_id": "primary",
            "kind": "natural_decay",
        },
        {
            "id": "p_disposal",
            "body_id": "primary",
            "kind": "disposal",
        },
    ]
    system_evidence = SystemPhysicalEvidenceResponse(
        trace_rows=[
            SystemTraceRow(
                key="payload-thermal",
                function_label="Thermal function",
                logical_label="Thermal logical element",
                physical_label="Thermal hardware",
                evidence="system.payload_thermal_control",
            ),
            SystemTraceRow(
                key="entry-survivability",
                function_label="Entry function",
                logical_label="Entry logical element",
                physical_label="Entry hardware",
                evidence="mission.deorbit_disposal",
            ),
        ],
        science_return_result=AnalysisResultRecord(
            id="system.science_return",
            module_id="system.science_return.low",
            status=AnalysisStatus.valid,
            values={
                "mission_duration_days": 30.0,
                "generated_mb_by_tier": {"science": 80.0},
                "downlink_rate_kbps": 100.0,
                "contact_windows_per_day": 4.0,
                "contact_duration_min": 10.0,
            },
        )
    )

    payload = build_conops_response(
        evidence_authority="scenario_definition",
        uq_mode="range",
        run_metadata={},
        stack_metadata={},
        mission=mission,
        mission_entry={"mission_duration_days": 30.0, "operational_states": []},
        system_evidence=system_evidence,
        compatibility_rows=_compatibility_rows(),
        scenario_phases=scenario_phases,
        legacy_adapter_id=None,
        terminal_dispositions=[
            {
                "body_id": "primary",
                "disposition_kind": "passive_decay",
                "decay_envelope": {
                    "duration_lower_yr": 1.76,
                    "duration_upper_yr": 20.92,
                },
            }
        ],
        declared_trace_phase_ids={
            "payload-thermal": ["p_science", "p_deorbit"],
            "entry-survivability": ["p_deorbit", "p_decay", "p_disposal"],
        },
    )

    phases = {phase.phase_id: phase for phase in payload.phases}
    assert list(phases) == ["p_science", "p_deorbit", "p_decay", "p_disposal"]
    assert phases["p_science"].duration_days == pytest.approx(30.0)
    assert phases["p_science"].data_generated_mb is not None
    assert phases["p_decay"].duration_lower_days == pytest.approx(1.76 * 365.25)
    assert phases["p_decay"].duration_upper_days == pytest.approx(20.92 * 365.25)
    assert phases["p_decay"].duration_days is None
    assert any("ScenarioDefinition" in note for note in payload.data_quality_notes)
    assert payload.evidence_authority == "scenario_definition"
    assert payload.legacy_adapter_id is None
    trace_phases = {
        row.key.rsplit(":", 1)[0]: []
        for row in payload.trace_links
    }
    for row in payload.trace_links:
        trace_phases[row.key.rsplit(":", 1)[0]].append(row.phase_id)
    assert trace_phases == {
        "payload-thermal": ["p_science", "p_deorbit"],
        "entry-survivability": ["p_deorbit", "p_decay", "p_disposal"],
    }


def test_integrated_vehicle_conops_uses_launch_interface_and_unbounded_downlink() -> None:
    mission = {
        "mission_phases": [
            {"id": "launch", "label": "Launch", "duration_hrs": 1.0},
            {"id": "separation", "label": "Separation", "duration_min": 10.0},
            {"id": "host_commissioning", "label": "Host Commissioning", "duration_days": 2.0},
            {"id": "orbit", "label": "Orbit", "duration_days": 60.0},
            {
                "id": "downlink_maintenance",
                "label": "Downlink / Maintenance",
                "duration_days": 5.0,
                "concurrent_with": "orbit",
            },
        ],
        "operational_states": [],
    }
    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={
            "selected_scenario_features": ["uses_onboard_power", "uses_free_surface_thermal"],
            "scenario_parameter_controls": [
                {"selection_field": "scenario_configuration"}
            ],
            "selected_host_platform_key": "Rocket Lab::Pioneer-class Carrier",
        },
        stack_metadata={},
        mission=mission,
        mission_entry={},
        system_evidence=SystemPhysicalEvidenceResponse(),
        compatibility_rows=_compatibility_rows(),
    )

    phases = {row.phase_id: row for row in payload.phases}
    assert payload.selected_host_platform_key is None
    assert phases["separation"].owner == "launch_provider"
    assert phases["host_commissioning"].label == "Vehicle Commissioning"
    assert phases["downlink_maintenance"].label == "Downlink / Vehicle Maintenance"
    assert phases["downlink_maintenance"].duration_days is None
    assert phases["downlink_maintenance"].timing_basis == "no-data"
    assert any("launch vehicle as the primary external interface" in note for note in payload.data_quality_notes)


def test_build_conops_response_rejects_unknown_concurrent_phase_anchor() -> None:
    mission = {
        "mission_phases": [
            {"id": "orbit", "label": "Orbit", "duration_days": 10.0},
            {
                "id": "downlink_maintenance",
                "label": "Downlink / Maintenance",
                "duration_days": 3.0,
                "concurrent_with": "unknown_phase",
            },
        ]
    }
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}

    with pytest.raises(ValueError, match="concurrent_with references unknown phase"):
        build_conops_response(
            uq_mode="distribution",
            run_metadata={},
            stack_metadata={},
            mission=mission,
            mission_entry=mission_entry,
            system_evidence=SystemPhysicalEvidenceResponse(),
            compatibility_rows=_compatibility_rows(),
        )


def test_build_conops_response_rejects_unknown_concurrent_anchor_even_without_duration() -> None:
    mission = {
        "mission_phases": [
            {"id": "orbit", "label": "Orbit", "duration_days": 10.0},
            {
                "id": "downlink_maintenance",
                "label": "Downlink / Maintenance",
                "concurrent_with": "unknown_phase",
            },
        ]
    }
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}

    with pytest.raises(ValueError, match="concurrent_with references unknown phase"):
        build_conops_response(
            uq_mode="distribution",
            run_metadata={},
            stack_metadata={},
            mission=mission,
            mission_entry=mission_entry,
            system_evidence=SystemPhysicalEvidenceResponse(),
            compatibility_rows=_compatibility_rows(),
        )


def test_build_conops_response_rejects_concurrent_anchor_without_day_bounds() -> None:
    mission = {
        "mission_phases": [
            {"id": "orbit", "label": "Orbit"},
            {
                "id": "downlink_maintenance",
                "label": "Downlink / Maintenance",
                "duration_days": 3.0,
                "concurrent_with": "orbit",
            },
        ]
    }
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}

    with pytest.raises(ValueError, match="without mission-day bounds"):
        build_conops_response(
            uq_mode="distribution",
            run_metadata={},
            stack_metadata={},
            mission=mission,
            mission_entry=mission_entry,
            system_evidence=SystemPhysicalEvidenceResponse(),
            compatibility_rows=_compatibility_rows(),
        )


def test_build_conops_response_preserves_unbacked_interface_rows() -> None:
    mission = {"mission_phases": [{"id": "orbit", "label": "Orbit", "duration_days": 1.0}]}
    mission_entry = {"operational_states": [{"name": "IDLE_HOLD", "actions": "Hold"}]}
    compatibility_rows = [
        CompatibilityRow(
            area="thermal",
            label="Thermal authority",
            criticality="important",
            state="not_run",
            is_backed=False,
            has_workaround=False,
            display_state="NO DATA",
            payload_demand="Maintain 37 C +/- 2 C",
            platform_basis="Host thermal ICD authority unavailable.",
            evidence_result_id=None,
            route=None,
            action_to_close="Capture host thermal authority.",
        )
    ]

    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission=mission,
        mission_entry=mission_entry,
        system_evidence=SystemPhysicalEvidenceResponse(),
        compatibility_rows=compatibility_rows,
    )

    assert len(payload.interface_rows) >= 1
    interface_row = payload.interface_rows[0]
    assert interface_row.state == "not_run"
    assert interface_row.display_state == "NO DATA"
    assert interface_row.is_backed is False


def test_build_conops_response_uses_shared_operational_states_when_entry_missing() -> None:
    mission = {
        "missions": [
            {
                "name": "Hosted_IOD",
                "operational_states": [
                    {"name": "IDLE_HOLD", "actions": "Hold biology envelope"},
                    {"name": "PRECHECK", "actions": "Check preconditions"},
                ],
            }
        ],
        "mission_phases": [
            {
                "id": "payload_commissioning",
                "label": "Payload Commissioning",
                "duration_days": 1.0,
                "linked_operational_states": ["IDLE_HOLD", "PRECHECK"],
            }
        ],
    }

    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={},
        stack_metadata={},
        mission=mission,
        mission_entry={},
        system_evidence=SystemPhysicalEvidenceResponse(),
        compatibility_rows=_compatibility_rows(),
    )

    mode_map = {row.mode_id: row for row in payload.modes}
    assert mode_map["IDLE_HOLD"].active_phase_ids == ["payload_commissioning"]
    assert mode_map["PRECHECK"].active_phase_ids == ["payload_commissioning"]
    assert any("shared operational_states" in note.lower() for note in payload.data_quality_notes)


def test_irv_conops_derives_six_month_timeline_and_resource_ledgers() -> None:
    mission = {
        "mission_phases": [
            {"id": "orbit", "label": "Orbit", "duration_days": 60.0},
            {
                "id": "downlink_maintenance",
                "label": "Downlink / Maintenance",
                "duration_days": 5.0,
                "concurrent_with": "orbit",
            },
            {"id": "deorbit", "label": "De-orbit", "duration_min": 15.0},
        ]
    }
    record = lambda result_id, values: AnalysisResultRecord(  # noqa: E731
        id=result_id,
        module_id=f"{result_id}.low",
        status=AnalysisStatus.valid,
        values=values,
    )
    system_evidence = SystemPhysicalEvidenceResponse(
        power_budget=record(
            "system.power_budget",
            {
                "kit_power_budget_W": 750.0,
                "average_power_W": 100.0,
                "power_modes": [
                    {"mode_id": "safe", "average_w": 20.0, "peak_w": 30.0},
                    {"mode_id": "nominal_science", "average_w": 100.0, "peak_w": 150.0},
                    {"mode_id": "comms_pass", "average_w": 120.0, "peak_w": 180.0},
                    {"mode_id": "deorbit_propulsion", "average_w": 320.0, "peak_w": 500.0},
                ],
            },
        ),
        science_return_result=record(
            "system.science_return",
            {
                "generated_mb_by_tier": {"l0": 100.0, "l1": 200.0},
                "mission_duration_days": 183.0,
                "downlink_rate_kbps": 100.0,
                "contact_windows_per_day": 4.0,
                "contact_duration_min": 10.0,
            },
        ),
        deorbit_disposal=record(
            "mission.deorbit_disposal",
            {
                "deorbit_execution_model": "impulsive_burn",
                "burn_duration_total_s": 600.0,
                "coast_duration_min": 20.0,
            },
        ),
    )

    payload = build_conops_response(
        uq_mode="distribution",
        run_metadata={
            "selected_scenario_features": ["uses_onboard_power"],
            "scenario_parameter_controls": [
                {"selection_field": "selected_propulsion_system_key"}
            ],
        },
        stack_metadata={},
        mission=mission,
        mission_entry={"mission_duration_days": 183.0, "operational_states": []},
        system_evidence=system_evidence,
        compatibility_rows=_compatibility_rows(),
    )

    phases = {row.phase_id: row for row in payload.phases}
    assert phases["orbit"].duration_days == pytest.approx(183.0)
    assert phases["downlink_maintenance"].start_day == phases["orbit"].start_day
    assert phases["downlink_maintenance"].end_day == phases["orbit"].end_day
    assert phases["downlink_maintenance"].recurring_activity is True
    assert phases["orbit"].power_mode_id == "nominal_science"
    assert phases["orbit"].power_average_w == pytest.approx(100.0)
    assert phases["orbit"].power_peak_w == pytest.approx(150.0)
    assert phases["downlink_maintenance"].power_mode_id == "comms_pass"
    assert phases["downlink_maintenance"].power_average_w == pytest.approx(120.0)
    assert phases["downlink_maintenance"].power_peak_w == pytest.approx(180.0)
    assert phases["downlink_maintenance"].data_generated_mb == pytest.approx(300.0)
    assert phases["downlink_maintenance"].downlink_capacity_mb == pytest.approx(5490.0)
    assert phases["deorbit"].duration_days == pytest.approx(30.0 / 1440.0)
    assert phases["deorbit"].power_mode_id == "deorbit_propulsion"
    assert phases["deorbit"].power_average_w == pytest.approx(320.0)
    assert phases["deorbit"].power_peak_w == pytest.approx(500.0)
    assert phases["deorbit"].power_demand_w == pytest.approx(500.0)
    assert phases["deorbit"].power_margin_w == pytest.approx(250.0)
