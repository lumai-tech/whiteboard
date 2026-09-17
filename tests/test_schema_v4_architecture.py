"""Pydantic-level tests for the v4 schema extension: architecture key + VehicleBlock.

Phase 18 Plan 02 / ARCH-01 ARCH-03 ARCH-05.
Tests cover: architecture: field preservation, VehicleBlock + PayloadBlock construction,
optional-field behaviour, and import correctness.
"""
from __future__ import annotations

from schema.mission_model import MissionConcept


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_concept_kwargs() -> dict:
    """Minimum fields required to construct MissionConcept (mirrors _VALID_YAML fixture)."""
    return {
        "name": "Test_Concept",
        "entry_mass_kg": 20.0,
        "diameter_m": 0.30,
        "height_m": 0.35,
        "cd": 1.05,
        "dry_mass_initial_kg": 18.0,
        "payload_mass_kg": 8.0,
        "tps_material": "PICA_family",
        "trajectory_class": "LEO_Nominal",
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_architecture_stage_ride_coercion() -> None:
    """Test 1: MissionConcept preserves its declared architecture key."""
    kwargs = _minimal_concept_kwargs()
    mc = MissionConcept(architecture="stage_ride", **kwargs)
    assert mc.architecture == "stage_ride"


def test_architecture_custom_string_is_preserved() -> None:
    """Scenario migration leaves architecture as opaque compatibility provenance."""
    kwargs = _minimal_concept_kwargs()
    mc = MissionConcept(architecture="bogus_arch", **kwargs)
    assert mc.architecture == "bogus_arch"


def test_architecture_optional_none() -> None:
    """Test 3: MissionConcept without architecture= constructs successfully (None)."""
    kwargs = _minimal_concept_kwargs()
    mc = MissionConcept(**kwargs)
    assert mc.architecture is None


def test_vehicle_block_with_biology_duration() -> None:
    """Test 4: MissionConcept with full vehicle: block including biology_min_duration_days."""
    kwargs = _minimal_concept_kwargs()
    vehicle_data = {
        "diameter_m": 0.5,
        "length_m": 0.3,
        "Cd": 1.05,
        "payload": {
            "mass_kg": 10.0,
            "volume_m3": 0.002,
            "biology_min_duration_days": 5,
            "temperature_limits_K": [274.0, 310.0],
        },
    }
    mc = MissionConcept(vehicle=vehicle_data, **kwargs)
    assert mc.vehicle is not None
    assert mc.vehicle.payload.biology_min_duration_days == 5.0


def test_vehicle_optional_none() -> None:
    """Test 5: MissionConcept without vehicle= constructs successfully (None)."""
    kwargs = _minimal_concept_kwargs()
    mc = MissionConcept(**kwargs)
    assert mc.vehicle is None


def test_architecture_is_a_plain_string() -> None:
    """MissionConcept no longer exposes an architecture enum."""
    kwargs = _minimal_concept_kwargs()
    mc = MissionConcept(architecture="free_flyer_tug", **kwargs)
    assert type(mc.architecture) is str
    assert mc.architecture == "free_flyer_tug"
