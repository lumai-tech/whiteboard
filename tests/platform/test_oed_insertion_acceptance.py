"""Unit coverage for the selected-product P2/P3 insertion acceptance grid."""

from __future__ import annotations

from pathlib import Path

import yaml

from analyses.astrodynamics.oed_acceptance import screen_insertion_acceptance_grid
from schema.oed import CoarseEntryCorridor, FiniteBurnScreeningRequest, LaunchInsertionEnvelope


def _azores_request() -> FiniteBurnScreeningRequest:
    raw = yaml.safe_load(
        Path("data/scenarios/hosted_reentry.controlled_recovery_azores_synthetic.yaml").read_text()
    )
    phase = next(item for item in raw["phases"] if item["id"] == "p_service_deorbit")
    return FiniteBurnScreeningRequest.model_validate(phase["state"]["finite_burn_screening"])


def _bandwagon_envelope() -> LaunchInsertionEnvelope:
    return LaunchInsertionEnvelope(
        vehicle_tag="falcon9_bandwagon",
        vehicle_name="Falcon 9 Bandwagon (mid-inclination rideshare)",
        catalogue_source="data/catalogue/launch/falcon9_bandwagon.yaml",
        inclination_min_deg=45.0,
        inclination_nominal_deg=45.0,
        inclination_max_deg=45.0,
        altitude_min_km=450.0,
        altitude_nominal_km=500.0,
        altitude_max_km=550.0,
    )


def test_bandwagon_fixed_inclination_keeps_all_three_labelled_columns() -> None:
    grid = screen_insertion_acceptance_grid(
        request=_azores_request(),
        launch_envelope=_bandwagon_envelope(),
        recovery_site_id="synthetic:azores_region_demo_v0",
        reference_radius_m=6_378_137.0,
    )

    assert len(grid.cells) == 9
    assert {cell.inclination_deg for cell in grid.cells} == {45.0}
    assert {cell.altitude_km for cell in grid.cells} == {450.0, 500.0, 550.0}
    assert [cell.inclination_axis for cell in grid.cells[:3]] == ["minimum", "nominal", "maximum"]
    assert all(cell.attempted_opportunity_count > 0 for cell in grid.cells)
    assert grid.reachable_cell_count == 3
    assert not grid.whole_envelope_disqualified


def test_grid_marks_a_wholly_unreachable_product_envelope_disqualified() -> None:
    request = _azores_request().model_copy(
        update={
            "corridor": CoarseEntryCorridor(
                minimum_latitude_deg=60.0,
                maximum_latitude_deg=70.0,
                central_longitude_deg=-20.4,
                longitude_half_width_deg=35.0,
            )
        }
    )
    grid = screen_insertion_acceptance_grid(
        request=request,
        launch_envelope=_bandwagon_envelope(),
        recovery_site_id="synthetic:azores_region_demo_v0",
        reference_radius_m=6_378_137.0,
    )

    assert grid.reachable_cell_count == 0
    assert grid.whole_envelope_disqualified
    assert {cell.status for cell in grid.cells} == {"disqualified"}
