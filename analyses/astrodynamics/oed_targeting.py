"""Pure F1 bounded open-loop state-vector targeting.

This is deliberately a target *selection* kernel, not a guidance or landing
containment model.  It searches only the declared finite-burn controls and
reports an entry-interface-point (EIP) miss.  A caller must retain the source
classification: synthetic inputs exercise the contract but are not flight data.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from analyses.astrodynamics.oed_access import (
    earth_fixed_latitude_longitude,
    propagate_cartesian_two_body,
    propagate_to_descending_entry_interface,
)
from analyses.astrodynamics.oed_burn import execute_finite_retrograde_burn
from analyses.astrodynamics.oed_descent import propagate_geographic_descent
from analyses.astrodynamics.oed_entry import propagate_geographic_entry
from schema.oed import (
    BurnExecutionCase,
    BurnExecutionModel,
    CartesianState,
    CoarseEntryCorridor,
    ControlAllocationRequest,
    ControlAllocationTerm,
    EntryVehicleModel,
    EnvironmentModel,
    FlatTerrainModel,
    GeographicDescentRequest,
    GeographicEntryCase,
    GeographicEntryRequest,
    ParachuteDescentSystem,
    RecoveryAreaModel,
    StateVectorTargetingCandidate,
    StateVectorTargetingRequest,
    StateVectorTargetingResult,
    StateVectorTargetingSensitivity,
    WindLayer,
)

_EARTH_SEMI_MAJOR_AXIS_M = 6_378_137.0
_STANDARD_GRAVITY_M_S2 = 9.80665
_LIMITATIONS = (
    "F1 bounded open-loop state-vector target selection only; it is not a guidance law or a "
    "landing-containment prediction.",
    "The target is an EIP aim point. P4/P5 atmospheric and descent uncertainty, wind, navigation, "
    "abort and recovery operations are not evaluated.",
    "The finite burn is constrained to the declared scalar delta-v grid and in-plane RTN pointing "
    "offsets; no normal-axis or closed-loop control authority is assumed.",
    "The two-body propagator uses J2000 state vectors with GMST(1982), UTC≈UT1 for Earth-fixed EIP "
    "coordinates; precision Earth-orientation data is not represented.",
    "The selected point is the best sampled candidate in the declared bounded grid, not a continuous "
    "global-optimal or flight-release solution.",
)


@dataclass(frozen=True)
class ControlAllocationPreparation:
    """Pure F1-R allocation before the caller attaches its P3 → P5 screen."""

    selected_candidate: StateVectorTargetingCandidate
    terms: tuple[ControlAllocationTerm, ...]
    required_capability_delta_v_m_s: float
    usable_capability_delta_v_m_s: float
    capability_margin_delta_v_m_s: float
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class ControlAllocationVerificationInput:
    """One P3 EIP state and source group for the deterministic P4/P5 screen."""

    case_id: str
    source_group: Literal["nominal", "insertion", "execution", "state"]
    eip_state: CartesianState


@dataclass(frozen=True)
class LandingTargetingSelection:
    """Internal P3→P5 selection result for an F1-R nominal command."""

    attempted_candidate_count: int
    p3_admissible_candidate_count: int
    p4_attempted_candidate_count: int
    p5_touchdown_candidate_count: int
    selected_candidate: StateVectorTargetingCandidate | None


@dataclass(frozen=True)
class LandingEvaluation:
    """P5 facts used to rank one P3-admissible candidate.

    This small analysis-owned seam keeps the selection objective explicit: the
    EIP miss remains diagnostic while the P5 touchdown miss is the only score.
    """

    touchdown_latitude_deg: float
    touchdown_longitude_deg: float
    touchdown_target_miss_m: float
    touchdown_inside_permitted_area: bool
    touchdown_exclusion_violated: bool


@dataclass(frozen=True)
class LandingTargetingContext:
    """All P3/P4/P5 inputs required by the pure landing-selection kernel."""

    body_id: str
    corridor: CoarseEntryCorridor
    vehicle: EntryVehicleModel
    environment: EnvironmentModel
    descent_system: ParachuteDescentSystem
    wind_mode: Literal["calm", "layered"]
    wind_layers: tuple[WindLayer, ...]
    wind_maturity: Literal["declared_screening", "sourced"]
    wind_source: str
    wind_limitations: tuple[str, ...]
    terrain: FlatTerrainModel
    recovery_area: RecoveryAreaModel


def select_landing_targeted_candidate(
    *,
    request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    coarse_epoch_spacing_s: float,
    is_p3_admissible: Callable[[StateVectorTargetingCandidate], bool],
    evaluate_landing: Callable[[StateVectorTargetingCandidate], LandingEvaluation | None],
) -> LandingTargetingSelection:
    """Select the F1-R nominal command by P5 touchdown miss, never EIP miss."""
    attempted = 0
    coarse: list[StateVectorTargetingCandidate] = []
    p3_admissible = 0
    p4_attempted = 0
    p5_touchdown = 0
    coarse_offsets = tuple(
        dict.fromkeys(
            value
            for value in (
                min(request.controls.in_plane_pointing_offset_deg),
                0.0,
                max(request.controls.in_plane_pointing_offset_deg),
            )
            if value in request.controls.in_plane_pointing_offset_deg
        )
    )
    for delta_v_m_s in request.controls.commanded_delta_v_m_s:
        for pointing_offset_deg in coarse_offsets:
            for offset_s in _time_grid(0.0, request.controls.search_duration_s, coarse_epoch_spacing_s):
                candidate, was_evaluated = _evaluate_candidate(
                    request=request,
                    burn_execution=burn_execution,
                    initial_state=request.initial_state,
                    offset_s=offset_s,
                    commanded_delta_v_m_s=delta_v_m_s,
                    pointing_offset_deg=pointing_offset_deg,
                    stage="coarse",
                    evaluated=None,
                )
                attempted += was_evaluated
                if candidate is not None and is_p3_admissible(candidate):
                    coarse.append(candidate)
                    p3_admissible += 1
    scored: list[tuple[float, StateVectorTargetingCandidate]] = []
    for candidate in coarse:
        p4_attempted += 1
        evaluation = evaluate_landing(candidate)
        if evaluation is not None:
            p5_touchdown += 1
            scored.append((evaluation.touchdown_target_miss_m, _candidate_with_landing(candidate, evaluation)))
    if not scored:
        return LandingTargetingSelection(attempted, p3_admissible, p4_attempted, p5_touchdown, None)
    _, seed = min(scored, key=lambda item: item[0])
    seed_offset_s = (seed.burn_epoch_utc - request.initial_state.epoch_utc).total_seconds()
    control_delta_v = _local_control_values(
        seed.commanded_delta_v_m_s,
        request.controls.commanded_delta_v_m_s,
        request.controls.landing_refinement_delta_v_spacing_m_s,
    )
    control_pointing = _local_control_values(
        seed.in_plane_pointing_offset_deg,
        request.controls.in_plane_pointing_offset_deg,
        request.controls.landing_refinement_pointing_spacing_deg,
    )
    for offset_s in _time_grid(
        max(0.0, seed_offset_s - coarse_epoch_spacing_s),
        min(request.controls.search_duration_s, seed_offset_s + coarse_epoch_spacing_s),
        request.controls.refinement_epoch_spacing_s,
    ):
        for commanded_delta_v_m_s in control_delta_v:
            for pointing_offset_deg in control_pointing:
                candidate, was_evaluated = _evaluate_candidate(
                    request=request,
                    burn_execution=burn_execution,
                    initial_state=request.initial_state,
                    offset_s=offset_s,
                    commanded_delta_v_m_s=commanded_delta_v_m_s,
                    pointing_offset_deg=pointing_offset_deg,
                    stage="refined",
                    evaluated=None,
                )
                attempted += was_evaluated
                if candidate is not None and is_p3_admissible(candidate):
                    p3_admissible += 1
                    p4_attempted += 1
                    evaluation = evaluate_landing(candidate)
                    if evaluation is not None:
                        p5_touchdown += 1
                        scored.append(
                            (
                                evaluation.touchdown_target_miss_m,
                                _candidate_with_landing(candidate, evaluation),
                            )
                        )
    _, selected = min(scored, key=lambda item: item[0])
    return LandingTargetingSelection(attempted, p3_admissible, p4_attempted, p5_touchdown, selected)


def _candidate_with_landing(
    candidate: StateVectorTargetingCandidate, evaluation: LandingEvaluation
) -> StateVectorTargetingCandidate:
    """Attach explicitly propagated P5 facts without changing the EIP metric."""
    return candidate.model_copy(
        update={
            "touchdown_latitude_deg": evaluation.touchdown_latitude_deg,
            "touchdown_longitude_deg": evaluation.touchdown_longitude_deg,
            "touchdown_target_miss_m": evaluation.touchdown_target_miss_m,
            "touchdown_inside_permitted_area": evaluation.touchdown_inside_permitted_area,
            "touchdown_exclusion_violated": evaluation.touchdown_exclusion_violated,
        }
    )


def _local_control_values(
    seed: float, declared_values: tuple[float, ...], refinement_spacing: float | None
) -> tuple[float, ...]:
    """Return one declared coarse interval around the seed at optional fine spacing."""
    if refinement_spacing is None:
        return (seed,)
    ordered = tuple(sorted(declared_values))
    seed_index = ordered.index(seed)
    lower = ordered[max(0, seed_index - 1)]
    upper = ordered[min(len(ordered) - 1, seed_index + 1)]
    return _value_grid(lower, upper, refinement_spacing)


def _value_grid(lower: float, upper: float, spacing: float) -> tuple[float, ...]:
    count = int(math.floor((upper - lower) / spacing))
    values = tuple(lower + index * spacing for index in range(count + 1))
    return values if math.isclose(values[-1], upper, abs_tol=1e-9) else (*values, upper)


def target_landing_state_vector(
    *,
    request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    coarse_epoch_spacing_s: float,
    context: LandingTargetingContext,
) -> LandingTargetingSelection:
    """Run the deterministic P3→P5 selection with touchdown miss as its sole score."""
    if context.body_id != request.body_id:
        raise ValueError("landing-targeting context body_id must match the targeting request")
    target = context.recovery_area.target
    if target is None:
        raise ValueError("landing-targeting requires an explicit recovery target")

    def is_p3_admissible(candidate: StateVectorTargetingCandidate) -> bool:
        return (
            context.corridor.minimum_latitude_deg <= candidate.eip_latitude_deg
            <= context.corridor.maximum_latitude_deg
            and abs(
                (candidate.eip_longitude_deg - context.corridor.central_longitude_deg + 180.0) % 360.0
                - 180.0
            )
            <= context.corridor.longitude_half_width_deg
        )

    def evaluate_landing(candidate: StateVectorTargetingCandidate) -> LandingEvaluation | None:
        entry_population = propagate_geographic_entry(
            GeographicEntryRequest(
                body_id=request.body_id,
                cases=(GeographicEntryCase(lineage_id="landing_target", eip_state=candidate.eip_state),),
                vehicle=context.vehicle,
                environment=context.environment,
            )
        )
        descent_population = propagate_geographic_descent(
            GeographicDescentRequest(
                body_id=request.body_id,
                entry_population=entry_population,
                descent_system=context.descent_system,
                environment=context.environment,
                wind_mode=context.wind_mode,
                wind_layers=context.wind_layers,
                wind_maturity=context.wind_maturity,
                wind_source=context.wind_source,
                wind_limitations=context.wind_limitations,
                terrain=context.terrain,
                recovery_area=context.recovery_area,
            )
        )
        sample = descent_population.samples[0]
        if (
            sample.touchdown_latitude_deg is None
            or sample.touchdown_longitude_deg is None
            or sample.touchdown_inside_exclusion is None
        ):
            return None
        return LandingEvaluation(
            touchdown_latitude_deg=sample.touchdown_latitude_deg,
            touchdown_longitude_deg=sample.touchdown_longitude_deg,
            touchdown_target_miss_m=_great_circle_distance_m(
                sample.touchdown_latitude_deg,
                sample.touchdown_longitude_deg,
                target.latitude_deg,
                target.longitude_deg,
            ),
            touchdown_inside_permitted_area=sample.outcome == "touchdown_inside_permitted_area",
            touchdown_exclusion_violated=sample.touchdown_inside_exclusion,
        )

    return select_landing_targeted_candidate(
        request=request,
        burn_execution=burn_execution,
        coarse_epoch_spacing_s=coarse_epoch_spacing_s,
        is_p3_admissible=is_p3_admissible,
        evaluate_landing=evaluate_landing,
    )


def target_state_vector(
    *, request: StateVectorTargetingRequest, burn_execution: BurnExecutionModel
) -> StateVectorTargetingResult:
    """Select the least-miss nominal EIP from declared F1 controls and time bounds."""
    attempted = 0
    candidates: list[StateVectorTargetingCandidate] = []
    evaluated: set[tuple[float, float, float]] = set()
    duration = request.controls.search_duration_s

    for delta_v_m_s in request.controls.commanded_delta_v_m_s:
        for pointing_offset_deg in request.controls.in_plane_pointing_offset_deg:
            for offset_s in _time_grid(0.0, duration, request.controls.coarse_epoch_spacing_s):
                candidate, was_evaluated = _evaluate_candidate(
                    request=request,
                    burn_execution=burn_execution,
                    initial_state=request.initial_state,
                    offset_s=offset_s,
                    commanded_delta_v_m_s=delta_v_m_s,
                    pointing_offset_deg=pointing_offset_deg,
                    stage="coarse",
                    evaluated=evaluated,
                )
                attempted += was_evaluated
                if candidate is not None:
                    candidates.append(candidate)

    seeds = sorted(candidates, key=lambda item: item.target_miss_m)[: request.controls.refinement_seed_count]
    for seed in seeds:
        seed_offset_s = (seed.burn_epoch_utc - request.initial_state.epoch_utc).total_seconds()
        lower_s = max(0.0, seed_offset_s - request.controls.coarse_epoch_spacing_s)
        upper_s = min(duration, seed_offset_s + request.controls.coarse_epoch_spacing_s)
        for offset_s in _time_grid(lower_s, upper_s, request.controls.refinement_epoch_spacing_s):
            candidate, was_evaluated = _evaluate_candidate(
                request=request,
                burn_execution=burn_execution,
                initial_state=request.initial_state,
                offset_s=offset_s,
                commanded_delta_v_m_s=seed.commanded_delta_v_m_s,
                pointing_offset_deg=seed.in_plane_pointing_offset_deg,
                stage="refined",
                evaluated=evaluated,
            )
            attempted += was_evaluated
            if candidate is not None:
                candidates.append(candidate)

    selected = min(candidates, key=lambda item: item.target_miss_m, default=None)
    sensitivities = _sensitivities(request, burn_execution, selected) if selected is not None else ()
    source_limitation = (
        "The initial state is explicitly synthetic_test data and proves software behaviour only; it is "
        "not provider or flight evidence."
        if request.state_source.kind == "synthetic_test"
        else "A provider-supplied state still requires independent targeting-model correlation before "
        "operational use."
    )
    return StateVectorTargetingResult(
        body_id=request.body_id,
        recovery_site_id=request.recovery_site_id,
        mode="bounded_open_loop_state_vector_targeting",
        model_version="oed-f1-state-vector-targeting-v1",
        state_source=request.state_source,
        target_eip=request.target_eip,
        attempted_candidate_count=attempted,
        feasible_candidate_count=len(candidates),
        selected_candidate=selected,
        sensitivities=sensitivities,
        limitations=(*_LIMITATIONS, source_limitation),
    )


def state_vector_sensitivities(
    *,
    request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    selected: StateVectorTargetingCandidate | None,
) -> tuple[StateVectorTargetingSensitivity, ...]:
    """Evaluate the required fixed-control state sensitivities for a selection."""
    return _sensitivities(request, burn_execution, selected) if selected is not None else ()


def prepare_control_allocation(
    *,
    request: ControlAllocationRequest,
    burn_execution: BurnExecutionModel,
    targeting_result: StateVectorTargetingResult | None = None,
) -> ControlAllocationPreparation | None:
    """Derive a five-term, source-separated F1-R ledger without a landing claim.

    The caller owns P4/P5 propagation and attaches its deterministic result before
    exposing the allocation.  An unproven insertion/state relation deliberately
    returns ``None``: two separately summed terms would be misleading.
    """
    if request.covariance_partition.mode != "independent_declared":
        return None
    targeting = targeting_result or target_state_vector(
        request=request.targeting_request, burn_execution=burn_execution
    )


    selected = targeting.selected_candidate
    if selected is None or request.navigation_covariance is None or request.navigation_source is None:
        return None
    execution_cases = {
        case.case_id: case
        for case in burn_execution.execution_cases
        if case.case_id in request.execution_case_ids
    }
    if set(request.execution_case_ids) != set(execution_cases):
        unknown = sorted(set(request.execution_case_ids) - set(execution_cases))
        raise ValueError(f"F1-R execution cases are absent from burn_execution: {unknown}")
    nominal_post_burn = _selected_post_burn_state(
        request=request.targeting_request,
        burn_execution=burn_execution,
        selected=selected,
        execution_case=next(case for case in burn_execution.execution_cases if case.case_id == "nominal"),
    )
    execution_delta_v = max(
        _state_velocity_difference_m_s(
            nominal_post_burn,
            _selected_post_burn_state(
                request=request.targeting_request,
                burn_execution=burn_execution,
                selected=selected,
                execution_case=case,
            ),
        )
        for case in execution_cases.values()
    )
    source_maturity: Literal["synthetic_test", "declared_screening", "sourced"] = (
        "synthetic_test" if request.targeting_request.state_source.kind == "synthetic_test" else "sourced"
    )
    insertion_delta_v = _cartesian_covariance_control_support_m_s(
        request.targeting_request.injection_covariance.matrix,
        request.targeting_request.initial_state,
        request.confidence_sigma,
    )
    state_delta_v = _cartesian_covariance_control_support_m_s(
        request.navigation_covariance.matrix,
        request.targeting_request.initial_state,
        request.confidence_sigma,
    )
    terms = (
        ControlAllocationTerm(
            term="nominal",
            delta_v_m_s=selected.delivered_delta_v_m_s,
            method="selected constrained finite-burn command",
            source=request.targeting_request.state_source.source,
            maturity=source_maturity,
        ),
        ControlAllocationTerm(
            term="insertion",
            delta_v_m_s=insertion_delta_v,
            method="full 6x6 Cartesian covariance linear-support mapping",
            source=request.targeting_request.state_source.source,
            maturity=source_maturity,
        ),
        ControlAllocationTerm(
            term="execution",
            delta_v_m_s=execution_delta_v,
            method="worst declared finite-burn execution-case state difference",
            source="; ".join(case.source for case in execution_cases.values()),
            maturity="declared_screening",
        ),
        ControlAllocationTerm(
            term="state",
            delta_v_m_s=state_delta_v,
            method="full 6x6 Cartesian navigation covariance linear-support mapping",
            source=request.navigation_source.source,
            maturity=source_maturity,
        ),
        ControlAllocationTerm(
            term="reserve",
            delta_v_m_s=burn_execution.programme_contingency.delta_v_m_s,
            method="declared programme contingency, excluded from physical propagation",
            source=burn_execution.programme_contingency.rationale,
            maturity="declared_screening",
        ),
    )
    required = sum(term.delta_v_m_s for term in terms)
    usable = _usable_delta_v_m_s(burn_execution)
    return ControlAllocationPreparation(
        selected_candidate=selected,
        terms=terms,
        required_capability_delta_v_m_s=required,
        usable_capability_delta_v_m_s=usable,
        capability_margin_delta_v_m_s=usable - required,
        limitations=(
            "F1-R is a deterministic, source-labelled screening allocation; it is not an F2 "
            "containment probability.",
            "Insertion and navigation terms use a full-covariance linear support mapping at the "
            "declared confidence multiplier; nonlinear re-targeting is not represented.",
            "The programme reserve is an arithmetic contingency only and is excluded from every "
            "propagated P3/P4/P5 case.",
        ),
    )


def control_allocation_verification_inputs(
    *, request: ControlAllocationRequest, burn_execution: BurnExecutionModel, selected: StateVectorTargetingCandidate
) -> tuple[ControlAllocationVerificationInput, ...]:
    """Build deterministic P3 cases without treating them as a probability sample."""
    if request.covariance_partition.mode != "independent_declared" or request.navigation_covariance is None:
        return ()
    inputs = [
        ControlAllocationVerificationInput(
            case_id="nominal", source_group="nominal", eip_state=selected.eip_state
        )
    ]
    for case_id in request.execution_case_ids:
        execution_case = next(
            (case for case in burn_execution.execution_cases if case.case_id == case_id), None
        )
        if execution_case is None:
            raise ValueError(f"F1-R execution case {case_id!r} is absent from burn_execution")
        post_burn = _selected_post_burn_state(
            request=request.targeting_request,
            burn_execution=burn_execution,
            selected=selected,
            execution_case=execution_case,
        )
        eip_state = propagate_to_descending_entry_interface(
            post_burn, request.targeting_request.entry_interface.altitude_m
        )
        if eip_state is not None:
            inputs.append(
                ControlAllocationVerificationInput(
                    case_id=f"execution:{case_id}", source_group="execution", eip_state=eip_state
                )
            )
    for source_group, covariance in (
        ("insertion", request.targeting_request.injection_covariance),
        ("state", request.navigation_covariance),
    ):
        for sign, label in ((-1.0, "negative_support"), (1.0, "positive_support")):
            perturbed = _covariance_support_state(
                request.targeting_request.initial_state,
                covariance.matrix,
                request.confidence_sigma * sign,
            )
            candidate, _ = _evaluate_candidate(
                request=request.targeting_request,
                burn_execution=burn_execution,
                initial_state=perturbed,
                offset_s=(selected.burn_epoch_utc - request.targeting_request.initial_state.epoch_utc).total_seconds(),
                commanded_delta_v_m_s=selected.commanded_delta_v_m_s,
                pointing_offset_deg=selected.in_plane_pointing_offset_deg,
                stage="refined",
                evaluated=None,
            )
            if candidate is not None:
                inputs.append(
                    ControlAllocationVerificationInput(
                        case_id=f"{source_group}:{label}",
                        source_group=source_group,
                        eip_state=candidate.eip_state,
                    )
                )
    return tuple(inputs)


def _evaluate_candidate(
    *,
    request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    initial_state: CartesianState,
    offset_s: float,
    commanded_delta_v_m_s: float,
    pointing_offset_deg: float,
    stage: Literal["coarse", "refined"],
    evaluated: set[tuple[float, float, float]] | None,
) -> tuple[StateVectorTargetingCandidate | None, int]:
    key = (round(offset_s, 9), commanded_delta_v_m_s, pointing_offset_deg)
    if evaluated is not None and key in evaluated:
        return None, 0
    if evaluated is not None:
        evaluated.add(key)
    burn_epoch = initial_state.epoch_utc + timedelta(seconds=offset_s)
    try:
        pre_burn = propagate_cartesian_two_body(initial_state, burn_epoch)
        nominal_case = next(
            case for case in burn_execution.execution_cases if case.case_id == "nominal"
        ).model_copy(update={"pointing_offset_deg": pointing_offset_deg})
        allocation = burn_execution.physical_allocation.model_copy(
            update={
                "commanded_delta_v_m_s": commanded_delta_v_m_s,
                "delta_v_error_cases_m_s": (0.0,),
                "burn_duration_fraction_cases": (1.0,),
            }
        )
        burn_model = burn_execution.model_copy(
            update={"physical_allocation": allocation, "execution_cases": (nominal_case,)}
        )
        burn = execute_finite_retrograde_burn(pre_burn, burn_model, execution_case=nominal_case)
        eip_state = propagate_to_descending_entry_interface(burn.post_burn_state, request.entry_interface.altitude_m)
    except ValueError:
        return None, 1
    if eip_state is None:
        return None, 1
    latitude_deg, longitude_deg = earth_fixed_latitude_longitude(eip_state)
    return (
        StateVectorTargetingCandidate(
            burn_epoch_utc=burn_epoch,
            commanded_delta_v_m_s=commanded_delta_v_m_s,
            in_plane_pointing_offset_deg=pointing_offset_deg,
            burn_direction_rtn_unit_vector=(
                math.sin(math.radians(pointing_offset_deg)),
                -math.cos(math.radians(pointing_offset_deg)),
                0.0,
            ),
            burn_duration_s=burn.burn_duration_s,
            delivered_delta_v_m_s=burn.delivered_delta_v_m_s,
            eip_state=eip_state,
            eip_latitude_deg=latitude_deg,
            eip_longitude_deg=longitude_deg,
            target_miss_m=_great_circle_distance_m(
                latitude_deg,
                longitude_deg,
                request.target_eip.latitude_deg,
                request.target_eip.longitude_deg,
            ),
            search_stage=stage,
        ),
        1,
    )


def _sensitivities(
    request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    selected: StateVectorTargetingCandidate,
) -> tuple[StateVectorTargetingSensitivity, ...]:
    """Evaluate fixed-control ±1σ state effects without re-optimising the burn."""
    offset_s = (selected.burn_epoch_utc - request.initial_state.epoch_utc).total_seconds()
    sensitivities: list[StateVectorTargetingSensitivity] = []
    components: tuple[Literal["x", "y", "z", "vx", "vy", "vz"], ...] = (
        "x",
        "y",
        "z",
        "vx",
        "vy",
        "vz",
    )
    for index, component in enumerate(components):
        sigma = math.sqrt(request.injection_covariance.matrix[index][index])
        negative = _fixed_control_miss(
            request=request,
            burn_execution=burn_execution,
            initial_state=_perturb_state(request.initial_state, index, -sigma),
            offset_s=offset_s,
            selected=selected,
        )
        positive = _fixed_control_miss(
            request=request,
            burn_execution=burn_execution,
            initial_state=_perturb_state(request.initial_state, index, sigma),
            offset_s=offset_s,
            selected=selected,
        )
        sensitivities.append(
            StateVectorTargetingSensitivity(
                component=component,
                standard_deviation=sigma,
                unit="m" if index < 3 else "m/s",
                negative_one_sigma_target_miss_m=negative,
                positive_one_sigma_target_miss_m=positive,
            )
        )
    return tuple(sensitivities)


def _fixed_control_miss(
    *,
    request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    initial_state: CartesianState,
    offset_s: float,
    selected: StateVectorTargetingCandidate,
) -> float | None:
    candidate, _ = _evaluate_candidate(
        request=request,
        burn_execution=burn_execution,
        initial_state=initial_state,
        offset_s=offset_s,
        commanded_delta_v_m_s=selected.commanded_delta_v_m_s,
        pointing_offset_deg=selected.in_plane_pointing_offset_deg,
        stage="refined",
        evaluated=None,
    )
    return candidate.target_miss_m if candidate is not None else None


def _selected_post_burn_state(
    *,
    request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    selected: StateVectorTargetingCandidate,
    execution_case: BurnExecutionCase,
) -> CartesianState:
    """Re-execute one selected control with a declared physical error case."""
    pre_burn = propagate_cartesian_two_body(request.initial_state, selected.burn_epoch_utc)
    allocation = burn_execution.physical_allocation.model_copy(
        update={
            "commanded_delta_v_m_s": selected.commanded_delta_v_m_s,
            "delta_v_error_cases_m_s": (0.0,),
            "burn_duration_fraction_cases": (1.0,),
        }
    )
    selected_case = execution_case.model_copy(
        update={"pointing_offset_deg": selected.in_plane_pointing_offset_deg + execution_case.pointing_offset_deg}
    )
    burn_model = burn_execution.model_copy(
        update={"physical_allocation": allocation, "execution_cases": (selected_case,)}
    )
    burn = execute_finite_retrograde_burn(pre_burn, burn_model, execution_case=selected_case)
    return burn.post_burn_state


def _state_velocity_difference_m_s(left: CartesianState, right: CartesianState) -> float:
    return math.dist(left.velocity_m_s, right.velocity_m_s)


def _cartesian_covariance_control_support_m_s(
    matrix: tuple[tuple[float, ...], ...], state: CartesianState, confidence_sigma: float
) -> float:
    """Map a full Cartesian covariance to a conservative local Δv-equivalent support.

    Position uncertainty is mapped at the local orbital rate |v|/|r|, and velocity
    uncertainty remains in velocity coordinates.  The quadratic form deliberately
    retains every position/velocity cross term in the declared 6 × 6 matrix.
    """
    orbital_rate = math.dist(state.velocity_m_s, (0.0, 0.0, 0.0)) / math.dist(
        state.position_m, (0.0, 0.0, 0.0)
    )
    weights = (orbital_rate, orbital_rate, orbital_rate, 1.0, 1.0, 1.0)
    variance = sum(
        weights[row] * matrix[row][column] * weights[column]
        for row in range(6)
        for column in range(6)
    )
    return confidence_sigma * math.sqrt(max(variance, 0.0))


def _covariance_support_state(
    state: CartesianState,
    matrix: tuple[tuple[float, ...], ...],
    scale: float,
) -> CartesianState:
    """Return the correlated support-direction state for the stated local metric."""
    orbital_rate = math.dist(state.velocity_m_s, (0.0, 0.0, 0.0)) / math.dist(
        state.position_m, (0.0, 0.0, 0.0)
    )
    weights = (orbital_rate, orbital_rate, orbital_rate, 1.0, 1.0, 1.0)
    variance = sum(
        weights[row] * matrix[row][column] * weights[column]
        for row in range(6)
        for column in range(6)
    )
    if variance <= 0.0:
        return state
    direction = tuple(
        sum(matrix[row][column] * weights[column] for column in range(6)) / math.sqrt(variance)
        for row in range(6)
    )
    return CartesianState(
        epoch_utc=state.epoch_utc,
        reference_frame=state.reference_frame,
        position_m=tuple(state.position_m[index] + scale * direction[index] for index in range(3)),
        velocity_m_s=tuple(state.velocity_m_s[index] + scale * direction[index + 3] for index in range(3)),
    )


def _usable_delta_v_m_s(burn_execution: BurnExecutionModel) -> float:
    return burn_execution.specific_impulse_s * _STANDARD_GRAVITY_M_S2 * math.log(
        burn_execution.initial_mass_kg / burn_execution.dry_mass_kg
    )


def _perturb_state(state: CartesianState, index: int, delta: float) -> CartesianState:
    if index < 3:
        position = list(state.position_m)
        position[index] += delta
        return state.model_copy(update={"position_m": tuple(position)})
    velocity = list(state.velocity_m_s)
    velocity[index - 3] += delta
    return state.model_copy(update={"velocity_m_s": tuple(velocity)})


def _time_grid(start_s: float, end_s: float, spacing_s: float) -> tuple[float, ...]:
    """Return an inclusive bounded time grid without floating-point endpoint loss."""
    count = int(math.floor((end_s - start_s) / spacing_s))
    values = tuple(start_s + index * spacing_s for index in range(count + 1))
    return values if math.isclose(values[-1], end_s, abs_tol=1e-9) else (*values, end_s)


def _great_circle_distance_m(
    from_latitude_deg: float,
    from_longitude_deg: float,
    to_latitude_deg: float,
    to_longitude_deg: float,
) -> float:
    latitude_delta = math.radians(to_latitude_deg - from_latitude_deg)
    longitude_delta = math.radians(to_longitude_deg - from_longitude_deg)
    from_latitude = math.radians(from_latitude_deg)
    to_latitude = math.radians(to_latitude_deg)
    haversine = (
        math.sin(latitude_delta / 2.0) ** 2
        + math.cos(from_latitude) * math.cos(to_latitude) * math.sin(longitude_delta / 2.0) ** 2
    )
    return 2.0 * _EARTH_SEMI_MAJOR_AXIS_M * math.atan2(math.sqrt(haversine), math.sqrt(1.0 - haversine))


__all__ = [
    "ControlAllocationPreparation",
    "ControlAllocationVerificationInput",
    "LandingEvaluation",
    "LandingTargetingContext",
    "LandingTargetingSelection",
    "control_allocation_verification_inputs",
    "prepare_control_allocation",
    "select_landing_targeted_candidate",
    "state_vector_sensitivities",
    "target_landing_state_vector",
    "target_state_vector",
]
