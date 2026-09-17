"""Pure P6 correlated orbit--entry--descent architecture-screening sampler."""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections import Counter

from analyses.astrodynamics.oed_burn import screen_finite_burn_opportunity
from analyses.astrodynamics.oed_descent import propagate_geographic_descent
from analyses.astrodynamics.oed_entry import propagate_geographic_entry
from schema.oed import (
    CorrelatedSamplingPlan,
    CoupledDispersionPopulation,
    CoupledDispersionSample,
    ErrorBudgetContribution,
    FiniteBurnAccessMap,
    FiniteBurnOpportunity,
    FiniteBurnScreeningRequest,
    GeographicDescentPopulation,
    GeographicDescentRequest,
    GeographicDescentSample,
    GeographicEntryCase,
    GeographicEntryRequest,
    ProportionInterval,
)

_LIMITATIONS = (
    "Architecture-envelope correlated screening only; declared distributions are not "
    "flight-calibrated probability inputs.",
    "Each P6 draw re-executes its selected injection, finite burn, EIP, entry and "
    "descent chain with one retained sample identity.",
    "Containment confidence is unavailable while the recovery-area package is OPEN; "
    "no geographic fallback or surrogate polygon is used.",
)
_Z_95 = 1.959963984540054


def propagate_coupled_dispersion(
    *,
    burn_request: FiniteBurnScreeningRequest,
    burn_population: FiniteBurnAccessMap,
    entry_template: GeographicEntryRequest,
    descent_template: GeographicDescentRequest,
    baseline_descent: GeographicDescentPopulation,
    sampling_plan: CorrelatedSamplingPlan,
) -> CoupledDispersionPopulation:
    """Re-execute correlated P6 draws through the existing P3/P4/P5 kernels.

    The P3 population supplies only the declared opportunity grid and stable parent
    lineage.  Every selected draw is then re-run, rather than borrowing a terminal
    position from an earlier record.  This keeps the only sampling implementation
    in the pure analysis layer and makes the handler a wiring concern.
    """
    if burn_population.body_id != entry_template.body_id or burn_population.body_id != descent_template.body_id:
        raise ValueError("P6 burn, entry and descent inputs must belong to the same body")
    if descent_template.entry_population.body_id != entry_template.body_id:
        raise ValueError("P6 descent template must retain the entry body identity")
    cholesky = _cholesky(sampling_plan.correlation_matrix)
    parents = _select_parents(burn_population, sampling_plan)
    generator = random.Random(sampling_plan.seed)
    samples: list[CoupledDispersionSample] = []
    for sample_index in range(sampling_plan.sample_count):
        parent = parents[generator.randrange(len(parents))]
        standard_draws, perturbations = _draw_perturbations(generator, cholesky, sampling_plan)
        samples.append(
            _propagate_draw(
                sample_id=f"p6-{sample_index:05d}",
                parent=parent,
                perturbations=perturbations,
                standard_draws=standard_draws,
                burn_request=burn_request,
                entry_template=entry_template,
                descent_template=descent_template,
                baseline_descent=baseline_descent,
            )
        )
    outcome_counts = dict(sorted(Counter(sample.terminal_outcome for sample in samples).items()))
    opportunity_count = sum(sample.terminal_outcome not in _UPSTREAM_FAILURES for sample in samples)
    batch_rates = tuple(
        sum(
            sample.terminal_outcome not in _UPSTREAM_FAILURES
            for sample in samples[start : start + sampling_plan.convergence_batch_size]
        )
        / sampling_plan.convergence_batch_size
        for start in range(0, sampling_plan.sample_count, sampling_plan.convergence_batch_size)
    )
    opportunity_interval = _wilson_interval(
        successes=opportunity_count,
        denominator=len(samples),
        confidence_level=sampling_plan.confidence_level,
    )
    containment_open = descent_template.recovery_area.status == "open"
    landed = any(sample.terminal_outcome.startswith("landed_") for sample in samples)
    containment_interval = None
    if not containment_open and landed:
        containment_interval = _wilson_interval(
            successes=sum(sample.terminal_outcome == "landed_permitted_polygon" for sample in samples),
            denominator=len(samples),
            confidence_level=sampling_plan.confidence_level,
        )
    payload = [sample.model_dump(mode="json") for sample in samples]
    sample_sha = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return CoupledDispersionPopulation(
        body_id=burn_population.body_id,
        model_version="oed-p6-coupled-dispersion-v1",
        sampling_plan=sampling_plan,
        samples=tuple(samples),
        attempted_sample_count=len(samples),
        parent_population_count=len(parents),
        opportunity_count=opportunity_count,
        terminal_outcome_counts=outcome_counts,
        opportunity_estimator_basis="conditional_on_reachable_parent",
        opportunity_interval=opportunity_interval,
        containment_interval=containment_interval,
        containment_status=(
            "blocked_recovery_geometry_open"
            if containment_open
            else "available"
            if landed
            else "unavailable_no_landings"
        ),
        convergence_met=_convergence_met(opportunity_interval, sampling_plan),
        convergence_batches=batch_rates,
        error_budget=_error_budget(samples, sampling_plan),
        detailed_sample_sha256=sample_sha,
        limitations=tuple(dict.fromkeys((*_LIMITATIONS, *sampling_plan.limitations))),
    )


_UPSTREAM_FAILURES = frozenset(
    {"no_orbital_access", "no_deorbit_opportunity", "burn_infeasible", "burn_terminated_early", "solver_failure"}
)


def _select_parents(
    burn_population: FiniteBurnAccessMap, sampling_plan: CorrelatedSamplingPlan
) -> tuple[FiniteBurnOpportunity, ...]:
    """Return the explicitly declared conditional P6 parent population."""
    parents = tuple(item for item in burn_population.opportunities if item.status == sampling_plan.parent_population)
    if not parents:
        raise ValueError("P6 declared parent population has no reachable P3 opportunities")
    return parents


def _draw_perturbations(
    generator: random.Random,
    cholesky: tuple[tuple[float, ...], ...],
    sampling_plan: CorrelatedSamplingPlan,
) -> tuple[tuple[float, float, float, float, float, float], tuple[float, float, float, float, float, float]]:
    """Draw one declared correlated perturbation vector from the P6 sampler."""
    standard_draws = tuple(generator.gauss(0.0, 1.0) for _ in sampling_plan.variable_order)
    correlated_draws = _correlate(standard_draws, cholesky)
    perturbations = tuple(
        draw * deviation for draw, deviation in zip(correlated_draws, sampling_plan.standard_deviations, strict=True)
    )
    return standard_draws, perturbations  # type: ignore[return-value]


def _convergence_met(interval: ProportionInterval, sampling_plan: CorrelatedSamplingPlan) -> bool:
    """Apply the declared interval-precision criterion without cumulative batches."""
    return (interval.upper - interval.lower) / 2.0 <= sampling_plan.convergence_half_width


def _propagate_draw(
    *,
    sample_id: str,
    parent: FiniteBurnOpportunity,
    perturbations: tuple[float, float, float, float, float, float],
    standard_draws: tuple[float, float, float, float, float, float],
    burn_request: FiniteBurnScreeningRequest,
    entry_template: GeographicEntryRequest,
    descent_template: GeographicDescentRequest,
    baseline_descent: GeographicDescentPopulation,
) -> CoupledDispersionSample:
    parent_lineage_id = parent.lineage_id
    injection_case_id = parent.injection_case_id
    base_execution_case_id = parent.execution_case_id
    injection_case = next(case for case in burn_request.injection_envelope.cases if case.case_id == injection_case_id)
    execution_case = next(
        case for case in burn_request.burn_execution.execution_cases if case.case_id == base_execution_case_id
    )
    raan_offset, pointing_offset, density_log_scale, cda_fraction, wind_north, wind_east = perturbations
    perturbed_orbit = injection_case.insertion_orbit.model_copy(
        update={"raan_deg": injection_case.insertion_orbit.raan_deg + raan_offset}
    )
    perturbed_case = injection_case.model_copy(update={"insertion_orbit": perturbed_orbit})
    perturbed_execution = execution_case.model_copy(
        update={"pointing_offset_deg": execution_case.pointing_offset_deg + pointing_offset}
    )
    draw_request = burn_request.model_copy(
        update={"injection_envelope": burn_request.injection_envelope.model_copy(update={"cases": (perturbed_case,)})}
    )
    burn = screen_finite_burn_opportunity(
        request=draw_request,
        injection_case_id=perturbed_case.case_id,
        execution_case=perturbed_execution,
        delta_v_error_m_s=parent.delta_v_error_m_s,
        burn_duration_fraction=parent.burn_duration_fraction,
        candidate_index=parent.candidate_index,
    )
    if burn.status != "reachable" or burn.eip_state is None:
        return _sample(sample_id, parent_lineage_id, _burn_terminal(burn.status), standard_draws, perturbations)
    entry_request = entry_template.model_copy(
        update={
            "cases": (GeographicEntryCase(lineage_id=parent_lineage_id, eip_state=burn.eip_state),),
            "environment": entry_template.environment.model_copy(
                update={"density_scale": entry_template.environment.density_scale * math.exp(density_log_scale)}
            ),
        }
    )
    entry_population = propagate_geographic_entry(entry_request)
    entry = entry_population.samples[0]
    if entry.outcome != "surface_intercept":
        return _sample(
            sample_id,
            parent_lineage_id,
            entry.outcome,
            standard_draws,
            perturbations,
            eip_latitude_deg=burn.eip_latitude_deg,
            eip_longitude_deg=burn.eip_longitude_deg,
        )
    wind_layers = tuple(
        layer.model_copy(update={"north_m_s": layer.north_m_s + wind_north, "east_m_s": layer.east_m_s + wind_east})
        for layer in descent_template.wind_layers
    )
    cda_multiplier = 1.0 + cda_fraction
    if cda_multiplier <= 0.0:
        return _parachute_failure_sample(
            sample_id, parent_lineage_id, standard_draws, perturbations, burn.eip_latitude_deg, burn.eip_longitude_deg
        )
    descent_request = descent_template.model_copy(
        update={
            "entry_population": entry_population,
            "descent_system": descent_template.descent_system.model_copy(
                update={"canopy_cda_m2": descent_template.descent_system.canopy_cda_m2 * cda_multiplier}
            ),
            "wind_mode": "layered",
            "wind_layers": wind_layers,
        }
    )
    descent = propagate_geographic_descent(descent_request).samples[0]
    return _sample(
        sample_id,
        parent_lineage_id,
        _descent_terminal(descent.outcome),
        standard_draws,
        perturbations,
        eip_latitude_deg=burn.eip_latitude_deg,
        eip_longitude_deg=burn.eip_longitude_deg,
        touchdown_latitude_deg=descent.touchdown_latitude_deg,
        touchdown_longitude_deg=descent.touchdown_longitude_deg,
        touchdown_speed_m_s=descent.touchdown_speed_m_s,
        **_footprint_offset(parent_lineage_id, descent, baseline_descent),
    )


def _sample(
    sample_id: str,
    parent_lineage_id: str,
    terminal_outcome: str,
    standard_draws: tuple[float, float, float, float, float, float],
    perturbations: tuple[float, float, float, float, float, float],
    **kwargs: float | None,
) -> CoupledDispersionSample:
    return CoupledDispersionSample(
        sample_id=sample_id,
        parent_lineage_id=parent_lineage_id,
        terminal_outcome=terminal_outcome,
        standard_normal_draws=standard_draws,
        correlated_perturbations=perturbations,
        **kwargs,
    )


def _parachute_failure_sample(
    sample_id: str,
    parent_lineage_id: str,
    standard_draws: tuple[float, float, float, float, float, float],
    perturbations: tuple[float, float, float, float, float, float],
    eip_latitude_deg: float | None,
    eip_longitude_deg: float | None,
) -> CoupledDispersionSample:
    """Retain known EIP provenance when an invalid perturbed canopy fails."""
    return _sample(
        sample_id,
        parent_lineage_id,
        "parachute_failure",
        standard_draws,
        perturbations,
        eip_latitude_deg=eip_latitude_deg,
        eip_longitude_deg=eip_longitude_deg,
    )


def _burn_terminal(status: str) -> str:
    return {"burn_truncated": "burn_terminated_early"}.get(status, status)


def _descent_terminal(outcome: str) -> str:
    return {
        "touchdown_inside_permitted_area": "landed_permitted_polygon",
        "touchdown_outside_permitted_area": "landed_outside_range",
        "deployment_envelope_missed": "parachute_deployment_inhibited",
        "entry_terminal_non_surface": "entry_constraint_exceeded",
        "recovery_geometry_open": "recovery_geometry_open",
    }.get(outcome, outcome)


def _cholesky(matrix: tuple[tuple[float, ...], ...]) -> tuple[tuple[float, ...], ...]:
    result: list[list[float]] = [[0.0] * len(matrix) for _ in matrix]
    for row in range(len(matrix)):
        for column in range(row + 1):
            value = matrix[row][column] - sum(result[row][index] * result[column][index] for index in range(column))
            if row == column:
                if value <= 1e-12:
                    raise ValueError("P6 correlation_matrix must be positive definite")
                result[row][column] = math.sqrt(value)
            else:
                result[row][column] = value / result[column][column]
    return tuple(tuple(row) for row in result)


def _correlate(draws: tuple[float, ...], cholesky: tuple[tuple[float, ...], ...]) -> tuple[float, ...]:
    return tuple(sum(cholesky[row][column] * draws[column] for column in range(row + 1)) for row in range(len(draws)))


def _wilson_interval(*, successes: int, denominator: int, confidence_level: float) -> ProportionInterval:
    # P6 currently supports the declared 95% review interval.  Keeping the level on
    # the record makes the assumption explicit instead of presenting a bare range.
    if not math.isclose(confidence_level, 0.95, abs_tol=1e-12):
        raise ValueError("P6 Wilson intervals currently require the declared 0.95 confidence level")
    fraction = successes / denominator
    denominator_term = 1.0 + _Z_95**2 / denominator
    centre = (fraction + _Z_95**2 / (2.0 * denominator)) / denominator_term
    spread = (
        _Z_95
        * math.sqrt(fraction * (1.0 - fraction) / denominator + _Z_95**2 / (4.0 * denominator**2))
        / denominator_term
    )
    return ProportionInterval(
        successes=successes,
        denominator=denominator,
        confidence_level=confidence_level,
        lower=max(0.0, centre - spread),
        upper=min(1.0, centre + spread),
    )


def _error_budget(
    samples: list[CoupledDispersionSample], plan: CorrelatedSamplingPlan
) -> tuple[ErrorBudgetContribution, ...]:
    """Account for pooled footprint variance with parent-centred, ordered regressors.

    Parent selection is a distinct term.  The six declared inputs are centred
    within each selected parent, then orthogonalised in the frozen variable
    order; this makes the stated correlation and ordering explicit while a
    residual row exposes all nonlinear and unmodelled variation.
    """
    groups = ("Injection", "Burn", "Atmosphere", "Deployment", "Wind north", "Wind east")
    footprint = [
        sample
        for sample in samples
        if sample.footprint_offset_north_m is not None and sample.footprint_offset_east_m is not None
    ]
    if not footprint:
        return _empty_error_budget(groups, plan)
    by_parent: dict[str, list[CoupledDispersionSample]] = {}
    for sample in footprint:
        by_parent.setdefault(sample.parent_lineage_id, []).append(sample)
    offsets = [_footprint_components(sample) for sample in footprint]
    north = [north_component for north_component, _ in offsets]
    east = [east_component for _, east_component in offsets]
    north_mean, east_mean = _mean(north), _mean(east)
    total_sum_squares = sum((value - north_mean) ** 2 for value in north) + sum(
        (value - east_mean) ** 2 for value in east
    )
    basis_text = (
        "Sequential conditional footprint variance allocation after within-parent centring; "
        "declared P6 correlation matrix; frozen variable order"
    )
    if total_sum_squares <= 0.0:
        return _empty_error_budget(groups, plan, correlation_basis=basis_text)
    parent_means = {
        parent: (
            _mean([_footprint_components(item)[0] for item in values]),
            _mean([_footprint_components(item)[1] for item in values]),
        )
        for parent, values in by_parent.items()
    }
    parent_sum_squares = sum(
        len(values) * ((parent_means[parent][0] - north_mean) ** 2 + (parent_means[parent][1] - east_mean) ** 2)
        for parent, values in by_parent.items()
    )
    centred_north = [
        value - parent_means[sample.parent_lineage_id][0] for sample, (value, _) in zip(footprint, offsets, strict=True)
    ]
    centred_east = [
        value - parent_means[sample.parent_lineage_id][1] for sample, (_, value) in zip(footprint, offsets, strict=True)
    ]
    orthogonal_predictors: list[list[float]] = []
    input_sum_squares: list[float] = []
    for index in range(6):
        candidate = [
            sample.correlated_perturbations[index]
            - _mean([item.correlated_perturbations[index] for item in by_parent[sample.parent_lineage_id]])
            for sample in footprint
        ]
        for basis in orthogonal_predictors:
            norm = _dot(basis, basis)
            if norm > 0.0:
                scale = _dot(candidate, basis) / norm
                candidate = [value - scale * base for value, base in zip(candidate, basis, strict=True)]
        norm = _dot(candidate, candidate)
        orthogonal_predictors.append(candidate)
        input_sum_squares.append(
            0.0 if norm <= 0.0 else (_dot(candidate, centred_north) ** 2 + _dot(candidate, centred_east) ** 2) / norm
        )
    named_sum_squares = sum(input_sum_squares)
    residual_sum_squares = total_sum_squares - parent_sum_squares - named_sum_squares
    rows = [
        ErrorBudgetContribution(
            group=group,
            standard_deviation=deviation,
            correlation_basis=basis_text,
            variance_fraction=sum_squares / total_sum_squares,
        )
        for group, deviation, sum_squares in zip(groups, plan.standard_deviations, input_sum_squares, strict=True)
    ]
    rows.extend(
        (
            ErrorBudgetContribution(
                group="Parent/opportunity selection",
                correlation_basis="Between-parent footprint variance in the declared reachable P3 population",
                variance_fraction=parent_sum_squares / total_sum_squares,
            ),
            ErrorBudgetContribution(
                group="Residual and interactions",
                correlation_basis=(
                    "Within-parent footprint variance not explained by the sequential declared-input allocation"
                ),
                variance_fraction=residual_sum_squares / total_sum_squares,
            ),
        )
    )
    return tuple(rows)


def _empty_error_budget(
    groups: tuple[str, ...],
    plan: CorrelatedSamplingPlan,
    *,
    correlation_basis: str = "No touchdown footprint offsets available",
) -> tuple[ErrorBudgetContribution, ...]:
    return tuple(
        [
            ErrorBudgetContribution(
                group=group, standard_deviation=deviation, correlation_basis=correlation_basis, variance_fraction=0.0
            )
            for group, deviation in zip(groups, plan.standard_deviations, strict=True)
        ]
        + [
            ErrorBudgetContribution(
                group="Parent/opportunity selection", correlation_basis=correlation_basis, variance_fraction=0.0
            ),
            ErrorBudgetContribution(
                group="Residual and interactions", correlation_basis=correlation_basis, variance_fraction=1.0
            ),
        ]
    )


def _footprint_offset(
    parent_lineage_id: str, descent: GeographicDescentSample, baseline_descent: GeographicDescentPopulation
) -> dict[str, float]:
    baseline = next((sample for sample in baseline_descent.samples if sample.lineage_id == parent_lineage_id), None)
    if baseline is None:
        raise ValueError(f"P6 selected parent {parent_lineage_id} has no matching baseline P5 descent sample")
    latitude = descent.touchdown_latitude_deg
    longitude = descent.touchdown_longitude_deg
    if (
        latitude is None
        or longitude is None
        or baseline.touchdown_latitude_deg is None
        or baseline.touchdown_longitude_deg is None
    ):
        return {}
    north = (latitude - baseline.touchdown_latitude_deg) * 111_320.0
    east = (
        (longitude - baseline.touchdown_longitude_deg)
        * 111_320.0
        * math.cos(math.radians(baseline.touchdown_latitude_deg))
    )
    return {"footprint_offset_north_m": north, "footprint_offset_east_m": east}


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _footprint_components(sample: CoupledDispersionSample) -> tuple[float, float]:
    north, east = sample.footprint_offset_north_m, sample.footprint_offset_east_m
    if north is None or east is None:
        raise ValueError("P6 error-budget samples must retain both footprint offsets")
    return north, east


def _dot(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))
