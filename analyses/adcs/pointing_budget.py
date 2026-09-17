"""Pointing accuracy budget from reaction wheel torque vs gravity-gradient.

Phase 24 / BUDGET-04.

DB/KB separation rule (PROJECT.md): this module MUST NOT open files and MUST NOT
import from process/, supply/, or app/. All inputs (catalogue-sourced
``max_torque_mNm``, vehicle mass + geometry, payload requirement) are passed as
parameters by the caller (typically ``process/run.py`` post-processing).

Decisions implemented
---------------------
* **D-18** -- File location ``analyses/adcs/pointing_budget.py``; uses
  ``max_torque_mNm`` from ``reaction_wheels.yaml`` catalogue (Phase 19 data).
* **D-19** -- Moment of inertia from solid-cylinder approximation (mass +
  length + diameter); gravity-gradient torque from ``mu_earth``/orbit radius and
  reaction-wheel torque closes the loop.
* **D-20** -- Returns ``None`` for ``stage_ride`` architecture (spin-stabilised;
  pointing accuracy is a separate computation out of scope for this phase).

First-order pointing-accuracy model
-----------------------------------
1. Solid-cylinder MOI about transverse and long axes:

   - ``I_yy = (1/12) m (3 r^2 + L^2)`` where ``r = D / 2``
   - ``I_zz = (1/2) m r^2``

2. Peak gravity-gradient disturbance torque (textbook closed form):

   ``tau_gg_max = 3 mu_e * |I_zz - I_yy| / (2 R^3)``

   with ``mu_e = 3.986e14 m^3/s^2`` and ``R = R_E + orbit_alt_km * 1000`` (m).

3. Pointing-accuracy heuristic that is bounded in ``(0 deg, 5 deg]`` and
   monotonically decreasing in wheel torque:

   ``pointing_accuracy_rad = atan2(tau_gg_max, 4 * tau_wheel)``

   The ``atan2`` form maps the torque ratio onto ``[0, pi/2]`` smoothly; the
   factor of four scales the result into the 0.01-1 deg range that is typical
   for LEO CubeSat-class reaction wheels. The result is then clamped at the
   conservative cap of 5 deg.

This is an SRR-fidelity (System Requirements Review) model: the absolute number
is a first-order estimate; what matters for downstream decisions is the
monotonic ``larger torque -> smaller pointing error`` relationship and the
CLOSED/OPEN comparison against the payload requirement.
"""
from __future__ import annotations

import math
from collections.abc import Callable

from analyses.types import PointingBudgetResult

# --- Module constants -------------------------------------------------------

_MU_EARTH_M3_S2 = 3.986e14       # m^3/s^2 -- Earth standard gravitational parameter
_EARTH_RADIUS_M = 6.371e6        # m -- mean Earth radius
_SPIN_STABILISED_ARCHITECTURES = frozenset({"stage_ride"})  # D-20
_MAX_POINTING_ACCURACY_DEG = 5.0  # deg -- conservative cap; beyond this is functionally unpointed
_TORQUE_SCALE_FACTOR = 4.0       # tuning constant for atan2-based heuristic (see module docstring)


def compute_pointing_budget(
    mass_kg: float,
    length_m: float,
    diameter_m: float,
    max_torque_mNm: float,  # noqa: N803  # SI prefix -- mN.m = milli-newton-metre
    pointing_requirement_deg: float,
    architecture: str,
    orbit_alt_km: float = 550.0,
) -> PointingBudgetResult | None:
    """Compute achievable pointing accuracy from reaction-wheel torque + MOI.

    Phase 24 / BUDGET-04 / D-18, D-19, D-20.

    Returns ``None`` for spin-stabilised architectures (Stage_Ride per D-20) --
    pointing accuracy for a spinner is defined by spin-rate stability, not by
    reaction-wheel torque, and is a separate computation out of scope here.

    DB/KB separation rule: this function MUST NOT open files. The caller is
    responsible for loading ``data/catalogue/adcs/reaction_wheels.yaml`` (or
    similar) and passing ``max_torque_mNm`` as a parameter.

    Parameters
    ----------
    mass_kg:
        Vehicle total mass (kg). Must be strictly positive.
    length_m:
        Vehicle axial length (m). Must be strictly positive.
    diameter_m:
        Vehicle outer diameter (m). Must be strictly positive.
    max_torque_mNm:
        Reaction-wheel maximum torque (mN.m). From catalogue
        ``products[n].performance['max_torque_mNm']`` (verified field name in
        ``data/catalogue/adcs/reaction_wheels.yaml``). Must be strictly positive.
    pointing_requirement_deg:
        Payload pointing requirement (deg). Must be strictly positive.
    architecture:
        Declared compatibility architecture key. When set to
        ``"stage_ride"`` the function returns ``None`` immediately (D-20).
    orbit_alt_km:
        Orbit altitude (km) for the gravity-gradient computation. Defaults to
        550 km (project-default LEO).

    Returns
    -------
    PointingBudgetResult | None
        ``None`` for spin-stabilised architectures; otherwise a populated
        ``PointingBudgetResult``.

    Raises
    ------
    ValueError
        On non-positive ``mass_kg``, ``max_torque_mNm``,
        ``pointing_requirement_deg``, ``length_m``, or ``diameter_m`` (when the
        architecture is not stage_ride).
    """
    # D-20: spin-stabilised -- skip validation and return None immediately.
    if architecture in _SPIN_STABILISED_ARCHITECTURES:
        return None

    if mass_kg <= 0.0:
        raise ValueError(
            f"pointing_budget.compute_pointing_budget: mass_kg must be > 0 "
            f"(got {mass_kg})"
        )
    if max_torque_mNm <= 0.0:
        raise ValueError(
            f"pointing_budget.compute_pointing_budget: max_torque_mNm must be > 0 "
            f"(got {max_torque_mNm})"
        )
    if pointing_requirement_deg <= 0.0:
        raise ValueError(
            f"pointing_budget.compute_pointing_budget: pointing_requirement_deg "
            f"must be > 0 (got {pointing_requirement_deg})"
        )
    if length_m <= 0.0 or diameter_m <= 0.0:
        raise ValueError(
            f"pointing_budget.compute_pointing_budget: length_m and diameter_m "
            f"must be > 0 (got length_m={length_m}, diameter_m={diameter_m})"
        )

    # --- Solid-cylinder moment of inertia (D-19) ----------------------------
    radius_m = 0.5 * diameter_m
    i_yy = (1.0 / 12.0) * mass_kg * (3.0 * radius_m * radius_m + length_m * length_m)
    i_zz = 0.5 * mass_kg * radius_m * radius_m
    delta_i = abs(i_zz - i_yy)

    # --- Peak gravity-gradient torque ---------------------------------------
    orbit_radius_m = _EARTH_RADIUS_M + orbit_alt_km * 1000.0
    tau_gg_max = (3.0 * _MU_EARTH_M3_S2 * delta_i) / (2.0 * orbit_radius_m**3)

    # --- Wheel torque in N.m ------------------------------------------------
    tau_wheel = max_torque_mNm * 1.0e-3

    # --- First-order pointing accuracy (heuristic; see module docstring) ----
    # atan2 maps the (gravity-gradient / wheel-torque) ratio smoothly into
    # [0, pi/2]; the factor _TORQUE_SCALE_FACTOR=4 places typical CubeSat
    # values in the 0.01-1 deg range.
    pointing_accuracy_rad = math.atan2(tau_gg_max, _TORQUE_SCALE_FACTOR * tau_wheel)
    pointing_accuracy_deg = math.degrees(pointing_accuracy_rad)

    # Conservative cap: beyond ~5 deg the vehicle is functionally unpointed and
    # the linear heuristic above breaks down; saturate to keep result bounded.
    pointing_accuracy_deg = min(pointing_accuracy_deg, _MAX_POINTING_ACCURACY_DEG)

    margin_deg = pointing_requirement_deg - pointing_accuracy_deg
    within_limits = pointing_accuracy_deg <= pointing_requirement_deg

    return PointingBudgetResult(
        pointing_accuracy_deg=pointing_accuracy_deg,
        pointing_requirement_deg=pointing_requirement_deg,
        margin_deg=margin_deg,
        within_limits=within_limits,
        method="gravity_gradient + reaction_wheel",
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "compute_pointing_budget": compute_pointing_budget,
}
