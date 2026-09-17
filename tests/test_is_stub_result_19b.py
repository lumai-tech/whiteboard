"""Phase 19b/20 — _is_stub_result sentinel scheme tests (TRADES-01 / D-3 / D-7).

Phase 20 (Plan 02) retires the -1/-2/-3 integer sentinel scheme.
None-based sentinel scheme replaces it:
  - _SENTINEL_FIELDS fields default to None (not -1)
  - _is_stub_result fires when a _SENTINEL_FIELDS field is None
  - Any integer value on a _SENTINEL_FIELDS field means "real computed value"
  - _is_stub_result does NOT fire on non-None integer values
"""
from __future__ import annotations


def test_is_stub_result_none_is_stub() -> None:
    """Test 1: None → True (Phase 18/20 behaviour preserved)."""
    from process.gate_readiness import _is_stub_result
    assert _is_stub_result(None) is True


def test_is_stub_result_non_dataclass_is_not_stub() -> None:
    """Test 2: A non-dataclass input → False (Phase 18/20 behaviour preserved)."""
    from process.gate_readiness import _is_stub_result
    assert _is_stub_result("hello") is False
    assert _is_stub_result(42) is False
    assert _is_stub_result({"x": 1}) is False


def test_default_regulatory_stub_detected() -> None:
    """Test 3: RegulatoryResult() (default Phase 20 — None sentinel) → True."""
    from analyses.base import RegulatoryResult
    from process.gate_readiness import _is_stub_result
    # Phase 20: default is None, not -1
    assert _is_stub_result(RegulatoryResult()) is True


def test_fully_populated_result_not_stub() -> None:
    """Test 4: RegulatoryResult with regulatory_critical_path_weeks=0 → False (CONFIRMED)."""
    from analyses.base import RegulatoryResult
    from process.gate_readiness import _is_stub_result
    r = RegulatoryResult(regulatory_critical_path_weeks=0)
    assert _is_stub_result(r) is False


def test_phase20_none_triggers_stub_detection() -> None:
    """Test 5: Phase 20 — None on _SENTINEL_FIELDS triggers stub detection; non-None int does not."""
    from analyses.base import (
        LaunchIntegrationResult,
        OperationsResult,
        RegulatoryResult,
    )
    from process.gate_readiness import _is_stub_result

    # None (NOT_ASSESSED) on each sentinel field type — must trigger
    assert _is_stub_result(RegulatoryResult(regulatory_critical_path_weeks=None)) is True
    assert _is_stub_result(OperationsResult(recovery_lead_time_days=None)) is True
    assert _is_stub_result(LaunchIntegrationResult(schedule_critical_path_weeks=None)) is True

    # Real integer values on sentinel fields — must NOT trigger
    assert _is_stub_result(RegulatoryResult(regulatory_critical_path_weeks=6)) is False
    assert _is_stub_result(OperationsResult(recovery_lead_time_days=30)) is False
    assert _is_stub_result(LaunchIntegrationResult(schedule_critical_path_weeks=12)) is False

    # Phase 19b arch_evidence values (still valid as non-None int inputs)
    # -2 (PRELIMINARY) and -3 (ASSUMED) do NOT trigger stub detection (non-None)
    assert _is_stub_result(RegulatoryResult(regulatory_critical_path_weeks=-2)) is False
    assert _is_stub_result(OperationsResult(recovery_lead_time_days=-2)) is False
    assert _is_stub_result(LaunchIntegrationResult(schedule_critical_path_weeks=-2)) is False
    assert _is_stub_result(RegulatoryResult(regulatory_critical_path_weeks=-3)) is False
