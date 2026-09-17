"""Unit tests for analyses/mass_properties.py (Phase 24 / BUDGET-03)."""
from __future__ import annotations

import math

import pytest

from analyses.mass_properties import compute_cog
from analyses.types import MassPropertiesResult
from schema.mission_model import GeometryLayout, PayloadBlock, SubsystemCentroids, VehicleBlock


def _build_layout(
    tps_aft: float = 0.04,
    propulsion: float = 0.14,
    eps: float = 0.28,
    adcs: float = 0.42,
    payload: float = 0.55,
    recovery: float = 0.72,
    tps_forward: float = 0.94,
    propellant_tank_centroid: float = 0.18,
) -> GeometryLayout:
    return GeometryLayout(
        reference_datum="aft_heatshield",
        subsystem_centroids=SubsystemCentroids(
            tps_aft=tps_aft,
            propulsion=propulsion,
            eps=eps,
            adcs=adcs,
            payload=payload,
            recovery=recovery,
            tps_forward=tps_forward,
        ),
        propellant_tank_centroid=propellant_tank_centroid,
    )


def _build_vehicle(length_m: float = 1.0) -> VehicleBlock:
    return VehicleBlock(
        diameter_m=0.75,
        length_m=length_m,
        Cd=1.4,
        payload=PayloadBlock(
            mass_kg=2.0,
            volume_m3=0.005,
            biology_min_duration_days=28.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )


class TestComputeCog:
    def test_cog_computation_matches_hand_calc(self) -> None:
        # Hand calc: (2*0.05 + 4*0.50 + 3*0.80 + 1*0.95) / 10.0 = 5.45 / 10.0 = 0.545 m
        layout = _build_layout(
            tps_aft=0.05,
            payload=0.50,
            recovery=0.80,
            tps_forward=0.95,
        )
        vehicle = _build_vehicle(length_m=1.0)
        component_masses = {
            "tps_aft": 2.0,
            "payload": 4.0,
            "recovery": 3.0,
            "tps_forward": 1.0,
        }
        result = compute_cog(vehicle, layout, component_masses, propellant_mass_kg=0.0)
        assert isinstance(result, MassPropertiesResult)
        assert math.isclose(result.cog_from_datum_m, 0.545, abs_tol=1e-9)
        assert math.isclose(result.total_dry_mass_kg, 10.0, abs_tol=1e-9)

    def test_missing_centroid_raises_valueerror(self) -> None:
        layout = _build_layout()
        vehicle = _build_vehicle()
        component_masses = {"foobar": 1.0}
        with pytest.raises(
            ValueError,
            match=r"mass_properties\.compute_cog: no centroid fraction for role='foobar'",
        ):
            compute_cog(vehicle, layout, component_masses, propellant_mass_kg=0.0)

    def test_centroid_fraction_out_of_range_raises_valueerror(self) -> None:
        layout = _build_layout(payload=1.5)
        vehicle = _build_vehicle()
        component_masses = {"payload": 1.0}
        with pytest.raises(ValueError, match=r"must be in \[0\.0, 1\.0\]"):
            compute_cog(vehicle, layout, component_masses, propellant_mass_kg=0.0)

    def test_negative_centroid_raises_valueerror(self) -> None:
        layout = _build_layout(payload=-0.1)
        vehicle = _build_vehicle()
        component_masses = {"payload": 1.0}
        with pytest.raises(ValueError, match=r"must be in \[0\.0, 1\.0\]"):
            compute_cog(vehicle, layout, component_masses, propellant_mass_kg=0.0)

    def test_wet_cog_with_propellant(self) -> None:
        # propellant_tank_centroid=0.18 is aft of the dry CoG; wet CoG should shift aft.
        layout = _build_layout(propellant_tank_centroid=0.18)
        vehicle = _build_vehicle(length_m=1.0)
        component_masses = {
            "tps_aft": 2.0,
            "payload": 4.0,
            "recovery": 3.0,
            "tps_forward": 1.0,
        }
        # Dry CoG (hand-calc): (2*0.04 + 4*0.55 + 3*0.72 + 1*0.94) / 10 = 0.5380 m
        result = compute_cog(vehicle, layout, component_masses, propellant_mass_kg=3.0)
        assert math.isclose(result.total_dry_mass_kg, 10.0, abs_tol=1e-9)
        assert math.isclose(result.total_wet_mass_kg, 13.0, abs_tol=1e-9)
        # propellant_tank_centroid (0.18) < dry CoG → wet CoG aft of dry
        assert result.cog_wet_from_datum_m < result.cog_from_datum_m
        # Exact wet CoG: (5.38 + 3*0.18) / 13 = (5.38 + 0.54) / 13 = 0.4554 m
        expected_wet = (
            (2 * 0.04 + 4 * 0.55 + 3 * 0.72 + 1 * 0.94) + 3.0 * 0.18
        ) / 13.0
        assert math.isclose(result.cog_wet_from_datum_m, expected_wet, abs_tol=1e-9)

    def test_wet_cog_equals_dry_when_no_propellant(self) -> None:
        layout = _build_layout()
        vehicle = _build_vehicle(length_m=1.0)
        component_masses = {
            "tps_aft": 2.0,
            "payload": 4.0,
            "recovery": 3.0,
            "tps_forward": 1.0,
        }
        result = compute_cog(vehicle, layout, component_masses, propellant_mass_kg=0.0)
        assert math.isclose(
            result.cog_wet_from_datum_m, result.cog_from_datum_m, abs_tol=1e-12
        )
        assert math.isclose(
            result.total_wet_mass_kg, result.total_dry_mass_kg, abs_tol=1e-12
        )

    def test_cp_fields_are_none(self) -> None:
        layout = _build_layout()
        vehicle = _build_vehicle()
        component_masses = {"payload": 1.0}
        result = compute_cog(vehicle, layout, component_masses, propellant_mass_kg=0.0)
        assert result.cog_margin_m is None
        assert result.cp_from_datum_m is None

    def test_zero_propulsion_architecture(self) -> None:
        # Stage_Ride / Hosted_IOD pattern: propulsion=0.0 mass with propulsion centroid=0.0.
        # Even though propulsion appears as a role, mass=0.0 skips the centroid lookup
        # and contributes nothing to the CoG numerator/denominator.
        layout = _build_layout(propulsion=0.0, propellant_tank_centroid=0.0)
        vehicle = _build_vehicle(length_m=1.0)
        component_masses = {
            "tps_aft": 2.0,
            "propulsion": 0.0,
            "payload": 4.0,
            "tps_forward": 1.0,
        }
        result = compute_cog(vehicle, layout, component_masses, propellant_mass_kg=0.0)
        # CoG should be computed from non-zero subsystems only: (2*0.04 + 4*0.55 + 1*0.94) / 7
        expected_dry = (2 * 0.04 + 4 * 0.55 + 1 * 0.94) / 7.0
        assert math.isclose(result.cog_from_datum_m, expected_dry, abs_tol=1e-9)
        assert math.isclose(result.total_dry_mass_kg, 7.0, abs_tol=1e-9)
        # wet == dry because propellant_mass_kg=0.0
        assert math.isclose(
            result.cog_wet_from_datum_m, result.cog_from_datum_m, abs_tol=1e-12
        )

    def test_propellant_tank_centroid_out_of_range_raises_valueerror(self) -> None:
        # T-24-04 mitigation: propellant_tank_centroid must also be range-validated.
        layout = _build_layout(propellant_tank_centroid=1.2)
        vehicle = _build_vehicle()
        component_masses = {"payload": 1.0}
        with pytest.raises(
            ValueError,
            match=r"propellant_tank_centroid.*must be in \[0\.0, 1\.0\]",
        ):
            compute_cog(vehicle, layout, component_masses, propellant_mass_kg=1.0)

    def test_zero_total_dry_mass_raises_valueerror(self) -> None:
        # T-24-06 mitigation: explicit guard against division by zero.
        layout = _build_layout()
        vehicle = _build_vehicle()
        component_masses = {"payload": 0.0, "tps_aft": 0.0}
        with pytest.raises(ValueError, match="total dry mass must be > 0"):
            compute_cog(vehicle, layout, component_masses, propellant_mass_kg=0.0)
