"""T5 Hosted Demonstrator Return dispersed entry/descent population adapter."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal, cast

from analyses.astrodynamics.oed_entry_descent_population import (
    EntryAngleSensitivityPlan,
    EntryDescentDispersedRequest,
    EntryDescentDispersionPlan,
    EntryDescentInterfaceParent,
    derive_achieved_landing_ellipse,
    derive_entry_angle_sensitivity_study,
    propagate_dispersed_entry_descent,
)
from process.platform.entry_descent_context import ResolvedEntryDescentContext
from process.platform.entry_descent_insertion_envelope import CompiledInsertionEnvelope
from process.platform.entry_descent_recovery_requirements import CompiledRecoveryRequirements
from schema.entry_descent import (
    DispersedCasePayload,
    EntryAngleSensitivityStudy,
    EntryDescentDispersedCase,
    EntryDescentPopulationResult,
    EntryLandingDecisionEvidence,
    GeodeticPoint,
    GeodeticPolygon,
    LandingEllipse,
)
from schema.oed import GeographicVertex

_LIMITATIONS = (
    "T5 is a deterministic declared-screening population, not a flight-calibrated probability or "
    "recovery authorisation.",
    "Density, canopy-CdA and wind perturbations are the selected entry/descent subset of the declared P6 covariance.",
    "Injection RAAN and burn-pointing perturbations are deliberately deferred to T7; Q1 parents "
    "remain exact retained access opportunities.",
    "Each lossless history is inline during pre-materialisation T5 and content-addressed by its "
    "SHA-256 payload digest; T8 owns atomic persistent storage.",
)


@dataclass(frozen=True)
class CompiledEntryDescentPopulation:
    """The immutable Q2 population, its retained Q1 parents and declared sampling plan."""

    result: EntryDescentPopulationResult
    q1_parent_count: int
    sampling_plan: EntryDescentDispersionPlan | None


def compile_entry_descent_population(
    context: ResolvedEntryDescentContext,
    requirements: CompiledRecoveryRequirements,
    insertion: CompiledInsertionEnvelope,
) -> CompiledEntryDescentPopulation:
    """Propagate every declared T5 sample before choosing a reference example."""
    identity = context.context.identity
    if requirements.result.identity != identity or insertion.result.identity != identity:
        raise ValueError("T5 predecessors must share the exact immutable run identity")
    plan = _entry_descent_plan(context)
    if insertion.result.state not in {"available", "preliminary"}:
        return _blocked(context, plan, "Q1 has no accepted insertion-orbit envelope.")
    if requirements.interface_boundary_domain.status != "derived":
        return _blocked(context, plan, "T3 has no derived permitted atmospheric-interface boundary.")
    if requirements.geometry_screen is None:
        return _blocked(context, plan, "T3 has no reviewed landing-geometry screen.")
    parents = _parents(insertion)
    if not parents:
        return _blocked(context, plan, "Q1 accepted no retained atmospheric-interface opportunity.")
    request = EntryDescentDispersedRequest(
        body_id=identity.body_id,
        parents=parents,
        vehicle=context.recovery_inputs.entry_vehicle,
        environment=context.recovery_inputs.environment,
        descent_system=context.recovery_inputs.descent_system,
        wind_mode=cast("Literal['calm', 'layered']", context.recovery_inputs.wind_mode),
        wind_layers=context.recovery_inputs.wind_layers,
        wind_maturity=cast("Literal['declared_screening', 'sourced']", context.recovery_inputs.wind_maturity),
        wind_source=context.recovery_inputs.wind_source,
        wind_limitations=context.recovery_inputs.wind_limitations,
        terrain=context.recovery_inputs.terrain,
        recovery_area=requirements.recovery_area,
        preferred_target_radius_m=requirements.geometry_screen.retained_clearance_m,
        plan=plan,
    )
    outcome = propagate_dispersed_entry_descent(request)
    cases = outcome.cases
    counts = dict(sorted(Counter(case.terminal_outcome for case in cases).items()))
    selected_reference = next(
        (case.case_id for case in cases if case.terminal_outcome in {"preferred_target_zone", "recovery_polygon"}),
        None,
    )
    if selected_reference is None:
        # Entry-angle sensitivity is a response study, not a containment
        # reward.  Preserve a deterministic touchdown reference when the
        # complete population misses the recovery polygon so the miss remains
        # visible while its sensitivity can still be quantified.
        selected_reference = next(
            (case.case_id for case in cases if case.landing is not None),
            None,
        )
    selected_case = next((case for case in cases if case.case_id == selected_reference), None)
    decision_evidence = _decision_evidence(
        context,
        requirements,
        request,
        cases,
        selected_case,
    )
    return CompiledEntryDescentPopulation(
        result=EntryDescentPopulationResult(
            identity=identity,
            state="preliminary",
            sampling_seed=plan.seed,
            attempted_case_count=len(cases),
            terminal_outcome_counts=counts,
            cases=DispersedCasePayload(
                storage="inline",
                cases=cases,
                payload_sha256=_payload_digest(cases),
            ),
            sampled_landing_statistics=outcome.sampled_landing_statistics,
            entry_angle_sensitivity=outcome.entry_angle_sensitivity,
            decision_evidence=decision_evidence,
            selected_reference_case_id=selected_reference,
        ),
        q1_parent_count=len(parents),
        sampling_plan=plan,
    )


def _blocked(
    context: ResolvedEntryDescentContext,
    plan: EntryDescentDispersionPlan,
    reason: str,
) -> CompiledEntryDescentPopulation:
    return CompiledEntryDescentPopulation(
        result=EntryDescentPopulationResult(
            identity=context.context.identity,
            state="blocked",
            sampling_seed=plan.seed,
            attempted_case_count=0,
            blocked_reason=reason,
        ),
        q1_parent_count=0,
        sampling_plan=plan,
    )


def _parents(insertion: CompiledInsertionEnvelope) -> tuple[EntryDescentInterfaceParent, ...]:
    parents: list[EntryDescentInterfaceParent] = []
    for cell in insertion.cells:
        for opportunity in cell.access.opportunities:
            if opportunity.status == "reachable":
                if opportunity.eip_state is None:
                    raise ValueError("reachable Q1 opportunity lacks its required interface state")
                parents.append(
                    EntryDescentInterfaceParent(
                        source_insertion_lineage_id=f"{cell.lineage_id}:candidate-{opportunity.candidate_index}",
                        eip_state=opportunity.eip_state,
                    )
                )
    return tuple(parents)


def _entry_descent_plan(context: ResolvedEntryDescentContext) -> EntryDescentDispersionPlan:
    source = context.recovery_inputs.coupled_dispersion
    return EntryDescentDispersionPlan(
        seed=source.seed,
        sample_count=source.sample_count,
        standard_deviations=(
            source.standard_deviations[2],
            source.standard_deviations[3],
            source.standard_deviations[4],
            source.standard_deviations[5],
        ),
        correlation_matrix=cast(
            tuple[
                tuple[float, float, float, float],
                tuple[float, float, float, float],
                tuple[float, float, float, float],
                tuple[float, float, float, float],
            ],
            tuple(tuple(source.correlation_matrix[row][index] for index in range(2, 6)) for row in range(2, 6)),
        ),
        source=source.source,
        limitations=source.limitations,
    )


def _decision_evidence(
    context: ResolvedEntryDescentContext,
    requirements: CompiledRecoveryRequirements,
    request: EntryDescentDispersedRequest,
    cases: tuple[EntryDescentDispersedCase, ...],
    selected_case: EntryDescentDispersedCase | None,
) -> EntryLandingDecisionEvidence | None:
    area = requirements.recovery_area
    geometry = requirements.geometry_screen
    containment = context.recovery_package.containment_criterion
    heading_policy = context.recovery_package.interface_heading_policy
    if area.target is None or geometry is None or containment is None or heading_policy is None:
        return None
    target = GeodeticPoint(
        latitude_deg=area.target.latitude_deg,
        longitude_deg=area.target.longitude_deg,
    )
    achieved = derive_achieved_landing_ellipse(
        cases,
        target=target,
        confidence_level=containment.confidence_level,
    )
    if achieved is None:
        return None
    if selected_case is None:
        sensitivity = EntryAngleSensitivityStudy(
            state="not_derived",
            blocked_reason=("No touchdown is available to anchor the controlled entry-angle comparison."),
        )
    else:
        sensitivity_input = context.recovery_package.entry_angle_sensitivity
        sensitivity = derive_entry_angle_sensitivity_study(
            request,
            source_case=selected_case,
            plan=EntryAngleSensitivityPlan(
                half_widths_deg=sensitivity_input.half_widths_deg,
                case_count_per_population=sensitivity_input.case_count_per_population,
                basis=sensitivity_input.basis,
                limitations=sensitivity_input.limitations,
            ),
        )
    return EntryLandingDecisionEvidence(
        recovery_boundary=_polygon(
            f"{area.area_id}:boundary",
            area.permitted_polygon,
            area.source,
        ),
        permitted_landing_polygon=_polygon(
            f"{area.area_id}:permitted",
            area.permitted_polygon,
            area.source,
        ),
        exclusion_zones=tuple(
            _polygon(f"{area.area_id}:keep-out-{index:02d}", polygon, area.source)
            for index, polygon in enumerate(area.exclusion_polygons)
        ),
        preferred_target=target,
        required_landing_ellipse=LandingEllipse(
            kind="required",
            centre=target,
            semi_major_m=geometry.retained_clearance_m,
            semi_minor_m=geometry.retained_clearance_m,
            bearing_deg=area.eip_approach_heading_deg or 0.0,
            confidence_level=containment.confidence_level,
            method=(
                f"{heading_policy.basis} Required population fraction "
                f"{containment.required_fraction:.3f}; confidence method {containment.confidence_method}."
            ),
        ),
        achieved_landing_ellipse=achieved,
        entry_angle_sensitivity=sensitivity,
    )


def _polygon(
    polygon_id: str,
    vertices: tuple[GeographicVertex, ...],
    source_reference: str,
) -> GeodeticPolygon:
    return GeodeticPolygon(
        polygon_id=polygon_id,
        vertices=tuple(
            GeodeticPoint(latitude_deg=vertex.latitude_deg, longitude_deg=vertex.longitude_deg) for vertex in vertices
        ),
        source_reference=source_reference,
    )


def _payload_digest(cases: tuple[object, ...]) -> str:
    return sha256(
        json.dumps(
            [case.model_dump(mode="json") for case in cases],  # type: ignore[attr-defined]
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
