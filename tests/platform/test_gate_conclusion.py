from __future__ import annotations

import pytest

from process.platform.api._closure import _build_gate_conclusion, _gate_scoped_records
from process.platform.api._run import _active_workspace_run_context
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.controlled_return import ControlledReturnDecisionEvidence


def _record(
    result_id: str,
    status: AnalysisStatus,
    *,
    warning: str | None = None,
) -> AnalysisResultRecord:
    return AnalysisResultRecord(
        id=result_id,
        module_id=f"{result_id}.low",
        status=status,
        warnings=[warning] if warning else [],
    )


def _closed_gate_records() -> list[AnalysisResultRecord]:
    return [
        _record("mission.closure", AnalysisStatus.valid),
        _record("system.closure", AnalysisStatus.valid),
        _record("safety.closure", AnalysisStatus.valid),
        _record("programme.closure", AnalysisStatus.valid),
    ]


def _open_controlled_return() -> ControlledReturnDecisionEvidence:
    return ControlledReturnDecisionEvidence.model_validate(
        {
            "authority": "native",
            "run_context": {
                "kind": "active_workspace",
                "run_id": "wsr-gate-native",
                "scenario_key": "hosted_reentry",
                "scenario_configuration": "controlled_land_recovery",
                "selection_digest": "a" * 64,
                "dependency_digests": ["b" * 64],
            },
            "body_id": "reentry_cubesat",
            "terminal_disposition_result_id": "mission.terminal_disposition.reentry_cubesat.recovery",
            "recovery_zone_ref": "open:koonibba_region_australia",
            "evidence": [
                {
                    "logical_output_id": "safety.landing_containment",
                    "record_ids": ["safety.landing_containment.reentry_cubesat"],
                    "statuses": ["warning"],
                }
            ],
            "populations": {
                "entry_descent_lineage_count": 55,
                "coupled_parent_lineage_count": 55,
                "coupled_sample_count": 128,
            },
            "recovery": {
                "area_id": "open:koonibba_region_australia",
                "geometry_status": "open",
                "authority": None,
                "containment_status": "blocked_recovery_geometry_open",
                "confidence_level": 0.95,
            },
            "group_digest": "c" * 64,
            "limitations": [],
        }
    )


def test_open_native_recovery_geometry_holds_gate_on_exact_containment_record() -> None:
    records = _closed_gate_records()
    records[2] = _record(
        "safety.landing_containment.reentry_cubesat",
        AnalysisStatus.warning,
    )

    conclusion = _build_gate_conclusion(records, _open_controlled_return())

    assert conclusion.status == AnalysisStatus.blocked
    assert conclusion.verdict == "HOLD"
    assert conclusion.controlling_domain == "safety_reg"
    assert (
        conclusion.controlling_result_id
        == "safety.landing_containment.reentry_cubesat"
    )
    assert conclusion.controlled_return_status == AnalysisStatus.blocked
    assert conclusion.blocker_count == 1


def test_gate_conclusion_carries_forward_only_when_every_scoped_domain_is_valid() -> None:
    conclusion = _build_gate_conclusion(_closed_gate_records())

    assert conclusion.status == AnalysisStatus.valid
    assert conclusion.verdict == "CARRY-FORWARD"
    assert conclusion.confidence == "high"
    assert conclusion.open_domain_count == 0
    assert conclusion.controlling_domain is None
    assert conclusion.controlling_result_id is None


@pytest.mark.parametrize(
    ("status", "verdict", "confidence"),
    [
        (AnalysisStatus.warning, "CONDITIONAL", "medium"),
        (AnalysisStatus.blocked, "HOLD", "low"),
        (AnalysisStatus.failed, "HOLD", "low"),
        (AnalysisStatus.unsupported, "HOLD", "low"),
        (AnalysisStatus.not_run, "HOLD", "low"),
    ],
)
def test_gate_conclusion_uses_conservative_status_precedence(
    status: AnalysisStatus,
    verdict: str,
    confidence: str,
) -> None:
    records = _closed_gate_records()
    records[1] = _record("system.closure", status, warning="system gate driver")

    conclusion = _build_gate_conclusion(records)

    assert conclusion.status == status
    assert conclusion.verdict == verdict
    assert conclusion.confidence == confidence
    assert conclusion.open_domain_count == 1
    assert conclusion.controlling_domain == "system"
    assert conclusion.controlling_result_id == "system.closure"


def test_gate_conclusion_fails_closed_when_a_required_domain_is_absent() -> None:
    records = [
        record
        for record in _closed_gate_records()
        if not record.id.startswith("programme.")
    ]

    conclusion = _build_gate_conclusion(records)

    assert conclusion.status == AnalysisStatus.not_run
    assert conclusion.verdict == "HOLD"
    assert conclusion.confidence == "low"
    assert conclusion.domain_statuses["programme"] == AnalysisStatus.not_run
    assert conclusion.controlling_domain == "programme"
    assert conclusion.controlling_result_id is None


def test_failed_domain_controls_over_blocked_domain() -> None:
    records = _closed_gate_records()
    records[0] = _record("mission.closure", AnalysisStatus.blocked)
    records[1] = _record("system.closure", AnalysisStatus.failed)

    conclusion = _build_gate_conclusion(records)

    assert conclusion.status == AnalysisStatus.failed
    assert conclusion.verdict == "HOLD"
    assert conclusion.controlling_domain == "system"
    assert conclusion.controlling_result_id == "system.closure"
    assert conclusion.blocker_count == 2


def test_gate_scope_excludes_unpromoted_exploratory_child_run_evidence() -> None:
    records = _closed_gate_records()
    records.append(
        AnalysisResultRecord(
            id="mission.entry_descent_v2.runs.edr-child.summary.reentry_cubesat",
            module_id="mission.entry_descent_v2.atomic_materialization",
            status=AnalysisStatus.blocked,
            provenance={
                "run_context": {
                    "kind": "exploratory_child",
                    "run_id": "edr-child",
                    "scenario_key": "hosted_reentry",
                    "scenario_configuration": None,
                    "body_id": "reentry_cubesat",
                    "parent_run_id": None,
                    "selection_digest": "a" * 64,
                    "dependency_digests": ["b" * 64],
                }
            },
        )
    )

    scoped = _gate_scoped_records(records)
    conclusion = _build_gate_conclusion(scoped)

    assert [record.id for record in scoped] == [record.id for record in records[:-1]]
    assert conclusion.verdict == "CARRY-FORWARD"


def test_gate_scope_rejects_and_diagnoses_invalid_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    invalid = _record("mission.invalid_context", AnalysisStatus.blocked)
    invalid.provenance["run_context"] = {
        "kind": "exploratory_child",
        "run_id": "edr-invalid",
    }

    with caplog.at_level("WARNING"):
        scoped = _gate_scoped_records([invalid])

    assert scoped == []
    assert "gate rejected invalid run context for result mission.invalid_context" in caplog.text


def test_active_workspace_context_is_deterministic_and_selection_bound() -> None:
    metadata = {
        "created_at": "2030-01-01T00:00:00Z",
        "selected_scenario": {
            "slug": "hosted_reentry",
            "configuration": "controlled_land_recovery",
        },
        "selected_scenario_content_hash": "a" * 64,
        "selected_launch_vehicle": "Falcon 9 Transporter",
    }
    first = _active_workspace_run_context(
        run_metadata=metadata,
        stack_metadata={"name": "default"},
    )
    later_timestamp = _active_workspace_run_context(
        run_metadata={**metadata, "created_at": "2030-01-02T00:00:00Z"},
        stack_metadata={"name": "default"},
    )
    changed_selection = _active_workspace_run_context(
        run_metadata={**metadata, "selected_launch_vehicle": "Falcon 9 Bandwagon"},
        stack_metadata={"name": "default"},
    )

    assert first is not None
    assert first.kind == "active_workspace"
    assert first == later_timestamp
    assert changed_selection is not None
    assert changed_selection.run_id != first.run_id


def test_stored_workspace_selection_is_not_changed_by_api_display_enrichment() -> None:
    metadata = {
        "selected_scenario": {
            "slug": "hosted_reentry",
            "configuration": "data_only",
        },
        "selected_scenario_content_hash": "a" * 64,
        "workspace_selection": {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
        },
    }
    stored = _active_workspace_run_context(
        run_metadata=metadata,
        stack_metadata={"name": "default"},
    )
    enriched = _active_workspace_run_context(
        run_metadata={
            **metadata,
            "selected_launch_vehicle": "API display default",
            "selected_thermal_fidelity": "asserted_profile",
        },
        stack_metadata={"name": "default"},
    )

    assert stored == enriched


def test_gate_scope_rejects_evidence_from_an_inactive_workspace_run() -> None:
    active = _record("mission.active", AnalysisStatus.valid)
    inactive = _record("mission.inactive", AnalysisStatus.blocked)
    inactive.provenance["run_context"] = {
        "kind": "active_workspace",
        "run_id": "wsr-inactive",
        "scenario_key": "hosted_reentry",
        "scenario_configuration": "controlled_land_recovery",
        "body_id": None,
        "parent_run_id": None,
        "selection_digest": "a" * 64,
        "dependency_digests": ["b" * 64],
    }

    assert _gate_scoped_records(
        [active, inactive],
        active_run_id="wsr-active",
    ) == [active]
