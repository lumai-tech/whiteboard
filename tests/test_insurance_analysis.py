"""Tests for InsuranceAnalysis — HOLISTIC-02, HOLISTIC-05."""
from __future__ import annotations

import math

import pytest

from analyses.insurance import InsuranceAnalysis
from analyses.insurance.liability import _casualty_area_m2


def test_ec_ff_tug_passes_faa_threshold():
    """HOLISTIC-05: FF Tug Ec must be < 1e-4 at UTTR using bounding zone model."""
    ia = InsuranceAnalysis()
    r = ia.evaluate("free_flyer_tug", capsule_diameter_m=0.75)
    assert r.expected_casualties_Ec is not None
    assert r.expected_casualties_Ec < 1e-4


def test_ec_ff_tug_nominal_value():
    """Ec ≈ 4.35e-6 for FF Tug at UTTR with 0.75m capsule (within 50% tolerance)."""
    ia = InsuranceAnalysis()
    r = ia.evaluate("free_flyer_tug", capsule_diameter_m=0.75)
    expected = 4.35e-6
    assert r.expected_casualties_Ec is not None
    assert abs(r.expected_casualties_Ec - expected) / expected < 0.5


def test_ec_na_for_stage_ride():
    ia = InsuranceAnalysis()
    r = ia.evaluate("stage_ride", capsule_diameter_m=0.75)
    assert r.expected_casualties_Ec is None
    assert r.third_party_liability_required is False


def test_ec_na_for_hosted_cubelab_iod():
    ia = InsuranceAnalysis()
    r = ia.evaluate("hosted_cubelab_iod", capsule_diameter_m=0.75)
    assert r.expected_casualties_Ec is None


def test_ec_not_none_for_free_flyer_architectures():
    ia = InsuranceAnalysis()
    for tag in ("free_flyer_tug", "free_flyer_bus", "free_flyer_inhouse"):
        r = ia.evaluate(tag, capsule_diameter_m=0.75)
        assert r.expected_casualties_Ec is not None, f"{tag} should have Ec"
        assert r.expected_casualties_Ec < 1e-4, f"{tag} Ec={r.expected_casualties_Ec} fails 1e-4"
        assert r.third_party_liability_required is True


def test_casualty_area_formula():
    """_casualty_area_m2(0.75) ≈ 2.07 m² (within 5% tolerance)."""
    ac = _casualty_area_m2(0.75)
    r_person = math.sqrt(0.6 / math.pi)
    expected = math.pi * (0.375 + r_person) ** 2
    assert abs(ac - expected) < 1e-6
    assert 1.9 < ac < 2.2


def test_insurance_result_is_frozen():
    ia = InsuranceAnalysis()
    r = ia.evaluate("free_flyer_tug", capsule_diameter_m=0.75)
    with pytest.raises(Exception):
        r.expected_casualties_Ec = 0.0  # type: ignore[misc]


def test_no_arch_evidence_parameter():
    """D-2: evaluate() must NOT accept arch_evidence."""
    import inspect
    sig = inspect.signature(InsuranceAnalysis.evaluate)
    assert "arch_evidence" not in sig.parameters
