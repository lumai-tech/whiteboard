from __future__ import annotations

import pytest

from tests.tps_validation_helpers import (
    integrated_heat_load_j_cm2,
    load_case_fixture,
    peak_time_s,
    run_constant_property_case,
)


@pytest.mark.benchmark
@pytest.mark.parametrize(
    ("fixture_name",),
    [
        ("pathfinder_case.yaml",),
        ("stardust_case.yaml",),
    ],
)
def test_published_case_digitized_profiles_match_reference_metrics(
    fixture_name: str,
) -> None:
    """Fixture-integrity guard for digitized Dec/Braun heat-rate profiles."""
    case = load_case_fixture(fixture_name)
    load_j_cm2 = integrated_heat_load_j_cm2(case)
    peak_rate_w_cm2 = max(case.heat_rate_w_cm2)
    peak_t = peak_time_s(case)

    tol = case.digitization_uncertainty_fraction
    assert peak_rate_w_cm2 == pytest.approx(case.reference.peak_heat_rate_w_cm2, rel=tol)
    assert load_j_cm2 == pytest.approx(case.reference.total_heat_load_j_cm2, rel=tol)
    assert peak_t == pytest.approx(case.reference.peak_heat_time_s, abs=8.0)


@pytest.mark.benchmark
@pytest.mark.parametrize(
    ("fixture_name",),
    [
        ("pathfinder_case.yaml",),
        ("stardust_case.yaml",),
    ],
)
def test_published_case_insulation_solver_converges_before_parity_checks(
    fixture_name: str,
) -> None:
    case = load_case_fixture(fixture_name)
    response = run_constant_property_case(case)

    assert response.convergence.converged is True
    assert response.response.surface_balance_converged is True


@pytest.mark.benchmark
@pytest.mark.parametrize(
    ("fixture_name",),
    [
        ("pathfinder_case.yaml",),
        ("stardust_case.yaml",),
    ],
)
def test_published_case_surface_temperature_scale_matches_reference(
    fixture_name: str,
) -> None:
    case = load_case_fixture(fixture_name)
    response = run_constant_property_case(case)

    assert response.response.surface_balance_converged is True
    ref_surface_c = case.reference.approximate_peak_surface_temp_c
    assert ref_surface_c is not None
    assert (response.response.peak_surface_temperature_k - 273.15) == pytest.approx(
        ref_surface_c,
        rel=0.10,
    )


@pytest.mark.benchmark
@pytest.mark.xfail(
    strict=True,
    reason=(
        "Strict Pathfinder parity is blocked by the constant-Q* recession closure; "
        "the current model predicts recession for an SLA-class case that should barely recede."
    ),
)
def test_pathfinder_thickness_parity_against_published_approximate_tool() -> None:
    case = load_case_fixture("pathfinder_case.yaml")
    response = run_constant_property_case(case)
    ref_thickness_cm = case.reference.approximate_thickness_cm
    assert ref_thickness_cm is not None
    assert (response.total_thickness_m * 100.0) == pytest.approx(ref_thickness_cm, rel=0.20)


@pytest.mark.benchmark
@pytest.mark.xfail(
    strict=True,
    reason=(
        "Pathfinder SLA-class recession sanity is blocked by the same constant-Q* "
        "recession closure that drives thickness over-prediction."
    ),
)
def test_pathfinder_sla_class_recession_remains_small_relative_to_insulation() -> None:
    case = load_case_fixture("pathfinder_case.yaml")
    response = run_constant_property_case(case)

    assert response.recession.recession_depth_m < (
        0.10 * response.effective_insulation_thickness_m
    )


@pytest.mark.benchmark
@pytest.mark.xfail(
    strict=True,
    reason=(
        "Strict Stardust thickness/recession parity is blocked by the constant-Q* "
        "recession closure; the effective ablation enthalpy must be pressure/blowing-aware."
    ),
)
def test_stardust_thickness_and_recession_parity_against_published_approximate_tool() -> None:
    case = load_case_fixture("stardust_case.yaml")
    response = run_constant_property_case(case)
    ref_thickness_cm = case.reference.approximate_thickness_cm
    ref_recession_cm = case.reference.approximate_recession_cm
    assert ref_thickness_cm is not None
    assert ref_recession_cm is not None
    assert (response.total_thickness_m * 100.0) == pytest.approx(ref_thickness_cm, rel=0.20)
    assert (response.recession.recession_depth_m * 100.0) == pytest.approx(
        ref_recession_cm,
        rel=0.20,
    )
