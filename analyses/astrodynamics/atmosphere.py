from __future__ import annotations

import math
from collections.abc import Callable

# Atmosphere constants locked in CONTEXT.md D-17
_RHO0_KG_M3 = 1.226  # sea-level density, kg/m³
_HD_M = 7256.0       # scale height, m (7.256 km)
_T_ENV_K = 300.0     # ambient temperature reference, K


def exponential_density(altitude_m: float) -> float:
    """Return air density at altitude_m using exponential atmosphere model.

    ρ(h) = ρ₀ × exp(-h / Hd)
    Source: workbook_spec_v2.json cell B21; constants from D-17.
    """
    return _RHO0_KG_M3 * math.exp(-altitude_m / _HD_M)


def scale_height_m() -> float:
    """Return atmospheric scale height in metres."""
    return _HD_M


def sea_level_density_kg_m3() -> float:
    """Return sea-level density constant."""
    return _RHO0_KG_M3


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "exponential": exponential_density,
}
