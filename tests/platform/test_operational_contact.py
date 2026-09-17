from __future__ import annotations

from process.platform.api.operational_contact import project_operational_contact_basis
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus


def _record(values: dict[str, object], *, result_id: str = "system.science_return") -> AnalysisResultRecord:
    return AnalysisResultRecord(
        id=result_id,
        module_id="system.science_return.low",
        status=AnalysisStatus.warning,
        values=values,
    )


def test_operational_contact_basis_projects_one_authoritative_record() -> None:
    basis = project_operational_contact_basis(
        _record(
            {
                "mission_duration_days": 183.0,
                "contact_windows_per_day": 4.0,
                "contact_duration_min": 10.0,
            }
        )
    )

    assert basis.source_result_id == "system.science_return"
    assert basis.operational_period_days == 183.0
    assert basis.contact_windows_per_day == 4.0
    assert basis.contact_minutes_per_window == 10.0
    assert basis.contact_minutes_per_day == 40.0
    assert basis.time_basis == "explicit_daily"
    assert basis.unavailable_fields == ()
    assert basis.validation_errors == ()


def test_operational_contact_basis_rejects_wrong_authority_and_invalid_values() -> None:
    wrong_authority = project_operational_contact_basis(
        _record({"contact_windows_per_day": 4.0}, result_id="mission.visibility_contact_windows")
    )
    invalid = project_operational_contact_basis(
        _record(
            {
                "mission_duration_days": 0.0,
                "contact_windows_per_day": float("inf"),
                "contact_duration_min": -1.0,
            }
        )
    )

    assert wrong_authority.source_result_id is None
    assert wrong_authority.contact_windows_per_day is None
    assert wrong_authority.time_basis == "not_available"
    assert wrong_authority.unavailable_fields == (
        "mission_duration_days",
        "contact_windows_per_day",
        "contact_duration_min",
    )
    assert wrong_authority.validation_errors == (
        "expected system.science_return, received mission.visibility_contact_windows",
    )
    assert invalid.operational_period_days is None
    assert invalid.contact_windows_per_day is None
    assert invalid.contact_minutes_per_window is None
    assert invalid.contact_minutes_per_day is None
    assert invalid.time_basis == "not_available"
    assert invalid.unavailable_fields == (
        "mission_duration_days",
        "contact_windows_per_day",
        "contact_duration_min",
    )
    assert invalid.validation_errors == (
        "mission_duration_days must be greater than zero",
        "contact_windows_per_day must be finite",
        "contact_duration_min must be non-negative",
    )
