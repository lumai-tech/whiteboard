"""Characterisation tests for P3 injection-envelope finite-burn screening."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest

from analyses.astrodynamics.oed_access import propagate_two_body
from analyses.astrodynamics.oed_burn import (
    BurnNumericalError,
    _apply_rtn_state_offset,
    execute_finite_retrograde_burn,
    screen_finite_burn_orbital_access,
)
from schema.oed import (
    BurnExecutionCase,
    BurnExecutionModel,
    CoarseEntryCorridor,
    EntryInterfaceDefinition,
    FiniteBurnScreeningRequest,
    InjectionEnvelope,
    InjectionOrbitCase,
    InsertionOrbit,
    PhysicalExecutionAllocation,
    ProgrammeContingency,
)

_EPOCH = datetime(2030, 1, 1, tzinfo=UTC)


def _request(
    *,
    thrust_n: float = 20.0,
    dry_mass_kg: float = 9.0,
    programme_contingency_m_s: float = 10.0,
    error_cases: tuple[float, ...] = (0.0,),
    duration_fraction_cases: tuple[float, ...] = (1.0,),
    execution_cases: tuple[BurnExecutionCase, ...] | None = None,
    body_id: str = "reentry_cubesat",
) -> FiniteBurnScreeningRequest:
    orbit = InsertionOrbit(
        epoch_utc=_EPOCH,
        semi_major_axis_m=6_771_000.0,
        eccentricity=0.001,
        inclination_deg=55.0,
        raan_deg=15.0,
    )
    alternate = orbit.model_copy(update={"raan_deg": 45.0})
    return FiniteBurnScreeningRequest(
        body_id=body_id,
        injection_envelope=InjectionEnvelope(
            cases=(
                InjectionOrbitCase(case_id="nominal", insertion_orbit=orbit),
                InjectionOrbitCase(case_id="raan_plus_30", insertion_orbit=alternate),
            ),
            mission_duration_s=1_800.0,
            candidate_spacing_s=900.0,
        ),
        burn_execution=BurnExecutionModel(
            thrust_n=thrust_n,
            specific_impulse_s=220.0,
            initial_mass_kg=10.0,
            dry_mass_kg=dry_mass_kg,
            physical_allocation=PhysicalExecutionAllocation(
                commanded_delta_v_m_s=120.0,
                delta_v_error_cases_m_s=error_cases,
                burn_duration_fraction_cases=duration_fraction_cases,
            ),
            programme_contingency=ProgrammeContingency(
                delta_v_m_s=programme_contingency_m_s,
                rationale="P3 screening programme reserve; excluded from physical burn",
            ),
            execution_cases=(
                execution_cases
                if execution_cases is not None
                else (
                    BurnExecutionCase(
                        case_id="nominal",
                        source="test nominal architecture-envelope case",
                        thrust_scale=1.0,
                        specific_impulse_scale=1.0,
                        pointing_offset_deg=0.0,
                        ignition_delay_s=0.0,
                        minimum_burn_duration_s=0.0,
                    ),
                )
            ),
        ),
        entry_interface=EntryInterfaceDefinition(altitude_m=120_000.0),
        corridor=CoarseEntryCorridor(
            minimum_latitude_deg=-60.0,
            maximum_latitude_deg=60.0,
            central_longitude_deg=0.0,
            longitude_half_width_deg=180.0,
        ),
    )


def _speed(vector: tuple[float, float, float]) -> float:
    return math.sqrt(sum(component**2 for component in vector))


def test_p3_finite_burn_conserves_rocket_equation_mass_and_declared_delta_v() -> None:
    request = _request()
    state = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH)

    result = execute_finite_retrograde_burn(state, request)

    expected_final_mass = 10.0 * math.exp(-120.0 / (220.0 * 9.80665))
    assert result.propellant_consumed_kg == pytest.approx(10.0 - expected_final_mass, abs=1e-10)
    assert result.ideal_delta_v_m_s == pytest.approx(120.0)
    assert result.integrated_delta_v_m_s > result.delivered_delta_v_m_s
    assert result.gravity_steering_loss_m_s > 0.0
    assert result.burn_duration_s == pytest.approx(
        result.propellant_consumed_kg / (20.0 / (220.0 * 9.80665)), abs=1e-10
    )


def test_p3_high_thrust_limit_matches_the_impulsive_delta_v() -> None:
    request = _request(thrust_n=1.0e8)
    state = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH)

    result = execute_finite_retrograde_burn(state, request)

    assert result.burn_duration_s < 1e-3
    assert _speed(state.velocity_m_s) - _speed(result.post_burn_state.velocity_m_s) == pytest.approx(120.0, abs=1e-3)


def test_p3_programme_contingency_does_not_change_physical_burn_state() -> None:
    nominal = _request(programme_contingency_m_s=0.0)
    reserve_changed = _request(programme_contingency_m_s=80.0)
    state = propagate_two_body(nominal.injection_envelope.cases[0].insertion_orbit, _EPOCH)

    nominal_result = execute_finite_retrograde_burn(state, nominal)
    reserve_result = execute_finite_retrograde_burn(state, reserve_changed)

    assert reserve_result == nominal_result


def test_p3_execution_case_changes_physical_burn_without_consuming_programme_reserve() -> None:
    request = _request()
    state = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH)
    degraded = BurnExecutionCase(
        case_id="low_isp_alignment",
        source="declared CP2 screening case",
        thrust_scale=0.9,
        specific_impulse_scale=0.95,
        pointing_offset_deg=3.0,
        ignition_delay_s=0.0,
        minimum_burn_duration_s=0.0,
    )

    nominal = execute_finite_retrograde_burn(state, request)
    degraded_result = execute_finite_retrograde_burn(state, request, execution_case=degraded)

    assert degraded_result.burn_duration_s > nominal.burn_duration_s
    assert degraded_result.propellant_consumed_kg > nominal.propellant_consumed_kg


def test_p3_thrust_scale_changes_duration_but_not_rocket_equation_propellant() -> None:
    request = _request()
    state = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH)
    half_thrust = BurnExecutionCase(
        case_id="half_thrust",
        source="test",
        thrust_scale=0.5,
        specific_impulse_scale=1.0,
        pointing_offset_deg=0.0,
        ignition_delay_s=0.0,
        minimum_burn_duration_s=0.0,
    )

    nominal = execute_finite_retrograde_burn(state, request)
    reduced = execute_finite_retrograde_burn(state, request, execution_case=half_thrust)

    assert reduced.burn_duration_s == pytest.approx(2.0 * nominal.burn_duration_s)
    assert reduced.propellant_consumed_kg == pytest.approx(nominal.propellant_consumed_kg)


def test_p3_isp_scale_changes_propellant_and_ideal_delta_v() -> None:
    request = _request()
    state = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH)
    low_isp = BurnExecutionCase(
        case_id="low_isp",
        source="test",
        thrust_scale=1.0,
        specific_impulse_scale=0.95,
        pointing_offset_deg=0.0,
        ignition_delay_s=0.0,
        minimum_burn_duration_s=0.0,
    )

    nominal = execute_finite_retrograde_burn(state, request)
    reduced = execute_finite_retrograde_burn(state, request, execution_case=low_isp)

    assert reduced.propellant_consumed_kg > nominal.propellant_consumed_kg
    assert reduced.ideal_delta_v_m_s == pytest.approx(nominal.ideal_delta_v_m_s)


def test_p3_pointing_sign_changes_integrated_delta_v_and_loss() -> None:
    request = _request()
    state = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH)
    outward = BurnExecutionCase(
        case_id="out",
        source="test",
        thrust_scale=1,
        specific_impulse_scale=1,
        pointing_offset_deg=5,
        ignition_delay_s=0,
        minimum_burn_duration_s=0,
    )
    inward = outward.model_copy(update={"case_id": "in", "pointing_offset_deg": -5.0})

    outward_result = execute_finite_retrograde_burn(state, request, execution_case=outward)
    inward_result = execute_finite_retrograde_burn(state, request, execution_case=inward)

    assert outward_result.integrated_delta_v_m_s != pytest.approx(inward_result.integrated_delta_v_m_s)
    assert outward_result.gravity_steering_loss_m_s != pytest.approx(inward_result.gravity_steering_loss_m_s)


def test_p3_coast_referenced_loss_is_positive_and_phase_stable() -> None:
    request = _request()
    losses: list[float] = []
    for true_anomaly_deg in (0.0, 90.0, 270.0):
        orbit = request.injection_envelope.cases[0].insertion_orbit.model_copy(
            update={"true_anomaly_deg": true_anomaly_deg}
        )
        state = propagate_two_body(orbit, _EPOCH)
        result = execute_finite_retrograde_burn(state, request)
        assert result.gravity_steering_loss_m_s > 0.0
        losses.append(result.gravity_steering_loss_m_s)

    assert max(losses) - min(losses) < 1e-3


def test_p3_execution_case_rejects_a_burn_below_its_declared_minimum_impulse() -> None:
    request = _request()
    state = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH)
    minimum_impulse = BurnExecutionCase(
        case_id="minimum_impulse",
        source="declared CP2 screening case",
        thrust_scale=1.0,
        specific_impulse_scale=1.0,
        pointing_offset_deg=0.0,
        ignition_delay_s=0.0,
        minimum_burn_duration_s=1_000.0,
    )

    with pytest.raises(ValueError, match="minimum_impulse_not_met"):
        execute_finite_retrograde_burn(state, request, execution_case=minimum_impulse)


def test_p3_screen_preserves_execution_case_timing_and_navigation_state_lineage() -> None:
    nominal = BurnExecutionCase(
        case_id="nominal",
        source="test nominal architecture-envelope case",
        thrust_scale=1.0,
        specific_impulse_scale=1.0,
        pointing_offset_deg=0.0,
        ignition_delay_s=0.0,
        minimum_burn_duration_s=0.0,
    )
    delayed = BurnExecutionCase(
        case_id="low_performance_alignment_delay",
        source="declared CP2 execution and navigation-state screening case",
        thrust_scale=0.95,
        specific_impulse_scale=0.97,
        pointing_offset_deg=2.0,
        ignition_delay_s=12.0,
        minimum_burn_duration_s=0.0,
        pre_burn_position_offset_rtn_m=(20.0, -10.0, 5.0),
        pre_burn_velocity_offset_rtn_m_s=(0.02, -0.01, 0.005),
    )

    result = screen_finite_burn_orbital_access(_request(execution_cases=(nominal, delayed)))
    delayed_case = next(item for item in result.opportunities if item.execution_case_id == delayed.case_id)
    nominal_case = next(
        item
        for item in result.opportunities
        if item.execution_case_id == nominal.case_id and item.candidate_index == delayed_case.candidate_index
    )

    assert result.execution_cases == (nominal, delayed)
    assert len(result.opportunities) == 12
    assert delayed_case.ignition_epoch_utc == delayed_case.burn_epoch_utc + timedelta(seconds=12.0)
    assert delayed_case.lineage_id.startswith("nominal:execution=low_performance_alignment_delay:")
    assert delayed_case.eip_longitude_deg != pytest.approx(nominal_case.eip_longitude_deg)


def test_p3_rtn_state_offset_changes_the_declared_ignition_state() -> None:
    request = _request()
    state = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH)
    offset = BurnExecutionCase(
        case_id="state_offset",
        source="test",
        thrust_scale=1.0,
        specific_impulse_scale=1.0,
        pointing_offset_deg=0.0,
        ignition_delay_s=0.0,
        minimum_burn_duration_s=0.0,
        pre_burn_position_offset_rtn_m=(20.0, -10.0, 5.0),
        pre_burn_velocity_offset_rtn_m_s=(0.02, -0.01, 0.005),
    )

    shifted = _apply_rtn_state_offset(state, offset)

    assert shifted.position_m != state.position_m
    assert shifted.velocity_m_s != state.velocity_m_s


def test_p3_numerical_singularity_is_typed_and_not_a_physical_failure() -> None:
    request = _request()
    singular = propagate_two_body(request.injection_envelope.cases[0].insertion_orbit, _EPOCH).model_copy(
        update={"position_m": (0.0, 0.0, 0.0)}
    )

    with pytest.raises(BurnNumericalError, match="singular"):
        execute_finite_retrograde_burn(singular, request)


def test_p3_screen_accounts_for_minimum_impulse_rejection_per_execution_case() -> None:
    nominal = BurnExecutionCase(
        case_id="nominal",
        source="test nominal architecture-envelope case",
        thrust_scale=1.0,
        specific_impulse_scale=1.0,
        pointing_offset_deg=0.0,
        ignition_delay_s=0.0,
        minimum_burn_duration_s=0.0,
    )
    minimum_impulse = BurnExecutionCase(
        case_id="minimum_impulse",
        source="declared CP2 minimum-impulse screening case",
        thrust_scale=1.0,
        specific_impulse_scale=1.0,
        pointing_offset_deg=0.0,
        ignition_delay_s=0.0,
        minimum_burn_duration_s=1_000.0,
    )

    result = screen_finite_burn_orbital_access(_request(execution_cases=(nominal, minimum_impulse)))
    rejected = [item for item in result.opportunities if item.execution_case_id == minimum_impulse.case_id]

    assert {item.status for item in rejected} == {"burn_infeasible"}
    assert {item.rejection_reason for item in rejected} == {"minimum_impulse_not_met"}


def test_p3_screen_has_exhaustive_stable_case_error_epoch_lineage() -> None:
    result = screen_finite_burn_orbital_access(_request(error_cases=(-2.0, 0.0, 2.0)))

    assert len(result.opportunities) == 18
    assert result.reachable_opportunity_count == 18
    assert result.rejected_opportunity_count == 0
    assert len({item.lineage_id for item in result.opportunities}) == len(result.opportunities)
    assert {item.injection_case_id for item in result.opportunities} == {"nominal", "raan_plus_30"}
    assert {item.delta_v_error_m_s for item in result.opportunities} == {-2.0, 0.0, 2.0}


def test_p3_zero_error_full_duration_collapses_to_one_case_per_injection_epoch() -> None:
    result = screen_finite_burn_orbital_access(_request())

    assert len(result.opportunities) == 6
    assert {item.delta_v_error_m_s for item in result.opportunities} == {0.0}
    assert {item.burn_duration_fraction for item in result.opportunities} == {1.0}


def test_p3_same_pure_kernel_supports_a_capsule_fixture() -> None:
    result = screen_finite_burn_orbital_access(_request(body_id="bus_capsule_return"))

    assert result.body_id == "bus_capsule_return"
    assert len(result.opportunities) == 6
    assert result.reachable_opportunity_count + result.rejected_opportunity_count == 6


def test_p3_early_termination_is_propagated_and_accounted_as_a_terminal_outcome() -> None:
    result = screen_finite_burn_orbital_access(_request(duration_fraction_cases=(0.8, 1.0)))

    truncated = [item for item in result.opportunities if item.burn_duration_fraction == 0.8]
    assert len(truncated) == 6
    assert {item.status for item in truncated} == {"burn_truncated"}
    assert {item.rejection_reason for item in truncated} == {"early_termination"}
    assert all(item.delivered_delta_v_m_s is not None and item.delivered_delta_v_m_s < 120.0 for item in truncated)
    assert result.corridor_eligible_opportunity_count == 6


def test_p3_insufficient_propellant_is_counted_for_every_case_not_raised() -> None:
    result = screen_finite_burn_orbital_access(_request(dry_mass_kg=9.99))

    assert {item.status for item in result.opportunities} == {"burn_infeasible"}
    assert {item.rejection_reason for item in result.opportunities} == {"insufficient_propellant"}
    assert result.reachable_opportunity_count == 0
    assert result.rejected_opportunity_count == len(result.opportunities)


def test_p3_injection_envelope_rejects_duplicate_case_identity() -> None:
    orbit = _request().injection_envelope.cases[0].insertion_orbit
    with pytest.raises(ValueError, match="case_id values must be unique"):
        InjectionEnvelope(
            cases=(
                InjectionOrbitCase(case_id="same", insertion_orbit=orbit),
                InjectionOrbitCase(case_id="same", insertion_orbit=orbit),
            ),
            mission_duration_s=900.0,
            candidate_spacing_s=900.0,
        )
