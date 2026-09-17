"""Tests for LaunchIntegrationAnalysis — HOLISTIC-04."""
from __future__ import annotations

import pytest

from analyses.launch_integration import LaunchIntegrationAnalysis


def test_stage_ride():
    la = LaunchIntegrationAnalysis()
    r = la.evaluate("stage_ride")
    assert r.nre_cost_gbp == 525000.0
    assert r.schedule_critical_path_weeks == 6


def test_hosted_cubelab_iod():
    la = LaunchIntegrationAnalysis()
    r = la.evaluate("hosted_cubelab_iod")
    assert r.nre_cost_gbp == 425000.0
    assert r.schedule_critical_path_weeks == 8


def test_free_flyer_tug():
    la = LaunchIntegrationAnalysis()
    r = la.evaluate("free_flyer_tug")
    assert r.nre_cost_gbp == 900000.0
    assert r.schedule_critical_path_weeks == 52


def test_free_flyer_bus_null_schedule():
    la = LaunchIntegrationAnalysis()
    r = la.evaluate("free_flyer_bus")
    assert r.nre_cost_gbp == 750000.0
    assert r.schedule_critical_path_weeks is None


def test_free_flyer_inhouse():
    la = LaunchIntegrationAnalysis()
    r = la.evaluate("free_flyer_inhouse")
    assert r.nre_cost_gbp == 1500000.0
    assert r.schedule_critical_path_weeks == 52


def test_unknown_tag_raises_key_error():
    la = LaunchIntegrationAnalysis()
    with pytest.raises(KeyError):
        la.evaluate("nonexistent_architecture")


def test_result_is_frozen():
    la = LaunchIntegrationAnalysis()
    r = la.evaluate("stage_ride")
    with pytest.raises(Exception):
        r.nre_cost_gbp = 0.0  # type: ignore[misc]


def test_no_arch_evidence_parameter():
    """D-2: evaluate() must NOT accept arch_evidence."""
    import inspect
    sig = inspect.signature(LaunchIntegrationAnalysis.evaluate)
    assert "arch_evidence" not in sig.parameters
