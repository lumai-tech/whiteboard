"""Focused P5 descent/recovery kernel tests."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from analyses.astrodynamics.oed_descent import propagate_geographic_descent
from schema.oed import (
    DescentDeploymentEnvelope,
    EntryVehicleModel,
    EnvironmentModel,
    FlatTerrainModel,
    GeographicDescentRequest,
    GeographicEntryPopulation,
    GeographicEntrySample,
    GeographicEntryTracePoint,
    GeographicVertex,
    ParachuteDescentSystem,
    PassiveStabilityEnvelope,
    RecoveryAreaModel,
    WindLayer,
)


def _environment() -> EnvironmentModel:
    return EnvironmentModel(
        gravitational_parameter_m3_s2=3.986004418e14,
        earth_semi_major_axis_m=6_378_137.0,
        earth_flattening=0.0033528106647474805,
        earth_rotation_rate_rad_s=7.292115e-5,
        sea_level_density_kg_m3=1.226,
        density_scale_height_m=7256.0,
        density_scale=1.0,
        source="test environment",
    )


def _entry_population(*, speed_m_s: float = 171.5, dynamic_pressure_pa: float = 1_000.0) -> GeographicEntryPopulation:
    epoch = datetime(2030, 1, 1, tzinfo=UTC)
    point = GeographicEntryTracePoint(
        time_s=10.0,
        latitude_deg=0.0,
        longitude_deg=0.0,
        altitude_m=1_000.0,
        speed_m_s=speed_m_s,
        flight_path_angle_deg=-90.0,
        downrange_m=0.0,
        crossrange_m=0.0,
        heating_rate_w_m2=0.0,
        dynamic_pressure_pa=dynamic_pressure_pa,
        deceleration_g=0.0,
    )
    sample = GeographicEntrySample(
        lineage_id="case-001",
        eip_epoch_utc=epoch,
        eip_reference_frame="J2000",
        outcome="surface_intercept",
        stability_accepted=True,
        initial_fpa_deg=-2.0,
        initial_speed_m_s=7_800.0,
        end_epoch_utc=epoch,
        trace=(point,),
    )
    vehicle = EntryVehicleModel(
        mass_kg=10.0,
        reference_diameter_m=0.2,
        drag_coefficient=1.5,
        nose_radius_m=0.05,
        stability_envelope=PassiveStabilityEnvelope(
            minimum_fpa_deg=-10.0,
            maximum_fpa_deg=0.0,
            minimum_speed_m_s=7_000.0,
            maximum_speed_m_s=8_000.0,
            source="test stability",
        ),
        source="test vehicle",
    )
    return GeographicEntryPopulation(
        body_id="test_body",
        model_version="test-entry",
        samples=(sample,),
        attempted_sample_count=1,
        surface_intercept_count=1,
        skip_out_count=0,
        duration_limit_exceeded_count=0,
        stability_rejection_count=0,
        solver_failure_count=0,
        vehicle=vehicle,
        environment=_environment(),
        representative_lineage_id="case-001",
    )


def _request(
    *,
    wind_layers: tuple[WindLayer, ...] = (),
    recovery_area: RecoveryAreaModel | None = None,
    speed_m_s: float = 171.5,
    dynamic_pressure_pa: float = 1_000.0,
) -> GeographicDescentRequest:
    envelope = DescentDeploymentEnvelope(
        minimum_altitude_m=1_000.0,
        maximum_altitude_m=1_000.0,
        minimum_mach=0.5,
        maximum_mach=0.5,
        minimum_dynamic_pressure_pa=1_000.0,
        maximum_dynamic_pressure_pa=1_000.0,
    )
    return GeographicDescentRequest(
        body_id="test_body",
        entry_population=_entry_population(
            speed_m_s=speed_m_s,
            dynamic_pressure_pa=dynamic_pressure_pa,
        ),
        descent_system=ParachuteDescentSystem(
            mass_kg=10.0,
            canopy_cda_m2=10.0,
            canopy_rise_time_s=0.0,
            deployment_envelope=envelope,
            integration_step_s=0.1,
            source="test descent system",
        ),
        environment=_environment(),
        wind_mode="calm" if not wind_layers else "layered",
        wind_layers=wind_layers
        or (WindLayer(minimum_altitude_m=0.0, maximum_altitude_m=1_000.0, north_m_s=0.0, east_m_s=0.0),),
        wind_source="test explicit calm wind" if not wind_layers else "test layered wind",
        terrain=FlatTerrainModel(source="test flat terrain"),
        recovery_area=recovery_area
        or RecoveryAreaModel(
            area_id="open-area",
            status="open",
            source="intentionally open test recovery area",
        ),
    )


def _synthetic_area(*, exclusions: tuple[tuple[GeographicVertex, ...], ...] = ()) -> RecoveryAreaModel:
    return RecoveryAreaModel(
        area_id="synthetic-square",
        status="synthetic_test",
        permitted_polygon=(
            GeographicVertex(latitude_deg=-1.0, longitude_deg=-1.0),
            GeographicVertex(latitude_deg=-1.0, longitude_deg=1.0),
            GeographicVertex(latitude_deg=1.0, longitude_deg=1.0),
            GeographicVertex(latitude_deg=1.0, longitude_deg=-1.0),
        ),
        exclusion_polygons=exclusions,
        target=GeographicVertex(latitude_deg=0.0, longitude_deg=0.0),
        eip_back_propagation_distance_min_m=2_050_000.0,
        eip_back_propagation_distance_max_m=2_934_000.0,
        eip_approach_heading_deg=90.0,
        source="synthetic geometry only",
    )


def test_terminal_velocity_and_calm_wind_touchdown() -> None:
    result = propagate_geographic_descent(_request())
    sample = result.samples[0]

    expected_terminal_speed = math.sqrt(2.0 * 10.0 * 9.80665 / (1.226 * 10.0))
    assert sample.outcome == "recovery_geometry_open"
    assert sample.touchdown_speed_m_s == pytest.approx(expected_terminal_speed, abs=0.2)
    assert sample.touchdown_latitude_deg == pytest.approx(0.0, abs=1e-12)
    assert sample.touchdown_longitude_deg == pytest.approx(0.0, abs=1e-12)
    assert result.recovery_linked_eip_envelope.status == "blocked_recovery_geometry_open"


def test_constant_wind_drift_is_time_integral() -> None:
    result = propagate_geographic_descent(
        _request(
            wind_layers=(WindLayer(minimum_altitude_m=0.0, maximum_altitude_m=2_000.0, north_m_s=3.0, east_m_s=-4.0),)
        )
    )
    sample = result.samples[0]

    assert sample.wind_drift_north_m == pytest.approx(3.0 * sample.touchdown_time_s - 30.0, abs=0.3)
    assert sample.wind_drift_east_m == pytest.approx(-4.0 * sample.touchdown_time_s + 40.0, abs=0.3)


def test_deployment_boundaries_are_inclusive_and_combined() -> None:
    accepted = propagate_geographic_descent(_request())
    rejected = propagate_geographic_descent(_request(speed_m_s=171.51))

    assert accepted.samples[0].outcome == "recovery_geometry_open"
    assert rejected.samples[0].outcome == "deployment_envelope_missed"


def test_polygon_keep_out_and_recovery_linked_eip_envelope() -> None:
    inside = propagate_geographic_descent(_request(recovery_area=_synthetic_area()))
    excluded = propagate_geographic_descent(
        _request(
            recovery_area=_synthetic_area(
                exclusions=(
                    (
                        GeographicVertex(latitude_deg=-0.1, longitude_deg=-0.1),
                        GeographicVertex(latitude_deg=-0.1, longitude_deg=0.1),
                        GeographicVertex(latitude_deg=0.1, longitude_deg=0.1),
                        GeographicVertex(latitude_deg=0.1, longitude_deg=-0.1),
                    ),
                )
            )
        )
    )

    assert inside.samples[0].outcome == "touchdown_inside_permitted_area"
    assert excluded.samples[0].outcome == "touchdown_outside_permitted_area"
    assert inside.recovery_linked_eip_envelope.status == "derived"
    assert len(inside.recovery_linked_eip_envelope.vertices) == 8


def test_dateline_polygon_is_normalised_without_global_fallback() -> None:
    area = RecoveryAreaModel(
        area_id="synthetic-dateline",
        status="synthetic_test",
        permitted_polygon=(
            GeographicVertex(latitude_deg=-1.0, longitude_deg=179.0),
            GeographicVertex(latitude_deg=-1.0, longitude_deg=-179.0),
            GeographicVertex(latitude_deg=1.0, longitude_deg=-179.0),
            GeographicVertex(latitude_deg=1.0, longitude_deg=179.0),
        ),
        target=GeographicVertex(latitude_deg=0.0, longitude_deg=180.0),
        eip_back_propagation_distance_min_m=2_050_000.0,
        eip_back_propagation_distance_max_m=2_934_000.0,
        eip_approach_heading_deg=90.0,
        source="synthetic dateline geometry only",
    )
    request = _request(recovery_area=area)
    entry = request.entry_population.samples[0].model_copy(
        update={"trace": (request.entry_population.samples[0].trace[0].model_copy(update={"longitude_deg": -180.0}),)}
    )
    result = propagate_geographic_descent(
        request.model_copy(
            update={"entry_population": request.entry_population.model_copy(update={"samples": (entry,)})}
        )
    )

    assert result.samples[0].outcome == "touchdown_inside_permitted_area"


def test_wind_layers_reject_an_interior_gap() -> None:
    with pytest.raises(ValueError, match="contiguous"):
        _request(
            wind_layers=(
                WindLayer(minimum_altitude_m=0.0, maximum_altitude_m=500.0, north_m_s=0.0, east_m_s=0.0),
                WindLayer(minimum_altitude_m=600.0, maximum_altitude_m=1_000.0, north_m_s=0.0, east_m_s=0.0),
            )
        )


def test_selected_scenario_limitations_remain_complete_sentences() -> None:
    scenario = yaml.safe_load(Path("data/scenarios/hosted_reentry.controlled_land_recovery.yaml").read_text())
    state = next(phase["state"] for phase in scenario["phases"] if phase["id"] == "p_service_deorbit")
    limitations: list[str] = []

    def collect(value: object) -> None:
        if isinstance(value, dict):
                for key, item in value.items():
                    if key in {"limitations", "wind_limitations", "source", "wind_source"}:
                        limitations.extend(item if isinstance(item, list) else [item])
                else:
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(state)
    assert all(item[:1].isupper() and item.endswith(".") for item in limitations)
