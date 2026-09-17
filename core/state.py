from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.data import Data

if TYPE_CHECKING:
    from core.mission import DesignPoint
    from core.vehicle import Vehicle


@dataclass
class PowerState:
    """Instantaneous power state."""
    battery_soc_Wh: float  # noqa: N815  # Wh = Watt-hours
    solar_available_W: float  # noqa: N815  # W = Watts


@dataclass
class OrbitalState:
    """Instantaneous orbital state (Keplerian elements — Phase 18 simplified)."""
    alt_km: float
    inclination_deg: float
    raan_deg: float = 0.0

    @classmethod
    def from_design_point(cls, dp: "DesignPoint") -> "OrbitalState":
        return cls(alt_km=dp.orbit_alt_km, inclination_deg=dp.inclination_deg)


@dataclass
class MissionState:
    """Mutable state propagated through mission segments by MDA.run().

    Created fresh inside every mda.run() call — never crosses Pool.map boundary.
    """
    mass_kg: float
    orbit: OrbitalState
    power: PowerState | None
    time_elapsed_days: float
    segment_results: Data = field(default_factory=Data)

    @classmethod
    def initial(cls, vehicle: "Vehicle", dp: "DesignPoint") -> "MissionState":
        """Construct the initial state for a mission from a vehicle and design point."""
        return cls(
            mass_kg=vehicle.total_dry_mass_kg(),
            orbit=OrbitalState.from_design_point(dp),
            power=None,
            time_elapsed_days=0.0,
        )
