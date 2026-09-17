"""HARLEM row sizing for hosted-CubeLab sweep rows — the one implementation.

This is the sizing that `process/solution_space.py` used to compute inline, and
that TD-054 recorded as **inert**: the inline block read the entry corridor out of
`data["entry_corridor"]`, which at sweep time (Step 5) is either absent (cold run)
or a *previous* run's file (warm run). Measured: warm gave `tps_mass_kg`
0.0120-0.0153, cold gave 0.0 — precisely the cold/warm divergence
`make verify-cold-warm` now forbids.

The fix is ordering, not arithmetic, so the arithmetic moves here **once** and is
called twice with different corridor availability:

* `run_sweep` calls it with `corridor=None`, producing the base parquet with the
  TPS-dependent fields unpopulated. Nothing downstream of the sweep consumes them
  before enrichment.
* the enrichment step (after the Step 7 corridor artefact exists) calls it again
  with the real `CorridorHeatLoad` and rewrites the affected rows.

Deliberately **not** a second implementation. A separate post-corridor sizing
could let `tps_mass_kg` disagree with the `feasible` flag derived from it, which
is the failure mode this shape exists to prevent: mass, thickness, bondline ratio,
science window, total mass and feasibility are all returned by one call, so they
cannot come from different generations of the inputs.

Pure: no filesystem, no clock, no `outputs/` read. Given the same inputs it
returns the same fields, which is what makes the enrichment step re-runnable and
the cold/warm gate meaningful.

Reference: ANALYSIS-SPEC §3.3-3.6; ADR-0006 (docs/architecture/decisions/).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

# QARMAN heritage survival-unit mass, used when MISSION.yaml does not override it.
_DEFAULT_SURVIVAL_UNIT_MASS_KG = 0.08
# Ballistic-coefficient defaults for the hosted 20 cm capsule.
_DEFAULT_CD = 1.05
_DEFAULT_DIAMETER_M = 0.20
_DEFAULT_ENTRY_MASS_KG = 6.0
_DEFAULT_MISSION_DURATION_DAYS = 90.0
# REQ-MS-01 science-window bounds, overridable per scenario via physics_check.
_DEFAULT_BIOLOGY_MINIMUM_DAYS = 28.0
_DEFAULT_PROGRAMME_MAX_DURATION_DAYS = 180.0
# ANALYSIS-SPEC §3.3 continuity rule: heat load scales with altitude to this power.
_ALTITUDE_SCALING_EXPONENT = 1.2
# Fallback exposure time when the corridor carries no EIP-to-80 km duration.
_DEFAULT_EXPOSURE_S = 150.0
# Below this altitude the King-Hele lifetime estimate is not meaningful.
_MIN_DECAY_ALTITUDE_KM = 80.0
# Nominal hosted altitude used to normalise the altitude scaling.
DEFAULT_HOSTED_NOMINAL_ALT_KM = 550.0

# The fields this helper owns. Any consumer wanting to know what enrichment may
# overwrite reads this rather than guessing from the merge site.
HOSTED_ROW_FIELDS = (
    "tps_mass_kg",
    "tps_thickness_m",
    "survival_unit_mass_kg",
    "bondline_penetration_ratio",
    "science_window_days",
    "science_gate_closed",
    "bondline_feasible",
    "total_mass_kg",
    "mass_margin_fraction",
    "feasible",
    "constraint_violated",
)


# The stable internal key for the hosted-CubeLab architecture. Dispatch is keyed
# on this rather than on `scenario.name`, which is a renameable display-adjacent
# string; the sweep grid is already built by the same declared-property dispatch.
HOSTED_CUBELAB_ARCHITECTURE = "hosted_cubelab_iod"


def is_hosted_cubelab_iod(scenario_obj: Any) -> bool:
    """Whether this scenario is the hosted CubeLab IOD architecture."""
    return getattr(scenario_obj, "architecture", None) == HOSTED_CUBELAB_ARCHITECTURE


@dataclass(frozen=True)
class CorridorHeatLoad:
    """The entry-corridor scalars the HARLEM sizing needs, at a nominal altitude.

    Carries only what §3.3-3.6 consumes, so a corridor artefact change that does
    not touch these four numbers cannot change sweep rows.
    """

    Q_total_J_m2: float
    q_peak_W_m2: float  # noqa: N815 — matches the corridor artefact's field name
    t_eip_to_80km_s: float
    nominal_alt_km: float

    @property
    def is_usable(self) -> bool:
        """Whether the sizing can run — the guard the inline block applied."""
        return self.nominal_alt_km > 0 and self.Q_total_J_m2 > 0


@dataclass(frozen=True)
class HostedScenarioInputs:
    """Scenario-declared inputs to the hosted row sizing.

    Flattened off the scenario model so the enrichment step can rebuild them from
    the mission without needing the sweep's `scenario_obj`/`grid_point` locals.
    """

    survival_unit_mass_kg: float
    cd: float
    diameter_m: float
    entry_mass_kg: float
    mission_duration_days: float
    payload_mass_kg: float
    avionics_mass_kg: float
    biology_minimum_days: float
    programme_max_duration_days: float
    bondline_feasibility_gate: bool

    @classmethod
    def from_scenario(cls, scenario_obj: Any) -> HostedScenarioInputs:
        """Read the declared values off a scenario model, defaults included.

        The `or default` idiom is deliberate and matches the original inline
        block: an explicit ``0``/``None`` in MISSION.yaml falls back rather than
        producing a zero ballistic coefficient.
        """
        physics = getattr(scenario_obj, "physics_check", None) or {}
        try:
            dumped = scenario_obj.model_dump()
        except AttributeError:
            dumped = {}
        return cls(
            survival_unit_mass_kg=float(
                dumped.get("survival_unit_mass_kg") or _DEFAULT_SURVIVAL_UNIT_MASS_KG
            ),
            cd=float(getattr(scenario_obj, "cd", _DEFAULT_CD) or _DEFAULT_CD),
            diameter_m=float(
                getattr(scenario_obj, "diameter_m", _DEFAULT_DIAMETER_M) or _DEFAULT_DIAMETER_M
            ),
            entry_mass_kg=float(
                getattr(scenario_obj, "entry_mass_kg", _DEFAULT_ENTRY_MASS_KG)
                or _DEFAULT_ENTRY_MASS_KG
            ),
            mission_duration_days=float(
                getattr(scenario_obj, "mission_duration_days", _DEFAULT_MISSION_DURATION_DAYS)
                or _DEFAULT_MISSION_DURATION_DAYS
            ),
            payload_mass_kg=float(getattr(scenario_obj, "payload_mass_kg", 0.0) or 0.0),
            avionics_mass_kg=float(getattr(scenario_obj, "avionics_mass_kg", 0.0) or 0.0),
            biology_minimum_days=float(
                physics.get("biology_minimum_days", _DEFAULT_BIOLOGY_MINIMUM_DAYS)
            ),
            programme_max_duration_days=float(
                physics.get(
                    "programme_max_duration_days", _DEFAULT_PROGRAMME_MAX_DURATION_DAYS
                )
            ),
            bondline_feasibility_gate=bool(physics.get("bondline_feasibility_gate", True)),
        )


def _science_window_days(
    *, scenario: HostedScenarioInputs, orbit_alt_km: float, host_duration_days: float
) -> float:
    """min(King-Hele orbital lifetime, host mission duration), in days."""
    beta = scenario.entry_mass_kg / (
        scenario.cd * math.pi * (scenario.diameter_m / 2.0) ** 2
    )
    lifetime_mean_yrs = 0.0
    if orbit_alt_km > _MIN_DECAY_ALTITUDE_KM and beta > 0:
        try:
            from analyses.astrodynamics.orbital_decay import (  # noqa: PLC0415
                lifetime_estimate_years,
            )

            lt_max, lt_min = lifetime_estimate_years(orbit_alt_km, orbit_alt_km, beta)
            lifetime_mean_yrs = (lt_max + lt_min) / 2.0
        except Exception:
            lifetime_mean_yrs = 0.0
    return min(lifetime_mean_yrs * 365.25, host_duration_days)


def hosted_row_fields(
    *,
    scenario: HostedScenarioInputs,
    corridor: CorridorHeatLoad | None,
    orbit_alt_km: float,
    host_duration_days: float,
    row_subsystem_mass_kg: float,
    row_entry_mass_kg: float,
    row_tps_mass_kg: float,
) -> dict[str, Any]:
    """Return the sweep-row fields for one hosted-CubeLab design point.

    **Idempotent.** Applying the result and calling again with the same corridor
    returns the same fields, which is what lets the sweep call this with
    `corridor=None` and enrichment call it again with the real heat load.

    `corridor=None` (or a corridor whose heat load is zero) leaves `tps_mass_kg`
    and `tps_thickness_m` **out of the returned mapping** rather than writing
    zeroes into them. That distinction is load-bearing: an absent key means "not
    yet sized", which enrichment fills in, whereas a zero would assert a sized
    mass of zero. TD-054 is about exactly that conflation.

    `feasible` and `constraint_violated` likewise appear only when a gate fails,
    so merging this result never resurrects a row the MDA already ruled out.
    """
    fields: dict[str, Any] = {}

    bondline_ratio = 0.0
    tps_mass_kg = row_tps_mass_kg
    if corridor is not None and corridor.is_usable:
        # Altitude-scaled heat load (ANALYSIS-SPEC §3.3 continuity rule).
        # Passed directly to compute_harlem_sizing — no inlined constants.
        from analyses.fast_path import compute_harlem_sizing  # noqa: PLC0415

        scale = (orbit_alt_km / corridor.nominal_alt_km) ** _ALTITUDE_SCALING_EXPONENT
        harlem = compute_harlem_sizing(
            q_peak_W_m2=corridor.q_peak_W_m2 * scale,
            Q_total_J_m2=corridor.Q_total_J_m2 * scale,
            t_exposure_s=(
                corridor.t_eip_to_80km_s
                if corridor.t_eip_to_80km_s > 0
                else _DEFAULT_EXPOSURE_S
            ),
        )
        fields["tps_mass_kg"] = harlem.m_TPS_kg
        fields["tps_thickness_m"] = harlem.t_TPS_m
        bondline_ratio = harlem.bondline_penetration_ratio
        tps_mass_kg = harlem.m_TPS_kg

    science_window = _science_window_days(
        scenario=scenario,
        orbit_alt_km=orbit_alt_km,
        host_duration_days=host_duration_days,
    )

    # science_gate_closed: True when the science window meets the REQ-MS-01 lower
    # bound. Independent of full feasibility so scatter can colour-encode science
    # viability even for points that are mass-infeasible or bondline-REVIEW.
    fields["science_gate_closed"] = science_window >= scenario.biology_minimum_days
    fields["science_window_days"] = science_window
    fields["survival_unit_mass_kg"] = scenario.survival_unit_mass_kg
    fields["bondline_penetration_ratio"] = bondline_ratio

    # Bondline feasibility is gated by physics_check.bondline_feasibility_gate.
    # Default True → gate active (standard for all architectures). Hosted_IOD sets
    # False because delta_pen ~ 9.4 mm exceeds t_TPS at all LEO altitudes, and a
    # permanent gate failure would hide the science-window dimension.
    fields["bondline_feasible"] = (
        (bondline_ratio < 1.0)
        if (bondline_ratio > 0 and scenario.bondline_feasibility_gate)
        else True
    )

    # total_mass_kg for a hosted row: the MDA leaves it 0 because there is no entry
    # segment. Payload + avionics + orbital subsystems + HARLEM nose TPS + survival.
    # Computed *before* the mass gate, which is a deliberate change from the inline
    # block — see the margin note below.
    total_mass = (
        scenario.payload_mass_kg
        + scenario.avionics_mass_kg
        + row_subsystem_mass_kg
        + tps_mass_kg
        + scenario.survival_unit_mass_kg
    )
    fields["total_mass_kg"] = total_mass

    # One margin, computed from the recomputed total, used for both the gate and
    # the published field.
    #
    # The inline block had two. Its feasibility gate read `total_mass_kg` *before*
    # the recompute — which for a hosted row is the MDA's 0, since there is no entry
    # segment — so the margin evaluated to +1.0 and the `< 0` branch could never
    # fire, while the published `mass_margin_fraction` used the recomputed total.
    # Two numbers called the same thing, one of them structurally dead.
    #
    # Unified here because this function is applied twice (sweep, then enrichment)
    # and a margin that depends on the pre-recompute total is not idempotent: the
    # second application would read the first's output and get a different answer.
    # Idempotence is what makes enrichment safe to re-run, so the quirk could not
    # be carried forward.
    #
    # Measured impact on the current mission: none. All 42 hosted rows have
    # total_mass 5.495 kg against an entry budget of 6.0 kg (margin +0.084), and
    # the HARLEM TPS mass adds ~0.015 kg, so no row crosses zero and the gate still
    # does not fire. It is now live rather than dead, which is the point.
    mass_margin = mass_margin_fraction(
        entry_mass_kg=row_entry_mass_kg, total_mass_kg=total_mass
    )
    fields["mass_margin_fraction"] = mass_margin

    window_in_bounds = (
        scenario.biology_minimum_days <= science_window <= scenario.programme_max_duration_days
    )
    if not window_in_bounds or mass_margin < 0:
        fields["feasible"] = False
        if not window_in_bounds:
            fields["constraint_violated"] = (
                f"science_window_{science_window:.1f}d_outside_"
                f"[{scenario.biology_minimum_days:.0f},"
                f"{scenario.programme_max_duration_days:.0f}]d"
            )
        elif mass_margin < 0:
            fields["constraint_violated"] = f"mass_margin_{mass_margin:.3f}_negative"
    return fields


def non_hosted_row_fields(
    *, row_entry_mass_kg: float, row_total_mass_kg: float
) -> dict[str, Any]:
    """The same field set for a non-hosted row: HARLEM does not apply.

    These are genuinely not-applicable rather than not-yet-known, which is why
    zeroes are correct here and absent keys are correct in the unsized hosted case.
    """
    return {
        "survival_unit_mass_kg": 0.0,
        "bondline_penetration_ratio": 0.0,
        "science_window_days": 0.0,
        "science_gate_closed": False,
        "bondline_feasible": True,
        "mass_margin_fraction": mass_margin_fraction(
            entry_mass_kg=row_entry_mass_kg, total_mass_kg=row_total_mass_kg
        ),
    }


def mass_margin_fraction(*, entry_mass_kg: float, total_mass_kg: float) -> float:
    """(entry_mass - total_mass) / entry_mass, 0.0 when either is unavailable."""
    if entry_mass_kg > 0 and total_mass_kg > 0:
        return (entry_mass_kg - total_mass_kg) / entry_mass_kg
    return 0.0
