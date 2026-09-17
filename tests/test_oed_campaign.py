"""Focused contract coverage for the synthetic landing-targeting campaign."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

import analyses.astrodynamics.oed_campaign as campaign
from analyses.astrodynamics.oed_targeting import LandingTargetingContext, LandingTargetingSelection
from schema.oed import (
    EntryVehicleModel,
    EnvironmentModel,
    FiniteBurnScreeningRequest,
    FlatTerrainModel,
    LaunchInsertionEnvelope,
    ParachuteDescentSystem,
    CoarseEntryCorridor,
    RecoveryAreaModel,
    StateVectorTargetingCandidate,
    StateVectorTargetingRequest,
    WindLayer,
)


def _campaign_inputs() -> tuple[StateVectorTargetingRequest, LandingTargetingContext]:
    scenario = yaml.safe_load(
        Path("data/scenarios/hosted_reentry.controlled_recovery_azores_targeting_synthetic.yaml").read_text()
    )
    phase = next(item for item in scenario["phases"] if item["id"] == "p_service_deorbit")["state"]
    entry = phase["geographic_entry"]
    descent = phase["geographic_descent"]
    request = StateVectorTargetingRequest.model_validate(phase["state_vector_targeting"])
    return request, LandingTargetingContext(
        body_id=request.body_id,
        corridor=CoarseEntryCorridor.model_validate(phase["finite_burn_screening"]["corridor"]),
        vehicle=EntryVehicleModel.model_validate(entry["vehicle"]),
        environment=EnvironmentModel.model_validate(entry["environment"]),
        descent_system=ParachuteDescentSystem.model_validate(descent["descent_system"]),
        wind_mode=descent["wind_mode"],
        wind_layers=tuple(WindLayer.model_validate(value) for value in descent["wind_layers"]),
        wind_maturity=descent["wind_maturity"],
        wind_source=descent["wind_source"],
        wind_limitations=tuple(descent.get("wind_limitations", ())),
        terrain=FlatTerrainModel.model_validate(descent["terrain"]),
        recovery_area=RecoveryAreaModel.model_validate(descent["recovery_area"]),
    )


def _launch_envelope() -> LaunchInsertionEnvelope:
    return LaunchInsertionEnvelope(
        vehicle_tag="test_product",
        vehicle_name="Test product",
        catalogue_source="test/catalogue.yaml",
        altitude_min_km=400.0,
        altitude_nominal_km=500.0,
        altitude_max_km=600.0,
        inclination_min_deg=45.0,
        inclination_nominal_deg=45.0,
        inclination_max_deg=45.0,
    )


def test_campaign_collapses_coincident_catalogue_axes_to_one_nominal_cell() -> None:
    assert campaign.campaign_axis_points(45.0, 45.0, 45.0) == (("nominal", 45.0),)
    assert campaign.campaign_axis_points(400.0, 500.0, 600.0) == (
        ("minimum", 400.0),
        ("nominal", 500.0),
        ("maximum", 600.0),
    )


def test_campaign_cell_keeps_product_cells_isolated_and_reports_a_landing_outcome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request, context = _campaign_inputs()
    candidate = StateVectorTargetingCandidate(
        burn_epoch_utc=request.initial_state.epoch_utc,
        commanded_delta_v_m_s=120.0,
        in_plane_pointing_offset_deg=0.0,
        burn_direction_rtn_unit_vector=(0.0, -1.0, 0.0),
        burn_duration_s=60.0,
        delivered_delta_v_m_s=120.0,
        eip_state=request.initial_state,
        eip_latitude_deg=55.0,
        eip_longitude_deg=-20.0,
        target_miss_m=900_000.0,
        search_stage="coarse",
        touchdown_latitude_deg=38.0,
        touchdown_longitude_deg=-35.0,
        touchdown_target_miss_m=850_000.0,
        touchdown_inside_permitted_area=False,
        touchdown_exclusion_violated=False,
    )
    monkeypatch.setattr(
        campaign,
        "target_landing_state_vector",
        lambda **_: LandingTargetingSelection(8, 2, 2, 2, candidate),
    )
    common = {
        "campaign_version": "synthetic-site-vehicle-v1",
        "recovery_site_id": request.recovery_site_id,
        "launch_envelope": _launch_envelope(),
        "inclination_axis": "nominal",
        "inclination_deg": 45.0,
        "synthetic_raan_deg": 30.0,
        "template_request": request,
        "burn_execution": phase_burn_execution(),
        "context": context,
        "reference_radius_m": 6_378_137.0,
    }
    low = campaign.screen_campaign_cell(
        altitude_axis="minimum", altitude_km=400.0, **common
    )
    high = campaign.screen_campaign_cell(
        altitude_axis="maximum", altitude_km=600.0, **common
    )

    assert low.outcome == high.outcome == "target_miss"
    assert low.initial_state != high.initial_state
    assert low.input_sha256 != high.input_sha256
    assert low.local_delta_v_pointing_refinement is True
    assert low.p3_admissible_candidate_count == low.p4_attempted_candidate_count == 2
    assert low.selected_candidate is not None
    assert low.selected_candidate.touchdown_target_miss_m == 850_000.0


def phase_burn_execution():
    scenario = yaml.safe_load(
        Path("data/scenarios/hosted_reentry.controlled_recovery_azores_targeting_synthetic.yaml").read_text()
    )
    phase = next(item for item in scenario["phases"] if item["id"] == "p_service_deorbit")["state"]
    return FiniteBurnScreeningRequest.model_validate(phase["finite_burn_screening"]).burn_execution
