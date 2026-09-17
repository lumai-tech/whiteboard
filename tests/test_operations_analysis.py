"""Tests for OperationsAnalysis — HOLISTIC-03."""
from __future__ import annotations

import pytest

from analyses.operations import OperationsAnalysis


def test_stage_ride():
    oa = OperationsAnalysis()
    r = oa.evaluate("stage_ride")
    assert r.commanding_authority == "rocket_lab"
    assert r.team_headcount_fte == 0.5
    assert r.recovery_vessel_required is False
    assert r.recovery_lead_time_days is None
    assert r.anomaly_response_required is False


def test_hosted_cubelab_iod():
    oa = OperationsAnalysis()
    r = oa.evaluate("hosted_cubelab_iod")
    assert r.team_headcount_fte == 0.25
    assert r.commanding_authority == "host_operator"


def test_free_flyer_tug():
    oa = OperationsAnalysis()
    r = oa.evaluate("free_flyer_tug")
    assert r.team_headcount_fte == 2.0
    assert r.recovery_lead_time_days == 90
    assert r.recovery_vessel_required is True
    assert r.contact_windows_per_day == 4.5
    assert r.anomaly_response_required is True
    assert r.ground_station_model == "svalbard_ksat"


def test_free_flyer_bus_nulls_propagate():
    oa = OperationsAnalysis()
    r = oa.evaluate("free_flyer_bus")
    # null team_headcount_fte → None
    assert r.team_headcount_fte is None
    # null contact_windows_per_day → None
    assert r.contact_windows_per_day is None
    # null anomaly_response_required → bool(None or False) = False
    assert r.anomaly_response_required is False
    # recovery_lead_time_days is a real value (90) despite other nulls
    assert r.recovery_lead_time_days == 90


def test_free_flyer_inhouse():
    oa = OperationsAnalysis()
    r = oa.evaluate("free_flyer_inhouse")
    assert r.team_headcount_fte == 3.25
    assert r.commanding_authority == "lumai"
    assert r.contact_windows_per_day == 4.5
    assert r.recovery_lead_time_days == 90


def test_unknown_tag_raises_key_error():
    oa = OperationsAnalysis()
    with pytest.raises(KeyError):
        oa.evaluate("nonexistent_architecture")


def test_no_arch_evidence_parameter():
    """D-2: evaluate() must NOT accept arch_evidence."""
    import inspect
    sig = inspect.signature(OperationsAnalysis.evaluate)
    assert "arch_evidence" not in sig.parameters
