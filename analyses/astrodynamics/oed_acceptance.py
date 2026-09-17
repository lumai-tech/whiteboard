"""Pure P3 insertion-envelope acceptance grid for one selected launch product."""

from __future__ import annotations

from itertools import product

from analyses.astrodynamics.oed_burn import screen_finite_burn_orbital_access
from schema.oed import (
    BurnExecutionModel,
    FiniteBurnScreeningRequest,
    InjectionEnvelope,
    InjectionOrbitCase,
    InsertionAcceptanceCell,
    InsertionAcceptanceGrid,
    InsertionOrbit,
    LaunchInsertionEnvelope,
)

_AXES = ("minimum", "nominal", "maximum")
_LIMITATIONS = (
    (
        "P2/P3-only insertion-envelope screen; no atmospheric entry, touchdown, containment or "
        "range authorisation is evaluated."
    ),
    (
        "Each cell uses the declared nominal finite-burn execution case and candidate epochs; "
        "full execution-error cases remain in the separate P3 record."
    ),
    (
        "A reachable cell means at least one sampled P3 opportunity reaches the declared coarse EIP "
        "corridor, not an available launch service or time-tagged window."
    ),
)


def screen_insertion_acceptance_grid(
    *,
    request: FiniteBurnScreeningRequest,
    launch_envelope: LaunchInsertionEnvelope,
    recovery_site_id: str,
    reference_radius_m: float,
) -> InsertionAcceptanceGrid:
    """Run the declared P3 screen at every labelled launch-envelope grid point."""
    if reference_radius_m <= 0.0:
        raise ValueError("reference_radius_m must be positive")
    nominal_orbit = request.injection_envelope.cases[0].insertion_orbit
    altitude_values = _axis_values(
        launch_envelope.altitude_min_km,
        launch_envelope.altitude_nominal_km,
        launch_envelope.altitude_max_km,
    )
    inclination_values = _axis_values(
        launch_envelope.inclination_min_deg,
        launch_envelope.inclination_nominal_deg,
        launch_envelope.inclination_max_deg,
    )
    axis_points = tuple(zip(_AXES, altitude_values, strict=True))
    inclination_points = tuple(zip(_AXES, inclination_values, strict=True))
    cases = tuple(
        InjectionOrbitCase(
            case_id=_case_id(altitude_axis, inclination_axis),
            insertion_orbit=InsertionOrbit(
                epoch_utc=nominal_orbit.epoch_utc,
                semi_major_axis_m=reference_radius_m + altitude_km * 1_000.0,
                eccentricity=nominal_orbit.eccentricity,
                inclination_deg=inclination_deg,
                raan_deg=nominal_orbit.raan_deg,
                argument_of_perigee_deg=nominal_orbit.argument_of_perigee_deg,
                true_anomaly_deg=nominal_orbit.true_anomaly_deg,
            ),
        )
        for (altitude_axis, altitude_km), (inclination_axis, inclination_deg) in product(
            axis_points, inclination_points
        )
    )
    nominal_execution_case = next(
        case for case in request.burn_execution.execution_cases if case.case_id == "nominal"
    )
    nominal_burn_execution = BurnExecutionModel(
        thrust_n=request.burn_execution.thrust_n,
        specific_impulse_s=request.burn_execution.specific_impulse_s,
        initial_mass_kg=request.burn_execution.initial_mass_kg,
        dry_mass_kg=request.burn_execution.dry_mass_kg,
        physical_allocation=request.burn_execution.physical_allocation.model_copy(
            update={"delta_v_error_cases_m_s": (0.0,), "burn_duration_fraction_cases": (1.0,)}
        ),
        programme_contingency=request.burn_execution.programme_contingency,
        execution_cases=(nominal_execution_case,),
        integration_step_s=request.burn_execution.integration_step_s,
    )
    grid_request = request.model_copy(
        update={
            "injection_envelope": InjectionEnvelope(
                cases=cases,
                mission_duration_s=request.injection_envelope.mission_duration_s,
                candidate_spacing_s=request.injection_envelope.candidate_spacing_s,
            ),
            "burn_execution": nominal_burn_execution,
        }
    )
    population = screen_finite_burn_orbital_access(grid_request)
    cells: list[InsertionAcceptanceCell] = []
    for (altitude_axis, altitude_km), (inclination_axis, inclination_deg) in product(
        axis_points, inclination_points
    ):
        injection_case_id = _case_id(altitude_axis, inclination_axis)
        opportunities = [
            item for item in population.opportunities if item.injection_case_id == injection_case_id
        ]
        reachable_count = sum(item.status == "reachable" for item in opportunities)
        cells.append(
            InsertionAcceptanceCell(
                altitude_axis=altitude_axis,
                inclination_axis=inclination_axis,
                altitude_km=altitude_km,
                inclination_deg=inclination_deg,
                injection_case_id=injection_case_id,
                attempted_opportunity_count=len(opportunities),
                reachable_opportunity_count=reachable_count,
                rejected_opportunity_count=len(opportunities) - reachable_count,
                status="reachable" if reachable_count else "disqualified",
            )
        )
    reachable_cell_count = sum(cell.status == "reachable" for cell in cells)
    return InsertionAcceptanceGrid(
        body_id=request.body_id,
        recovery_site_id=recovery_site_id,
        launch_envelope=launch_envelope,
        reference_radius_m=reference_radius_m,
        model_version="oed-p3-insertion-acceptance-v1",
        cells=tuple(cells),
        reachable_cell_count=reachable_cell_count,
        whole_envelope_disqualified=reachable_cell_count == 0,
        limitations=_LIMITATIONS,
    )


def _axis_values(minimum: float, nominal: float, maximum: float) -> tuple[float, float, float]:
    return (minimum, nominal, maximum)


def _case_id(altitude_axis: str, inclination_axis: str) -> str:
    return f"altitude_{altitude_axis}__inclination_{inclination_axis}"


__all__ = ["screen_insertion_acceptance_grid"]
