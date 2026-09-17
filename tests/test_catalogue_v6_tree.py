"""Phase 27 / Plan 02 — Verify the v6 catalogue tree exists + programme YAMLs parse."""
from __future__ import annotations

from pathlib import Path

import yaml


_ROOT = Path("data/catalogue")


class TestCatalogueTreeSkeleton:
    """Verify the new subtrees exist with README placeholders."""

    def test_existing_vocabularies_untouched(self) -> None:
        for vocab in ("adcs", "comms", "launch", "propulsion", "tps"):
            assert (_ROOT / vocab).is_dir(), f"existing vocabulary {vocab} missing — must be preserved"

    def test_mission_subtree(self) -> None:
        mission = _ROOT / "mission"
        assert mission.is_dir()
        for mid in ("M1", "M2", "M3"):
            assert (mission / mid).is_dir(), f"mission/{mid} missing"
            assert (mission / mid / "README.md").is_file(), f"mission/{mid}/README.md missing"
        for variant in ("_shared", "primary_commercial_bus", "in_house_bus", "tug"):
            assert (mission / "M3" / variant).is_dir(), f"mission/M3/{variant} missing"
            assert (mission / "M3" / variant / "README.md").is_file()

    def test_system_subtree(self) -> None:
        system = _ROOT / "system"
        assert system.is_dir()
        for sub in ("_common", "M1", "M2", "M3"):
            assert (system / sub).is_dir(), f"system/{sub} missing"
            assert (system / sub / "README.md").is_file()

    def test_safety_case_subtree(self) -> None:
        """arch-phase-A.5 — directory renamed from regulatory/ to safety_case/."""
        reg = _ROOT / "safety_case"
        assert reg.is_dir()
        for profile in ("hosted_demonstrator", "upper_stage_demonstrator", "return_vehicle"):
            assert (reg / profile).is_dir(), f"safety_case/{profile} missing"
            assert (reg / profile / "README.md").is_file()


class TestProgrammeYamls:
    """Verify the two new programme YAML files load + contain expected keys."""

    def test_capability_staircase_loads(self) -> None:
        path = _ROOT / "programme" / "capability_staircase.yaml"
        assert path.is_file()
        doc = yaml.safe_load(path.read_text())
        assert "staircase" in doc
        for mid in ("M1", "M2", "M3"):
            assert mid in doc["staircase"], f"staircase.{mid} missing"
            entries = doc["staircase"][mid]["entries"]
            assert isinstance(entries, list) and len(entries) > 0
            for entry in entries:
                assert "type" in entry and entry["type"] in ("validation_objective", "capability"), (
                    f"entry {entry.get('id')} has invalid type — must be validation_objective | capability"
                )

    def test_capability_staircase_inheritance(self) -> None:
        doc = yaml.safe_load((_ROOT / "programme" / "capability_staircase.yaml").read_text())
        assert doc["staircase"]["M1"]["inherited_from"] is None
        assert doc["staircase"]["M2"]["inherited_from"] == "M1"
        assert doc["staircase"]["M3"]["inherited_from"] == "M2"

    def test_operator_posture_loads(self) -> None:
        path = _ROOT / "programme" / "operator_posture.yaml"
        assert path.is_file()
        doc = yaml.safe_load(path.read_text())
        assert "postures" in doc
        for mid in ("M1", "M2", "M3"):
            p = doc["postures"][mid]
            assert "operator_class" in p
            assert "deorbit_authority" in p
            assert "recovery_mode" in p
            assert "tile_summary" in p, f"tile_summary missing on postures.{mid}"

    def test_operator_posture_values(self) -> None:
        """Spot-check CAA-pack-sourced values per CONTEXT D-26."""
        doc = yaml.safe_load((_ROOT / "programme" / "operator_posture.yaml").read_text())
        assert doc["postures"]["M1"]["operator_class"] == "payload_customer"
        assert doc["postures"]["M2"]["operator_class"] == "capsule_operator"
        assert doc["postures"]["M3"]["operator_class"] == "spacecraft_operator"
        assert doc["postures"]["M3"]["recovery_mode"] == "azores_controlled"
