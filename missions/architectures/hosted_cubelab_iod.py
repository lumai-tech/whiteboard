"""Architecture 0 — Hosted CubeLab IOD factory (Phase 18 / ARCH-01).

Segment list: OnOrbit (HOSTED) → NaturalDecay → DestructiveEntry.

Hosted IOD: the lumai vehicle is a hosted payload on a carrier spacecraft.
The carrier provides EPS/ADCS/comms; the vehicle passively decays at end-of-life
and destructively enters (no recovery, no controlled re-entry).

Phase 18 nominal-only — no l2_trades sweep (CONTEXT.md Decision 2).
Design-point defaults (orbit_alt_km=550.0, inclination_deg=97.5,
launch_vehicle="rocketlab_electron") are Phase 18 placeholders;
Phase 19 threads these through MissionConcept.shared.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from core.mission import DesignPoint, Mission
from missions.segments.destructive_entry import DestructiveEntry
from missions.segments.natural_decay import NaturalDecay
from missions.segments.on_orbit import OnOrbit

if TYPE_CHECKING:
    from schema.mission_model import MissionConcept


def build(concept: "MissionConcept") -> Mission:
    """Architecture 0 (Hosted IOD) factory.

    Segments:
      1. OnOrbit (HOSTED — carrier provides EPS/ADCS/comms; subsystem masses
         are zero on the lumai vehicle side because the carrier supplies them).
      2. NaturalDecay (passive orbital lifetime).
      3. DestructiveEntry (no recovery; characterise heating only).

    Phase 18 nominal-only — no l2_trades sweep (CONTEXT.md Decision 2).
    """
    # Subsystems block has been back-filled by validate.py — safe to read.
    subs = concept.subsystems
    assert subs is not None  # _inject_legacy_subsystems guarantees non-None

    # CO-03: thread orbit_alt_km and inclination_deg from concept.shared (Phase 19).
    shared = concept.shared
    raw_alt = shared.orbit_alt_km
    orbit_alt_km_val = float(getattr(raw_alt, "value", raw_alt))
    inclination_val = float(shared.inclination_deg) if shared.inclination_deg is not None else 97.5

    # Biology eclipse power: avionics + eclipse heater + pump + CO2 controller.
    # Uses the worst-case (eclipse) mode because that drives battery sizing.
    # Falls back to 15.0 W if biological_requirements is absent from the payload spec.
    _payload_eclipse_W: float = 15.0
    try:
        _pl = concept.vehicle.payload if concept.vehicle else None
        _bio = _pl.biological_requirements if _pl is not None else None
        if isinstance(_bio, dict):
            _payload_eclipse_W = (
                float(_bio.get("avionics_power_W") or 2.0)
                + float(_bio.get("thermal_heater_eclipse_W") or 8.0)
                + float(_bio.get("media_pump_power_W") or 3.5)
                + float(_bio.get("co2_controller_power_W") or 1.5)
            )
    except Exception:  # noqa: BLE001
        _payload_eclipse_W = 15.0

    return Mission(
        tag=concept.name,
        architecture="hosted_cubelab_iod",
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
                payload_avg_power_W=_payload_eclipse_W,
            ),
            NaturalDecay(initial_alt_km=orbit_alt_km_val),
            DestructiveEntry(),
        ],
    )
