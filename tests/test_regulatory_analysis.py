"""Tests for RegulatoryAnalysis — HOLISTIC-01."""
from __future__ import annotations

import pytest

from analyses.regulatory import RegulatoryAnalysis


def test_stage_ride_critical_path():
    ra = RegulatoryAnalysis()
    r = ra.evaluate("stage_ride")
    assert r.regulatory_critical_path_weeks == 6
    assert r.operator_licence_required is False
    assert r.ofcom_filing_required is False
    assert r.caa_reentry_approval_required is False
    assert r.debris_mitigation_responsibility == "Rocket Lab"
    assert r.itar_ear_exposure == "low"


def test_hosted_cubelab_iod():
    ra = RegulatoryAnalysis()
    r = ra.evaluate("hosted_cubelab_iod")
    assert r.regulatory_critical_path_weeks == 8
    assert r.operator_licence_required is False
    assert r.biological_export_required is True


def test_free_flyer_tug_full():
    ra = RegulatoryAnalysis()
    r = ra.evaluate("free_flyer_tug")
    assert r.operator_licence_required is True
    assert r.operator_licence_lead_weeks == 52
    assert r.caa_reentry_approval_required is True
    assert r.caa_lead_weeks == 52
    assert r.regulatory_critical_path_weeks == 52
    assert r.ofcom_filing_required is True
    assert r.ofcom_lead_weeks == 20


def test_free_flyer_bus_nulls_propagate():
    ra = RegulatoryAnalysis()
    r = ra.evaluate("free_flyer_bus")
    # null operator_licence_required → bool(None or False) = False
    assert r.operator_licence_required is False
    # null regulatory_critical_path_weeks → None (NOT_ASSESSED)
    assert r.regulatory_critical_path_weeks is None
    # caa fields are real values
    assert r.caa_reentry_approval_required is True
    assert r.caa_lead_weeks == 52


def test_free_flyer_inhouse():
    ra = RegulatoryAnalysis()
    r = ra.evaluate("free_flyer_inhouse")
    assert r.operator_licence_required is True
    assert r.regulatory_critical_path_weeks == 52
    assert r.debris_mitigation_responsibility == "Lumai"


def test_unknown_tag_raises_key_error():
    ra = RegulatoryAnalysis()
    with pytest.raises(KeyError):
        ra.evaluate("nonexistent_architecture")


def test_result_is_frozen():
    ra = RegulatoryAnalysis()
    r = ra.evaluate("stage_ride")
    with pytest.raises(Exception):
        r.regulatory_critical_path_weeks = 999  # type: ignore[misc]


def test_no_arch_evidence_parameter():
    """D-2: evaluate() must NOT accept arch_evidence."""
    import inspect
    sig = inspect.signature(RegulatoryAnalysis.evaluate)
    assert "arch_evidence" not in sig.parameters
