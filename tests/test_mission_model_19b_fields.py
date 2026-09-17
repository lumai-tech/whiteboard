"""Phase 19b / Plan 02 — MissionConcept optional fields (TRADES-01)."""
from __future__ import annotations


def test_mission_concept_accepts_robustness_sweep() -> None:
    """Test 1: MissionConcept parses a robustness_sweep dict."""
    from schema.mission_model import MissionConcept
    concept = MissionConcept(
        name="Test", entry_mass_kg=50.0, diameter_m=0.5, height_m=0.6, cd=1.0,
        dry_mass_initial_kg=45.0, payload_mass_kg=10.0,
        tps_material="PICA_family", trajectory_class="LEO_Nominal",
        robustness_sweep={
            "axis": "entry_vel_offset_kms",
            "values": [-0.5, 0.0, 0.5, 1.0, 1.5],
            "threshold": {"metric": "peak_decel_g", "operator": "lte", "value": 12.0},
        },
    )
    assert concept.robustness_sweep is not None
    assert concept.robustness_sweep["axis"] == "entry_vel_offset_kms"
    assert len(concept.robustness_sweep["values"]) == 5


def test_mission_concept_accepts_physics_check() -> None:
    """Test 2: MissionConcept parses a physics_check dict."""
    from schema.mission_model import MissionConcept
    concept = MissionConcept(
        name="Test", entry_mass_kg=50.0, diameter_m=0.5, height_m=0.6, cd=1.0,
        dry_mass_initial_kg=45.0, payload_mass_kg=10.0,
        tps_material="PICA_family", trajectory_class="LEO_Nominal",
        physics_check={"biology_minimum_days": 28, "entry_feasibility": True},
    )
    assert concept.physics_check == {"biology_minimum_days": 28, "entry_feasibility": True}


def test_mission_concept_accepts_arch_evidence() -> None:
    """Test 3: MissionConcept parses arch_evidence as raw dict (parsing deferred to load_arch_evidence)."""
    from schema.mission_model import MissionConcept
    concept = MissionConcept(
        name="Test", entry_mass_kg=50.0, diameter_m=0.5, height_m=0.6, cd=1.0,
        dry_mass_initial_kg=45.0, payload_mass_kg=10.0,
        tps_material="PICA_family", trajectory_class="LEO_Nominal",
        arch_evidence={
            "sample_return": {
                "claim": "no sample return",
                "evidence_source": "ARCH-01",
                "evidence_quality": "CONFIRMED",
                "engagement_required": False,
                "owner": "Lumai",
            },
        },
    )
    assert concept.arch_evidence is not None
    assert "sample_return" in concept.arch_evidence
    assert concept.arch_evidence["sample_return"]["evidence_quality"] == "CONFIRMED"


def test_mission_concept_new_fields_default_to_none() -> None:
    """Test 4: All 3 new optional fields default to None when omitted (backward compat)."""
    from schema.mission_model import MissionConcept
    concept = MissionConcept(
        name="Test", entry_mass_kg=50.0, diameter_m=0.5, height_m=0.6, cd=1.0,
        dry_mass_initial_kg=45.0, payload_mass_kg=10.0,
        tps_material="PICA_family", trajectory_class="LEO_Nominal",
    )
    assert concept.robustness_sweep is None
    assert concept.physics_check is None
    assert concept.arch_evidence is None
