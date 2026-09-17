"""Phase 19b / Plan 01 — TDD tests for analyses/arch_evidence.py (TRADES-01 / D-4 sentinel scheme)."""
from __future__ import annotations

import dataclasses
import pytest


def test_evidence_quality_enum_members() -> None:
    """Test 1: EvidenceQuality has exactly 4 string members per PRD §Part 2."""
    from analyses.arch_evidence import EvidenceQuality
    expected = {"CONFIRMED", "PRELIMINARY", "ASSUMED", "NOT_ASSESSED"}
    assert {e.name for e in EvidenceQuality} == expected
    assert {e.value for e in EvidenceQuality} == expected
    assert EvidenceQuality.CONFIRMED.value == "CONFIRMED"


def test_engagement_status_enum_members() -> None:
    """Test 2: EngagementStatus has 4 members; NA.value == 'N/A' per PRD §Part 2."""
    from analyses.arch_evidence import EngagementStatus
    assert {e.name for e in EngagementStatus} == {"REQUIRED", "IN_PROGRESS", "COMPLETE", "NA"}
    assert EngagementStatus.NA.value == "N/A"
    assert EngagementStatus.REQUIRED.value == "REQUIRED"


def test_evidence_record_is_frozen() -> None:
    """Test 3: EvidenceRecord is frozen — assignment raises FrozenInstanceError."""
    from analyses.arch_evidence import EvidenceQuality, EvidenceRecord
    rec = EvidenceRecord(
        driver="x", claim="c", evidence_source="s",
        evidence_quality=EvidenceQuality.CONFIRMED,
        engagement_required=False, owner="Lumai",
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.claim = "changed"  # type: ignore[misc]


def test_evidence_record_has_twelve_fields_and_defaults() -> None:
    """Test 4 (Phase 22): EvidenceRecord has 12 fields; the 5 new qual fields default to None."""
    from analyses.arch_evidence import EngagementStatus, EvidenceQuality, EvidenceRecord
    fields = list(EvidenceRecord.__dataclass_fields__)
    assert fields == [
        "driver", "claim", "evidence_source", "evidence_quality",
        "engagement_required", "owner", "engagement_status",
        "qualification_type", "validates_driver", "lead_time_weeks",
        "cost_estimate_gbp", "cost_confidence",
    ]
    rec = EvidenceRecord(
        driver="x", claim="c", evidence_source="s",
        evidence_quality=EvidenceQuality.CONFIRMED,
        engagement_required=False, owner="Lumai",
    )
    assert rec.engagement_status == EngagementStatus.NA
    # New optional fields all default to None
    assert rec.qualification_type is None
    assert rec.validates_driver is None
    assert rec.lead_time_weeks is None
    assert rec.cost_estimate_gbp is None
    assert rec.cost_confidence is None


def test_architecture_evidence_set_get() -> None:
    """Test 5: ArchitectureEvidenceSet.get returns record or None."""
    from analyses.arch_evidence import (
        ArchitectureEvidenceSet, EvidenceQuality, EvidenceRecord,
    )
    rec = EvidenceRecord(driver="d1", claim="c", evidence_source="s",
                         evidence_quality=EvidenceQuality.CONFIRMED,
                         engagement_required=False, owner="Lumai")
    aes = ArchitectureEvidenceSet(architecture_tag="x", records={"d1": rec})
    assert aes.get("d1") is rec
    assert aes.get("missing") is None


def test_engagement_checklist_sorted_by_owner() -> None:
    """Test 6: engagement_checklist returns only engagement_required=True, sorted by owner."""
    from analyses.arch_evidence import (
        ArchitectureEvidenceSet, EvidenceQuality, EvidenceRecord,
    )
    def _r(driver, owner, required):
        return EvidenceRecord(driver=driver, claim="c", evidence_source="s",
                              evidence_quality=EvidenceQuality.ASSUMED,
                              engagement_required=required, owner=owner)
    aes = ArchitectureEvidenceSet(architecture_tag="x", records={
        "a": _r("a", "Zeta", True),
        "b": _r("b", "Alpha", True),
        "c": _r("c", "Beta", False),  # excluded
    })
    chk = aes.engagement_checklist()
    assert len(chk) == 2
    assert [r.owner for r in chk] == ["Alpha", "Zeta"]


def test_closure_status_mapping() -> None:
    """Test 7: closure_status maps CONFIRMED→CLOSED, PRELIMINARY→OPEN, ASSUMED→OPEN, NOT_ASSESSED→INFEASIBLE."""
    from analyses.arch_evidence import (
        ArchitectureEvidenceSet, EvidenceQuality, EvidenceRecord,
    )
    def _r(driver, eq):
        return EvidenceRecord(driver=driver, claim="c", evidence_source="s",
                              evidence_quality=eq, engagement_required=False, owner="Lumai")
    aes = ArchitectureEvidenceSet(architecture_tag="x", records={
        "c1": _r("c1", EvidenceQuality.CONFIRMED),
        "p1": _r("p1", EvidenceQuality.PRELIMINARY),
        "a1": _r("a1", EvidenceQuality.ASSUMED),
        "n1": _r("n1", EvidenceQuality.NOT_ASSESSED),
    })
    assert aes.closure_status("c1") == "CLOSED"
    assert aes.closure_status("p1") == "OPEN"
    assert aes.closure_status("a1") == "OPEN"
    assert aes.closure_status("n1") == "INFEASIBLE"
    assert aes.closure_status("missing") == "N/A"


def test_load_arch_evidence_parses_concept_dict() -> None:
    """Test 8: load_arch_evidence parses a MISSION.yaml concept dict into ArchitectureEvidenceSet."""
    from analyses.arch_evidence import (
        EngagementStatus, EvidenceQuality, load_arch_evidence,
    )
    concept_dict = {
        "name": "Stage_Ride",
        "architecture": "stage_ride",
        "arch_evidence": {
            "sample_return": {
                "claim": "no sample return",
                "evidence_source": "ARCH-01",
                "evidence_quality": "CONFIRMED",
                "engagement_required": False,
                "owner": "Lumai",
            },
            "operator_licence": {
                "claim": "Rocket Lab holds licence",
                "evidence_source": "Rocket Lab User Guide",
                "evidence_quality": "PRELIMINARY",
                "engagement_required": True,
                "owner": "Rocket Lab",
                "engagement_status": "REQUIRED",
            },
            "eip_trajectory": {
                "claim": "EIP determined by Rocket Lab",
                "evidence_source": "TBD",
                "evidence_quality": "ASSUMED",
                "engagement_required": True,
                "owner": "Rocket Lab",
                "engagement_status": "REQUIRED",
            },
        },
    }
    aes = load_arch_evidence(concept_dict)
    assert aes.architecture_tag == "stage_ride"
    assert len(aes.records) == 3
    assert aes.records["sample_return"].evidence_quality == EvidenceQuality.CONFIRMED
    assert aes.records["operator_licence"].engagement_status == EngagementStatus.REQUIRED
    assert aes.records["operator_licence"].engagement_required is True
    assert aes.records["eip_trajectory"].evidence_quality == EvidenceQuality.ASSUMED


# ---------------------------------------------------------------------------
# Phase 22 / Plan 01 — qualification field extensions
# ---------------------------------------------------------------------------


def test_evidence_record_backward_compat_seven_positional_args() -> None:
    """Test B (Phase 22): Constructing EvidenceRecord with 7 positional args (old style,
    no qual fields) produces a record with the 5 new fields defaulting to None."""
    from analyses.arch_evidence import (
        EngagementStatus, EvidenceQuality, EvidenceRecord,
    )
    rec = EvidenceRecord(
        "drv_x",
        "claim text",
        "source X",
        EvidenceQuality.ASSUMED,
        True,
        "Lumai",
        EngagementStatus.REQUIRED,
    )
    assert rec.driver == "drv_x"
    assert rec.owner == "Lumai"
    assert rec.engagement_status == EngagementStatus.REQUIRED
    assert rec.qualification_type is None
    assert rec.validates_driver is None
    assert rec.lead_time_weeks is None
    assert rec.cost_estimate_gbp is None
    assert rec.cost_confidence is None


def test_evidence_record_all_twelve_fields_populated() -> None:
    """Test C (Phase 22): Constructing EvidenceRecord with all 12 fields sets them correctly."""
    from analyses.arch_evidence import (
        EngagementStatus, EvidenceQuality, EvidenceRecord,
    )
    rec = EvidenceRecord(
        driver="tps_arc_jet_qual",
        claim="TPS arc jet campaign",
        evidence_source="NASA Ames arc jet",
        evidence_quality=EvidenceQuality.ASSUMED,
        engagement_required=True,
        owner="NASA Ames",
        engagement_status=EngagementStatus.REQUIRED,
        qualification_type="arc_jet",
        validates_driver="tps_mass_fraction",
        lead_time_weeks=48,
        cost_estimate_gbp=180000.0,
        cost_confidence="ASSUMED",
    )
    assert rec.qualification_type == "arc_jet"
    assert rec.validates_driver == "tps_mass_fraction"
    assert rec.lead_time_weeks == 48
    assert rec.cost_estimate_gbp == 180000.0
    assert rec.cost_confidence == "ASSUMED"


def test_load_arch_evidence_parses_qualification_fields() -> None:
    """Test D (Phase 22): load_arch_evidence parses new qual fields when present in YAML dict."""
    from analyses.arch_evidence import load_arch_evidence
    concept_dict = {
        "name": "Stage_Ride",
        "architecture": "stage_ride",
        "arch_evidence": {
            "tps_arc_jet_qual": {
                "claim": "TPS arc jet qualification campaign",
                "evidence_source": "NASA Ames arc jet",
                "evidence_quality": "ASSUMED",
                "engagement_required": True,
                "owner": "NASA Ames",
                "engagement_status": "REQUIRED",
                "qualification_type": "arc_jet",
                "validates_driver": "tps_mass_fraction",
                "lead_time_weeks": 48,
                "cost_estimate_gbp": 180000.0,
                "cost_confidence": "ASSUMED",
            },
        },
    }
    aes = load_arch_evidence(concept_dict)
    rec = aes.records["tps_arc_jet_qual"]
    assert rec.qualification_type == "arc_jet"
    assert rec.validates_driver == "tps_mass_fraction"
    assert rec.lead_time_weeks == 48
    assert rec.cost_estimate_gbp == 180000.0
    assert rec.cost_confidence == "ASSUMED"


def test_load_arch_evidence_missing_qual_fields_defaults_to_none() -> None:
    """Test E (Phase 22): load_arch_evidence returns records with qual fields = None
    when those fields are absent from the YAML entry (backward compatibility)."""
    from analyses.arch_evidence import load_arch_evidence
    concept_dict = {
        "name": "Stage_Ride",
        "architecture": "stage_ride",
        "arch_evidence": {
            "operator_licence": {
                "claim": "Rocket Lab licence",
                "evidence_source": "Rocket Lab User Guide",
                "evidence_quality": "PRELIMINARY",
                "engagement_required": True,
                "owner": "Rocket Lab",
                "engagement_status": "REQUIRED",
            },
        },
    }
    aes = load_arch_evidence(concept_dict)
    rec = aes.records["operator_licence"]
    assert rec.qualification_type is None
    assert rec.validates_driver is None
    assert rec.lead_time_weeks is None
    assert rec.cost_estimate_gbp is None
    assert rec.cost_confidence is None


def test_load_arch_evidence_lead_time_weeks_int_coercion() -> None:
    """Test F (Phase 22): lead_time_weeks parsed from YAML int (or numeric str) becomes int."""
    from analyses.arch_evidence import load_arch_evidence
    concept_dict = {
        "name": "Test",
        "architecture": "stage_ride",
        "arch_evidence": {
            "campaign_x": {
                "claim": "x",
                "evidence_source": "s",
                "evidence_quality": "ASSUMED",
                "engagement_required": True,
                "owner": "Lumai",
                "engagement_status": "REQUIRED",
                "qualification_type": "tvac",
                "validates_driver": "biology_minimum",
                "lead_time_weeks": 16,
                "cost_estimate_gbp": None,  # explicit null permitted
                "cost_confidence": "ASSUMED",
            },
        },
    }
    aes = load_arch_evidence(concept_dict)
    rec = aes.records["campaign_x"]
    assert rec.lead_time_weeks == 16
    assert isinstance(rec.lead_time_weeks, int)
    assert rec.cost_estimate_gbp is None  # null in YAML round-trips to None
