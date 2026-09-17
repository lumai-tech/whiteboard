"""NaturalDecay segment — pass-through stub (Phase 18; full impl in Phase 20).

Phase 20 will add: NRLMSISE00 drag model, decay lifetime estimation.
The decay_lifetime_days=-1.0 sentinel is intentional — Phase 20 fills this
via NRLMSISE00 drag integration.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from core.data import Data
from core.state import MissionState
from missions.segments.base import MissionSegment

if TYPE_CHECKING:
    from analyses.base import AnalysisSet
    from core.vehicle import Vehicle


class NaturalDecay(MissionSegment):
    """Natural orbital decay segment (Architecture 5: Natural Decay).

    Phase 18 stub: passes state through unchanged; returns feasible=True.
    Full NRLMSISE00 drag + decay lifetime estimation added in Phase 20.
    """

    tag: str = "natural_decay"

    def __init__(self, initial_alt_km: float) -> None:
        self.initial_alt_km = initial_alt_km

    @property
    def recovers_samples(self) -> bool:
        return False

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
        data["initial_alt_km"] = self.initial_alt_km
        data["decay_lifetime_days"] = -1.0  # sentinel — Phase 20 fills via NRLMSISE00 drag
        return data, state
