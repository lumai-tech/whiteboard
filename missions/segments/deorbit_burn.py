"""DeorbitBurn segment — ΔV budget and Tsiolkovsky mass decrement (Phase 18).

Delegates to knowledge.deorbit.compute_deorbit_budget exactly as process/run.py does
today. Returns Data with delta_v and propellant fields; decrements state.mass_kg.

Phase 18 default parameters for inclination_change_deg, incl_abs_deg, landing_lat_deg
mirror process/run.py lines 419-440. Phase 19 will thread these through MissionConcept.shared.
"""
from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any

from core.data import Data
from core.state import MissionState
from analyses.astrodynamics.deorbit import compute_deorbit_budget
from missions.segments.base import MissionSegment

if TYPE_CHECKING:
    from analyses.base import AnalysisSet
    from core.vehicle import Vehicle


class DeorbitBurn(MissionSegment):
    """De-orbit burn segment — computes ΔV budget and decrements propellant mass.

    Phase 18: calls compute_deorbit_budget with Phase 18 defaults for inclination
    and landing latitude. Phase 19 will thread these through MissionConcept.shared.
    """

    tag: str = "deorbit_burn"

    def __init__(
        self,
        executor: str,        # "contractor" | "lumai" | "carrier"
        target_fpa_deg: float = -1.5,
        target_alt_km: float = 120.0,
        isp_s: float = 220.0,  # cold-gas default; cold_gas Isp from existing propulsion deck
    ) -> None:
        self.executor = executor
        self.target_fpa_deg = target_fpa_deg
        self.target_alt_km = target_alt_km
        self.isp_s = isp_s

    @property
    def recovers_samples(self) -> bool:
        return False  # the BURN does not recover samples; the Recovery segment that follows does

    def evaluate(
        self,
        vehicle: "Vehicle",
        state: MissionState,
        analyses: "AnalysisSet",
        registry: Any,
    ) -> tuple[Data, MissionState]:
        """Compute de-orbit ΔV budget and update state.mass_kg via Tsiolkovsky.

        Phase 18 defaults:
          inclination_change_deg = 0.0      — no plane change  # Phase 18 default — TODO: thread through MissionConcept.shared in Phase 19
          incl_deg = 97.5                   — representative SSO inclination  # Phase 18 default — TODO: thread through MissionConcept.shared in Phase 19
          landing_lat_deg = 0.0             — equatorial default  # Phase 18 default — TODO: thread through MissionConcept.shared in Phase 19
        """
        result = compute_deorbit_budget(
            orbit_alt_km=state.orbit.alt_km,
            inclination_change_deg=0.0,          # Phase 18 default — TODO: thread through MissionConcept.shared in Phase 19
            eip_alt_km=self.target_alt_km,
            eip_fpa_deg=self.target_fpa_deg,
            mass_kg=state.mass_kg,
            isp_s=self.isp_s,
            incl_deg=97.5,                        # Phase 18 default — TODO: thread through MissionConcept.shared in Phase 19
            landing_lat_deg=0.0,                  # Phase 18 default — TODO: thread through MissionConcept.shared in Phase 19
        )

        propellant_mass_kg = getattr(result, "propellant_mass_kg", 0.0)

        data = Data()
        data["tag"] = self.tag
        data["feasible"] = True
        data["executor"] = self.executor
        data["delta_v_total_ms"] = result.delta_v_total_ms
        data["delta_v_altitude_ms"] = result.delta_v_altitude_ms
        data["delta_v_plane_ms"] = result.delta_v_plane_ms
        data["delta_v_targeting_ms"] = result.delta_v_targeting_ms
        data["delta_v_margin_ms"] = result.delta_v_margin_ms
        data["propellant_mass_kg"] = propellant_mass_kg
        data["eip_velocity_ms"] = result.eip_velocity_ms
        data["coast_duration_min"] = result.coast_duration_min

        # Decrement state.mass_kg by propellant burned
        new_state = dataclasses.replace(
            state,
            mass_kg=state.mass_kg - propellant_mass_kg,
        )

        return data, new_state
