"""T7 schema/provenance adapter for candidate-independent Q3 requirements."""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from statistics import median

from analyses.astrodynamics.oed_propulsion_requirements import (
    PropulsionRequirementEvaluation,
    PropulsionRequirementInputs,
    derive_propulsion_requirement,
)
from process.platform.entry_descent_context import (
    ResolvedEntryDescentContext,
    ReviewedPropulsionRequirementProfile,
)
from process.platform.entry_descent_insertion_envelope import CompiledInsertionEnvelope
from process.platform.entry_descent_population import CompiledEntryDescentPopulation
from process.platform.entry_descent_recovery_requirements import CompiledRecoveryRequirements
from schema.entry_descent import (
    DeltaVAllocation,
    EntryStateErrorAllocation,
    InterfaceStateErrorContribution,
    NumericInterval,
    PropulsionDecisionEvidence,
    PropulsionDesignRegion,
    PropulsionDesignRegionBoundary,
    PropulsionDesignRegionCell,
    PropulsionDesignRegionCurve,
    PropulsionRequirementResult,
    ReconstructedInterfaceRequirement,
    RecoveryRequirementLevel,
    RecoveryRequirementResult,
    RequiredPerformanceEnvelope,
    RequirementQuantity,
)

_INSERTION_RECORD_PREFIX = "insertion_orbit_envelope"
_POPULATION_RECORD_PREFIX = "entry_descent_population"
_RECOVERY_RECORD_PREFIX = "recovery_requirements"


@dataclass(frozen=True)
class CompiledPropulsionRequirement:
    """T7 in-memory join for T8's future atomic result transaction."""

    recovery_requirements: RecoveryRequirementResult
    result: PropulsionRequirementResult
    profile_id: str
    basis: str
    limitations: tuple[str, ...]


def compile_propulsion_requirement(
    context: ResolvedEntryDescentContext,
    requirements: CompiledRecoveryRequirements,
    insertion: CompiledInsertionEnvelope,
    population: CompiledEntryDescentPopulation,
) -> CompiledPropulsionRequirement:
    """Derive Q3 from Q1/Q2 and reviewed operating constraints, never candidate hardware."""

    identity = context.context.identity
    if any(result.identity != identity for result in (requirements.result, insertion.result, population.result)):
        raise ValueError("T7 predecessors must share the exact immutable run identity")
    profile = context.recovery_inputs.propulsion_requirement
    if insertion.result.state not in {"available", "preliminary"}:
        return _blocked(context, requirements.result, "Q1 has no accepted insertion-orbit envelope.")
    if population.result.state not in {"available", "preliminary"}:
        return _blocked(context, requirements.result, "Q2 has no complete dispersed entry/descent population.")
    sensitivity = population.result.entry_angle_sensitivity
    if sensitivity is None or sensitivity.state != "available":
        return _blocked(
            context,
            requirements.result,
            "Q2 has no derived entry-angle sensitivity for the post-burn accuracy allocation.",
        )
    heat_flux_gradient = sensitivity.heat_flux_gradient_w_m2_per_deg
    if heat_flux_gradient is None:
        return _blocked(
            context,
            requirements.result,
            "Q2 declared entry-angle sensitivity available without a heat-flux gradient.",
        )
    accepted_opportunities = tuple(
        (
            f"{cell.lineage_id}:candidate-{opportunity.candidate_index}",
            opportunity.applied_retrograde_delta_v_m_s,
        )
        for cell in insertion.cells
        for opportunity in cell.access.opportunities
        if opportunity.status == "reachable"
        and opportunity.applied_retrograde_delta_v_m_s is not None
    )
    if not accepted_opportunities:
        return _blocked(
            context,
            requirements.result,
            "Q1 has no committed de-orbit opportunity with a derived ideal delta-v.",
        )
    nominal_delta_v_m_s = median(delta_v for _, delta_v in accepted_opportunities)
    allocations = {allocation.source: allocation for allocation in profile.entry_state_error_allocations}
    try:
        evaluation = derive_propulsion_requirement(
            PropulsionRequirementInputs(
                accepted_opportunities=accepted_opportunities,
                nominal_delta_v_m_s=nominal_delta_v_m_s,
                vehicle_mass_kg=context.recovery_inputs.entry_vehicle.mass_kg,
                execution_delta_v_error_m_s=profile.execution_delta_v_error_m_s,
                state_knowledge_delta_v_m_s=profile.state_knowledge_delta_v_m_s,
                reserve_fraction=profile.reserve_fraction,
                maximum_manoeuvre_duration_s=profile.maximum_manoeuvre_duration_s,
                maximum_longitudinal_acceleration_m_s2=profile.maximum_longitudinal_acceleration_m_s2,
                reference_exhaust_velocity_m_s=profile.reference_exhaust_velocity_m_s,
                entry_heat_flux_gradient_w_m2_per_deg=heat_flux_gradient,
                post_burn_flight_path_angle_error_deg=profile.post_burn_flight_path_angle_error_deg,
                vehicle_mass_min_kg=profile.vehicle_mass_min_kg,
                vehicle_mass_max_kg=profile.vehicle_mass_max_kg,
                burn_time_resolution_s=profile.burn_time_resolution_s,
                valve_transient_duration_s=profile.valve_transient_duration_s,
                burn_magnitude_error_m_s=max(
                    abs(allocations["burn_magnitude"].lower), abs(allocations["burn_magnitude"].upper)
                ),
                thruster_transient_error_m_s=max(
                    abs(allocations["thruster_transient"].lower), abs(allocations["thruster_transient"].upper)
                ),
                design_region_grid_count=profile.design_region_grid_count,
            )
        )
    except ValueError as error:
        return _blocked(context, requirements.result, f"Q3 requirement inputs are infeasible: {error}")
    level_six = _post_burn_level(
        context,
        evaluation.entry_heat_flux_variation_w_m2,
        evaluation.total_delta_v_m_s,
    )
    return CompiledPropulsionRequirement(
        recovery_requirements=requirements.result.model_copy(
            update={"levels": (*requirements.result.levels[:5], level_six)}
        ),
        result=PropulsionRequirementResult(
            identity=identity,
            state="preliminary",
            insertion_envelope_record_id=f"{_INSERTION_RECORD_PREFIX}:{identity.body_id}",
            recovery_requirement_record_id=f"{_RECOVERY_RECORD_PREFIX}:{identity.body_id}",
            entry_population_record_id=f"{_POPULATION_RECORD_PREFIX}:{identity.body_id}",
            delta_v=DeltaVAllocation(
                nominal_m_s=nominal_delta_v_m_s,
                insertion_dispersion_m_s=evaluation.insertion_dispersion_delta_v_m_s,
                execution_m_s=evaluation.execution_delta_v_m_s,
                state_knowledge_m_s=evaluation.state_knowledge_delta_v_m_s,
                reserve_m_s=evaluation.reserve_delta_v_m_s,
                total_required_m_s=evaluation.total_delta_v_m_s,
            ),
            required_performance=RequiredPerformanceEnvelope(
                thrust_min_n=evaluation.thrust_min_n,
                thrust_max_n=evaluation.thrust_max_n,
                burn_duration_min_s=evaluation.burn_duration_min_s,
                burn_duration_max_s=evaluation.burn_duration_max_s,
                required_usable_propellant_kg=evaluation.required_usable_propellant_kg,
                timing_error_s=profile.timing_error_s,
                pointing_error_deg=profile.pointing_error_deg,
            ),
            decision_evidence=_decision_evidence(context, profile, evaluation, accepted_opportunities),
        ),
        profile_id=profile.profile_id,
        basis=profile.basis,
        limitations=profile.limitations,
    )


def _decision_evidence(
    context: ResolvedEntryDescentContext,
    profile: ReviewedPropulsionRequirementProfile,
    evaluation: PropulsionRequirementEvaluation,
    accepted_opportunities: tuple[tuple[str, float], ...],
) -> PropulsionDecisionEvidence:
    """Compile stored Q3 evidence from reviewed source bounds and pure output only."""

    # The profile and evaluation are intentionally only consumed here after the
    # pure candidate-independent solver has made the region.  The adapter adds
    # schema/provenance, never a numerical propulsion calculation.
    error_allocations = tuple(
        EntryStateErrorAllocation(
            source=allocation.source,
            allocated_source_bound=NumericInterval(
                lower=allocation.lower, upper=allocation.upper, unit=allocation.unit
            ),
            propagation_method=allocation.propagation_method,
            interface_contribution=InterfaceStateErrorContribution(
                epoch_s=allocation.epoch_s,
                along_track_m=allocation.along_track_m,
                cross_track_m=allocation.cross_track_m,
                altitude_m=allocation.altitude_m,
                speed_m_s=allocation.speed_m_s,
                flight_path_angle_deg=allocation.flight_path_angle_deg,
                heading_deg=allocation.heading_deg,
                covariance_contribution_basis=allocation.covariance_contribution_basis,
            ),
            architecture_response=allocation.architecture_response,
            verification_method=allocation.verification_method,
        )
        for allocation in profile.entry_state_error_allocations
    )
    region = evaluation.design_region
    boundaries = (
        PropulsionDesignRegionBoundary(
            boundary_id="insufficient-impulse",
            kind="insufficient_impulse",
            governing_case_id=accepted_opportunities[0][0],
            description="The highest reviewed wet mass must receive the complete five-term delta-v allocation.",
        ),
        PropulsionDesignRegionBoundary(
            boundary_id="maximum-duration",
            kind="maximum_duration",
            governing_case_id=accepted_opportunities[0][0],
            description="The burn must complete before the reviewed manoeuvre-duration ceiling.",
        ),
        PropulsionDesignRegionBoundary(
            boundary_id="attitude-disturbance",
            kind="attitude_disturbance",
            governing_case_id=accepted_opportunities[0][0],
            description="Longitudinal acceleration remains within the reviewed settled-attitude disturbance bound.",
        ),
        PropulsionDesignRegionBoundary(
            boundary_id="transient-minimum-impulse",
            kind="transient_minimum_impulse",
            governing_case_id=accepted_opportunities[0][0],
            description=(
                "Valve transient impulse remains inside the retained thruster-transient entry-state allocation."
            ),
        ),
        PropulsionDesignRegionBoundary(
            boundary_id="interface-accuracy",
            kind="interface_accuracy",
            governing_case_id=accepted_opportunities[0][0],
            description="One command-resolution increment remains inside the burn-magnitude interface allocation.",
        ),
        PropulsionDesignRegionBoundary(
            boundary_id="propellant-mass",
            kind="propellant_mass",
            governing_case_id=accepted_opportunities[0][0],
            description="Low and high reviewed wet-mass curves both deliver the full required delta-v.",
        ),
    )
    cells = tuple(
        PropulsionDesignRegionCell(
            thrust_n=thrust,
            burn_duration_s=duration,
            state="feasible" if feasible else "infeasible",
            governing_boundary_ids=boundary_ids,
        )
        for thrust, duration, feasible, boundary_ids in region.cells
    )
    curves = tuple(
        PropulsionDesignRegionCurve(
            curve_id=curve_id,
            label=f"Required Δv at {mass_kg:g} kg wet mass",
            thrust_n=thrusts,
            burn_duration_s=durations,
        )
        for curve_id, mass_kg, thrusts, durations in region.required_delta_v_curves
    )
    payload = {
        "cells": [cell.model_dump(mode="json") for cell in cells],
        "curves": [curve.model_dump(mode="json") for curve in curves],
    }
    payload_digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    reconstructed_digest = sha256(
        json.dumps(
            {
                "allocation": [item.model_dump(mode="json") for item in error_allocations],
                "context": context.context.identity.model_dump(mode="json"),
                "corridor_reference": profile.corridor_reference,
                "confidence": profile.required_confidence_level,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return PropulsionDecisionEvidence(
        entry_state_error_allocations=error_allocations,
        reconstructed_interface_requirement=ReconstructedInterfaceRequirement(
            pre_burn_covariance_reference=profile.pre_burn_covariance_reference,
            manoeuvre_set_reference=profile.manoeuvre_set_reference,
            corridor_reference=profile.corridor_reference,
            corridor_version=profile.corridor_version,
            required_confidence_level=profile.required_confidence_level,
            confidence_method=profile.confidence_method,
            reconstruction_deadline_s=profile.reconstruction_deadline_s,
            irrevocable_entry_condition=profile.irrevocable_entry_condition,
            reconstructed_interface_covariance_digest=reconstructed_digest,
        ),
        design_region=PropulsionDesignRegion(
            state="available",
            thrust_n=NumericInterval(lower=region.thrust_min_n, upper=region.thrust_max_n, unit="N"),
            burn_duration_s=NumericInterval(
                lower=region.burn_duration_min_s, upper=region.burn_duration_max_s, unit="s"
            ),
            payload_ref=f"inline:propulsion-design-region:{context.context.identity.run_id}",
            payload_sha256=payload_digest,
            cells=cells,
            curves=curves,
            boundaries=boundaries,
        ),
    )


def _post_burn_level(
    context: ResolvedEntryDescentContext,
    heat_flux_variation_w_m2: float,
    total_delta_v_m_s: float,
) -> RecoveryRequirementLevel:
    profile = context.recovery_inputs.propulsion_requirement
    source_ids = (
        f"{_INSERTION_RECORD_PREFIX}:{context.context.identity.body_id}",
        f"{_POPULATION_RECORD_PREFIX}:{context.context.identity.body_id}",
        f"propulsion-profile:{profile.profile_id}",
    )
    return RecoveryRequirementLevel(
        level=6,
        name="permitted post-burn state envelope",
        state="available",
        source_ids=source_ids,
        quantities=(
            _quantity(
                "required total retrograde delta-v",
                total_delta_v_m_s,
                total_delta_v_m_s,
                "m/s",
                "candidate-independent five-term Q3 allocation",
            ),
            _quantity(
                "post-burn flight-path-angle error allocation",
                -profile.post_burn_flight_path_angle_error_deg,
                profile.post_burn_flight_path_angle_error_deg,
                "deg",
                "declared F0 interface-control allocation",
            ),
            _quantity(
                "entry heat-flux variation at allocated flight-path-angle error",
                -heat_flux_variation_w_m2,
                heat_flux_variation_w_m2,
                "W/m^2",
                "T5 retained entry-angle sensitivity; not a flight-control inversion",
            ),
            _quantity(
                "burn timing error allocation",
                -profile.timing_error_s,
                profile.timing_error_s,
                "s",
                "declared F0 reconstruction/deadline screening allocation",
            ),
            _quantity(
                "burn pointing error allocation",
                -profile.pointing_error_deg,
                profile.pointing_error_deg,
                "deg",
                "declared F0 thrust-axis/alignment screening allocation",
            ),
        ),
        limitations=profile.limitations,
    )


def _blocked(
    context: ResolvedEntryDescentContext,
    requirements: RecoveryRequirementResult,
    reason: str,
) -> CompiledPropulsionRequirement:
    profile = context.recovery_inputs.propulsion_requirement
    blocked_level = RecoveryRequirementLevel(
        level=6,
        name="permitted post-burn state envelope",
        state="blocked",
        blocked_reason=reason,
    )
    identity = context.context.identity
    return CompiledPropulsionRequirement(
        recovery_requirements=requirements.model_copy(update={"levels": (*requirements.levels[:5], blocked_level)}),
        result=PropulsionRequirementResult(
            identity=identity,
            state="blocked",
            insertion_envelope_record_id=f"{_INSERTION_RECORD_PREFIX}:{identity.body_id}",
            recovery_requirement_record_id=f"{_RECOVERY_RECORD_PREFIX}:{identity.body_id}",
            entry_population_record_id=f"{_POPULATION_RECORD_PREFIX}:{identity.body_id}",
            blocked_reason=reason,
        ),
        profile_id=profile.profile_id,
        basis=profile.basis,
        limitations=profile.limitations,
    )


def _quantity(label: str, lower: float, upper: float, unit: str, confidence_basis: str) -> RequirementQuantity:
    return RequirementQuantity(
        label=label,
        requirement_kind="required",
        interval=NumericInterval(lower=lower, upper=upper, unit=unit),
        confidence_basis=confidence_basis,
    )
