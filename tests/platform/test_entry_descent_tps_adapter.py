"""Focused T6 shared TPS-response tests."""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache

from analyses.structures.entry_tps_population import (
    TPSMaterialProperties,
    TPSPopulationRequest,
    evaluate_tps_population,
)
from process.platform.entry_descent.tps_adapter import compile_entry_tps_response
from process.platform.entry_descent_context import resolve_entry_descent_context
from process.platform.entry_descent_insertion_envelope import compile_insertion_envelope
from process.platform.entry_descent_population import compile_entry_descent_population
from process.platform.entry_descent_recovery_requirements import compile_recovery_requirements
from schema.entry_descent import EntryDescentRunSelection


@lru_cache(maxsize=1)
def _population():
    context = resolve_entry_descent_context(
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id="falcon9_transporter",
            recovery_package_id="synthetic:koonibba_region_demo_v0",
        )
    )
    requirements = compile_recovery_requirements(context)
    insertion = compile_insertion_envelope(context, requirements)
    return context, compile_entry_descent_population(context, requirements, insertion)


def test_t6_sizes_every_lossless_history_and_retains_the_failed_mass_closure_signal() -> None:
    context, population = _population()

    compiled = compile_entry_tps_response(context, population)

    result = compiled.result
    assert result.identity == context.context.identity
    assert result.state == "preliminary"
    assert result.requested_method == "dec_braun_decomposing"
    assert result.effective_method == "dec_braun_decomposing"
    assert result.fidelity_rung == "L2"
    assert result.attempted_history_count == population.result.attempted_case_count == 128
    assert (result.evaluated_count, result.ineligible_count, result.failed_count) == (128, 0, 0)
    assert len(result.per_case) == 128
    assert result.required_tps_envelope is not None
    assert result.required_tps_envelope.protected_area_m2 > 0.0
    assert result.required_tps_envelope.mass_kg > result.required_tps_envelope.allocated_tps_mass_kg
    assert result.required_tps_envelope.allocation_state == "mass_envelope_reanalysis_required"
    assert set(result.governing_case_ids) == {"peak_flux", "heat_load", "thickness", "mass"}
    assert result.decision_evidence is not None
    assert result.decision_evidence.peak_heat_flux_w_m2.upper >= result.decision_evidence.peak_heat_flux_w_m2.lower
    assert (
        result.decision_evidence.integrated_heat_load_j_m2.upper
        >= result.decision_evidence.integrated_heat_load_j_m2.lower
    )
    assert len(result.decision_evidence.lineage_responses) == result.evaluated_count
    assert {item.lineage_id for item in result.decision_evidence.lineage_responses} == {
        case.lineage_id for case in result.per_case if case.state == "evaluated"
    }
    assert all(
        case.required_total_thickness_m is None and case.estimated_mass_kg is None
        for case in result.per_case
        if case.state == "ineligible"
    )
    assert "not a mould-line" in compiled.protected_area_basis
    assert "new mass-envelope run" in compiled.allocation_basis


def test_t6_l3_and_missing_kinetics_are_explicitly_blocked_without_a_surrogate_envelope() -> None:
    context, population = _population()
    assert population.result.cases is not None
    thermal_case = next(case for case in population.result.cases.cases if case.aerothermal_history is not None)
    history = thermal_case.aerothermal_history
    assert history is not None
    profile = context.recovery_inputs.tps_response
    request = TPSPopulationRequest(
        cases=(thermal_case,),
        requested_method="cma_charring",
        material=TPSMaterialProperties(
            density_kg_m3=270.0,
            conductivity_w_mk=0.30,
            specific_heat_j_kgk=1200.0,
            ablation_enthalpy_j_kg=417_000_000.0,
            emissivity=0.88,
            bondline_allowable_temperature_k=523.15,
        ),
        decomposing_material=None,
        reference_diameter_m=context.recovery_inputs.entry_vehicle.reference_diameter_m,
        protected_area_m2=0.04154756284372583,
        allocated_tps_mass_kg=profile.allocated_tps_mass_kg,
        initial_temperature_k=profile.initial_temperature_k,
        initial_thickness_m=profile.initial_thickness_m,
        min_thickness_m=profile.min_thickness_m,
        max_thickness_m=profile.max_thickness_m,
        temperature_tolerance_k=profile.temperature_tolerance_k,
        thickness_tolerance_m=profile.thickness_tolerance_m,
        max_iterations=profile.max_iterations,
    )

    l3 = evaluate_tps_population(request)
    missing_l2 = evaluate_tps_population(replace(request, requested_method="dec_braun_decomposing"))
    l0 = evaluate_tps_population(replace(request, requested_method="engineering_correlation"))
    l1 = evaluate_tps_population(replace(request, requested_method="conduction_constant_property"))
    capsule_history = history.model_copy(update={"lineage_id": "capsule-case-001"})
    capsule_case = thermal_case.model_copy(
        update={"case_id": "capsule-case-001", "aerothermal_history": capsule_history}
    )
    capsule_l1 = evaluate_tps_population(
        replace(request, requested_method="conduction_constant_property", cases=(capsule_case,))
    )

    assert l0.fidelity_rung == "L0" and l0.required_tps_envelope is not None
    assert l1.fidelity_rung == "L1" and l1.required_tps_envelope is not None
    assert capsule_l1.required_tps_envelope == l1.required_tps_envelope
    assert l3.effective_method == "cma_charring"
    assert l3.required_tps_envelope is None
    assert l3.blocked_reason is not None and "external solver adapter" in l3.blocked_reason
    assert l3.ineligible_count == 1
    assert missing_l2.required_tps_envelope is None
    assert missing_l2.failed_count == 1
    assert missing_l2.blocked_reason is not None and "failed TPS evaluation" in missing_l2.blocked_reason

    missing_material_context = replace(
        context,
        recovery_inputs=replace(
            context.recovery_inputs,
            tps_response=replace(profile, selected_material_id="unreviewed-material"),
        ),
    )
    missing_material = compile_entry_tps_response(missing_material_context, population)
    assert missing_material.result.state == "blocked"
    assert missing_material.result.required_tps_envelope is None
    assert "material input is unavailable" in (missing_material.result.blocked_reason or "")

    l3_context = replace(
        context,
        recovery_inputs=replace(
            context.recovery_inputs,
            tps_response=replace(profile, requested_method="cma_charring"),
        ),
    )
    blocked_l3 = compile_entry_tps_response(l3_context, population)
    assert blocked_l3.result.state == "blocked"
    assert blocked_l3.result.decision_evidence is None
    assert blocked_l3.result.required_tps_envelope is None
