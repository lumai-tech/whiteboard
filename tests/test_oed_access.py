"""OED P2 characterization of two-body orbital-access screening."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

import analyses.astrodynamics.oed_access as oed_access
from analyses.astrodynamics.oed_access import (
    apply_tangential_separation_delta_v,
    earth_fixed_latitude_longitude,
    greenwich_mean_sidereal_time_deg,
    mean_anomaly_from_true_anomaly_deg,
    orbital_period_s,
    osculating_perigee_altitude_m,
    propagate_two_body,
    reconstruct_insertion_orbit,
    screen_impulsive_orbital_access,
    vis_viva_speed_m_s,
)
from schema.oed import (
    CartesianState,
    CoarseEntryCorridor,
    EntryInterfaceDefinition,
    InsertionOrbit,
    OrbitalAccessScreeningRequest,
)

_EPOCH = datetime(2030, 1, 1, tzinfo=UTC)
_RADIUS_M = 6_771_000.0


def _request(
    *,
    body_id: str = "reentry_cubesat",
    inclination_deg: float = 55.0,
    corridor: CoarseEntryCorridor | None = None,
    retrograde_delta_v_m_s: float = 120.0,
) -> OrbitalAccessScreeningRequest:
    return OrbitalAccessScreeningRequest(
        body_id=body_id,
        insertion_orbit=InsertionOrbit(
            epoch_utc=_EPOCH,
            semi_major_axis_m=_RADIUS_M,
            eccentricity=0.001,
            inclination_deg=inclination_deg,
            raan_deg=15.0,
            true_anomaly_deg=0.0,
        ),
        mission_duration_s=3.0 * 3600.0,
        candidate_spacing_s=900.0,
        retrograde_delta_v_m_s=retrograde_delta_v_m_s,
        maximum_committed_perigee_altitude_m=80_000.0,
        entry_interface=EntryInterfaceDefinition(altitude_m=120_000.0),
        corridor=corridor
        or CoarseEntryCorridor(
            minimum_latitude_deg=-60.0,
            maximum_latitude_deg=60.0,
            central_longitude_deg=0.0,
            longitude_half_width_deg=180.0,
        ),
    )


def test_p2_period_and_vis_viva_match_analytic_circular_orbit_relations() -> None:
    assert orbital_period_s(_RADIUS_M) == pytest.approx(5_544.9, abs=1.0)
    assert vis_viva_speed_m_s(radius_m=_RADIUS_M, semi_major_axis_m=_RADIUS_M) == pytest.approx(7_672.6, abs=1.0)


def test_bounded_tangential_separation_impulse_preserves_plane_and_changes_orbit_energy() -> None:
    orbit = _request(inclination_deg=97.5).insertion_orbit
    prograde = apply_tangential_separation_delta_v(orbit, 1.0)
    retrograde = apply_tangential_separation_delta_v(orbit, -1.0)

    assert prograde.epoch_utc == orbit.epoch_utc
    assert prograde.inclination_deg == pytest.approx(orbit.inclination_deg)
    assert prograde.raan_deg == pytest.approx(orbit.raan_deg)
    assert prograde.semi_major_axis_m > orbit.semi_major_axis_m > retrograde.semi_major_axis_m
    with pytest.raises(ValueError, match="eliminates the orbital velocity"):
        apply_tangential_separation_delta_v(orbit, -100_000.0)


def test_p2_mean_anomaly_conversion_retains_a_non_singular_phase_coordinate() -> None:
    assert mean_anomaly_from_true_anomaly_deg(true_anomaly_deg=90.0, eccentricity=0.0) == pytest.approx(90.0)
    eccentric_anomaly = 2.0 * math.atan2(math.sqrt(0.9), math.sqrt(1.1))
    expected_rad = eccentric_anomaly - 0.1 * math.sin(eccentric_anomaly)
    assert mean_anomaly_from_true_anomaly_deg(true_anomaly_deg=90.0, eccentricity=0.1) == pytest.approx(
        math.degrees(expected_rad)
    )


def test_p2_two_body_propagation_returns_to_its_epoch_state_after_one_period() -> None:
    orbit = _request().insertion_orbit
    initial = propagate_two_body(orbit, orbit.epoch_utc)
    after_period = propagate_two_body(orbit, orbit.epoch_utc + timedelta(seconds=orbital_period_s(_RADIUS_M)))

    assert after_period.position_m == pytest.approx(initial.position_m, abs=0.01)
    assert after_period.velocity_m_s == pytest.approx(initial.velocity_m_s, abs=0.0001)


def test_campaign_state_round_trip_preserves_declared_orbit_cell_and_epoch() -> None:
    orbit = _request(inclination_deg=97.5).insertion_orbit.model_copy(update={"raan_deg": 42.0})
    state = propagate_two_body(orbit, orbit.epoch_utc)
    reconstructed = reconstruct_insertion_orbit(state)

    assert reconstructed.epoch_utc == orbit.epoch_utc
    assert reconstructed.semi_major_axis_m == pytest.approx(orbit.semi_major_axis_m, abs=1e-5)
    assert reconstructed.eccentricity == pytest.approx(orbit.eccentricity, abs=1e-10)
    assert reconstructed.inclination_deg == pytest.approx(orbit.inclination_deg, abs=1e-8)
    assert reconstructed.raan_deg == pytest.approx(orbit.raan_deg, abs=1e-8)


@pytest.mark.parametrize("body_id", ["reentry_cubesat", "vehicle"])
def test_p2_screen_is_body_agnostic_and_emits_a_complete_population(body_id: str) -> None:
    result = screen_impulsive_orbital_access(_request(body_id=body_id))

    assert result.body_id == body_id
    assert len(result.opportunities) == 13
    assert result.geometrically_reachable_opportunity_count == 13
    assert result.reachable_opportunity_count <= result.geometrically_reachable_opportunity_count
    assert result.reachable_opportunity_count + result.rejected_opportunity_count == 13
    assert all(item.eip_state is not None for item in result.opportunities)
    assert all(item.osculating_perigee_altitude_m is not None for item in result.opportunities)
    assert all(
        item.eip_state is not None and item.eip_state.reference_frame == "J2000" for item in result.opportunities
    )


def test_p2_rejects_a_geometric_corridor_intersection_that_is_not_entry_committed() -> None:
    result = screen_impulsive_orbital_access(
        _request().model_copy(update={"maximum_committed_perigee_altitude_m": -100_000.0})
    )

    assert result.geometrically_reachable_opportunity_count == 13
    assert result.reachable_opportunity_count == 0
    assert {item.rejection_reason for item in result.opportunities} == {
        "grazing_entry_not_committed"
    }
    assert all(item.geometrically_reachable and not item.entry_committed for item in result.opportunities)


def test_p2_perigee_derivation_matches_the_reconstructed_osculating_orbit() -> None:
    state = propagate_two_body(_request().insertion_orbit, _EPOCH)
    orbit = reconstruct_insertion_orbit(state)

    assert osculating_perigee_altitude_m(state) == pytest.approx(
        orbit.semi_major_axis_m * (1.0 - orbit.eccentricity) - 6_371_000.0,
        abs=1e-5,
    )


def test_p2_eip_event_is_at_the_declared_altitude_on_the_descending_branch() -> None:
    result = screen_impulsive_orbital_access(_request())
    state = result.opportunities[0].eip_state

    assert state is not None
    radius_m = math.sqrt(sum(component**2 for component in state.position_m))
    radial_velocity_m_s = (
        sum(position * velocity for position, velocity in zip(state.position_m, state.velocity_m_s, strict=True))
        / radius_m
    )
    assert radius_m == pytest.approx(6_491_000.0, abs=0.01)
    assert radial_velocity_m_s < 0.0


def test_p2_unreachable_latitude_fails_closed_for_every_candidate() -> None:
    result = screen_impulsive_orbital_access(
        _request(
            inclination_deg=28.5,
            corridor=CoarseEntryCorridor(
                minimum_latitude_deg=50.0,
                maximum_latitude_deg=55.0,
                central_longitude_deg=0.0,
                longitude_half_width_deg=30.0,
            ),
        )
    )

    assert result.reachable_opportunity_count == 0
    assert {item.status for item in result.opportunities} == {"no_orbital_access"}
    assert {item.rejection_reason for item in result.opportunities} == {"unreachable_latitude"}


def test_p2_outside_corridor_retains_inspectable_eip_state_and_reason() -> None:
    result = screen_impulsive_orbital_access(
        _request(
            corridor=CoarseEntryCorridor(
                minimum_latitude_deg=-60.0,
                maximum_latitude_deg=60.0,
                central_longitude_deg=0.0,
                longitude_half_width_deg=0.1,
            )
        )
    )

    assert result.reachable_opportunity_count < len(result.opportunities)
    rejected = next(item for item in result.opportunities if item.status != "reachable")
    assert rejected.rejection_reason == "outside_entry_corridor"
    assert rejected.eip_state is not None
    assert rejected.eip_latitude_deg is not None
    assert rejected.eip_longitude_deg is not None


def test_p2_insufficient_impulse_is_an_explicit_no_eip_outcome() -> None:
    result = screen_impulsive_orbital_access(_request(retrograde_delta_v_m_s=20.0))

    assert {item.status for item in result.opportunities} == {"no_deorbit_opportunity"}
    assert {item.rejection_reason for item in result.opportunities} == {"no_descending_entry_interface"}


def test_p2_gmst_matches_the_external_j2000_reference_vector() -> None:
    """Reference: IAU 1982 GMST / USNO sidereal-time convention at JD 2451545.0."""
    state = CartesianState(
        epoch_utc=datetime(2000, 1, 1, 12, tzinfo=UTC),
        reference_frame="J2000",
        position_m=(7_000_000.0, 0.0, 0.0),
        velocity_m_s=(0.0, 7_500.0, 0.0),
    )

    latitude_deg, longitude_deg = earth_fixed_latitude_longitude(state)

    assert greenwich_mean_sidereal_time_deg(state.epoch_utc) == pytest.approx(280.46061837)
    assert latitude_deg == pytest.approx(0.0, abs=1e-12)
    assert longitude_deg == pytest.approx(79.53938163, abs=1e-8)


def test_p2_gmst_rotation_direction_is_westward_for_fixed_j2000_position() -> None:
    state = CartesianState(
        epoch_utc=datetime(2000, 1, 1, 12, tzinfo=UTC),
        reference_frame="J2000",
        position_m=(7_000_000.0, 0.0, 0.0),
        velocity_m_s=(0.0, 7_500.0, 0.0),
    )

    _, longitude = earth_fixed_latitude_longitude(state)
    _, shifted_longitude = earth_fixed_latitude_longitude(
        state.model_copy(update={"epoch_utc": state.epoch_utc + timedelta(hours=1)})
    )

    assert shifted_longitude - longitude == pytest.approx(-15.04106864, abs=1e-6)


def test_p2_burn_infeasibility_is_counted_not_raised() -> None:
    result = screen_impulsive_orbital_access(_request(retrograde_delta_v_m_s=8_000.0))

    assert {item.status for item in result.opportunities} == {"burn_infeasible"}
    assert {item.rejection_reason for item in result.opportunities} == {"retrograde_delta_v_exceeds_speed"}
    assert result.reachable_opportunity_count == 0
    assert result.rejected_opportunity_count == len(result.opportunities)


def test_p2_solver_failure_is_counted_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_nonconvergence(*_args: object, **_kwargs: object) -> float:
        raise ValueError("Kepler solver did not converge")

    monkeypatch.setattr(oed_access, "_solve_kepler", _raise_nonconvergence)

    result = screen_impulsive_orbital_access(_request())

    assert {item.status for item in result.opportunities} == {"solver_failure"}
    assert {item.rejection_reason for item in result.opportunities} == {"solver_nonconvergence"}
    assert result.reachable_opportunity_count == 0
    assert result.rejected_opportunity_count == len(result.opportunities)


def test_p2_missing_epoch_is_rejected_at_the_typed_input_boundary() -> None:
    with pytest.raises(ValidationError, match="epoch_utc"):
        InsertionOrbit.model_validate(
            {
                "semi_major_axis_m": _RADIUS_M,
                "eccentricity": 0.001,
                "inclination_deg": 55.0,
                "raan_deg": 15.0,
            }
        )


def test_p2_kernel_is_pure_and_does_not_import_orchestrators_or_result_store() -> None:
    from pathlib import Path

    source = Path("analyses/astrodynamics/oed_access.py").read_text()

    assert "process." not in source
    assert "result_store" not in source
    assert "open(" not in source
