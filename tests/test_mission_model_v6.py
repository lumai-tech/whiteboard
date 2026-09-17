"""Canonical MISSION.yaml schema tests."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from schema.mission_model import MissionModel

# ── Minimal fixtures ───────────────────────────────────────────────────


def _minimal_programme() -> dict[str, Any]:
    return {"name": "Test", "phase": "MCR_prep", "gate_target": "MCR"}


def _minimal_shared() -> dict[str, Any]:
    """Shared block requires orbit_alt_km (Union[SweepParam, float])."""
    return {"orbit_alt_km": 550.0}


def _minimal_methods() -> dict[str, Any]:
    """Methods block is required on MissionModel."""
    return {
        "trajectory": {"entry_integrator": "numeric_3dof"},
        "thermal": {"heating_relation": "sutton_graves", "tps_sizing_method": "pica_2001"},
        "mass": {"structural_method": "regress",
                 "recovery_method": "fraction",
                 "closure_method": "iterative"},
    }


def _minimal_mission_concept_dict(name: str, architecture: str | None = None) -> dict[str, Any]:
    """Minimal MissionConcept dict that passes Pydantic validation.

    Pattern lifted from tests/test_mission_model_19b_fields.py.
    """
    d: dict[str, Any] = {
        "name": name,
        "entry_mass_kg": 50.0,
        "diameter_m": 0.5,
        "height_m": 0.6,
        "cd": 1.0,
        "dry_mass_initial_kg": 45.0,
        "payload_mass_kg": 10.0,
        "tps_material": "PICA_family",
        "trajectory_class": "LEO_Nominal",
    }
    if architecture is not None:
        d["architecture"] = architecture
    return d


def _minimal_model_kwargs() -> dict[str, Any]:
    return {
        "programme": _minimal_programme(),
        "shared": _minimal_shared(),
        "methods": _minimal_methods(),
    }


# ── Canonical MISSION.yaml ─────────────────────────────────────────────


class TestMissionYamlV6Shape:
    """MISSION.yaml carries five fully-materialized canonical mission concepts."""

    def test_mission_yaml_parses(self) -> None:
        raw = yaml.safe_load(Path("MISSION.yaml").read_text())
        assert "mission_block" not in raw
        model = MissionModel(**raw)
        assert len(model.missions) == 5, (
            f"expected 5 canonical mission concepts, got {len(model.missions)}"
        )

    def test_legacy_concept_names_present(self) -> None:
        raw = yaml.safe_load(Path("MISSION.yaml").read_text())
        assert {m["name"] for m in raw["missions"]} == {
            "Hosted_IOD", "Stage_Ride", "Free_Flyer_Bus", "Free_Flyer_Inhouse", "Free_Flyer_Tug",
        }

    def test_architectures_preserved(self) -> None:
        """Every mission declares its compatibility provenance explicitly."""
        raw = yaml.safe_load(Path("MISSION.yaml").read_text())
        assert {m["architecture"] for m in raw["missions"]} == {
            "hosted_cubelab_iod", "stage_ride", "free_flyer_bus", "free_flyer_inhouse", "free_flyer_tug",
        }

    def test_mission_design_subviews_present(self) -> None:
        """Each mission carries the declarative sub-view config per CONTEXT D-17."""
        raw = yaml.safe_load(Path("MISSION.yaml").read_text())
        expected = [
            "shape_claim",
            "science_envelope",
            "entry_descent",
            "orbital_lifetime",
            "visibility",
            "cost_per_performance",
            "trade_studies",
            "closure",
        ]
        assert all(m["mission_design_subviews"] == expected for m in raw["missions"])

    def test_keyed_compatibility_blocks_are_absent(self) -> None:
        raw = yaml.safe_load(Path("MISSION.yaml").read_text())
        assert "mission_block" not in raw
        assert "mission_block" not in raw["programme"]
