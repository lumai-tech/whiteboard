"""Recovery segment — pass-through stub (Phase 18; full impl in Phase 20).

Phase 20 will add: landing ellipse computation, Ec (expected casualties), recovery
logistics cost model (HOLISTIC-02 / RECOVERY-01).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from core.data import Data
from core.state import MissionState
from missions.segments.base import MissionSegment

if TYPE_CHECKING:
    from analyses.base import AnalysisSet
    from core.vehicle import Vehicle


class Recovery(MissionSegment):
    """Recovery segment — sample physical recovery after re-entry.

    Phase 18 stub: passes state through unchanged; returns feasible=True.
    Full landing ellipse + Ec + recovery logistics added in Phase 20.
    """

    tag: str = "recovery"

    def __init__(self, target_zone: str = "utah_test_training_range") -> None:
        self.target_zone = target_zone

    @property
    def recovers_samples(self) -> bool:
        return True  # Recovery is the segment that physically recovers samples

    def evaluate(
        self,
        vehicle: "Vehicle",
        state: MissionState,
        analyses: "AnalysisSet",
        registry: Any,
    ) -> tuple[Data, MissionState]:
        data = Data()
        data["tag"] = self.tag
        data["feasible"] = True
        data["target_zone"] = self.target_zone
        # Phase 20: landing ellipse, Ec, recovery logistics added here.
        return data, state
