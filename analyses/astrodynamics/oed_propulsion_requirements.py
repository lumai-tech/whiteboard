"""Pure candidate-independent Q3 propulsion requirement sizing."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class PropulsionRequirementInputs:
    """Mission-envelope and operating inputs only; no candidate hardware fields."""

    accepted_opportunities: tuple[tuple[str, float], ...]
    nominal_delta_v_m_s: float
    vehicle_mass_kg: float
    execution_delta_v_error_m_s: float
    state_knowledge_delta_v_m_s: float
    reserve_fraction: float
    maximum_manoeuvre_duration_s: float
    maximum_longitudinal_acceleration_m_s2: float
    reference_exhaust_velocity_m_s: float
    entry_heat_flux_gradient_w_m2_per_deg: float
    post_burn_flight_path_angle_error_deg: float
    vehicle_mass_min_kg: float
    vehicle_mass_max_kg: float
    burn_time_resolution_s: float
    valve_transient_duration_s: float
    burn_magnitude_error_m_s: float
    thruster_transient_error_m_s: float
    design_region_grid_count: int


@dataclass(frozen=True)
class PropulsionDesignRegionEvaluation:
    """Stored evaluation payload for the candidate-independent Figure 4 region."""

    thrust_min_n: float
    thrust_max_n: float
    burn_duration_min_s: float
    burn_duration_max_s: float
    cells: tuple[tuple[float, float, bool, tuple[str, ...]], ...]
    required_delta_v_curves: tuple[tuple[str, float, tuple[float, ...], tuple[float, ...]], ...]


@dataclass(frozen=True)
class PropulsionRequirementEvaluation:
    """Required performance, determined without a selected propulsion product."""

    insertion_dispersion_delta_v_m_s: float
    execution_delta_v_m_s: float
    state_knowledge_delta_v_m_s: float
    reserve_delta_v_m_s: float
    total_delta_v_m_s: float
    thrust_min_n: float
    thrust_max_n: float
    burn_duration_min_s: float
    burn_duration_max_s: float
    required_usable_propellant_kg: float
    entry_heat_flux_variation_w_m2: float
    design_region: PropulsionDesignRegionEvaluation


def derive_propulsion_requirement(inputs: PropulsionRequirementInputs) -> PropulsionRequirementEvaluation:
    """Derive a bounded F0 requirement envelope over every accepted Q1 orbit.

    Insertion dispersion is the largest ideal-impulse correction implied by the
    retained Q1 committed-opportunity family relative to its derived nominal. The
    function intentionally has no thrust curve, tank capacity, candidate Isp or
    finite-burn execution-case input.
    """

    _validate(inputs)
    insertion_dispersion = max(
        abs(required_delta_v_m_s - inputs.nominal_delta_v_m_s)
        for _, required_delta_v_m_s in inputs.accepted_opportunities
    )
    subtotal = (
        inputs.nominal_delta_v_m_s
        + insertion_dispersion
        + inputs.execution_delta_v_error_m_s
        + inputs.state_knowledge_delta_v_m_s
    )
    reserve = subtotal * inputs.reserve_fraction
    total = subtotal + reserve
    design_region = _design_region(inputs, total)
    thrust_min = design_region.thrust_min_n
    thrust_max = design_region.thrust_max_n
    burn_duration_min = design_region.burn_duration_min_s
    if burn_duration_min > inputs.maximum_manoeuvre_duration_s:
        raise ValueError("declared maximum acceleration cannot meet the manoeuvre-duration requirement")
    propellant = inputs.vehicle_mass_kg * (1.0 - math.exp(-total / inputs.reference_exhaust_velocity_m_s))
    heat_flux_variation = abs(
        inputs.entry_heat_flux_gradient_w_m2_per_deg * inputs.post_burn_flight_path_angle_error_deg
    )
    return PropulsionRequirementEvaluation(
        insertion_dispersion_delta_v_m_s=insertion_dispersion,
        execution_delta_v_m_s=inputs.execution_delta_v_error_m_s,
        state_knowledge_delta_v_m_s=inputs.state_knowledge_delta_v_m_s,
        reserve_delta_v_m_s=reserve,
        total_delta_v_m_s=total,
        thrust_min_n=thrust_min,
        thrust_max_n=thrust_max,
        burn_duration_min_s=burn_duration_min,
        burn_duration_max_s=inputs.maximum_manoeuvre_duration_s,
        required_usable_propellant_kg=propellant,
        entry_heat_flux_variation_w_m2=heat_flux_variation,
        design_region=design_region,
    )


def _design_region(
    inputs: PropulsionRequirementInputs, total_delta_v_m_s: float
) -> PropulsionDesignRegionEvaluation:
    """Evaluate a conservative all-mass thrust-duration region without hardware data.

    A point is feasible only when it can deliver the allocated total delta-v to
    the highest reviewed mass and remains below every acceleration, command
    resolution and transient bound at the lowest reviewed mass.  This is an
    analytic requirement screen, deliberately not a candidate burn simulation.
    """

    mass_low = inputs.vehicle_mass_min_kg
    mass_high = inputs.vehicle_mass_max_kg
    impulse_limited_thrust = mass_low * inputs.maximum_longitudinal_acceleration_m_s2
    accuracy_limited_thrust = mass_low * inputs.burn_magnitude_error_m_s / inputs.burn_time_resolution_s
    transient_limited_thrust = mass_low * inputs.thruster_transient_error_m_s / inputs.valve_transient_duration_s
    thrust_max = min(impulse_limited_thrust, accuracy_limited_thrust, transient_limited_thrust)
    thrust_min = mass_high * total_delta_v_m_s / inputs.maximum_manoeuvre_duration_s
    if thrust_min > thrust_max:
        raise ValueError("declared thrust-duration constraints have no coupled feasible region")
    duration_min = mass_high * total_delta_v_m_s / thrust_max
    duration_max = inputs.maximum_manoeuvre_duration_s
    durations = _linspace(duration_min, duration_max, inputs.design_region_grid_count)
    thrusts = _linspace(thrust_min, thrust_max, inputs.design_region_grid_count)
    cells: list[tuple[float, float, bool, tuple[str, ...]]] = []
    for duration in durations:
        for thrust in thrusts:
            constraints: list[str] = []
            if thrust * duration / mass_high < total_delta_v_m_s:
                constraints.append("insufficient-impulse")
            if duration > duration_max:
                constraints.append("maximum-duration")
            if thrust > impulse_limited_thrust:
                constraints.append("attitude-disturbance")
            if thrust > accuracy_limited_thrust:
                constraints.append("interface-accuracy")
            if thrust > transient_limited_thrust:
                constraints.append("transient-minimum-impulse")
            cells.append((thrust, duration, not constraints, tuple(constraints)))
    curves = tuple(
        (
            f"required-delta-v-{mass:g}kg",
            mass,
            tuple(mass * total_delta_v_m_s / duration for duration in durations),
            tuple(durations),
        )
        for mass in (mass_low, mass_high)
    )
    return PropulsionDesignRegionEvaluation(
        thrust_min_n=thrust_min,
        thrust_max_n=thrust_max,
        burn_duration_min_s=duration_min,
        burn_duration_max_s=duration_max,
        cells=tuple(cells),
        required_delta_v_curves=curves,
    )


def _linspace(lower: float, upper: float, count: int) -> tuple[float, ...]:
    if count < 2:
        raise ValueError("design-region grid count must be at least two")
    if count == 2:
        return (lower, upper)
    return tuple(lower + (upper - lower) * index / (count - 1) for index in range(count))


def _validate(inputs: PropulsionRequirementInputs) -> None:
    if not inputs.accepted_opportunities:
        raise ValueError("Q3 requires at least one committed Q1 de-orbit opportunity")
    if any(
        not lineage_id or not math.isfinite(required_delta_v_m_s) or required_delta_v_m_s <= 0.0
        for lineage_id, required_delta_v_m_s in inputs.accepted_opportunities
    ):
        raise ValueError("accepted opportunities require lineage and positive finite ideal delta-v")
    if any(
        not math.isfinite(value) or value <= 0.0
        for value in (
            inputs.nominal_delta_v_m_s,
            inputs.vehicle_mass_kg,
            inputs.execution_delta_v_error_m_s,
            inputs.state_knowledge_delta_v_m_s,
            inputs.maximum_manoeuvre_duration_s,
            inputs.maximum_longitudinal_acceleration_m_s2,
            inputs.reference_exhaust_velocity_m_s,
        )
    ):
        raise ValueError("Q3 requirement inputs must be finite and positive")
    if not 0.0 < inputs.reserve_fraction < 1.0:
        raise ValueError("reserve_fraction must be in (0, 1)")
    if not math.isfinite(inputs.entry_heat_flux_gradient_w_m2_per_deg):
        raise ValueError("entry heat-flux gradient must be finite")
    if (
        not math.isfinite(inputs.post_burn_flight_path_angle_error_deg)
        or inputs.post_burn_flight_path_angle_error_deg <= 0.0
    ):
        raise ValueError("post-burn flight-path-angle error must be finite and positive")
    if (
        not 0.0 < inputs.vehicle_mass_min_kg <= inputs.vehicle_mass_max_kg
        or not math.isfinite(inputs.burn_time_resolution_s)
        or inputs.burn_time_resolution_s <= 0.0
        or not math.isfinite(inputs.valve_transient_duration_s)
        or inputs.valve_transient_duration_s <= 0.0
        or not math.isfinite(inputs.burn_magnitude_error_m_s)
        or inputs.burn_magnitude_error_m_s <= 0.0
        or not math.isfinite(inputs.thruster_transient_error_m_s)
        or inputs.thruster_transient_error_m_s <= 0.0
        or inputs.design_region_grid_count < 2
    ):
        raise ValueError("Q3 coupled-region inputs must be finite, positive and mass-ordered")
