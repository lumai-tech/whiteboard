"""P6 correlated sampling, convergence and footprint-attribution tests."""

from __future__ import annotations

import math
import random
from types import SimpleNamespace

import pytest

from analyses.astrodynamics.oed_dispersion import (
    _cholesky,
    _convergence_met,
    _descent_terminal,
    _draw_perturbations,
    _error_budget,
    _parachute_failure_sample,
    _select_parents,
    _wilson_interval,
)
from schema.oed import CorrelatedSamplingPlan, CoupledDispersionSample


def _plan() -> CorrelatedSamplingPlan:
    return CorrelatedSamplingPlan(
        seed=8,
        sample_count=32,
        standard_deviations=(0.01, 0.02, 0.03, 0.05, 1.0, 1.0),
        correlation_matrix=(
            (1.0, 0.2, 0.0, 0.0, 0.0, 0.0),
            (0.2, 1.0, 0.0, 0.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.25, 0.0, 0.0),
            (0.0, 0.0, 0.25, 1.0, 0.15, 0.15),
            (0.0, 0.0, 0.0, 0.15, 1.0, 0.3),
            (0.0, 0.0, 0.0, 0.15, 0.3, 1.0),
        ),
        source="P6 test plan.",
    )


def test_cholesky_reconstructs_declared_correlation_and_rejects_non_positive_definite_input() -> None:
    plan = _plan()
    lower = _cholesky(plan.correlation_matrix)
    reconstructed = tuple(
        tuple(
            sum(lower[row][index] * lower[column][index] for index in range(min(row, column) + 1))
            for column in range(6)
        )
        for row in range(6)
    )
    for actual_row, expected_row in zip(reconstructed, plan.correlation_matrix, strict=True):
        assert actual_row == pytest.approx(expected_row)
    with pytest.raises(ValueError, match="positive definite"):
        _cholesky(((1.0, 1.0), (1.0, 1.0)))


def test_wilson_interval_keeps_the_declared_unconditional_denominator() -> None:
    interval = _wilson_interval(successes=0, denominator=128, confidence_level=0.95)
    assert interval.denominator == 128
    assert interval.successes == 0
    assert interval.lower == 0.0
    assert interval.upper == pytest.approx(0.02914, abs=1e-4)


def test_footprint_error_budget_uses_observed_output_covariance_not_cross_unit_sigma_weights() -> None:
    samples = [
        CoupledDispersionSample(
            sample_id=f"p6-{index}",
            parent_lineage_id="reachable-parent",
            terminal_outcome="recovery_geometry_open",
            standard_normal_draws=(0.0,) * 6,
            correlated_perturbations=(float(index), 0.0, 0.0, 0.0, 0.0, 0.0),
            footprint_offset_north_m=float(index) * 100.0,
            footprint_offset_east_m=0.0,
        )
        for index in range(4)
    ]
    budget = _error_budget(samples, _plan())
    assert budget[0].variance_fraction == pytest.approx(1.0)
    assert all(item.variance_fraction == 0.0 for item in budget[1:])
    assert sum(item.variance_fraction for item in budget) == pytest.approx(1.0)
    assert "within-parent centring" in budget[0].correlation_basis


def test_footprint_error_budget_separates_parent_selection_and_discloses_residual() -> None:
    samples = [
        CoupledDispersionSample(
            sample_id=f"p6-{index}",
            parent_lineage_id="a" if index < 2 else "b",
            terminal_outcome="recovery_geometry_open",
            standard_normal_draws=(0.0,) * 6,
            correlated_perturbations=(0.0,) * 6,
            footprint_offset_north_m=(0.0, 2.0, 10.0, 12.0)[index],
            footprint_offset_east_m=0.0,
        )
        for index in range(4)
    ]
    by_group = {item.group: item for item in _error_budget(samples, _plan())}
    assert by_group["Parent/opportunity selection"].variance_fraction == pytest.approx(100.0 / 104.0)
    assert by_group["Residual and interactions"].variance_fraction == pytest.approx(4.0 / 104.0)
    assert sum(item.variance_fraction for item in by_group.values()) == pytest.approx(1.0)


def test_terminal_class_mapping_preserves_explicit_p5_open_geometry_state() -> None:
    assert _descent_terminal("recovery_geometry_open") == "recovery_geometry_open"
    assert _descent_terminal("deployment_envelope_missed") == "parachute_deployment_inhibited"
    assert math.isfinite(_plan().convergence_half_width)


def test_sampler_draws_are_seed_deterministic_and_reproduce_declared_correlation() -> None:
    plan = _plan().model_copy(update={"sample_count": 2_048})
    lower = _cholesky(plan.correlation_matrix)
    first = random.Random(plan.seed)
    second = random.Random(plan.seed)
    first_draws = [_draw_perturbations(first, lower, plan)[1] for _ in range(plan.sample_count)]
    second_draws = [_draw_perturbations(second, lower, plan)[1] for _ in range(plan.sample_count)]
    assert first_draws == second_draws
    alternate = random.Random(plan.seed + 1)
    assert first_draws != [_draw_perturbations(alternate, lower, plan)[1] for _ in range(plan.sample_count)]
    injection = [draw[0] for draw in first_draws]
    burn = [draw[1] for draw in first_draws]
    correlation = _correlation(injection, burn)
    assert correlation == pytest.approx(0.2, abs=0.06)


def test_parent_filter_is_explicit_and_empty_population_is_rejected() -> None:
    plan = _plan()
    population = SimpleNamespace(
        opportunities=(SimpleNamespace(status="reachable"), SimpleNamespace(status="burn_infeasible"))
    )
    assert _select_parents(population, plan) == (population.opportunities[0],)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="no reachable P3 opportunities"):
        _select_parents(SimpleNamespace(opportunities=(SimpleNamespace(status="burn_infeasible"),)), plan)  # type: ignore[arg-type]


def test_interval_precision_criterion_can_fail_and_parachute_failure_retains_eip() -> None:
    plan = _plan()
    assert not _convergence_met(_wilson_interval(successes=16, denominator=32, confidence_level=0.95), plan)
    sample = _parachute_failure_sample("p6-00000", "parent", (0.0,) * 6, (0.0,) * 6, -31.2, 132.4)
    assert sample.terminal_outcome == "parachute_failure"
    assert (sample.eip_latitude_deg, sample.eip_longitude_deg) == (-31.2, 132.4)


def _correlation(left: list[float], right: list[float]) -> float:
    left_mean = sum(left) / len(left)
    right_mean = sum(right) / len(right)
    covariance = sum((x - left_mean) * (y - right_mean) for x, y in zip(left, right, strict=True))
    left_variance = sum((value - left_mean) ** 2 for value in left)
    right_variance = sum((value - right_mean) ** 2 for value in right)
    return covariance / math.sqrt(left_variance * right_variance)
