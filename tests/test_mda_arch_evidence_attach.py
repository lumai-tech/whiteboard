"""Phase 19b / Plan 03 — MissionResults.arch_evidence + MDA.run() attachment (TRADES-01)."""
from __future__ import annotations

import dataclasses


def test_mission_results_has_arch_evidence_field() -> None:
    """Test A: MissionResults has arch_evidence field defaulting to None."""
    from process.mda import MissionResults
    fields = [f.name for f in dataclasses.fields(MissionResults)]
    assert "arch_evidence" in fields
    mr = MissionResults(tag="test", architecture="stage_ride")
    assert mr.arch_evidence is None


def _build_stage_ride() -> tuple:
    """Helper — build a real Stage_Ride Vehicle + Mission via process/run.py factories."""
    import yaml
    from pathlib import Path
    from schema.mission_model import MissionConcept
    from process.run import (
        _build_mission_for_concept,
        _build_phase18_analyses,
        _build_vehicle_from_concept,
    )
    from process.validate import validate_mission

    mm = validate_mission("MISSION.yaml")
    concept = next(s for s in mm.missions if s.architecture is not None
                   and s.architecture == "stage_ride")
    concept.shared = mm.shared
    vehicle = _build_vehicle_from_concept(concept)
    mission = _build_mission_for_concept(concept)
    analyses = _build_phase18_analyses()
    return vehicle, mission, analyses


def test_mda_attaches_arch_evidence_when_present() -> None:
    """Test B: MDA.run() attaches analyses.arch_evidence[arch_tag] to MissionResults."""
    from analyses.arch_evidence import (
        ArchitectureEvidenceSet, EvidenceQuality, EvidenceRecord,
    )
    from process.mda import MDA

    vehicle, mission, analyses = _build_stage_ride()
    fake_aes = ArchitectureEvidenceSet(
        architecture_tag="stage_ride",
        records={
            "sample_return": EvidenceRecord(
                driver="sample_return", claim="no", evidence_source="x",
                evidence_quality=EvidenceQuality.CONFIRMED,
                engagement_required=False, owner="Lumai",
            )
        },
    )
    analyses.arch_evidence = {"stage_ride": fake_aes}

    from pathlib import Path
    from supply.registry import SupplyRegistry
    registry = SupplyRegistry(Path("data/catalogue"))

    mr = MDA(analyses).run(vehicle, mission, registry=registry)
    assert mr.arch_evidence is fake_aes


def test_mda_leaves_arch_evidence_none_when_absent() -> None:
    """Test C: MDA.run() leaves results.arch_evidence None when no matching key in analyses.arch_evidence."""
    from process.mda import MDA

    vehicle, mission, analyses = _build_stage_ride()
    # analyses.arch_evidence is default {} — no "stage_ride" key
    assert analyses.arch_evidence == {}

    from pathlib import Path
    from supply.registry import SupplyRegistry
    registry = SupplyRegistry(Path("data/catalogue"))

    mr = MDA(analyses).run(vehicle, mission, registry=registry)
    assert mr.arch_evidence is None
