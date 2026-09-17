"""Tests for missions/architectures/ — 5 architecture factory functions.

Phase 18 / ARCH-02: Verifies each factory produces the correct Mission segment
list and that all 5 architectures run end-to-end via MDA.run() without exception.
"""
from __future__ import annotations

import pytest

from analyses.base import AnalysisSet, RegulatoryResult
from analyses.stubs import (
    InsuranceAnalysisStub,
    LaunchIntegrationAnalysisStub,
    OperationsAnalysisStub,
    RegulatoryAnalysisStub,
)
from core.mission import Mission
from core.vehicle import Geometry, Payload, Vehicle
from process.mda import MDA, MissionResults
from schema.mission_model import MissionConcept, SubsystemConfig


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

def _make_phase18_analyses() -> AnalysisSet:
    return AnalysisSet(
        trajectory=object(),
        thermal=object(),
        mass=object(),
        orbital=object(),
        power=object(),
        comms=object(),
        deorbit=object(),
        cost=object(),
        regulatory=RegulatoryAnalysisStub(),
        insurance=InsuranceAnalysisStub(),
        operations=OperationsAnalysisStub(),
        launch_integration=LaunchIntegrationAnalysisStub(),
    )


def _make_phase18_vehicle(name: str = "test_vehicle") -> Vehicle:
    return Vehicle(
        tag=name,
        geometry=Geometry(diameter_m=0.5, length_m=0.3, Cd=1.05),
        payload=Payload(
            mass_kg=10.0,
            volume_m3=0.002,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )


def _make_nominal_concept(name: str = "Test_Concept") -> MissionConcept:
    """Minimal valid MissionConcept for Phase 18 architecture factory tests."""
    return MissionConcept(
        name=name,
        entry_mass_kg=15.0,
        diameter_m=0.5,
        height_m=0.3,
        cd=1.05,
        dry_mass_initial_kg=12.0,
        payload_mass_kg=10.0,
        tps_material="PICA_family",
        trajectory_class="LEO_Nominal",
        mission_duration_days=90.0,
        subsystems=SubsystemConfig(
            adcs_type="3axis",
            comms_link_type="sband",
            power_architecture="solar_battery",
            propulsion_type=None,
        ),
    )


# ---------------------------------------------------------------------------
# Test 1: missions.architectures has a build() for each architecture
# ---------------------------------------------------------------------------

def test_all_architecture_modules_have_build_function() -> None:
    """Each architecture module exposes a callable build() function."""
    import missions.architectures.hosted_cubelab_iod as hosted
    import missions.architectures.stage_ride as stage
    import missions.architectures.free_flyer_tug as tug
    import missions.architectures.free_flyer_bus as bus
    import missions.architectures.free_flyer_inhouse as inhouse

    for mod in [hosted, stage, tug, bus, inhouse]:
        assert callable(getattr(mod, "build", None)), (
            f"{mod.__name__} must expose a build() function"
        )


# ---------------------------------------------------------------------------
# Test 2: stage_ride.build returns Mission with 2 segments (no Recovery)
# ---------------------------------------------------------------------------

def test_stage_ride_build_segment_list() -> None:
    """stage_ride.build returns Mission with architecture=STAGE_RIDE and [OnOrbit, StageDisposalRide]."""
    from missions.architectures import stage_ride
    from missions.segments.on_orbit import OnOrbit
    from missions.segments.stage_disposal_ride import StageDisposalRide

    concept = _make_nominal_concept("Stage_Ride_Test")
    mission = stage_ride.build(concept)

    assert isinstance(mission, Mission)
    assert mission.architecture == "stage_ride"
    assert len(mission.segments) == 2
    assert isinstance(mission.segments[0], OnOrbit)
    assert isinstance(mission.segments[1], StageDisposalRide)
    # No Recovery segment — Stage Ride is destructive
    from missions.segments.recovery import Recovery
    assert not any(isinstance(s, Recovery) for s in mission.segments)


# ---------------------------------------------------------------------------
# Test 3: hosted_cubelab_iod.build returns Mission with 3 segments
# ---------------------------------------------------------------------------

def test_hosted_cubelab_iod_build_segment_list() -> None:
    """hosted_cubelab_iod.build returns Mission with [OnOrbit, NaturalDecay, DestructiveEntry]."""
    from missions.architectures import hosted_cubelab_iod
    from missions.segments.destructive_entry import DestructiveEntry
    from missions.segments.natural_decay import NaturalDecay
    from missions.segments.on_orbit import OnOrbit

    concept = _make_nominal_concept("Hosted_IOD_Test")
    mission = hosted_cubelab_iod.build(concept)

    assert isinstance(mission, Mission)
    assert mission.architecture == "hosted_cubelab_iod"
    assert len(mission.segments) == 3
    assert isinstance(mission.segments[0], OnOrbit)
    assert isinstance(mission.segments[1], NaturalDecay)
    assert isinstance(mission.segments[2], DestructiveEntry)


# ---------------------------------------------------------------------------
# Test 4: free_flyer_tug.build returns Mission with 4 segments
# ---------------------------------------------------------------------------

def test_free_flyer_tug_build_segment_list() -> None:
    """free_flyer_tug.build returns [OnOrbit, DeorbitBurn(executor='contractor'), Entry, Recovery]."""
    from missions.architectures import free_flyer_tug
    from missions.segments.deorbit_burn import DeorbitBurn
    from missions.segments.entry import Entry
    from missions.segments.on_orbit import OnOrbit
    from missions.segments.recovery import Recovery

    concept = _make_nominal_concept("FF_Tug_Test")
    mission = free_flyer_tug.build(concept)

    assert isinstance(mission, Mission)
    assert mission.architecture == "free_flyer_tug"
    assert len(mission.segments) == 4
    assert isinstance(mission.segments[0], OnOrbit)
    assert isinstance(mission.segments[1], DeorbitBurn)
    assert isinstance(mission.segments[2], Entry)
    assert isinstance(mission.segments[3], Recovery)
    # Tug: contractor executes deorbit
    assert mission.segments[1].executor == "contractor"


# ---------------------------------------------------------------------------
# Test 5: free_flyer_bus and free_flyer_inhouse segment shapes
# ---------------------------------------------------------------------------

def test_free_flyer_bus_build_segment_list() -> None:
    """free_flyer_bus.build returns same 4-segment shape as tug, architecture=FREE_FLYER_BUS."""
    from missions.architectures import free_flyer_bus
    from missions.segments.deorbit_burn import DeorbitBurn
    from missions.segments.entry import Entry
    from missions.segments.on_orbit import OnOrbit
    from missions.segments.recovery import Recovery

    concept = _make_nominal_concept("FF_Bus_Test")
    mission = free_flyer_bus.build(concept)

    assert mission.architecture == "free_flyer_bus"
    assert len(mission.segments) == 4
    assert isinstance(mission.segments[0], OnOrbit)
    assert isinstance(mission.segments[1], DeorbitBurn)
    assert isinstance(mission.segments[2], Entry)
    assert isinstance(mission.segments[3], Recovery)
    assert mission.segments[1].executor == "contractor"


def test_free_flyer_inhouse_build_segment_list() -> None:
    """free_flyer_inhouse.build returns same 4-segment shape but DeorbitBurn(executor='lumai')."""
    from missions.architectures import free_flyer_inhouse
    from missions.segments.deorbit_burn import DeorbitBurn
    from missions.segments.entry import Entry
    from missions.segments.on_orbit import OnOrbit
    from missions.segments.recovery import Recovery

    concept = _make_nominal_concept("FF_Inhouse_Test")
    mission = free_flyer_inhouse.build(concept)

    assert mission.architecture == "free_flyer_inhouse"
    assert len(mission.segments) == 4
    assert isinstance(mission.segments[0], OnOrbit)
    assert isinstance(mission.segments[1], DeorbitBurn)
    assert isinstance(mission.segments[2], Entry)
    assert isinstance(mission.segments[3], Recovery)
    # Inhouse: lumai executes deorbit
    assert mission.segments[1].executor == "lumai"


# ---------------------------------------------------------------------------
# Test 6 (ARCH-02): All 5 architectures run end-to-end via MDA.run()
# ---------------------------------------------------------------------------

_ARCHITECTURE_PARAMS = [
    ("hosted_cubelab_iod", "hosted_cubelab_iod"),
    ("stage_ride", "stage_ride"),
    ("free_flyer_tug", "free_flyer_tug"),
    ("free_flyer_bus", "free_flyer_bus"),
    ("free_flyer_inhouse", "free_flyer_inhouse"),
]


@pytest.mark.parametrize("arch_module,arch_type", _ARCHITECTURE_PARAMS)
def test_arch02_all_architectures_produce_mission_results(
    arch_module: str, arch_type: str
) -> None:
    """ARCH-02: each architecture factory + MDA.run() produces a populated MissionResults."""
    import importlib

    mod = importlib.import_module(f"missions.architectures.{arch_module}")
    concept = _make_nominal_concept(arch_module)
    mission = mod.build(concept)

    vehicle = _make_phase18_vehicle(arch_module)
    analyses = _make_phase18_analyses()

    # Phase 19 / CO-01: StageDisposalRide requires a real registry; pass one for all archs.
    from pathlib import Path
    from supply.registry import SupplyRegistry
    reg = SupplyRegistry(Path("data/catalogue"))

    # No exception must be raised
    results = MDA(analyses).run(vehicle, mission, reg)

    assert isinstance(results, MissionResults)
    assert results.architecture == arch_type
    # segments must be populated (at least the first segment ran)
    assert len(list(results.segments.keys())) > 0
    # all 4 holistic stubs must have fired
    assert results.regulatory is not None
    assert results.insurance is not None
    assert results.operations is not None
    assert results.launch_integration is not None
    # regulatory is the typed RegulatoryResult — Phase 20 real class returns catalogue value (not -1 sentinel)
    assert isinstance(results.regulatory, RegulatoryResult)
    assert results.regulatory.regulatory_critical_path_weeks != -1
