"""Zone-weighted CG/CP calculation for the Hosted_IOD integrated entry vehicle.

The COTS bus + re-entry mission kit architecture is divided into five zones.
Each zone has a known mass and a centroid position along the vehicle axis
(expressed as a fraction of total vehicle length from the nose).

CG strategy: heavy masses (TPS forebody + survival unit battery reserve) biased
forward (low centroid fraction) to keep CG ahead of CP, producing a positive
static margin for nose-forward passive aerodynamic stabilisation.

CP location is computed by compute_cuboid_stability() in cuboid_stability.py
using the vehicle geometry and this CG position. The design target is SM > 0
(nose-heavy), with SM > 0.05 providing meaningful restoring torque.

Source: HOSTED_IOD_considerations.md — CG strategy and vehicle concept sections.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ZoneDef:
    """One architecture zone: name, mass, and centroid along the vehicle axis."""
    name: str
    mass_kg: float
    centroid_fraction_x: float  # 0.0 = nose, 1.0 = aft


@dataclass(frozen=True)
class VehicleCGResult:
    """Result of zone-weighted CG calculation."""
    cg_fraction_x: float          # CG position as fraction of vehicle length from nose
    total_mass_kg: float          # sum of all zone masses
    zones: tuple[ZoneDef, ...]    # the input zones (for traceability)
    design_target_met: bool       # True when cg_fraction_x <= 0.40 (CG forward of CP target)


def compute_zone_cg(zones: list[ZoneDef]) -> VehicleCGResult:
    """Compute CG fraction from a list of zone definitions.

    Returns a VehicleCGResult. Falls back to 0.50 (neutral) when total mass
    is zero or no zones are provided.
    """
    if not zones:
        return VehicleCGResult(
            cg_fraction_x=0.50,
            total_mass_kg=0.0,
            zones=(),
            design_target_met=False,
        )

    total_mass = sum(z.mass_kg for z in zones)
    if total_mass <= 0.0:
        return VehicleCGResult(
            cg_fraction_x=0.50,
            total_mass_kg=0.0,
            zones=tuple(zones),
            design_target_met=False,
        )

    cg = sum(z.mass_kg * z.centroid_fraction_x for z in zones) / total_mass
    return VehicleCGResult(
        cg_fraction_x=cg,
        total_mass_kg=total_mass,
        zones=tuple(zones),
        design_target_met=(cg <= 0.40),
    )


def zones_from_mission(
    active_mission: dict[str, Any],
    cubesat_platforms: list[dict[str, Any]] | None = None,
    selected_platform_idx: int = 0,
) -> list[ZoneDef]:
    """Build zone list for the Hosted_IOD vehicle from MISSION.yaml data.

    Reads the `reentry_kit` block for forebody, survival unit, and aero package
    centroid fractions. Uses the selected platform's dry_mass_kg for bus services.
    Falls back to design-target defaults from the considerations doc when fields
    are absent.
    """
    kit = active_mission.get("reentry_kit") or {}
    forebody = kit.get("forebody") or {}
    survival = kit.get("survival_unit") or {}
    aero     = kit.get("aero_package") or {}

    # Vehicle = entry_mass_kg; payload mass from vehicle.payload block
    lumai_mass_kg = float(active_mission.get("entry_mass_kg") or 6.0)

    forebody_mass = float(forebody.get("mass_kg") or 0.50)
    survival_mass = float(survival.get("mass_kg") or 0.80)
    aero_mass     = float(aero.get("mass_kg") or 0.35)

    # Centroid fractions: default to design-target values from the doc
    forebody_cx  = float(forebody.get("centroid_fraction_x") or 0.08)
    survival_cx  = float(survival.get("centroid_fraction_x") or 0.22)
    cubelab_cx   = float(kit.get("cubelab_centroid_fraction_x") or 0.50)
    bus_cx       = float(kit.get("bus_services_centroid_fraction_x") or 0.73)
    aero_cx      = float(aero.get("centroid_fraction_x") or 0.92)

    # Bus mass from selected platform
    platforms = cubesat_platforms or []
    bus_mass = 0.0
    if platforms:
        p = platforms[min(selected_platform_idx, len(platforms) - 1)]
        bus_mass = float(p.get("dry_mass_kg") or 0.0)

    # CubeLab mass = payload + avionics (everything not in the entry kit or bus)
    cubelab_mass = max(0.0, lumai_mass_kg - forebody_mass - survival_mass - aero_mass)

    return [
        ZoneDef("TPS Forebody",  forebody_mass,  forebody_cx),
        ZoneDef("Survival Unit", survival_mass,  survival_cx),
        ZoneDef("CubeLab Core",  cubelab_mass,   cubelab_cx),
        ZoneDef("Bus Services",  bus_mass,        bus_cx),
        ZoneDef("Aero Package",  aero_mass,       aero_cx),
    ]


def static_margin_from_zones(
    zones: list[ZoneDef],
    vehicle_length_m: float,
    vehicle_diameter_m: float,
) -> tuple[float | None, float | None, str]:
    """Compute static margin using zone-weighted CG and Newtonian CP estimate.

    Returns (static_margin, cg_fraction_x, stability_label).
    Returns (None, None, 'not_computed') when geometry is invalid.
    """
    if not zones or vehicle_length_m <= 0:
        return None, None, "not_computed"

    cg_result = compute_zone_cg(zones)
    cg_fraction = cg_result.cg_fraction_x

    try:
        from analyses.aerodynamics.cuboid_stability import compute_cuboid_stability  # noqa: PLC0415
        result = compute_cuboid_stability(
            length_m=vehicle_length_m,
            width_m=vehicle_diameter_m,
            height_m=vehicle_diameter_m,
            cg_fraction_x=cg_fraction,
        )
        sm = result.static_margin
        if result.stable and abs(sm) > 0.001:
            label = "CLOSED"
        elif abs(sm) <= 0.001:
            label = "PARTIAL"
        else:
            label = "OPEN"
        return sm, cg_fraction, label
    except Exception:  # noqa: BLE001
        # Fall back to simple Newtonian estimate: CP at ~46% for blunt-nosed cuboid
        cp_fraction = 0.46
        sm = cp_fraction - cg_fraction
        label = "CLOSED" if sm > 0.001 else "PARTIAL" if abs(sm) <= 0.001 else "OPEN"
        return sm, cg_fraction, label
