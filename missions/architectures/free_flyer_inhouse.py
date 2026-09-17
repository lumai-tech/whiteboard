"""Architecture 4 — Free Flyer Inhouse factory (Phase 18 / ARCH-01).

Segment list: OnOrbit (INDEPENDENT) → DeorbitBurn(executor='lumai') → Entry → Recovery.

Free Flyer Inhouse: lumai designs and operates its own spacecraft bus.
Lumai executes the deorbit burn (executor='lumai'). Physics identical to
Free Flyer Tug/Bus — the distinction is operational (lumai owns and operates
the bus, hence executor='lumai') and the regulatory/operations burden models
diverge in Phase 20.

Phase 18 nominal-only — no l2_trades sweep (CONTEXT.md Decision 2).
Design-point defaults are Phase 18 placeholders; Phase 19 threads through
MissionConcept.shared.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from core.mission import DesignPoint, Mission
from missions.segments.deorbit_burn import DeorbitBurn
from missions.segments.entry import Entry
from missions.segments.on_orbit import OnOrbit
from missions.segments.recovery import Recovery

if TYPE_CHECKING:
    from schema.mission_model import MissionConcept


def build(concept: "MissionConcept") -> Mission:
    """Architecture 4 (Free Flyer Inhouse) factory.

    Segments:
      1. OnOrbit (INDEPENDENT — lumai designs and operates the spacecraft bus).
      2. DeorbitBurn (executor='lumai' — lumai executes the deorbit burn).
      3. Entry (controlled re-entry trajectory).
      4. Recovery (sample recovery at Utah Test and Training Range).

    Physics identical to Free Flyer Tug/Bus. Regulatory and operations burden
    differs in Phase 20 (HOLISTIC-01, HOLISTIC-03) since lumai holds the
    operator licence, commanding authority, and range safety responsibility.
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
        architecture="free_flyer_inhouse",
        design_point=DesignPoint(
            orbit_alt_km=orbit_alt_km_val,
            inclination_deg=inclination_val,
            launch_vehicle="rocketlab_electron",
        ),
        segments=[
            OnOrbit(
                duration_days=concept.mission_duration_days or 90.0,
                adcs_type=subs.adcs_type,
                comms_link_type=subs.comms_link_type,
                power_architecture=subs.power_architecture,
            ),
            DeorbitBurn(executor="lumai"),
            Entry(
                trajectory_class=concept.trajectory_class,
                tps_material=concept.tps_material,
                dry_mass_initial_kg=float(concept.dry_mass_initial_kg),
                entry_mass_kg=float(concept.entry_mass_kg),
                avionics_mass_kg=float(concept.avionics_mass_kg) if concept.avionics_mass_kg else 0.0,
            ),
            Recovery(target_zone="utah_test_training_range"),
        ],
    )
