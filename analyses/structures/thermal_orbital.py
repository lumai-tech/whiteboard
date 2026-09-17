"""Deprecated shim — use `analyses.thermal_orbital` directly.

The Tier-1 single-node Stefan-Boltzmann equilibrium model lived here
under PHYS-35 from May 2026 until P44B (2026-06-14). It was moved
verbatim to `analyses/thermal_orbital.py` to coexist with the new
Tier-3 30-node lumped conduction/radiation transient model
(`compute_orbital_thermal` / `compute_thermal_margin`) without
duplicating the legacy callables. Algorithm and result type are
unchanged.

This file will be removed at v4.0 when the 16 legacy callsites
(`process/mda_kernel.py`, `missions/segments/on_orbit.py`,
`analyses/structures/thermal_budget.py`, `process/run.py`) migrate
to the canonical module as part of the OnOrbit segment restructure.
That migration is a simple import-path change — no logic change, no
test regression risk.
"""
from __future__ import annotations

import warnings

warnings.warn(
    "analyses.structures.thermal_orbital is deprecated; import from "
    "analyses.thermal_orbital. Legacy callers continue working via this "
    "shim. The shim will be removed at v4.0 when MDA callsites migrate.",
    DeprecationWarning,
    stacklevel=2,
)

from analyses.thermal_orbital import (  # noqa: E402  # re-export after warn()
    AVAILABLE_METHODS,
    ThermalOrbitalResult,
    heater_power,
    orbital_thermal_balance,
    thermal_control_mass,
)

__all__ = [
    "AVAILABLE_METHODS",
    "ThermalOrbitalResult",
    "heater_power",
    "orbital_thermal_balance",
    "thermal_control_mass",
]
