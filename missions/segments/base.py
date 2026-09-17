"""MissionSegment abstract base class — Phase 18 / ARCHITECTURE.md §9.1.

All mission segments implement this contract. Segments are pure:
evaluate() must have no side effects outside its return values.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from core.data import Data
from core.state import MissionState

if TYPE_CHECKING:
    from analyses.base import AnalysisSet
    from core.vehicle import Vehicle


class MissionSegment(ABC):
    """A typed phase of the mission. Per ARCHITECTURE.md §9.1.

    Segments are pure: evaluate() must have no side effects outside its
    return values. Convergence loops (orbital, entry) are segment-internal
    per ARCHITECTURE.md §10.1 — the MDA walker runs each segment in order
    and does no convergence checks of its own.
    """

    tag: str

    @abstractmethod
    def evaluate(
        self,
        vehicle: "Vehicle",
        state: MissionState,
        analyses: "AnalysisSet",
        registry: Any,  # Phase 18: stub registry; Phase 19: SupplyRegistry
    ) -> tuple[Data, MissionState]:
        """Run this segment.

        Returns: (segment_results, updated_state).
            segment_results — Data container keyed by analysis output name.
            updated_state   — reflects mass consumed, time elapsed, orbit updated.
        """
        ...

    @property
    @abstractmethod
    def recovers_samples(self) -> bool:
        """True only if this segment sequence leads to physical sample recovery."""
        ...
