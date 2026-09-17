from __future__ import annotations

import pytest

from analyses.astrodynamics.recovery_targeting import compute_recovery_targeting

AZORES_BOUNDARY = (
    (36.10, -24.95),
    (36.10, -24.35),
    (36.60, -24.35),
    (36.60, -24.95),
)


def test_selected_orbit_drives_access_and_target_geometry() -> None:
    result = compute_recovery_targeting(
        orbit_alt_km=525.0,
        inclination_deg=97.5,
        recovery_lat_deg=36.35,
        recovery_lon_deg=-24.65,
        recovery_radius_km=30.0,
        recovery_boundary=AZORES_BOUNDARY,
        entry_downrange_km=1050.0,
        coast_duration_min=47.0,
        north_offsets_m=(0.0, 1_000.0, -1_000.0),
        east_offsets_m=(0.0, 1_000.0, -1_000.0),
        ellipse_major_sigma_m=1_000.0,
        ellipse_minor_sigma_m=500.0,
        delta_v_margin_ms=20.0,
    )

    assert result.plane_access is True
    assert result.plane_access_margin_deg == pytest.approx(46.15)
    assert result.orbit_period_min == pytest.approx(95.2, rel=0.02)
    assert result.nominal_opportunities_per_day == 2
    assert result.eip_lat_deg != pytest.approx(result.recovery_lat_deg)
    assert result.burn_lon_deg != pytest.approx(result.eip_lon_deg)
    assert result.containment_probability == 1.0
    assert result.containment_pass is True
    assert result.targeting_closed is False


def test_low_inclination_orbit_cannot_reach_azores_plane() -> None:
    result = compute_recovery_targeting(
        orbit_alt_km=500.0,
        inclination_deg=28.5,
        recovery_lat_deg=36.35,
        recovery_lon_deg=-24.65,
        recovery_radius_km=30.0,
        entry_downrange_km=900.0,
        coast_duration_min=42.0,
    )

    assert result.plane_access is False
    assert result.plane_access_margin_deg < 0.0
    assert result.nominal_opportunities_per_day == 0
    assert result.nominal_opportunity_spacing_hr is None


def test_targeting_only_closes_with_state_authority_guidance_and_margins() -> None:
    result = compute_recovery_targeting(
        orbit_alt_km=500.0,
        inclination_deg=45.0,
        recovery_lat_deg=36.35,
        recovery_lon_deg=-24.65,
        recovery_radius_km=30.0,
        recovery_boundary=AZORES_BOUNDARY,
        entry_downrange_km=900.0,
        coast_duration_min=42.0,
        north_offsets_m=(0.0, 500.0, -500.0),
        east_offsets_m=(0.0, 500.0, -500.0),
        ellipse_major_sigma_m=500.0,
        ellipse_minor_sigma_m=250.0,
        delta_v_margin_ms=15.0,
        launch_raan_deg=120.0,
        launch_epoch_utc="2027-06-01T12:00:00Z",
        launch_argument_of_latitude_deg=15.0,
        recovery_zone_authority_confirmed=True,
        guidance_dispersion_qualified=True,
    )

    assert result.missing_launch_state_fields == ()
    assert result.propulsion_margin_pass is True
    assert result.targeting_closed is True


def test_polygon_not_radius_controls_declared_zone_containment() -> None:
    result = compute_recovery_targeting(
        orbit_alt_km=525.0,
        inclination_deg=97.5,
        recovery_lat_deg=36.35,
        recovery_lon_deg=-24.65,
        recovery_radius_km=100.0,
        recovery_boundary=AZORES_BOUNDARY,
        entry_downrange_km=1050.0,
        coast_duration_min=47.0,
        north_offsets_m=(0.0, 40_000.0),
        east_offsets_m=(0.0, 0.0),
    )

    assert result.containment_probability == pytest.approx(0.5)
    assert result.containment_pass is False
