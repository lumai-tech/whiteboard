"""missions/architectures — Five architecture factory subpackage.

Each module exposes a single ``build(concept: MissionConcept) -> Mission``
factory function that composes the correct segment list for that architecture.

Phase 18: nominal-only. Only Stage_Ride and Free_Flyer have l2_trades blocks
in MISSION.yaml (CONTEXT.md Decision 2). New architectures added in Plan 05.

Phase 27 (v6.0): MISSION_REGISTRY exposes the architecture modules keyed by
(mission_id[, .variant_id]) per CONTEXT D-06. The module bodies of
hosted_cubelab_iod.py, stage_ride.py, free_flyer_{bus,inhouse,tug}.py are
NOT modified — only the registry around them changes.
"""
from __future__ import annotations

from missions.architectures import (
    free_flyer_bus,
    free_flyer_inhouse,
    free_flyer_tug,
    hosted_cubelab_iod,
    stage_ride,
)

# Mission-block keyed registry per Phase 27 CONTEXT D-06 + research §code_context.
# Keys MUST match the resolver in core/mission.py (M3 variants use dot-notation).
MISSION_REGISTRY = {
    "M1": hosted_cubelab_iod,
    "M2": stage_ride,
    "M3.primary_commercial_bus": free_flyer_bus,
    "M3.in_house_bus": free_flyer_inhouse,
    "M3.tug": free_flyer_tug,
}

__all__ = [
    "MISSION_REGISTRY",
    "free_flyer_bus",
    "free_flyer_inhouse",
    "free_flyer_tug",
    "hosted_cubelab_iod",
    "stage_ride",
]
