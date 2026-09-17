from __future__ import annotations

import pytest

from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
    THERMAL_FIDELITY_ASSERTED_PROFILE,
    resolve_thermal_fidelity,
    selectable_thermal_fidelities,
    thermal_fidelity_metadata,
)
from analyses.thermal_orbital import HostBoundaryProvider, HostProfile, StandardCase
from analyses.thermal_orbital import (
    BOUNDARY_PROVIDER_AEROHEATING,
    BOUNDARY_PROVIDER_FREE_SURFACE_FLUX,
    BOUNDARY_PROVIDER_HOST_REGULATED,
    BOUNDARY_PROVIDER_PROVIDER_SUPPLIED,
    HostBoundaryOptics,
    resolve_provider_kind,
)
from schema.scenario_model import ScenarioFeature


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "  ",
        "asserted",
        "rung0",
        "analytic",
        "rung1",
        "legacy-token",
    ],
)
def test_resolve_thermal_fidelity_is_total(raw: str | None) -> None:
    selection = resolve_thermal_fidelity(raw)
    assert selection.effective_method in selectable_thermal_fidelities()
    if raw in {None, "", "  ", "legacy-token"}:
        assert selection.effective_method == THERMAL_FIDELITY_ASSERTED_PROFILE


def test_thermal_fidelity_metadata_is_declared_for_each_rung() -> None:
    for method in selectable_thermal_fidelities():
        metadata = thermal_fidelity_metadata(method)
        assert metadata.method_id == method
        assert metadata.fidelity_rung.startswith("rung ")
        assert len(metadata.physics_claims) > 0
        assert len(metadata.limitations) > 0
        assert len(metadata.required_inputs) > 0


def test_analytic_fidelity_metadata_mentions_hosted_range_and_sourced_optics() -> None:
    metadata = thermal_fidelity_metadata(THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX)
    claims_blob = " ".join(metadata.physics_claims).lower()
    limits_blob = " ".join(metadata.limitations).lower()
    assert "declared host-interface" in claims_blob
    assert "sourced optics" in claims_blob
    assert "radiator area" in limits_blob


def test_host_boundary_provider_asserted_rung_returns_case_profile() -> None:
    case = StandardCase(
        case_id="C2",
        name="Steady cold survival",
        host_profile=HostProfile(mean_K=263.15, amplitude_K=0.0, period_s=0.0),
        operating_mode="SAFE",
        heater_enabled=False,
        duration_s=3600.0,
        initial_T_K=310.15,
    )
    provider = HostBoundaryProvider(THERMAL_FIDELITY_ASSERTED_PROFILE)
    boundary = provider.boundary_for(
        case,
        orbit_altitude_km=550.0,
        inclination_deg=45.0,
    )
    assert boundary.host_profile_source == "asserted_profile"
    assert boundary.host_profile.mean_K == pytest.approx(263.15)
    assert boundary.host_profile.amplitude_K == pytest.approx(0.0)
    assert boundary.provider_kind is None
    assert boundary.boundary_source == "asserted_profile"


def test_host_boundary_provider_analytic_rung_tracks_attitude_and_beta() -> None:
    case = StandardCase(
        case_id="X2",
        name="Cyclic cold operating",
        host_profile=HostProfile(mean_K=283.15, amplitude_K=10.0, period_s=5400.0),
        operating_mode="SAFE",
        heater_enabled=False,
        duration_s=3600.0,
        initial_T_K=310.15,
    )
    attitude_provider = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        beta_override_deg=20.0,
    )
    nadir = attitude_provider.boundary_for(
        case,
        orbit_altitude_km=550.0,
        inclination_deg=45.0,
        attitude="nadir",
    )
    sun_pointing = attitude_provider.boundary_for(
        case,
        orbit_altitude_km=550.0,
        inclination_deg=45.0,
        attitude="sun_pointing",
    )
    assert nadir.host_profile_source == "analytic_orbital_flux"
    assert sun_pointing.host_profile_source == "analytic_orbital_flux"
    assert nadir.provider_kind == BOUNDARY_PROVIDER_FREE_SURFACE_FLUX
    assert sun_pointing.provider_kind == BOUNDARY_PROVIDER_FREE_SURFACE_FLUX
    assert nadir.attitude == "nadir"
    assert sun_pointing.attitude == "sun_pointing"
    assert sun_pointing.host_profile.mean_K > nadir.host_profile.mean_K

    low_beta = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        beta_override_deg=5.0,
    ).boundary_for(case, orbit_altitude_km=550.0, inclination_deg=45.0, attitude="nadir")
    high_beta = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        beta_override_deg=60.0,
    ).boundary_for(case, orbit_altitude_km=550.0, inclination_deg=45.0, attitude="nadir")
    assert low_beta.eclipse_fraction is not None
    assert high_beta.eclipse_fraction is not None
    assert low_beta.eclipse_fraction > high_beta.eclipse_fraction


def test_resolve_provider_kind_maps_features_and_phase() -> None:
    assert resolve_provider_kind(features=frozenset({ScenarioFeature.uses_host_regulated_thermal}), phase="on_orbit") == BOUNDARY_PROVIDER_HOST_REGULATED
    assert resolve_provider_kind(features=frozenset({ScenarioFeature.uses_free_surface_thermal}), phase="on_orbit") == BOUNDARY_PROVIDER_FREE_SURFACE_FLUX
    assert resolve_provider_kind(features=frozenset({ScenarioFeature.uses_provider_supplied_service}), phase="on_orbit") == BOUNDARY_PROVIDER_PROVIDER_SUPPLIED
    assert resolve_provider_kind(features=frozenset({ScenarioFeature.uses_host_regulated_thermal}), phase="entry") == BOUNDARY_PROVIDER_AEROHEATING
    assert resolve_provider_kind(features=frozenset({ScenarioFeature.uses_free_surface_thermal}), phase="attached") == BOUNDARY_PROVIDER_PROVIDER_SUPPLIED


def test_host_regulated_provider_uses_declared_interface_range_when_available() -> None:
    case = StandardCase(
        case_id="H1",
        name="Steady hot operational",
        host_profile=HostProfile(mean_K=313.15, amplitude_K=0.0, period_s=0.0),
        operating_mode="SCI_H",
        heater_enabled=True,
        duration_s=3600.0,
        initial_T_K=310.15,
    )
    provider = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        features=frozenset({ScenarioFeature.uses_host_regulated_thermal}),
        host_interface_min_K=283.15,
        host_interface_max_K=303.15,
    )
    boundary = provider.boundary_for(case, orbit_altitude_km=550.0, inclination_deg=45.0, phase="on_orbit")
    assert boundary.provider_kind == BOUNDARY_PROVIDER_HOST_REGULATED
    assert boundary.boundary_source == "host_interface_declared"
    assert boundary.host_authority_state == "sourced"
    assert boundary.host_profile.mean_K == pytest.approx(293.15)
    assert boundary.host_profile.amplitude_K == pytest.approx(10.0)


def test_host_regulated_provider_falls_back_to_asserted_profile_when_unsourced() -> None:
    case = StandardCase(
        case_id="H1",
        name="Steady hot operational",
        host_profile=HostProfile(mean_K=313.15, amplitude_K=0.0, period_s=0.0),
        operating_mode="SCI_H",
        heater_enabled=True,
        duration_s=3600.0,
        initial_T_K=310.15,
    )
    provider = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        features=frozenset({ScenarioFeature.uses_host_regulated_thermal}),
    )
    boundary = provider.boundary_for(case, orbit_altitude_km=550.0, inclination_deg=45.0, phase="on_orbit")
    assert boundary.provider_kind == BOUNDARY_PROVIDER_HOST_REGULATED
    assert boundary.boundary_source == "host_interface_asserted_fallback"
    assert boundary.host_authority_state == "open"
    assert boundary.host_profile.mean_K == pytest.approx(case.host_profile.mean_K)
    assert boundary.host_profile.amplitude_K == pytest.approx(case.host_profile.amplitude_K)


def test_free_surface_flux_provider_cools_with_larger_radiator_area() -> None:
    case = StandardCase(
        case_id="X2",
        name="Cyclic cold operating",
        host_profile=HostProfile(mean_K=283.15, amplitude_K=10.0, period_s=5400.0),
        operating_mode="SAFE",
        heater_enabled=False,
        duration_s=3600.0,
        initial_T_K=310.15,
    )
    low_radiator = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        features=frozenset({ScenarioFeature.uses_free_surface_thermal}),
        optics=HostBoundaryOptics(radiator_area_m2=0.0),
        beta_override_deg=20.0,
    ).boundary_for(case, orbit_altitude_km=550.0, inclination_deg=45.0, attitude="nadir", phase="on_orbit")
    high_radiator = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        features=frozenset({ScenarioFeature.uses_free_surface_thermal}),
        optics=HostBoundaryOptics(radiator_area_m2=0.03),
        beta_override_deg=20.0,
    ).boundary_for(case, orbit_altitude_km=550.0, inclination_deg=45.0, attitude="nadir", phase="on_orbit")
    assert low_radiator.provider_kind == BOUNDARY_PROVIDER_FREE_SURFACE_FLUX
    assert high_radiator.provider_kind == BOUNDARY_PROVIDER_FREE_SURFACE_FLUX
    assert high_radiator.host_profile.mean_K < low_radiator.host_profile.mean_K


def test_free_surface_flux_amplitude_scales_with_eclipse_presence() -> None:
    case = StandardCase(
        case_id="X2",
        name="Cyclic cold operating",
        host_profile=HostProfile(mean_K=283.15, amplitude_K=10.0, period_s=5400.0),
        operating_mode="SAFE",
        heater_enabled=False,
        duration_s=3600.0,
        initial_T_K=310.15,
    )
    provider = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        features=frozenset({ScenarioFeature.uses_free_surface_thermal}),
        optics=HostBoundaryOptics(radiator_area_m2=0.08),
    )
    low_beta = provider.boundary_for(
        case,
        orbit_altitude_km=550.0,
        inclination_deg=45.0,
        attitude="nadir",
    )
    high_beta = HostBoundaryProvider(
        THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
        features=frozenset({ScenarioFeature.uses_free_surface_thermal}),
        optics=HostBoundaryOptics(radiator_area_m2=0.08),
        beta_override_deg=89.0,
    ).boundary_for(
        case,
        orbit_altitude_km=550.0,
        inclination_deg=45.0,
        attitude="nadir",
    )
    assert low_beta.eclipse_fraction is not None
    assert high_beta.eclipse_fraction is not None
    assert low_beta.host_eq_sunlit_K is not None
    assert low_beta.host_eq_eclipse_K is not None
    assert high_beta.host_eq_sunlit_K is not None
    assert high_beta.host_eq_eclipse_K is not None
    low_raw_half = 0.5 * (low_beta.host_eq_sunlit_K - low_beta.host_eq_eclipse_K)
    high_raw_half = 0.5 * (high_beta.host_eq_sunlit_K - high_beta.host_eq_eclipse_K)
    low_scale = 4.0 * low_beta.eclipse_fraction * (1.0 - low_beta.eclipse_fraction)
    high_scale = 4.0 * high_beta.eclipse_fraction * (1.0 - high_beta.eclipse_fraction)
    assert low_beta.host_profile.amplitude_K == pytest.approx(low_raw_half * low_scale, abs=1e-6)
    assert high_beta.host_profile.amplitude_K == pytest.approx(high_raw_half * high_scale, abs=1e-6)
    assert high_beta.host_profile.amplitude_K < low_beta.host_profile.amplitude_K
    assert high_beta.host_profile.amplitude_K < 1.0
