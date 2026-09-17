"""CO-03 tests: architecture factories thread orbit_alt_km / inclination_deg from concept.shared."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml


def _load_concept(architecture: str):  # type: ignore[return]
    from schema.mission_model import MissionConcept
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    entry = next(m for m in data["missions"] if m.get("architecture") == architecture)
    return MissionConcept(**entry)


def test_stage_ride_threads_orbit_alt() -> None:
    """CO-03: stage_ride factory uses concept.shared.orbit_alt_km (not hardcoded 550.0)."""
    from schema.mission_model import MissionConcept
    import yaml
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    # Load Stage_Ride entry but patch the concept's shared with orbit_alt=450.0
    entry = next(m for m in raw["missions"] if m.get("architecture") == "stage_ride")
    shared = raw.get("shared", {})
    entry_with_shared = dict(entry)
    from missions.architectures.stage_ride import build
    concept = MissionConcept(**entry_with_shared)
    # Inject a different orbit altitude via shared override
    concept.shared.orbit_alt_km = 450.0  # type: ignore[assignment]
    mission = build(concept)
    assert mission.design_point.orbit_alt_km == pytest.approx(450.0), (
        f"Expected 450.0 but got {mission.design_point.orbit_alt_km}; "
        "stage_ride.py must read orbit_alt_km from concept.shared"
    )


def test_stage_ride_threads_inclination() -> None:
    """CO-03: stage_ride factory uses concept.shared.inclination_deg (not hardcoded 97.5)."""
    from schema.mission_model import MissionConcept
    import yaml
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    entry = next(m for m in raw["missions"] if m.get("architecture") == "stage_ride")
    from missions.architectures.stage_ride import build
    concept = MissionConcept(**entry)
    concept.shared.inclination_deg = 51.6  # type: ignore[assignment]
    mission = build(concept)
    assert mission.design_point.inclination_deg == pytest.approx(51.6), (
        f"Expected 51.6 but got {mission.design_point.inclination_deg}; "
        "stage_ride.py must read inclination_deg from concept.shared"
    )


@pytest.mark.parametrize("architecture,module", [
    ("free_flyer_tug", "missions.architectures.free_flyer_tug"),
    ("free_flyer_bus", "missions.architectures.free_flyer_bus"),
    ("free_flyer_inhouse", "missions.architectures.free_flyer_inhouse"),
])
def test_ff_factories_thread_orbit_alt(architecture: str, module: str) -> None:
    """CO-03: free flyer factories read orbit_alt_km from concept.shared."""
    import importlib
    from schema.mission_model import MissionConcept
    import yaml
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    entry = next(m for m in raw["missions"] if m.get("architecture") == architecture)
    mod = importlib.import_module(module)
    concept = MissionConcept(**entry)
    concept.shared.orbit_alt_km = 425.0  # type: ignore[assignment]
    mission = mod.build(concept)
    assert mission.design_point.orbit_alt_km == pytest.approx(425.0), (
        f"{module}: expected orbit_alt_km=425.0, got {mission.design_point.orbit_alt_km}"
    )


def test_no_factory_hardcodes_orbit_or_inclination() -> None:
    """CO-03: no factory file contains hardcoded 550.0 or 97.5 in DesignPoint() call."""
    factory_paths = [
        "missions/architectures/stage_ride.py",
        "missions/architectures/hosted_cubelab_iod.py",
        "missions/architectures/free_flyer_tug.py",
        "missions/architectures/free_flyer_bus.py",
        "missions/architectures/free_flyer_inhouse.py",
    ]
    for path_str in factory_paths:
        text = Path(path_str).read_text()
        assert "DesignPoint(" in text, f"{path_str} has no DesignPoint call"
        ds_start = text.index("DesignPoint(")
        # Find closing paren of DesignPoint (may span multiple lines — just check the area)
        area = text[ds_start:ds_start + 300]
        assert "550.0" not in area, f"{path_str}: hardcoded 550.0 found in DesignPoint"
        assert "97.5" not in area, f"{path_str}: hardcoded 97.5 found in DesignPoint"


def test_mission_yaml_vehicle_blocks_present() -> None:
    """CO-04: every mission entry in MISSION.yaml has a vehicle: block with required fields."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    missions = data.get("missions", [])
    assert len(missions) == 5, f"Expected 5 mission entries (Phase 19b: Free_Flyer retired), found {len(missions)}"
    for entry in missions:
        name = entry.get("name", "?")
        vehicle = entry.get("vehicle")
        assert vehicle is not None, f"Mission '{name}' is missing vehicle: block (CO-04)"
        for key in ("diameter_m", "length_m", "Cd"):
            assert key in vehicle, f"Mission '{name}' vehicle: missing '{key}'"
        payload = vehicle.get("payload")
        assert payload is not None, f"Mission '{name}' vehicle.payload is missing"
        assert "mass_kg" in payload, f"Mission '{name}' vehicle.payload missing mass_kg"
        assert "biology_min_duration_days" in payload, (
            f"Mission '{name}' vehicle.payload missing biology_min_duration_days"
        )
