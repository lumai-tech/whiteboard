"""Phase 19b/20 — Holistic stubs accept arch_evidence and map quality to sentinels (TRADES-01 / D-3 / D-4).

Phase 20 (Plan 02) changes:
  - NOT_ASSESSED quality → None (not -1) for all sentinel int|None fields
  - CONFIRMED → 0 (unchanged)
  - PRELIMINARY → -2 (unchanged)
  - ASSUMED → -3 (unchanged)
  - insurance_premium_estimate_gbp is float|None; InsuranceStub no longer writes -3 to it
"""
from __future__ import annotations


def _aes(records_spec: dict[str, str]) -> object:
    """Build a minimal ArchitectureEvidenceSet from {driver_name: quality_string}."""
    from analyses.arch_evidence import (
        ArchitectureEvidenceSet, EvidenceQuality, EvidenceRecord,
    )
    records = {
        d: EvidenceRecord(driver=d, claim="c", evidence_source="s",
                          evidence_quality=EvidenceQuality(q),
                          engagement_required=False, owner="Lumai")
        for d, q in records_spec.items()
    }
    return ArchitectureEvidenceSet(architecture_tag="test", records=records)


def test_regulatory_stub_backward_compat_no_arch_evidence() -> None:
    """Test 1: Regulatory stub returns None sentinel when arch_evidence is omitted (Phase 20 D-3)."""
    from analyses.stubs import RegulatoryAnalysisStub
    r = RegulatoryAnalysisStub().evaluate(None, None, None, None)
    # Phase 20: NOT_ASSESSED returns None, not -1
    assert r.regulatory_critical_path_weeks is None
    assert r.operator_licence_required is False
    assert r.caa_lead_weeks is None


def test_regulatory_stub_confirmed_evidence_gives_zero_weeks() -> None:
    """Test 2: CONFIRMED evidence on regulatory_critical_path maps to 0 weeks (D-4)."""
    from analyses.stubs import RegulatoryAnalysisStub
    aes = _aes({"regulatory_critical_path": "CONFIRMED"})
    r = RegulatoryAnalysisStub().evaluate(None, None, None, None, arch_evidence=aes)
    assert r.regulatory_critical_path_weeks == 0
    # operator_licence is NOT in the evidence set — stays at None (NOT_ASSESSED)
    assert r.operator_licence_lead_weeks is None


def test_regulatory_stub_preliminary_operator_licence() -> None:
    """Test 3: PRELIMINARY operator_licence → -2 sentinel and required=True (D-4)."""
    from analyses.stubs import RegulatoryAnalysisStub
    aes = _aes({"operator_licence": "PRELIMINARY"})
    r = RegulatoryAnalysisStub().evaluate(None, None, None, None, arch_evidence=aes)
    assert r.operator_licence_lead_weeks == -2
    assert r.operator_licence_required is True  # -2 != None and -2 != 0


def test_insurance_stub_backward_compat_no_evidence() -> None:
    """Test 4: Insurance stub returns None sentinel when arch_evidence is omitted (Phase 20 D-3)."""
    from analyses.stubs import InsuranceAnalysisStub
    r = InsuranceAnalysisStub().evaluate(None, None, None)
    # Phase 20: insurance_premium_estimate_gbp is out of scope — stays None
    assert r.insurance_premium_estimate_gbp is None
    assert r.third_party_liability_required is False


def test_insurance_stub_assumed_third_party_liability() -> None:
    """Test 5: ASSUMED third_party_liability → required=True (D-4); premium stays None (out of scope)."""
    from analyses.stubs import InsuranceAnalysisStub
    aes = _aes({"third_party_liability": "ASSUMED"})
    r = InsuranceAnalysisStub().evaluate(None, None, None, arch_evidence=aes)
    # Phase 20: insurance_premium_estimate_gbp is out of scope; third_party_liability_required comes from _weeks_to_required
    assert r.insurance_premium_estimate_gbp is None
    assert r.third_party_liability_required is True  # ASSUMED → _weeks_to_required(-3) = True


def test_operations_stub_backward_compat_and_evidence() -> None:
    """Test 6: Operations stub backward-compat returns None; CONFIRMED ops_fte → 0."""
    from analyses.stubs import OperationsAnalysisStub
    # Backward-compat path — NOT_ASSESSED → None
    r0 = OperationsAnalysisStub().evaluate(None, None, None)
    assert r0.recovery_lead_time_days is None
    # Evidence path — CONFIRMED → 0
    aes = _aes({"ops_fte": "CONFIRMED"})
    r1 = OperationsAnalysisStub().evaluate(None, None, None, arch_evidence=aes)
    assert r1.recovery_lead_time_days == 0


def test_launch_integration_stub_backward_compat_and_evidence() -> None:
    """Test 7: LaunchIntegration backward-compat returns None; PRELIMINARY programme_cost → -2."""
    from analyses.stubs import LaunchIntegrationAnalysisStub
    # Backward-compat path — NOT_ASSESSED → None
    r0 = LaunchIntegrationAnalysisStub().evaluate(None, None, None)
    assert r0.schedule_critical_path_weeks is None
    # PRELIMINARY → -2
    aes = _aes({"programme_cost": "PRELIMINARY"})
    r1 = LaunchIntegrationAnalysisStub().evaluate(None, None, None, arch_evidence=aes)
    assert r1.schedule_critical_path_weeks == -2
