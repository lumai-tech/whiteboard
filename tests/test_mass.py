"""Unit tests for knowledge/mass.py."""
from __future__ import annotations

import pytest

from analyses.structures.mass import (
    ballistic_coefficient_check,
    closed_loop,
    recovery_parachute,
    structural_mass,
)


class TestRecoveryParachute:
    def test_chute_area_positive(self) -> None:
        result = recovery_parachute(50.0, 8.0)
        assert result.chute_area_m2 > 0.0

    def test_recovery_mass_includes_fixed_hardware(self) -> None:
        # recovery_mass = area × 0.12 + 1.5 kg fixed hardware
        result = recovery_parachute(50.0, 8.0)
        assert result.recovery_mass_kg > 1.5

    def test_recovery_mass_formula(self) -> None:
        result = recovery_parachute(50.0, 8.0)
        expected = result.chute_area_m2 * 0.12 + 1.5
        assert result.recovery_mass_kg == pytest.approx(expected, rel=1e-9)

    def test_heavier_vehicle_needs_larger_chute(self) -> None:
        r_light = recovery_parachute(20.0, 8.0)
        r_heavy = recovery_parachute(80.0, 8.0)
        assert r_heavy.chute_area_m2 > r_light.chute_area_m2

    def test_lower_terminal_velocity_needs_larger_chute(self) -> None:
        r_fast = recovery_parachute(50.0, 10.0)
        r_slow = recovery_parachute(50.0, 5.0)
        assert r_slow.chute_area_m2 > r_fast.chute_area_m2

    def test_cd_chute_is_1p5(self) -> None:
        # Verify Cd=1.5 (ringsail): A = 2mg/(ρ·Cd·v²)
        m, v = 50.0, 8.0
        g0, rho_sl = 9.80665, 1.226
        expected_area = (2 * m * g0) / (rho_sl * 1.5 * v ** 2)
        result = recovery_parachute(m, v)
        assert result.chute_area_m2 == pytest.approx(expected_area, rel=1e-6)


class TestStructuralMass:
    def test_returns_positive(self) -> None:
        s = structural_mass(20.0, 5.0, 0.18)
        assert s > 0.0

    def test_scales_with_masses(self) -> None:
        s1 = structural_mass(20.0, 5.0, 0.18)
        s2 = structural_mass(40.0, 10.0, 0.18)
        assert s2 == pytest.approx(2 * s1, rel=1e-9)

    def test_higher_frac_gives_more_struct(self) -> None:
        s_low = structural_mass(20.0, 5.0, 0.10)
        s_high = structural_mass(20.0, 5.0, 0.30)
        assert s_high > s_low


class TestClosedLoop:
    def test_converges(self) -> None:
        import math
        area = math.pi * 0.0625  # D=0.5m
        result = closed_loop(
            fixed_mass_kg=13.5,  # payload+avionics+battery+tps
            tps_mass_kg=5.0,
            cd=1.05,
            ref_area_m2=area,
            entry_mass_kg=50.0,
        )
        assert result.mass_closure_ok is True

    def test_workbook_struct_formula(self) -> None:
        import math
        area = math.pi * 0.0625
        entry_mass = 50.0
        struct_frac = 0.18
        result = closed_loop(
            fixed_mass_kg=13.5,
            tps_mass_kg=5.0,
            cd=1.05,
            ref_area_m2=area,
            struct_mass_frac=struct_frac,
            entry_mass_kg=entry_mass,
        )
        # struct = frac × entry_mass (non-circular workbook formula)
        assert result.struct_mass_kg == pytest.approx(struct_frac * entry_mass, rel=1e-6)

    def test_closed_dry_positive(self) -> None:
        import math
        result = closed_loop(
            fixed_mass_kg=20.0,
            tps_mass_kg=8.0,
            cd=1.05,
            ref_area_m2=math.pi * 0.0625,
            entry_mass_kg=50.0,
        )
        assert result.closed_dry_mass_kg > 0.0

    def test_ballistic_coeff_consistent(self) -> None:
        import math
        area = math.pi * 0.0625
        result = closed_loop(
            fixed_mass_kg=13.5,
            tps_mass_kg=5.0,
            cd=1.05,
            ref_area_m2=area,
            entry_mass_kg=50.0,
        )
        expected_beta = result.closed_dry_mass_kg / (1.05 * area)
        assert result.ballistic_coeff_kg_m2 == pytest.approx(expected_beta, rel=1e-6)

    def test_fallback_without_entry_mass(self) -> None:
        import math
        area = math.pi * 0.0625
        # Should not raise even without entry_mass_kg
        result = closed_loop(
            fixed_mass_kg=15.0,
            tps_mass_kg=5.0,
            cd=1.05,
            ref_area_m2=area,
        )
        assert result.closed_dry_mass_kg > 0.0


class TestBallisticCoefficientCheck:
    def test_known_value(self) -> None:
        import math
        area = math.pi * (0.25) ** 2
        beta = ballistic_coefficient_check(50.0, 1.05, area)
        assert beta == pytest.approx(50.0 / (1.05 * area), rel=1e-9)
