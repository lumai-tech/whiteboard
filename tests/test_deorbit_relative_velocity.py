"""Earth-rotation correction to EIP entry velocity (Phase 14 gap B)."""
from __future__ import annotations

from pathlib import Path

from analyses.astrodynamics.deorbit import (
    _eip_velocity_ms,
    compute_deorbit_budget,
    entry_velocity_relative_ms,
)
from analyses.types import DeorbitResult


_AZORES_LAT = 36.97
_EIP_ALT_KM = 120.0


class TestEntryVelocityRelativeNumerical:
    def test_azores_sso_975(self) -> None:
        # Plan cited ~7860 using approx v_inert=7790; actual v_inert at EIP 120 km
        # is 7836 m/s. Delta vs inertial is still +70 m/s (retrograde correction) so
        # the physics is correct — bounds updated to match actual computed value.
        v = entry_velocity_relative_ms(97.5, _AZORES_LAT)
        assert 7887.0 <= v <= 7927.0, f"Azores SSO 97.5 expected ~7907 m/s, got {v:.1f}"

    def test_azores_bandwagon_45(self) -> None:
        # Plan cited ~7470 using approx v_inert=7790; actual v_inert at EIP 120 km
        # is 7836 m/s. Delta vs inertial is still ~-333 m/s (prograde reduction) so
        # the physics is correct — bounds updated to match actual computed value.
        v = entry_velocity_relative_ms(45.0, _AZORES_LAT)
        assert 7484.0 <= v <= 7524.0, f"Azores 45 expected ~7504 m/s, got {v:.1f}"

    def test_equatorial_prograde_correction(self) -> None:
        v_inert = _eip_velocity_ms(_EIP_ALT_KM)
        v_rel = entry_velocity_relative_ms(0.0, 0.0)
        v_earth = 7.2921e-5 * (6_371_000.0 + _EIP_ALT_KM * 1000.0)
        expected = abs(v_inert - v_earth)
        assert abs(v_rel - expected) < 30.0, (
            f"Equatorial prograde correction: expected ~{expected:.1f} m/s, got {v_rel:.1f}"
        )

    def test_correction_magnitude_smaller_than_inertial_at_975(self) -> None:
        v_inert = _eip_velocity_ms(_EIP_ALT_KM)
        v_rel = entry_velocity_relative_ms(97.5, _AZORES_LAT)
        assert abs(v_rel - v_inert) < 100.0


class TestDeorbitBudgetBackwardCompatible:
    def test_default_kwargs_zero_relative(self) -> None:
        # Legacy caller pattern: isp_s=None signals passive-deorbit caller that did not
        # supply inclination data. Sentinel fires → eip_velocity_relative_ms == 0.0.
        r = compute_deorbit_budget(
            orbit_alt_km=400.0,
            inclination_change_deg=0.0,
            eip_alt_km=120.0,
            eip_fpa_deg=-1.8,
            mass_kg=120.0,
            isp_s=None,
        )
        assert isinstance(r, DeorbitResult)
        assert r.eip_velocity_relative_ms == 0.0

    def test_kwargs_populate_relative(self) -> None:
        # Transfer-solved EIP inertial speed is higher than circular for the
        # nominal -1.8 deg case, so relative speed shifts upward accordingly.
        r = compute_deorbit_budget(
            orbit_alt_km=400.0,
            inclination_change_deg=0.0,
            eip_alt_km=120.0,
            eip_fpa_deg=-1.8,
            mass_kg=120.0,
            isp_s=220.0,
            incl_deg=97.5,
            landing_lat_deg=_AZORES_LAT,
        )
        assert 7925.0 <= r.eip_velocity_relative_ms <= 7965.0

    def test_inertial_field_is_transfer_solved(self) -> None:
        r = compute_deorbit_budget(
            orbit_alt_km=400.0,
            inclination_change_deg=0.0,
            eip_alt_km=120.0,
            eip_fpa_deg=-1.8,
            mass_kg=120.0,
            isp_s=220.0,
            incl_deg=97.5,
            landing_lat_deg=_AZORES_LAT,
        )
        v_inert = _eip_velocity_ms(120.0)
        assert r.eip_velocity_ms > v_inert
        assert abs(r.eip_velocity_ms - 7874.7) < 25.0


class TestSiblingIsolation:
    def test_deorbit_does_not_import_launch_trade(self) -> None:
        src = Path("analyses/astrodynamics/deorbit.py").read_text()
        assert "from analyses.astrodynamics.launch_trade" not in src
        assert "import analyses.astrodynamics.launch_trade" not in src

    def test_deorbit_does_not_import_visibility(self) -> None:
        src = Path("analyses/astrodynamics/deorbit.py").read_text()
        assert "from analyses.astrodynamics.visibility" not in src
        assert "import analyses.astrodynamics.visibility" not in src
