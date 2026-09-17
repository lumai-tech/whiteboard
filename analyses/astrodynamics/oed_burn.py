"""Pure P3 finite-burn and injection-envelope orbital-access screening."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypedDict

from analyses.astrodynamics.oed_access import (
    earth_fixed_latitude_longitude,
    propagate_to_descending_entry_interface,
    propagate_two_body,
)
from schema.oed import (
    BurnExecutionCase,
    BurnExecutionModel,
    CartesianState,
    CoarseEntryCorridor,
    FiniteBurnAccessMap,
    FiniteBurnOpportunity,
    FiniteBurnScreeningRequest,
    InsertionOrbit,
)

_MU_EARTH_M3_S2 = 3.986004418e14
_STANDARD_GRAVITY_M_S2 = 9.80665
_TWO_PI = 2.0 * math.pi
_LIMITATIONS = (
    "Architecture-envelope screening only; no provider state or commitment is represented.",
    "Finite burn uses constant thrust and Isp with declared thrust, pointing, ignition-delay and "
    "minimum-impulse execution cases; transient valve and attitude dynamics are not modelled.",
    "Injection, execution, delta-v error, duration and RTN navigation-state cases are declared "
    "deterministic cases, not a correlated probability distribution.",
    "Declared reduced-duration cases model early termination only; they do not model fault detection, "
    "attitude response or recovery procedures.",
    "Candidate epochs use the declared screening grid (600 s in the selected scenario). "
    "Reachability is a sampled architecture result, "
    "not a continuous-time opportunity-rate or operational-timing claim; resolution evidence is retained.",
    "Programme contingency is reported separately and is never consumed by the physical burn model.",
    "The coarse EIP corridor is not a landing footprint, containment result or range authorisation.",
)


@dataclass(frozen=True)
class FiniteBurnResult:
    """Finite-burn terminal state and accountable rocket-performance values."""

    post_burn_state: CartesianState
    burn_duration_s: float
    propellant_consumed_kg: float
    delivered_delta_v_m_s: float
    ideal_delta_v_m_s: float
    integrated_delta_v_m_s: float
    gravity_steering_loss_m_s: float


class BurnInfeasibleError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class BurnNumericalError(ValueError):
    """Finite-burn numerical propagation failed; this is not a physical outcome."""


class _OpportunityContext(TypedDict):
    lineage_id: str
    injection_case_id: str
    execution_case_id: str
    delta_v_error_m_s: float
    burn_duration_fraction: float
    candidate_index: int
    burn_epoch: datetime
    ignition_epoch: datetime


def execute_finite_retrograde_burn(
    state: CartesianState,
    request: FiniteBurnScreeningRequest | BurnExecutionModel,
    delta_v_error_m_s: float = 0.0,
    burn_duration_fraction: float = 1.0,
    execution_case: BurnExecutionCase | None = None,
) -> FiniteBurnResult:
    """Integrate a constant-thrust velocity-opposed burn through two-body gravity.

    Programme contingency is intentionally absent from this function's dynamics:
    only the physical allocation and declared execution-error case can affect the
    delivered burn.
    """
    model = request.burn_execution if isinstance(request, FiniteBurnScreeningRequest) else request
    execution_case = execution_case or next(case for case in model.execution_cases if case.case_id == "nominal")
    physical = model.physical_allocation
    requested_delta_v_m_s = physical.commanded_delta_v_m_s + delta_v_error_m_s
    if requested_delta_v_m_s <= 0.0 or not 0.0 < burn_duration_fraction <= 1.0:
        raise BurnInfeasibleError("invalid_physical_delta_v")
    exhaust_velocity_m_s = model.specific_impulse_s * execution_case.specific_impulse_scale * _STANDARD_GRAVITY_M_S2
    final_mass_kg = model.initial_mass_kg * math.exp(-requested_delta_v_m_s / exhaust_velocity_m_s)
    if final_mass_kg < model.dry_mass_kg:
        raise BurnInfeasibleError("insufficient_propellant")
    mass_flow_kg_s = model.thrust_n * execution_case.thrust_scale / exhaust_velocity_m_s
    nominal_burn_duration_s = (model.initial_mass_kg - final_mass_kg) / mass_flow_kg_s
    burn_duration_s = nominal_burn_duration_s * burn_duration_fraction
    if burn_duration_s < execution_case.minimum_burn_duration_s:
        raise BurnInfeasibleError("minimum_impulse_not_met")
    final_mass_kg = model.initial_mass_kg - mass_flow_kg_s * burn_duration_s
    position, velocity = state.position_m, state.velocity_m_s
    elapsed_s = 0.0
    while elapsed_s < burn_duration_s:
        step_s = min(model.integration_step_s, burn_duration_s - elapsed_s)
        position, velocity = _rk4_burn_step(
            position=position,
            velocity=velocity,
            mass_kg=model.initial_mass_kg - mass_flow_kg_s * elapsed_s,
            mass_flow_kg_s=mass_flow_kg_s,
            thrust_n=model.thrust_n,
            thrust_scale=execution_case.thrust_scale,
            pointing_offset_deg=execution_case.pointing_offset_deg,
            step_s=step_s,
        )
        elapsed_s += step_s
    coast_position, coast_velocity = _propagate_coast_arc(
        state=state,
        duration_s=burn_duration_s,
        integration_step_s=model.integration_step_s,
        mass_kg=model.initial_mass_kg,
    )
    burn_relative_delta_v = _subtract(velocity, coast_velocity)
    integrated_delta_v_m_s = _norm(burn_relative_delta_v)
    delivered_delta_v_m_s = -_dot(burn_relative_delta_v, _unit(state.velocity_m_s))
    ideal_delta_v_m_s = exhaust_velocity_m_s * math.log(model.initial_mass_kg / final_mass_kg)
    return FiniteBurnResult(
        post_burn_state=CartesianState(
            epoch_utc=state.epoch_utc + timedelta(seconds=burn_duration_s),
            reference_frame=state.reference_frame,
            position_m=position,
            velocity_m_s=velocity,
        ),
        burn_duration_s=burn_duration_s,
        propellant_consumed_kg=model.initial_mass_kg - final_mass_kg,
        delivered_delta_v_m_s=delivered_delta_v_m_s,
        ideal_delta_v_m_s=ideal_delta_v_m_s,
        integrated_delta_v_m_s=integrated_delta_v_m_s,
        gravity_steering_loss_m_s=ideal_delta_v_m_s - delivered_delta_v_m_s,
    )


def screen_finite_burn_orbital_access(request: FiniteBurnScreeningRequest) -> FiniteBurnAccessMap:
    """Screen every declared injection/burn case/epoch combination deterministically."""
    candidates_per_case = (
        int(math.floor(request.injection_envelope.mission_duration_s / request.injection_envelope.candidate_spacing_s))
        + 1
    )
    opportunities: list[FiniteBurnOpportunity] = []
    for injection_case in request.injection_envelope.cases:
        plane_reaches = _plane_reaches_corridor(injection_case.insertion_orbit.inclination_deg, request.corridor)
        for execution_case in request.burn_execution.execution_cases:
            for delta_v_error_m_s in request.burn_execution.physical_allocation.delta_v_error_cases_m_s:
                for burn_duration_fraction in request.burn_execution.physical_allocation.burn_duration_fraction_cases:
                    for candidate_index in range(candidates_per_case):
                        opportunities.append(
                            _screen_candidate(
                                request=request,
                                injection_case_id=injection_case.case_id,
                                insertion_orbit=injection_case.insertion_orbit,
                                execution_case=execution_case,
                                plane_reaches=plane_reaches,
                                delta_v_error_m_s=delta_v_error_m_s,
                                burn_duration_fraction=burn_duration_fraction,
                                candidate_index=candidate_index,
                            )
                        )
    reachable_count = sum(item.status == "reachable" for item in opportunities)
    physical_terminal_count = sum(item.status == "burn_infeasible" for item in opportunities)
    numerical_failure_count = sum(item.status == "solver_failure" for item in opportunities)
    return FiniteBurnAccessMap(
        body_id=request.body_id,
        model_version="oed-p3-finite-burn-v2",
        opportunities=tuple(opportunities),
        reachable_opportunity_count=reachable_count,
        rejected_opportunity_count=len(opportunities) - reachable_count,
        eligible_opportunity_count=len(opportunities) - physical_terminal_count - numerical_failure_count,
        corridor_eligible_opportunity_count=sum(
            item.status not in {"burn_infeasible", "solver_failure", "burn_truncated"} for item in opportunities
        ),
        physical_terminal_opportunity_count=physical_terminal_count,
        numerical_failure_opportunity_count=numerical_failure_count,
        physical_allocation=request.burn_execution.physical_allocation,
        programme_contingency=request.burn_execution.programme_contingency,
        execution_cases=request.burn_execution.execution_cases,
        limitations=_LIMITATIONS,
    )


def screen_finite_burn_opportunity(
    *,
    request: FiniteBurnScreeningRequest,
    injection_case_id: str,
    execution_case: BurnExecutionCase,
    delta_v_error_m_s: float,
    burn_duration_fraction: float,
    candidate_index: int,
) -> FiniteBurnOpportunity:
    """Execute one declared P3 opportunity for P6's preserved sample lineage.

    The population function above remains the P3 authority.  P6 uses this narrow
    entry point to perturb a selected P3 source opportunity without recreating a
    parallel burn implementation or losing its original candidate epoch.
    """
    injection_case = next(case for case in request.injection_envelope.cases if case.case_id == injection_case_id)
    return _screen_candidate(
        request=request,
        injection_case_id=injection_case.case_id,
        insertion_orbit=injection_case.insertion_orbit,
        execution_case=execution_case,
        plane_reaches=_plane_reaches_corridor(injection_case.insertion_orbit.inclination_deg, request.corridor),
        delta_v_error_m_s=delta_v_error_m_s,
        burn_duration_fraction=burn_duration_fraction,
        candidate_index=candidate_index,
    )


def _screen_candidate(
    *,
    request: FiniteBurnScreeningRequest,
    injection_case_id: str,
    insertion_orbit: InsertionOrbit,
    execution_case: BurnExecutionCase,
    plane_reaches: bool,
    delta_v_error_m_s: float,
    burn_duration_fraction: float,
    candidate_index: int,
) -> FiniteBurnOpportunity:
    """Execute one fully declared P3 case and retain its timing/provenance."""
    epoch_utc = insertion_orbit.epoch_utc
    burn_epoch = epoch_utc + timedelta(seconds=candidate_index * request.injection_envelope.candidate_spacing_s)
    ignition_epoch = burn_epoch + timedelta(seconds=execution_case.ignition_delay_s)
    lineage_id = (
        f"{injection_case_id}:execution={execution_case.case_id}:dv_error={delta_v_error_m_s:+.6f}:"
        f"duration_fraction={burn_duration_fraction:.6f}:epoch={candidate_index}"
    )
    common: _OpportunityContext = {
        "lineage_id": lineage_id,
        "injection_case_id": injection_case_id,
        "execution_case_id": execution_case.case_id,
        "delta_v_error_m_s": delta_v_error_m_s,
        "burn_duration_fraction": burn_duration_fraction,
        "candidate_index": candidate_index,
        "burn_epoch": burn_epoch,
        "ignition_epoch": ignition_epoch,
    }
    if not plane_reaches:
        return _opportunity(
            **common,
            status="no_orbital_access",
            rejection_reason="unreachable_latitude",
        )
    try:
        pre_burn = propagate_two_body(insertion_orbit, ignition_epoch)
        pre_burn = _apply_rtn_state_offset(pre_burn, execution_case)
        burn = execute_finite_retrograde_burn(
            pre_burn,
            request,
            delta_v_error_m_s,
            burn_duration_fraction,
            execution_case,
        )
        eip_state = propagate_to_descending_entry_interface(burn.post_burn_state, request.entry_interface.altitude_m)
    except ValueError as exc:
        status, reason = _terminal_outcome(exc)
        return _opportunity(**common, status=status, rejection_reason=reason)
    early_termination = burn_duration_fraction < 1.0
    if eip_state is None:
        return _opportunity(
            **common,
            status="burn_truncated" if early_termination else "no_deorbit_opportunity",
            rejection_reason="early_termination" if early_termination else "no_descending_entry_interface",
            burn=burn,
        )
    latitude_deg, longitude_deg = earth_fixed_latitude_longitude(eip_state)
    inside = _inside_corridor(latitude_deg, longitude_deg, request.corridor)
    return _opportunity(
        **common,
        status="burn_truncated" if early_termination else "reachable" if inside else "no_deorbit_opportunity",
        rejection_reason="early_termination" if early_termination else None if inside else "outside_entry_corridor",
        burn=burn,
        eip_state=eip_state,
        eip_latitude_deg=latitude_deg,
        eip_longitude_deg=longitude_deg,
    )


def _opportunity(
    *,
    lineage_id: str,
    injection_case_id: str,
    execution_case_id: str,
    delta_v_error_m_s: float,
    burn_duration_fraction: float,
    candidate_index: int,
    burn_epoch: object,
    ignition_epoch: object,
    status: str,
    rejection_reason: str | None,
    burn: FiniteBurnResult | None = None,
    eip_state: CartesianState | None = None,
    eip_latitude_deg: float | None = None,
    eip_longitude_deg: float | None = None,
) -> FiniteBurnOpportunity:
    return FiniteBurnOpportunity(
        lineage_id=lineage_id,
        injection_case_id=injection_case_id,
        execution_case_id=execution_case_id,
        delta_v_error_m_s=delta_v_error_m_s,
        burn_duration_fraction=burn_duration_fraction,
        candidate_index=candidate_index,
        burn_epoch_utc=burn_epoch,  # type: ignore[arg-type]
        ignition_epoch_utc=ignition_epoch,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        rejection_reason=rejection_reason,  # type: ignore[arg-type]
        burn_duration_s=burn.burn_duration_s if burn else None,
        propellant_consumed_kg=burn.propellant_consumed_kg if burn else None,
        delivered_delta_v_m_s=burn.delivered_delta_v_m_s if burn else None,
        ideal_delta_v_m_s=burn.ideal_delta_v_m_s if burn else None,
        integrated_delta_v_m_s=burn.integrated_delta_v_m_s if burn else None,
        gravity_steering_loss_m_s=burn.gravity_steering_loss_m_s if burn else None,
        post_burn_state=burn.post_burn_state if burn else None,
        eip_state=eip_state,
        eip_latitude_deg=eip_latitude_deg,
        eip_longitude_deg=eip_longitude_deg,
    )


def _rk4_burn_step(
    *,
    position: tuple[float, float, float],
    velocity: tuple[float, float, float],
    mass_kg: float,
    mass_flow_kg_s: float,
    thrust_n: float,
    thrust_scale: float,
    pointing_offset_deg: float,
    step_s: float,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    def derivative(
        p: tuple[float, float, float], v: tuple[float, float, float], mass: float
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        radius = _norm(p)
        speed = _norm(v)
        if radius == 0.0 or speed == 0.0 or mass <= 0.0:
            raise BurnNumericalError("finite-burn state is singular")
        gravity = _scale(p, -_MU_EARTH_M3_S2 / radius**3)
        velocity_unit = _scale(v, 1.0 / speed)
        radial_unit = _scale(p, 1.0 / radius)
        offset = math.radians(pointing_offset_deg)
        thrust_direction = _add(
            _scale(velocity_unit, -math.cos(offset)),
            _scale(radial_unit, math.sin(offset)),
        )
        thrust = _scale(thrust_direction, thrust_n * thrust_scale / mass)
        return v, _add(gravity, thrust)

    k1_p, k1_v = derivative(position, velocity, mass_kg)
    k2_p, k2_v = derivative(
        _add(position, _scale(k1_p, step_s / 2.0)),
        _add(velocity, _scale(k1_v, step_s / 2.0)),
        mass_kg - mass_flow_kg_s * step_s / 2.0,
    )
    k3_p, k3_v = derivative(
        _add(position, _scale(k2_p, step_s / 2.0)),
        _add(velocity, _scale(k2_v, step_s / 2.0)),
        mass_kg - mass_flow_kg_s * step_s / 2.0,
    )
    k4_p, k4_v = derivative(
        _add(position, _scale(k3_p, step_s)),
        _add(velocity, _scale(k3_v, step_s)),
        mass_kg - mass_flow_kg_s * step_s,
    )
    weighted_position = _scale(
        _add(_add(k1_p, _scale(k2_p, 2.0)), _add(_scale(k3_p, 2.0), k4_p)),
        step_s / 6.0,
    )
    weighted_velocity = _scale(
        _add(_add(k1_v, _scale(k2_v, 2.0)), _add(_scale(k3_v, 2.0), k4_v)),
        step_s / 6.0,
    )
    return _add(position, weighted_position), _add(velocity, weighted_velocity)


def _propagate_coast_arc(
    *,
    state: CartesianState,
    duration_s: float,
    integration_step_s: float,
    mass_kg: float,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Propagate the identical two-body arc without thrust for burn-effect accounting."""
    position, velocity = state.position_m, state.velocity_m_s
    elapsed_s = 0.0
    while elapsed_s < duration_s:
        step_s = min(integration_step_s, duration_s - elapsed_s)
        position, velocity = _rk4_burn_step(
            position=position,
            velocity=velocity,
            mass_kg=mass_kg,
            mass_flow_kg_s=0.0,
            thrust_n=0.0,
            thrust_scale=1.0,
            pointing_offset_deg=0.0,
            step_s=step_s,
        )
        elapsed_s += step_s
    return position, velocity


def _terminal_outcome(exc: ValueError) -> tuple[str, str]:
    if isinstance(exc, BurnInfeasibleError):
        return "burn_infeasible", exc.reason
    return "solver_failure", "solver_nonconvergence"


def _plane_reaches_corridor(inclination_deg: float, corridor: CoarseEntryCorridor) -> bool:
    maximum_latitude_deg = min(inclination_deg, 180.0 - inclination_deg)
    return not (
        corridor.minimum_latitude_deg > maximum_latitude_deg or corridor.maximum_latitude_deg < -maximum_latitude_deg
    )


def _inside_corridor(latitude_deg: float, longitude_deg: float, corridor: CoarseEntryCorridor) -> bool:
    longitude_offset = abs((longitude_deg - corridor.central_longitude_deg + 180.0) % 360.0 - 180.0)
    return (
        corridor.minimum_latitude_deg <= latitude_deg <= corridor.maximum_latitude_deg
        and longitude_offset <= corridor.longitude_half_width_deg
    )


def _add(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple(a + b for a, b in zip(left, right, strict=True))  # type: ignore[return-value]


def _subtract(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple(a - b for a, b in zip(left, right, strict=True))  # type: ignore[return-value]


def _scale(vector: tuple[float, float, float], scalar: float) -> tuple[float, float, float]:
    return tuple(component * scalar for component in vector)  # type: ignore[return-value]


def _norm(vector: tuple[float, float, float]) -> float:
    return math.sqrt(sum(component**2 for component in vector))


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def _cross(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _unit(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    magnitude = _norm(vector)
    if magnitude == 0.0:
        raise BurnNumericalError("finite-burn state is singular")
    return _scale(vector, 1.0 / magnitude)


def _apply_rtn_state_offset(state: CartesianState, execution_case: BurnExecutionCase) -> CartesianState:
    """Apply declared RTN navigation offsets at ignition without adding probability claims."""
    radial = _unit(state.position_m)
    normal = _unit(_cross(state.position_m, state.velocity_m_s))
    along_track = _unit(_cross(normal, radial))

    def resolve(offset: tuple[float, float, float]) -> tuple[float, float, float]:
        return _add(_add(_scale(radial, offset[0]), _scale(along_track, offset[1])), _scale(normal, offset[2]))

    return state.model_copy(
        update={
            "position_m": _add(state.position_m, resolve(execution_case.pre_burn_position_offset_rtn_m)),
            "velocity_m_s": _add(state.velocity_m_s, resolve(execution_case.pre_burn_velocity_offset_rtn_m_s)),
        }
    )


__all__ = [
    "BurnInfeasibleError",
    "BurnNumericalError",
    "FiniteBurnResult",
    "execute_finite_retrograde_burn",
    "screen_finite_burn_orbital_access",
]
