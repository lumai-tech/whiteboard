"""Centre-of-gravity and mass-property computation (Phase 24 / BUDGET-03).

DB/KB separation rule (PROJECT.md / Phase 23 import-linter contracts): this module
MUST NOT open files and MUST NOT import from process/, supply/, or app/. All input
data (vehicle block, geometry layout, per-component masses) is passed as parameters
by the caller (process/run.py).

Decisions:
  D-01..D-05 - positions come from MISSION.yaml geometry_layout; D-04 fail-fast on
               missing centroid; D-05 ADCS centroid fixed nominal regardless of sweep.
  D-06     - cog_margin_m and cp_from_datum_m return None until CorridorResult
             carries centre-of-pressure data (deferred).
"""
from __future__ import annotations

from collections.abc import Callable

from analyses.types import MassPropertiesResult
from schema.mission_model import GeometryLayout, VehicleBlock


def compute_cog(
    vehicle_block: VehicleBlock,
    geometry_layout: GeometryLayout,
    component_masses: dict[str, float],
    propellant_mass_kg: float = 0.0,
) -> MassPropertiesResult:
    """Compute dry and wet CoG from the aft heatshield datum (Phase 24 / BUDGET-03).

    Args:
        vehicle_block: Provides length_m for converting fractional centroids to absolute metres.
        geometry_layout: Per-subsystem fractional centroids (must be in [0.0, 1.0]).
        component_masses: kg per subsystem role; role names must match
            geometry_layout.subsystem_centroids field names. Zero-mass roles are skipped
            (architectures without propulsion can pass propulsion=0.0 with centroid=0.0).
        propellant_mass_kg: Propellant mass; 0.0 for architectures without propulsion.

    Returns:
        MassPropertiesResult with dry and wet CoG. cog_margin_m and cp_from_datum_m
        are None per D-06 (CP not yet in CorridorResult).

    Raises:
        ValueError: missing centroid role, centroid fraction outside [0.0, 1.0], or
            total dry mass <= 0.0.
    """
    length_m = vehicle_block.length_m
    centroids = geometry_layout.subsystem_centroids

    # Validate all centroid fractions are in [0.0, 1.0] (Pitfall 3).
    for field_name, frac in centroids.model_dump().items():
        if not (0.0 <= frac <= 1.0):
            raise ValueError(
                f"mass_properties.compute_cog: centroid fraction "
                f"{field_name}={frac!r} must be in [0.0, 1.0]"
            )
    if not (0.0 <= geometry_layout.propellant_tank_centroid <= 1.0):
        raise ValueError(
            f"mass_properties.compute_cog: propellant_tank_centroid="
            f"{geometry_layout.propellant_tank_centroid!r} must be in [0.0, 1.0]"
        )

    # Accumulate dry CoG numerator + denominator.
    num = 0.0
    total_dry_mass_kg = 0.0
    for role, mass_kg in component_masses.items():
        if mass_kg == 0.0:
            continue  # zero-mass roles contribute nothing; do not require centroid lookup
        if not hasattr(centroids, role):
            raise ValueError(
                f"mass_properties.compute_cog: no centroid fraction for "
                f"role={role!r} in geometry_layout.subsystem_centroids "
                f"(known roles: {list(type(centroids).model_fields.keys())})"
            )
        frac = float(getattr(centroids, role))
        num += mass_kg * frac * length_m
        total_dry_mass_kg += mass_kg

    if total_dry_mass_kg <= 0.0:
        raise ValueError(
            f"mass_properties.compute_cog: total dry mass must be > 0 "
            f"(got {total_dry_mass_kg} from component_masses={component_masses})"
        )

    cog_from_datum_m = num / total_dry_mass_kg

    # Wet CoG includes propellant if any.
    total_wet_mass_kg = total_dry_mass_kg + propellant_mass_kg
    if propellant_mass_kg == 0.0:
        cog_wet_from_datum_m = cog_from_datum_m
    else:
        propellant_contribution = (
            propellant_mass_kg * geometry_layout.propellant_tank_centroid * length_m
        )
        cog_wet_from_datum_m = (num + propellant_contribution) / total_wet_mass_kg

    return MassPropertiesResult(
        cog_from_datum_m=cog_from_datum_m,
        cog_wet_from_datum_m=cog_wet_from_datum_m,
        total_dry_mass_kg=total_dry_mass_kg,
        total_wet_mass_kg=total_wet_mass_kg,
        cog_margin_m=None,   # D-06: CP not yet in CorridorResult
        cp_from_datum_m=None,
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "compute_cog": compute_cog,
}
