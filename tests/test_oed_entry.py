"""OED P4 geographic zero-lift entry contracts and physics characterization."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from analyses.astrodynamics.oed_entry import (
    _downrange_crossrange,
    _geodetic,
    _normalise_longitude,
    describe_geographic_interface,
    j2000_to_earth_fixed,
    propagate_geographic_entry,
    propagate_geographic_entry_with_lossless_histories,
    with_geographic_interface_flight_path_angle,
)
from analyses.astrodynamics.trajectory import integrate_3dof
from schema.oed import (
    CartesianState,
    EntryVehicleModel,
    EnvironmentModel,
    GeographicEntryCase,
    GeographicEntryRequest,
    PassiveStabilityEnvelope,
)

_EPOCH = datetime(2030, 1, 1, tzinfo=UTC)
_MU = 3.986004418e14
_RADIUS = 6_371_000.0
_OMEGA = 7.292115e-5


def _environment(
    *,
    rotation_rate_rad_s: float = _OMEGA,
    density_kg_m3: float = 1.226,
    maximum_duration_s: float = 2_400.0,
) -> EnvironmentModel:
    return EnvironmentModel(
        earth_shape="sphere",
        gravitational_parameter_m3_s2=_MU,
        earth_semi_major_axis_m=_RADIUS,
        earth_flattening=0.0,
        earth_rotation_rate_rad_s=rotation_rate_rad_s,
        sea_level_density_kg_m3=density_kg_m3,
        density_scale_height_m=7_256.0,
        density_scale=1.0,
        maximum_duration_s=maximum_duration_s,
        integration_step_s=2.0,
        source="P4 deterministic test environment",
    )


def _vehicle(
    *,
    mass_kg: float = 10.0,
    minimum_fpa_deg: float = -15.0,
    maximum_fpa_deg: float = 0.0,
    maximum_speed_m_s: float = 10_000.0,
) -> EntryVehicleModel:
    return EntryVehicleModel(
        mass_kg=mass_kg,
        reference_diameter_m=0.23,
        drag_coefficient=1.5,
        nose_radius_m=0.08,
        stability_envelope=PassiveStabilityEnvelope(
            minimum_fpa_deg=minimum_fpa_deg,
            maximum_fpa_deg=maximum_fpa_deg,
            minimum_speed_m_s=100.0,
            maximum_speed_m_s=maximum_speed_m_s,
            source="P4 deterministic test stability envelope",
        ),
        source="P4 deterministic test vehicle",
    )


def _j2000_state_from_earth_fixed(
    *,
    environment: EnvironmentModel,
    altitude_m: float = 120_000.0,
    speed_m_s: float = 7_300.0,
    fpa_deg: float = -1.8,
) -> CartesianState:
    elapsed_days = (_EPOCH - datetime(2000, 1, 1, 12, tzinfo=UTC)).total_seconds() / 86_400.0
    theta = math.radians(280.46061837 + 360.98564736629 * elapsed_days)
    radius = environment.earth_semi_major_axis_m + altitude_m
    fpa = math.radians(fpa_deg)
    position_ecef = np.array([radius, 0.0, 0.0])
    velocity_ecef = np.array([speed_m_s * math.sin(fpa), speed_m_s * math.cos(fpa), 0.0])
    omega_cross_radius = np.array([0.0, environment.earth_rotation_rate_rad_s * radius, 0.0])
    cosine = math.cos(theta)
    sine = math.sin(theta)
    rotation = np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])
    return CartesianState(
        epoch_utc=_EPOCH,
        reference_frame="J2000",
        position_m=tuple(float(value) for value in rotation @ position_ecef),  # type: ignore[arg-type]
        velocity_m_s=tuple(  # type: ignore[arg-type]
            float(value) for value in rotation @ (velocity_ecef + omega_cross_radius)
        ),
    )


def _request(
    state: CartesianState,
    *,
    environment: EnvironmentModel | None = None,
    vehicle: EntryVehicleModel | None = None,
) -> GeographicEntryRequest:
    return GeographicEntryRequest(
        body_id="reentry_cubesat",
        cases=(GeographicEntryCase(lineage_id="case-001", eip_state=state),),
        vehicle=vehicle or _vehicle(),
        environment=environment or _environment(),
    )


def test_interface_fpa_sensitivity_transform_preserves_position_speed_and_heading() -> None:
    environment = _environment()
    state = _j2000_state_from_earth_fixed(environment=environment, fpa_deg=-1.8)
    before = describe_geographic_interface(state, environment)

    adjusted = with_geographic_interface_flight_path_angle(state, environment, -1.72)
    after = describe_geographic_interface(adjusted, environment)

    assert adjusted.position_m == state.position_m
    assert after.latitude_deg == pytest.approx(before.latitude_deg, abs=1e-10)
    assert after.longitude_deg == pytest.approx(before.longitude_deg, abs=1e-10)
    assert after.altitude_m == pytest.approx(before.altitude_m, abs=1e-7)
    assert after.speed_m_s == pytest.approx(before.speed_m_s, rel=1e-12)
    assert after.heading_deg == pytest.approx(before.heading_deg, abs=1e-10)
    assert after.flight_path_angle_deg == pytest.approx(-1.72, abs=1e-10)


def test_j2000_transform_carries_atmosphere_relative_velocity_and_rotation_sign() -> None:
    environment = _environment()
    state = _j2000_state_from_earth_fixed(environment=environment)

    position, velocity = j2000_to_earth_fixed(state, environment)
    reversed_environment = environment.model_copy(
        update={"earth_rotation_rate_rad_s": -environment.earth_rotation_rate_rad_s}
    )
    _, reversed_velocity = j2000_to_earth_fixed(state, reversed_environment)

    assert position == pytest.approx((_RADIUS + 120_000.0, 0.0, 0.0), abs=1e-5)
    assert velocity[0] == pytest.approx(7_300.0 * math.sin(math.radians(-1.8)), abs=1e-8)
    assert velocity[1] == pytest.approx(7_300.0 * math.cos(math.radians(-1.8)), abs=1e-8)
    assert reversed_velocity[1] - velocity[1] == pytest.approx(2.0 * _OMEGA * (_RADIUS + 120_000.0), abs=1e-8)


def test_geographic_entry_preserves_loads_coordinates_and_explicit_outcome() -> None:
    environment = _environment()
    state = _j2000_state_from_earth_fixed(environment=environment)

    result = propagate_geographic_entry(_request(state, environment=environment))
    sample = result.samples[0]

    assert result.model_version == "oed-p4-geographic-entry-v2"
    assert result.reference_frame == "WGS84_EARTH_FIXED"
    assert result.attempted_sample_count == 1
    assert result.surface_intercept_count == 1
    assert sample.outcome == "surface_intercept"
    assert sample.end_altitude_m == 0.0
    assert sample.downrange_m is not None and sample.downrange_m > 1_000_000.0
    assert sample.crossrange_m == pytest.approx(0.0, abs=2.0)
    assert sample.peak_heating_rate_w_m2 is not None and sample.peak_heating_rate_w_m2 > 0.0
    assert sample.heat_load_j_m2 is not None and sample.heat_load_j_m2 > 0.0
    assert sample.peak_deceleration_g is not None and sample.peak_deceleration_g > 0.0
    assert sample.peak_dynamic_pressure_pa is not None and sample.peak_dynamic_pressure_pa > 0.0
    assert sample.time_to_subsonic_s is not None and sample.time_to_subsonic_s > 0.0
    assert sample.trace[0].longitude_deg == pytest.approx(0.0, abs=1e-9)
    assert sample.trace[-1].longitude_deg == pytest.approx(sample.end_longitude_deg)


def test_geographic_entry_lossless_history_is_not_the_decimated_public_trace() -> None:
    environment = _environment().model_copy(update={"integration_step_s": 1.0})
    execution = propagate_geographic_entry_with_lossless_histories(
        _request(_j2000_state_from_earth_fixed(environment=environment), environment=environment)
    )
    sample = execution.population.samples[0]
    history = execution.lossless_histories[0]

    assert len(history.time_s) > len(sample.trace) == 240
    assert max(history.heating_rate_w_m2) == pytest.approx(sample.peak_heating_rate_w_m2)
    assert len(history.time_s) == len(history.density_kg_m3)


def test_zero_atmosphere_orbit_limit_is_retained_as_skip_out() -> None:
    environment = _environment(density_kg_m3=0.0, maximum_duration_s=600.0)
    circular_speed = math.sqrt(_MU / (_RADIUS + 120_000.0))
    atmosphere_relative_circular_speed = circular_speed - _OMEGA * (_RADIUS + 120_000.0)
    state = _j2000_state_from_earth_fixed(
        environment=environment,
        speed_m_s=atmosphere_relative_circular_speed,
        fpa_deg=0.0,
    )

    sample = propagate_geographic_entry(_request(state, environment=environment)).samples[0]

    assert sample.outcome == "duration_limit_exceeded"
    assert sample.end_altitude_m == pytest.approx(120_000.0, abs=2.0)
    assert sample.initial_speed_m_s == pytest.approx(atmosphere_relative_circular_speed)
    assert sample.peak_dynamic_pressure_pa == 0.0
    assert sample.heat_load_j_m2 == 0.0


def test_zero_atmosphere_escape_is_classified_as_physical_skip_out() -> None:
    environment = _environment(density_kg_m3=0.0, maximum_duration_s=600.0)
    escape_vehicle = _vehicle(maximum_speed_m_s=15_000.0)
    state = _j2000_state_from_earth_fixed(
        environment=environment,
        speed_m_s=12_000.0,
        fpa_deg=-1.0,
    )

    sample = propagate_geographic_entry(_request(state, environment=environment, vehicle=escape_vehicle)).samples[0]

    assert sample.outcome == "skip_out"
    assert sample.end_altitude_m is not None and sample.end_altitude_m > 120_000.0


@pytest.mark.parametrize("latitude_deg", [-80.0, -40.0, 0.0, 35.0, 70.0])
@pytest.mark.parametrize("altitude_m", [0.0, 10_000.0, 120_000.0])
def test_wgs84_geodetic_round_trip(latitude_deg: float, altitude_m: float) -> None:
    environment = _environment().model_copy(
        update={
            "earth_shape": "wgs84",
            "earth_semi_major_axis_m": 6_378_137.0,
            "earth_flattening": 1.0 / 298.257223563,
        }
    )
    latitude = math.radians(latitude_deg)
    semi_major = environment.earth_semi_major_axis_m
    eccentricity_squared = environment.earth_flattening * (2.0 - environment.earth_flattening)
    prime_vertical = semi_major / math.sqrt(1.0 - eccentricity_squared * math.sin(latitude) ** 2)
    position = (
        (prime_vertical + altitude_m) * math.cos(latitude),
        0.0,
        (prime_vertical * (1.0 - eccentricity_squared) + altitude_m) * math.sin(latitude),
    )

    actual_latitude, actual_longitude, actual_altitude = _geodetic(position, environment)

    assert actual_latitude == pytest.approx(latitude_deg, abs=2e-12)
    assert actual_longitude == pytest.approx(0.0, abs=1e-12)
    assert actual_altitude == pytest.approx(altitude_m, abs=1e-6)


def test_longitude_normalisation_and_downrange_cross_dateline() -> None:
    assert _normalise_longitude(181.0) == -179.0
    assert _normalise_longitude(-181.0) == 179.0
    assert _normalise_longitude(180.0) == -180.0

    downrange_m, crossrange_m = _downrange_crossrange(
        initial_latitude_deg=0.0,
        initial_longitude_deg=179.0,
        latitude_deg=0.0,
        longitude_deg=-179.0,
        initial_heading_rad=math.pi / 2.0,
        radius_m=_RADIUS,
    )

    assert downrange_m == pytest.approx(math.radians(2.0) * _RADIUS, abs=1e-6)
    assert crossrange_m == pytest.approx(0.0, abs=1e-6)


def test_passive_stability_rejection_is_not_dropped_or_propagated() -> None:
    environment = _environment()
    state = _j2000_state_from_earth_fixed(environment=environment, fpa_deg=-1.8)
    rejected_vehicle = _vehicle(minimum_fpa_deg=-8.0, maximum_fpa_deg=-3.0)

    result = propagate_geographic_entry(_request(state, environment=environment, vehicle=rejected_vehicle))

    assert result.attempted_sample_count == 1
    assert result.stability_rejection_count == 1
    assert result.samples[0].outcome == "stability_outside_envelope"
    assert result.samples[0].trace == ()


def test_longitudinal_solver_parity_with_rotation_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    environment = _environment(rotation_rate_rad_s=0.0)
    state = _j2000_state_from_earth_fixed(environment=environment, speed_m_s=7_800.0)
    monkeypatch.setattr(
        "analyses.astrodynamics.trajectory._atmosphere_density",
        lambda altitude_m: 1.226 * math.exp(-max(altitude_m, 0.0) / 7_256.0),
    )

    geographic = propagate_geographic_entry(_request(state, environment=environment)).samples[0]
    longitudinal = integrate_3dof(
        mass_kg=10.0,
        diameter_m=0.23,
        cd=1.5,
        fpa_deg=-1.8,
        velocity_ms=7_800.0,
        altitude_km=120.0,
        dt_max_s=2.0,
        rn_m=0.08,
    )

    assert longitudinal.time_series is not None
    assert geographic.outcome == "surface_intercept"
    assert geographic.peak_deceleration_g == pytest.approx(longitudinal.peak_decel_g, rel=0.015)
    assert geographic.heat_load_j_m2 == pytest.approx(longitudinal.heat_load_proxy_J, rel=0.015)
    assert geographic.trace[-1].speed_m_s == pytest.approx(longitudinal.time_series.vel_ms[-1], rel=0.005)
    assert geographic.trace[-1].flight_path_angle_deg == pytest.approx(longitudinal.time_series.fpa_deg[-1], abs=0.1)


def test_production_dop853_matches_independent_fixed_step_rk4_reference() -> None:
    environment = _environment(density_kg_m3=0.0, maximum_duration_s=60.0)
    state = _j2000_state_from_earth_fixed(environment=environment)
    sample = propagate_geographic_entry(_request(state, environment=environment)).samples[0]
    position, velocity = j2000_to_earth_fixed(state, environment)
    reference = np.asarray((*position, *velocity), dtype=float)
    step_s = 0.05

    def rhs(vector: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        radius = vector[:3]
        relative_velocity = vector[3:]
        norm = float(np.linalg.norm(radius))
        omega = np.array([0.0, 0.0, environment.earth_rotation_rate_rad_s])
        gravity = -environment.gravitational_parameter_m3_s2 * radius / norm**3
        rotating = -2.0 * np.cross(omega, relative_velocity) - np.cross(omega, np.cross(omega, radius))
        return np.concatenate((relative_velocity, gravity + rotating))

    for _ in range(round(environment.maximum_duration_s / step_s)):
        k1 = rhs(reference)
        k2 = rhs(reference + 0.5 * step_s * k1)
        k3 = rhs(reference + 0.5 * step_s * k2)
        k4 = rhs(reference + step_s * k3)
        reference = reference + step_s * (k1 + 2.0 * k2 + 2.0 * k3 + k4) / 6.0

    reference_radius = float(np.linalg.norm(reference[:3]))
    reference_latitude = math.degrees(math.asin(reference[2] / reference_radius))
    reference_longitude = math.degrees(math.atan2(reference[1], reference[0]))
    reference_altitude = reference_radius - environment.earth_semi_major_axis_m

    assert sample.end_latitude_deg == pytest.approx(reference_latitude, abs=2e-7)
    assert sample.end_longitude_deg == pytest.approx(reference_longitude, abs=2e-7)
    assert sample.end_altitude_m == pytest.approx(reference_altitude, abs=0.03)
    assert sample.trace[-1].speed_m_s == pytest.approx(float(np.linalg.norm(reference[3:])), abs=3e-5)


@pytest.mark.parametrize(
    ("fixture_name", "mass_kg", "diameter_m"),
    (("cubesat_controlled_recovery.json", 10.0, 0.23), ("capsule_controlled_recovery.json", 300.0, 1.0)),
)
def test_cubesat_and_capsule_fixtures_use_the_same_geographic_kernel(
    fixture_name: str,
    mass_kg: float,
    diameter_m: float,
) -> None:
    payload = json.loads((Path("tests/fixtures/oed") / fixture_name).read_text())
    state = CartesianState.model_validate(payload["nominal_state"])
    vehicle = _vehicle(mass_kg=mass_kg).model_copy(update={"reference_diameter_m": diameter_m})

    result = propagate_geographic_entry(_request(state, vehicle=vehicle))

    assert result.model_version == "oed-p4-geographic-entry-v2"
    assert result.attempted_sample_count == 1
    assert (
        sum(
            (
                result.surface_intercept_count,
                result.skip_out_count,
                result.stability_rejection_count,
                result.solver_failure_count,
            )
        )
        == 1
    )
