"""Tests for process/mda.py — MDA walker + MissionResults dataclass.

Phase 18 / ARCH-02: Tests 1-7 verify the generic segment walker contract.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from analyses.base import AnalysisSet, RegulatoryResult
from analyses.stubs import (
    InsuranceAnalysisStub,
    LaunchIntegrationAnalysisStub,
    OperationsAnalysisStub,
    RegulatoryAnalysisStub,
)
from core.data import Data
from core.mission import DesignPoint, Mission
from core.state import MissionState
from core.vehicle import Geometry, Payload, Vehicle
from missions.segments.base import MissionSegment
from process.mda import MDA, MissionResults


# ---------------------------------------------------------------------------
# Test fixtures
# ---------------------------------------------------------------------------

class _MockSegment(MissionSegment):
    """Minimal stub segment for walker isolation — no physics."""

    def __init__(self, tag: str, feasible: bool = True) -> None:
        self.tag = tag
        self._feasible = feasible

    def evaluate(
        self,
        vehicle: Any,
        state: MissionState,
        analyses: Any,
        registry: Any,
    ) -> tuple[Data, MissionState]:
        d = Data()
        d["tag"] = self.tag
        d["feasible"] = self._feasible
        return d, state

    @property
    def recovers_samples(self) -> bool:
        return False


def _make_analyses() -> AnalysisSet:
    """Build an AnalysisSet with stub holistic analyses and object() placeholders
    for physics fields (MDA.run does not call the physics stubs)."""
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


def _make_vehicle(tag: str = "test_vehicle") -> Vehicle:
    return Vehicle(
        tag=tag,
        geometry=Geometry(diameter_m=0.5, length_m=0.3, Cd=1.05),
        payload=Payload(
            mass_kg=10.0,
            volume_m3=0.002,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )


def _make_design_point() -> DesignPoint:
    return DesignPoint(orbit_alt_km=550.0, inclination_deg=97.5, launch_vehicle="rocketlab_electron")


def _make_mission(segments: list[MissionSegment]) -> Mission:
    return Mission(
        tag="test_mission",
        architecture="stage_ride",
        segments=segments,
        design_point=_make_design_point(),
    )


# ---------------------------------------------------------------------------
# Test 1: MissionResults construction with defaults
# ---------------------------------------------------------------------------

def test_mission_results_construction_defaults() -> None:
    """MissionResults(tag, architecture) constructs with empty Data segments and None holistic fields."""
    mr = MissionResults(tag="X", architecture="stage_ride")
    assert mr.tag == "X"
    assert mr.architecture == "stage_ride"
    # segments is an empty Data container
    assert isinstance(mr.segments, Data)
    assert list(mr.segments) == []  # no keys
    # holistic fields default to None
    assert mr.regulatory is None
    assert mr.insurance is None
    assert mr.operations is None
    assert mr.launch_integration is None


# ---------------------------------------------------------------------------
# Test 2: physics_feasible property
# ---------------------------------------------------------------------------

def test_physics_feasible_no_entry_segment() -> None:
    """physics_feasible returns True when no entry or stage_disposal_ride key is in segments."""
    mr = MissionResults(tag="X", architecture="hosted_cubelab_iod")
    assert mr.physics_feasible is True


def test_physics_feasible_with_entry_segment_true() -> None:
    """physics_feasible returns True when entry segment has feasible=True."""
    mr = MissionResults(tag="X", architecture="stage_ride")
    entry_data = Data()
    entry_data["feasible"] = True
    mr.segments["entry"] = entry_data
    assert mr.physics_feasible is True


def test_physics_feasible_with_entry_segment_false() -> None:
    """physics_feasible returns False when entry segment has feasible=False."""
    mr = MissionResults(tag="X", architecture="stage_ride")
    entry_data = Data()
    entry_data["feasible"] = False
    mr.segments["entry"] = entry_data
    assert mr.physics_feasible is False


def test_physics_feasible_with_stage_disposal_ride() -> None:
    """physics_feasible also checks stage_disposal_ride key."""
    mr = MissionResults(tag="X", architecture="stage_ride")
    ride_data = Data()
    ride_data["feasible"] = True
    mr.segments["stage_disposal_ride"] = ride_data
    assert mr.physics_feasible is True


# ---------------------------------------------------------------------------
# Test 3: landing_ellipse property
# ---------------------------------------------------------------------------

def test_landing_ellipse_no_recovery() -> None:
    """landing_ellipse returns None when no recovery segment ran."""
    mr = MissionResults(tag="X", architecture="stage_ride")
    assert mr.landing_ellipse is None


def test_landing_ellipse_with_recovery() -> None:
    """landing_ellipse returns segments['recovery'] Data when present."""
    mr = MissionResults(tag="X", architecture="free_flyer_tug")
    recovery_data = Data()
    recovery_data["target_zone"] = "utah_test_training_range"
    mr.segments["recovery"] = recovery_data
    result = mr.landing_ellipse
    assert result is recovery_data


# ---------------------------------------------------------------------------
# Test 4: MDA construction
# ---------------------------------------------------------------------------

def test_mda_construction_stores_analyses() -> None:
    """MDA(analyses) constructs and stores analyses reference."""
    analyses = _make_analyses()
    mda = MDA(analyses)
    assert mda.analyses is analyses


# ---------------------------------------------------------------------------
# Test 5: MDA.run walks segments and populates results
# ---------------------------------------------------------------------------

def test_mda_run_walks_two_segments() -> None:
    """MDA.run returns MissionResults with both segment tags populated."""
    vehicle = _make_vehicle()
    analyses = _make_analyses()
    mission = _make_mission([
        _MockSegment("on_orbit"),
        _MockSegment("entry", feasible=True),
    ])
    mda = MDA(analyses)
    results = mda.run(vehicle, mission, None)

    assert isinstance(results, MissionResults)
    assert "on_orbit" in results.segments
    assert "entry" in results.segments
    assert results.segments["on_orbit"]["tag"] == "on_orbit"
    assert results.segments["entry"]["tag"] == "entry"


# ---------------------------------------------------------------------------
# Test 6: MDA.run calls each holistic stub exactly once
# ---------------------------------------------------------------------------

def test_mda_run_calls_holistic_stubs_exactly_once() -> None:
    """MDA.run calls each holistic stub's evaluate once; regulatory is a RegulatoryResult with sentinel."""
    vehicle = _make_vehicle()
    analyses = _make_analyses()
    mission = _make_mission([_MockSegment("on_orbit")])
    mda = MDA(analyses)
    results = mda.run(vehicle, mission, None)

    # All 4 holistic results must be populated (stubs fire unconditionally)
    assert results.regulatory is not None
    assert results.insurance is not None
    assert results.operations is not None
    assert results.launch_integration is not None

    # regulatory is a RegulatoryResult — Phase 20 real class returns catalogue value (not -1 sentinel)
    assert isinstance(results.regulatory, RegulatoryResult)
    assert results.regulatory.regulatory_critical_path_weeks != -1


def test_mda_run_holistic_stubs_via_mock_called_once() -> None:
    """Verify each holistic stub.evaluate is called exactly once via mock."""
    vehicle = _make_vehicle()
    analyses = _make_analyses()

    # Replace stubs with mocks that return correct result types
    analyses.regulatory = MagicMock(spec=RegulatoryAnalysisStub)
    analyses.regulatory.evaluate.return_value = RegulatoryResult()
    from analyses.base import InsuranceResult, LaunchIntegrationResult, OperationsResult
    analyses.insurance = MagicMock()
    analyses.insurance.evaluate.return_value = InsuranceResult()
    analyses.operations = MagicMock()
    analyses.operations.evaluate.return_value = OperationsResult()
    analyses.launch_integration = MagicMock()
    analyses.launch_integration.evaluate.return_value = LaunchIntegrationResult()

    mission = _make_mission([_MockSegment("on_orbit")])
    mda = MDA(analyses)
    mda.run(vehicle, mission, None)

    analyses.regulatory.evaluate.assert_called_once()
    analyses.insurance.evaluate.assert_called_once()
    analyses.operations.evaluate.assert_called_once()
    analyses.launch_integration.evaluate.assert_called_once()


# ---------------------------------------------------------------------------
# Test 7: MDA is stateless — two runs produce equivalent results
# ---------------------------------------------------------------------------

def test_mda_is_stateless_two_runs_equivalent() -> None:
    """Calling run() twice on the same MDA instance returns equivalent MissionResults."""
    vehicle = _make_vehicle()
    analyses = _make_analyses()
    mission = _make_mission([
        _MockSegment("on_orbit"),
        _MockSegment("entry", feasible=True),
    ])
    mda = MDA(analyses)

    results1 = mda.run(vehicle, mission, None)
    results2 = mda.run(vehicle, mission, None)

    # Both runs must produce the same segment tags with identical feasible flags
    assert set(results1.segments.keys()) == set(results2.segments.keys())
    for key in results1.segments.keys():
        assert results1.segments[key]["feasible"] == results2.segments[key]["feasible"]

    # Architecture and tag must match
    assert results1.tag == results2.tag
    assert results1.architecture == results2.architecture

    # Holistic results must have identical types
    assert type(results1.regulatory) == type(results2.regulatory)
    assert type(results1.insurance) == type(results2.insurance)
