from __future__ import annotations

from typing import Literal

# Neutral owner for structural per-(architecture, driver) overrides used by
# both process and app closure paths.
ClosureOverrideStatus = Literal["CLOSED", "OPEN", "INFEASIBLE", "N/A"]

_NA_RULES: dict[tuple[str, str], tuple[str, ClosureOverrideStatus]] = {
    # Stage_Ride structural INFEASIBLE cells
    ("stage_ride", "biology_minimum"): (
        "Mission duration ~7d constrained by upper-stage disposal timeline; ≥28d impossible.",
        "INFEASIBLE",
    ),
    ("stage_ride", "sample_return"): (
        "Stage Ride is non-recoverable. No sample return possible.",
        "INFEASIBLE",
    ),
    # Stage_Ride physics N/A
    ("stage_ride", "expected_casualties"): (
        "no recovery segment",
        "N/A",
    ),
    # Hosted_IOD N/A
    ("hosted_cubelab_iod", "expected_casualties"): (
        "no controlled re-entry",
        "N/A",
    ),
    ("hosted_cubelab_iod", "eip_constrained_by_stage"): (
        "no entry — natural decay",
        "N/A",
    ),
    ("hosted_cubelab_iod", "peak_decel"): (
        "no controlled entry",
        "N/A",
    ),
    ("hosted_cubelab_iod", "tps_mass_fraction"): (
        "no TPS — natural decay",
        "N/A",
    ),
    ("hosted_cubelab_iod", "entry_corridor_width"): (
        "no entry corridor",
        "N/A",
    ),
    # Free_Flyer_Bus
    ("free_flyer_bus", "eip_constrained_by_stage"): (
        "deorbit executor: bus provider",
        "N/A",
    ),
    # Free_Flyer_Tug
    ("free_flyer_tug", "eip_constrained_by_stage"): (
        "deorbit executor: D-Orbit ION",
        "N/A",
    ),
}
