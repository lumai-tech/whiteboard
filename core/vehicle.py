from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from core.data import Data


@dataclass
class Geometry:
    """Vehicle outer mold line geometry."""
    diameter_m: float
    length_m: float
    Cd: float  # noqa: N815  # SI symbol — drag coefficient
    Aref_m2: float = field(init=False)  # noqa: N815  # m² = reference area unit

    def __post_init__(self) -> None:
        self.Aref_m2 = math.pi * (self.diameter_m / 2) ** 2


@dataclass
class Payload:
    """Biology payload characteristics."""
    mass_kg: float
    volume_m3: float
    biology_min_duration_days: float
    temperature_limits_K: tuple[float, float]  # noqa: N815  # K = Kelvin


@dataclass
class Vehicle:
    """Top-level vehicle model (Phase 18: geometry + payload; subsystems deferred to Phase 19)."""
    tag: str
    geometry: Geometry
    payload: Payload
    subsystems: Data = field(default_factory=Data)

    def total_dry_mass_kg(self) -> float:
        """Return payload mass plus mass of all registered subsystem items."""
        subsystem_mass = sum(
            getattr(c, "mass_kg", 0.0) for c in self.subsystems.values()
        )
        return self.payload.mass_kg + float(subsystem_mass)

    def with_component(self, role: str, component: "Any") -> "Vehicle":
        """Return a NEW Vehicle with `component` bound at `role`. Receiver is unchanged.

        Used by supply.selector.ProductSelector to swap candidate items
        through the MDA without mutating the baseline vehicle.

        The `component` parameter is typed Any so this method has no compile-
        time or runtime dependency on any caller package (CONTEXT.md
        Decision 3). Callers MUST pre-build a typed instance (e.g.
        ``Component.from_product(role, product)``) and pass it in; this
        method simply stores the caller-supplied object verbatim.

        Performs a one-level copy of self.subsystems so callers can freely set
        keys on the returned Vehicle without aliasing the receiver's dict.
        """
        import copy  # noqa: PLC0415

        v = copy.copy(self)
        v.subsystems = copy.copy(self.subsystems)
        v.subsystems[role] = component
        return v
