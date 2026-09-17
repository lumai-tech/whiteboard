"""Focused T7 candidate-independent propulsion requirement tests."""

from __future__ import annotations

import inspect
from functools import lru_cache
from types import SimpleNamespace

import pytest

from analyses.astrodynamics import oed_propulsion_requirements
from analyses.astrodynamics.oed_propulsion_requirements import (
    PropulsionRequirementInputs,
    derive_propulsion_requirement,
)
from process.platform.api._entry_descent import build_entry_descent_figure
from process.platform.entry_descent.propulsion_adapter import compile_propulsion_requirement
from process.platform.entry_descent_context import resolve_entry_descent_context
from process.platform.entry_descent_insertion_envelope import compile_insertion_envelope
from process.platform.entry_descent_population import compile_entry_descent_population
from process.platform.entry_descent_recovery_requirements import compile_recovery_requirements
from schema.entry_descent import EntryDescentRunSelection


@lru_cache(maxsize=2)
def _compile(launch_product_id: str = "falcon9_transporter"):
    context = resolve_entry_descent_context(
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id=launch_product_id,
            recovery_package_id="synthetic:koonibba_region_demo_v0",
        )
    )
    requirements = compile_recovery_requirements(context)
    insertion = compile_insertion_envelope(context, requirements)
    population = compile_entry_descent_population(context, requirements, insertion)
    return context, requirements, insertion, population


def test_t7_derives_level_six_and_a_candidate_independent_five_term_requirement() -> None:
    context, requirements, insertion, population = _compile()

    compiled = compile_propulsion_requirement(context, requirements, insertion, population)

    result = compiled.result
    assert result.identity == context.context.identity
    assert result.state == "preliminary"
    assert result.delta_v is not None
    assert result.required_performance is not None
    assert result.delta_v.total_required_m_s == pytest.approx(
        result.delta_v.nominal_m_s
        + result.delta_v.insertion_dispersion_m_s
        + result.delta_v.execution_m_s
        + result.delta_v.state_knowledge_m_s
        + result.delta_v.reserve_m_s
    )
    assert 100.0 < result.delta_v.nominal_m_s < 170.0
    assert result.delta_v.insertion_dispersion_m_s > 0.0
    assert result.required_performance.thrust_min_n > 0.0
    assert result.required_performance.thrust_max_n > result.required_performance.thrust_min_n
    assert result.required_performance.burn_duration_min_s < result.required_performance.burn_duration_max_s
    assert result.required_performance.timing_error_s == 5.0
    assert result.required_performance.pointing_error_deg == 0.5
    assert result.decision_evidence is not None
    assert {
        allocation.source for allocation in result.decision_evidence.entry_state_error_allocations
    } == {
        "burn_magnitude", "burn_timing", "burn_pointing", "state_vector", "vehicle_mass", "thruster_transient"
    }
    region = result.decision_evidence.design_region
    assert region.state == "available"
    assert region.thrust_n is not None and region.burn_duration_s is not None
    assert region.cells and region.curves
    assert any(cell.state == "feasible" for cell in region.cells)
    assert len(region.curves) == 2
    assert {boundary.kind for boundary in region.boundaries} == {
        "insufficient_impulse",
        "maximum_duration",
        "attitude_disturbance",
        "transient_minimum_impulse",
        "interface_accuracy",
        "propellant_mass",
    }
    reconstructed = result.decision_evidence.reconstructed_interface_requirement
    assert reconstructed.required_confidence_level == 0.95
    assert reconstructed.reconstruction_deadline_s == 120.0
    level_six = compiled.recovery_requirements.levels[-1]
    assert level_six.level == 6 and level_six.state == "available"
    assert all(quantity.requirement_kind == "required" for quantity in level_six.quantities)
    assert "candidate-independent" in level_six.quantities[0].confidence_basis
    assert compiled.profile_id == "synthetic:hosted_reentry_propulsion_requirement_f0"
    assert "not a selected" in compiled.basis

    figure, notes = build_entry_descent_figure(
        SimpleNamespace(propulsion_requirement=result),  # type: ignore[arg-type]
        "propulsion_requirement",
    )
    names = {trace["name"] for trace in figure["data"]}
    assert {"Required feasible region", "Outside coupled region"} <= names
    assert any(str(name).startswith("Required Δv at") for name in names)
    assert len(figure["layout"]["annotations"]) == len(region.boundaries)
    assert "no candidate hardware" in notes[0]


def test_t7_blocks_without_an_accepted_q1_envelope() -> None:
    context, requirements, insertion, population = _compile("falcon9_bandwagon")

    compiled = compile_propulsion_requirement(context, requirements, insertion, population)

    assert compiled.result.state == "blocked"
    assert compiled.result.delta_v is None
    assert compiled.result.required_performance is None
    assert compiled.recovery_requirements.levels[-1].state == "blocked"
    assert "Q1 has no accepted" in (compiled.result.blocked_reason or "")


def test_t7_solver_exposes_no_candidate_thruster_input_and_rejects_an_infeasible_region() -> None:
    source = inspect.getsource(oed_propulsion_requirements)
    adapter_source = inspect.getsource(compile_propulsion_requirement)
    assert "BurnExecutionModel" not in source
    assert "specific_impulse" not in source
    assert "finite_burn_screening" not in adapter_source

    with pytest.raises(ValueError, match="no coupled feasible region"):
        derive_propulsion_requirement(
            PropulsionRequirementInputs(
                accepted_opportunities=(("q1-case-001", 120.0),),
                nominal_delta_v_m_s=120.0,
                vehicle_mass_kg=10.0,
                execution_delta_v_error_m_s=5.0,
                state_knowledge_delta_v_m_s=2.0,
                reserve_fraction=0.1,
                maximum_manoeuvre_duration_s=10.0,
                maximum_longitudinal_acceleration_m_s2=0.5,
                reference_exhaust_velocity_m_s=2_941.995,
                entry_heat_flux_gradient_w_m2_per_deg=1_000.0,
                post_burn_flight_path_angle_error_deg=0.25,
                vehicle_mass_min_kg=9.5,
                vehicle_mass_max_kg=10.5,
                burn_time_resolution_s=0.1,
                valve_transient_duration_s=0.05,
                burn_magnitude_error_m_s=5.0,
                thruster_transient_error_m_s=0.75,
                design_region_grid_count=3,
            )
        )
