"""Architecture 1 — Stage Ride factory (Phase 18 / ARCH-01, ARCH-03).

Segment list: OnOrbit (STAGE_ATTACHED) → StageDisposalRide.

Stage Ride: the lumai vehicle rides the upper stage to its disposal orbit
and follows the stage to EIP. Destructive Pacific splashdown — no Recovery.

The StageDisposalRide segment derives EIP via Keplerian vis-viva from the
launch vehicle catalogue (ARCH-03) — not from MISSION.yaml directly.

Phase 18: Stage_Ride has an l2_trades block in MISSION.yaml and is
sweep-eligible (CONTEXT.md Decision 2). All other architectures are nominal-only.
Design-point defaults are Phase 18 placeholders; Phase 19 threads through
MissionConcept.shared.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from core.mission import DesignPoint, Mission
from missions.segments.on_orbit import OnOrbit
from missions.segments.stage_disposal_ride import StageDisposalRide

if TYPE_CHECKING:
    from schema.mission_model import MissionConcept


def build(concept: "MissionConcept") -> Mission:
    """Architecture 1 (Stage Ride) factory.

    Segments:
      1. OnOrbit (STAGE_ATTACHED — vehicle is attached to the upper stage).
      2. StageDisposalRide (rides stage to disposal orbit; EIP from catalogue).

    No Recovery segment — Stage Ride ends in destructive entry (Pacific splashdown).
    """
    subs = concept.subsystems
    assert subs is not None  # _inject_legacy_subsystems guarantees non-None

    # CO-03: thread orbit_alt_km and inclination_deg from concept.shared (Phase 19).
    shared = concept.shared
    raw_alt = shared.orbit_alt_km
    orbit_alt_km_val = float(getattr(raw_alt, "value", raw_alt))
    inclination_val = float(shared.inclination_deg) if shared.inclination_deg is not None else 97.5

    return Mission(
        tag=concept.name,
        architecture="stage_ride",
        design_point=DesignPoint(
            orbit_alt_km=orbit_alt_km_val,
            inclination_deg=inclination_val,
            launch_vehicle="rocketlab_electron",
        ),
        segments=[
            OnOrbit(
                duration_days=concept.mission_duration_days or 5.0,
                adcs_type=subs.adcs_type,
                comms_link_type=subs.comms_link_type,
                power_architecture=subs.power_architecture,
            ),
            StageDisposalRide(
                launch_vehicle_tag="rocketlab_electron",
                trajectory_class=concept.trajectory_class,
                tps_material=concept.tps_material,
                dry_mass_initial_kg=float(concept.dry_mass_initial_kg),
                entry_mass_kg=float(concept.entry_mass_kg),
                avionics_mass_kg=float(concept.avionics_mass_kg) if concept.avionics_mass_kg else 0.0,
            ),
            # No Recovery segment — Stage Ride is destructive (Pacific splashdown).
        ],
    )
