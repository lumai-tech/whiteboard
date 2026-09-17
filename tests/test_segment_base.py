"""Tests for MissionSegment ABC contract.

Task 1 TDD RED phase: tests written before implementation.
"""
from __future__ import annotations

import pytest


def test_mission_segment_is_abc() -> None:
    """MissionSegment is abstract — instantiating it directly raises TypeError."""
    from missions.segments.base import MissionSegment

    with pytest.raises(TypeError):
        MissionSegment()  # type: ignore[abstract]


def test_subclass_without_evaluate_raises() -> None:
    """A subclass that doesn't implement evaluate() also raises TypeError."""
    from missions.segments.base import MissionSegment

    class BadSegment(MissionSegment):
        tag = "bad"

        @property
        def recovers_samples(self) -> bool:
            return False

    with pytest.raises(TypeError):
        BadSegment()  # type: ignore[abstract]


def test_concrete_subclass_can_be_constructed() -> None:
    """A concrete subclass that implements both abstract members can be instantiated."""
    from typing import Any

    from core.data import Data
    from core.state import MissionState
    from missions.segments.base import MissionSegment

    class GoodSegment(MissionSegment):
        tag = "good"

        def evaluate(
            self, vehicle: Any, state: MissionState, analyses: Any, registry: Any
        ) -> tuple[Data, MissionState]:
            return Data(), state

        @property
        def recovers_samples(self) -> bool:
            return False

    seg = GoodSegment()
    assert seg.recovers_samples is False
    assert seg.tag == "good"
