"""T5 dispersed Hosted Demonstrator Return population contracts."""

from __future__ import annotations

import pytest

from process.platform.entry_descent_context import resolve_entry_descent_context
from process.platform.entry_descent_insertion_envelope import compile_insertion_envelope
from process.platform.entry_descent_population import compile_entry_descent_population
from process.platform.entry_descent_recovery_requirements import compile_recovery_requirements
from schema.entry_descent import EntryDescentRunSelection


def _compile(
    *,
    launch_product_id: str = "falcon9_transporter",
    recovery_package_id: str = "synthetic:koonibba_region_demo_v0",
):
    context = resolve_entry_descent_context(
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id=launch_product_id,
            recovery_package_id=recovery_package_id,
        )
    )
    requirements = compile_recovery_requirements(context)
    insertion = compile_insertion_envelope(context, requirements)
    return context, insertion, compile_entry_descent_population(context, requirements, insertion)


def test_t5_propagates_the_complete_deterministic_population_before_reference_selection() -> None:
    context, insertion, population = _compile()

    result = population.result
    assert result.identity == context.context.identity
    assert result.state == "preliminary"
    assert population.q1_parent_count == sum(cell.access.reachable_opportunity_count for cell in insertion.cells)
    assert result.attempted_case_count == 128
    assert result.cases is not None and result.cases.storage == "inline"
    assert len(result.cases.cases) == result.attempted_case_count
    assert sum(result.terminal_outcome_counts.values()) == result.attempted_case_count
    assert result.terminal_outcome_counts.get("entry_failure", 0) == 0
    assert result.terminal_outcome_counts.get("solver_failure", 0) == 0
    contained_count = result.terminal_outcome_counts.get(
        "preferred_target_zone", 0
    ) + result.terminal_outcome_counts.get("recovery_polygon", 0)
    assert contained_count >= 1
    assert result.terminal_outcome_counts.get("outside_range", 0) >= 1
    assert len({case.case_id for case in result.cases.cases}) == result.attempted_case_count
    assert all(case.dispersion.source_insertion_lineage_id.startswith("q1:") for case in result.cases.cases)
    assert result.sampled_landing_statistics is not None
    assert result.sampled_landing_statistics.touchdown_case_count == sum(
        case.landing is not None for case in result.cases.cases
    )
    assert result.sampled_landing_statistics.touchdown_case_count == sum(
        (
            result.sampled_landing_statistics.preferred_target_zone_count,
            result.sampled_landing_statistics.recovery_polygon_count,
            result.sampled_landing_statistics.outside_range_count,
            result.sampled_landing_statistics.keep_out_area_count,
        )
    )
    landed_cases = tuple(case for case in result.cases.cases if case.landing is not None)
    assert all(case.parachute_deployment is not None for case in landed_cases)
    assert all(case.parachute_drift is not None for case in landed_cases)
    assert result.entry_angle_sensitivity is not None
    assert result.entry_angle_sensitivity.state == "available"
    assert result.selected_reference_case_id is not None
    selected = next(case for case in result.cases.cases if case.case_id == result.selected_reference_case_id)
    assert selected.terminal_outcome in {"preferred_target_zone", "recovery_polygon"}


def test_u2_derives_distinct_geometry_ellipses_and_reconciled_angle_populations() -> None:
    context, _insertion, population = _compile()
    result = population.result
    evidence = result.decision_evidence

    assert evidence is not None
    area = context.recovery_inputs.recovery_area
    assert [point.model_dump() for point in evidence.recovery_boundary.vertices] == [
        point.model_dump() for point in area.permitted_polygon
    ]
    assert evidence.recovery_boundary.polygon_id != evidence.permitted_landing_polygon.polygon_id
    assert len(evidence.exclusion_zones) == len(area.exclusion_polygons)
    assert evidence.required_landing_ellipse.kind == "required"
    assert evidence.achieved_landing_ellipse.kind == "achieved"
    assert evidence.required_landing_ellipse.centre == evidence.preferred_target
    assert evidence.achieved_landing_ellipse.semi_major_m > evidence.achieved_landing_ellipse.semi_minor_m

    sensitivity = evidence.entry_angle_sensitivity
    assert sensitivity.state == "available"
    assert sensitivity.source_case_id == result.selected_reference_case_id
    assert len(sensitivity.populations) == 2
    narrow, wide = sensitivity.populations
    assert narrow.flight_path_angle_uncertainty_deg.lower == pytest.approx(-0.002)
    assert narrow.flight_path_angle_uncertainty_deg.upper == pytest.approx(0.002)
    assert narrow.flight_path_angle_uncertainty_deg.unit == "deg"
    assert wide.flight_path_angle_uncertainty_deg.lower == pytest.approx(-0.08)
    assert wide.flight_path_angle_uncertainty_deg.upper == pytest.approx(0.08)
    assert wide.flight_path_angle_uncertainty_deg.unit == "deg"
    assert narrow.case_count == wide.case_count == 9
    assert wide.footprint_width_m.lower > narrow.footprint_width_m.upper
    for sensitivity_population in sensitivity.populations:
        assert len(sensitivity_population.cases) == sensitivity_population.case_count
        assert sum(sensitivity_population.terminal_outcome_counts.values()) == sensitivity_population.case_count
        assert all((case.downrange_m is None) == (case.crossrange_m is None) for case in sensitivity_population.cases)


def test_t5_lossless_histories_reconcile_with_case_responses_and_are_content_hashed() -> None:
    _, _, population = _compile()
    assert population.result.cases is not None
    thermal_cases = tuple(case for case in population.result.cases.cases if case.aerothermal_history is not None)

    assert thermal_cases
    for case in thermal_cases:
        assert case.entry_response is not None
        history = case.aerothermal_history
        assert history is not None
        assert history.lineage_id == case.case_id
        assert history.is_lossless is True
        assert history.payload_sha256
        assert history.peak_heat_flux_w_m2 == case.entry_response.peak_heating_proxy_w_m2
        assert history.integrated_heat_load_j_m2 == pytest.approx(case.entry_response.integrated_heat_load_proxy_j_m2)


def test_t5_blocks_explicitly_when_q1_has_no_solution() -> None:
    context, _insertion, population = _compile(launch_product_id="falcon9_bandwagon")

    assert population.result.identity == context.context.identity
    assert population.result.state == "blocked"
    assert population.result.attempted_case_count == 0
    assert population.result.cases is None
    assert "Q1 has no accepted insertion-orbit envelope" in (population.result.blocked_reason or "")


def test_t5_seeded_population_is_reproducible_and_recovery_selection_changes_its_identity() -> None:
    context, _insertion, first = _compile()
    repeated_context, _repeated_insertion, repeated = _compile()
    changed_context, _changed_insertion, changed = _compile(recovery_package_id="synthetic:azores_region_demo_v0")

    assert repeated_context.context.identity == context.context.identity
    assert repeated.result == first.result
    assert changed.result.identity.run_id != first.result.identity.run_id
    assert changed.result.sampling_seed == first.result.sampling_seed
    assert changed.result.state == "preliminary"
    assert changed.result.attempted_case_count == 128
    assert changed.result.decision_evidence is not None
    assert changed.result.decision_evidence.entry_angle_sensitivity.state == "available"
    assert changed.result.selected_reference_case_id is not None
