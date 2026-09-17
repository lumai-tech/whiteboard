"""Single API projection for operational contact cadence and duration."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from schema.analysis_contracts import AnalysisResultRecord

_SCIENCE_RETURN_RESULT_ID = "system.science_return"


@dataclass(frozen=True)
class OperationalContactBasis:
    """Validated shared quantities owned by the science-return result."""

    source_result_id: str | None
    operational_period_days: float | None
    contact_windows_per_day: float | None
    contact_minutes_per_window: float | None
    contact_minutes_per_day: float | None
    time_basis: Literal["explicit_daily", "not_available"]
    unavailable_fields: tuple[str, ...]
    validation_errors: tuple[str, ...]


def project_operational_contact_basis(
    record: AnalysisResultRecord | None,
) -> OperationalContactBasis:
    """Validate shared contact fields without fallback or consumer-specific parsing."""
    if record is None:
        return OperationalContactBasis(
            source_result_id=None,
            operational_period_days=None,
            contact_windows_per_day=None,
            contact_minutes_per_window=None,
            contact_minutes_per_day=None,
            time_basis="not_available",
            unavailable_fields=(
                "mission_duration_days",
                "contact_windows_per_day",
                "contact_duration_min",
            ),
            validation_errors=("system.science_return result is unavailable",),
        )
    if record.id != _SCIENCE_RETURN_RESULT_ID:
        return OperationalContactBasis(
            source_result_id=None,
            operational_period_days=None,
            contact_windows_per_day=None,
            contact_minutes_per_window=None,
            contact_minutes_per_day=None,
            time_basis="not_available",
            unavailable_fields=(
                "mission_duration_days",
                "contact_windows_per_day",
                "contact_duration_min",
            ),
            validation_errors=(
                f"expected {_SCIENCE_RETURN_RESULT_ID}, received {record.id}",
            ),
        )

    errors: list[str] = []
    unavailable_fields: list[str] = []
    operational_period_days = _validated_number(
        record.values.get("mission_duration_days"),
        field="mission_duration_days",
        strictly_positive=True,
        unavailable_fields=unavailable_fields,
        errors=errors,
    )
    contact_windows_per_day = _validated_number(
        record.values.get("contact_windows_per_day"),
        field="contact_windows_per_day",
        strictly_positive=False,
        unavailable_fields=unavailable_fields,
        errors=errors,
    )
    contact_minutes_per_window = _validated_number(
        record.values.get("contact_duration_min"),
        field="contact_duration_min",
        strictly_positive=False,
        unavailable_fields=unavailable_fields,
        errors=errors,
    )
    contact_minutes_per_day = (
        contact_windows_per_day * contact_minutes_per_window
        if contact_windows_per_day is not None and contact_minutes_per_window is not None
        else None
    )
    return OperationalContactBasis(
        source_result_id=record.id,
        operational_period_days=operational_period_days,
        contact_windows_per_day=contact_windows_per_day,
        contact_minutes_per_window=contact_minutes_per_window,
        contact_minutes_per_day=contact_minutes_per_day,
        time_basis=(
            "explicit_daily" if contact_windows_per_day is not None else "not_available"
        ),
        unavailable_fields=tuple(unavailable_fields),
        validation_errors=tuple(errors),
    )


def _validated_number(
    value: Any,
    *,
    field: str,
    strictly_positive: bool,
    unavailable_fields: list[str],
    errors: list[str],
) -> float | None:
    if value is None:
        unavailable_fields.append(field)
        errors.append(f"{field} is missing")
        return None
    if isinstance(value, bool):
        unavailable_fields.append(field)
        errors.append(f"{field} must be numeric")
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        unavailable_fields.append(field)
        errors.append(f"{field} must be numeric")
        return None
    if not math.isfinite(parsed):
        unavailable_fields.append(field)
        errors.append(f"{field} must be finite")
        return None
    if strictly_positive and parsed <= 0.0:
        unavailable_fields.append(field)
        errors.append(f"{field} must be greater than zero")
        return None
    if not strictly_positive and parsed < 0.0:
        unavailable_fields.append(field)
        errors.append(f"{field} must be non-negative")
        return None
    return parsed
