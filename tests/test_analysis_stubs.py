from __future__ import annotations

"""Tests for analyses/base.py and analyses/stubs.py."""

import dataclasses

import pytest


def test_analysis_set_has_slots() -> None:
    """Test 1: AnalysisSet is a dataclass with slots=True."""
    from analyses.base import AnalysisSet

    assert hasattr(AnalysisSet, "__slots__"), "AnalysisSet must have __slots__ (slots=True)"


def test_analysis_set_has_12_fields() -> None:
    """Test 2: AnalysisSet has exactly 13 typed fields (Phase 19b: arch_evidence added)."""
    from analyses.base import AnalysisSet

    fields = list(AnalysisSet.__dataclass_fields__)
    assert len(fields) == 13
    expected = {
        "trajectory", "thermal", "mass", "orbital", "power", "comms",
        "deorbit", "cost", "regulatory", "insurance", "operations", "launch_integration",
        "arch_evidence",
    }
    assert set(fields) == expected


def test_regulatory_stub_returns_none_sentinel() -> None:
    """Test 3: RegulatoryAnalysisStub().evaluate(...) returns RegulatoryResult with regulatory_critical_path_weeks is None (Phase 20 D-3)."""
    from analyses.base import RegulatoryResult
    from analyses.stubs import RegulatoryAnalysisStub

    result = RegulatoryAnalysisStub().evaluate(
        architecture=None, vehicle=None, mission=None, registry=None
    )
    assert isinstance(result, RegulatoryResult)
    # Phase 20: NOT_ASSESSED returns None, not -1
    assert result.regulatory_critical_path_weeks is None


def test_all_stubs_return_correct_result_types() -> None:
    """Test 4: All four stubs return their respective result types."""
    from analyses.base import InsuranceResult, LaunchIntegrationResult, OperationsResult
    from analyses.stubs import (
        InsuranceAnalysisStub,
        LaunchIntegrationAnalysisStub,
        OperationsAnalysisStub,
    )

    insurance = InsuranceAnalysisStub().evaluate(mission=None, landing_ellipse=None, registry=None)
    assert isinstance(insurance, InsuranceResult)

    ops = OperationsAnalysisStub().evaluate(architecture=None, mission=None, registry=None)
    assert isinstance(ops, OperationsResult)

    li = LaunchIntegrationAnalysisStub().evaluate(vehicle=None, design_point=None, registry=None)
    assert isinstance(li, LaunchIntegrationResult)


def test_none_sentinel_in_all_result_types() -> None:
    """Test 5: Phase 20 — all four result dataclasses default sentinel fields to None (not -1)."""
    from analyses.base import (
        InsuranceResult,
        LaunchIntegrationResult,
        OperationsResult,
        RegulatoryResult,
    )

    # Phase 20 D-3: sentinel fields are int|None defaulting to None
    r = RegulatoryResult()
    assert r.regulatory_critical_path_weeks is None, "RegulatoryResult sentinel not None"

    ops = OperationsResult()
    assert ops.recovery_lead_time_days is None, "OperationsResult sentinel not None"

    li = LaunchIntegrationResult()
    assert li.schedule_critical_path_weeks is None, "LaunchIntegrationResult sentinel not None"
    assert li.nre_cost_gbp is None, "LaunchIntegrationResult.nre_cost_gbp not None"

    ins = InsuranceResult()
    assert ins.insurance_premium_estimate_gbp is None, "InsuranceResult.insurance_premium_estimate_gbp not None"


def test_result_dataclasses_are_frozen() -> None:
    """Test 6: All four stub result dataclasses are frozen — assigning to a field raises FrozenInstanceError."""
    from analyses.base import (
        InsuranceResult,
        LaunchIntegrationResult,
        OperationsResult,
        RegulatoryResult,
    )

    for cls in (RegulatoryResult, InsuranceResult, OperationsResult, LaunchIntegrationResult):
        instance = cls()  # type: ignore[call-arg]
        with pytest.raises(dataclasses.FrozenInstanceError):
            instance.x = 999  # type: ignore[attr-defined]


def test_regulatory_result_string_defaults() -> None:
    """Test 7: Phase 20 — RegulatoryResult().itar_ear_exposure == 'none'; debris_mitigation_responsibility == 'UNSET'."""
    from analyses.base import RegulatoryResult

    r = RegulatoryResult()
    # Phase 20: PHASE_18_STUB strings replaced with semantically correct defaults
    assert r.itar_ear_exposure == "none"
    assert r.debris_mitigation_responsibility == "UNSET"
