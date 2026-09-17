"""Unit tests for knowledge/entry_corridor.py compute_entry_corridor (CORR-01/02/03 / Phase 12).

Mirrors the structure of tests/test_deorbit.py. All formulas and behaviors are
sourced from .planning/phases/12-.../12-CONTEXT.md decisions D-01..D-04 and the
12-02-PLAN.md scope.
"""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from analyses.astrodynamics.entry_corridor import compute_entry_corridor
from analyses.types import CorridorResult

# Representative Lumai Gen-1 inputs
_REP_MASS_KG = 120.0
_REP_DIAMETER_M = 0.6
_REP_CD = 1.05
_REP_CONSTRAINTS = {
    "payload_decel_limit_g": 12.0,
    "peak_heat_flux_limit_W_m2": 2e6,
    "heat_load_limit_J": 50e6,
}
_DEGENERATE_CONSTRAINTS = {
    # Make decel limit physically unreachable to force degenerate corridor:
    # 0.5 g cannot be met by any FPA in a real LEO entry.
    "payload_decel_limit_g": 0.5,
    "peak_heat_flux_limit_W_m2": 1.0,        # 1 W/m² — unreachable upper bound
    "heat_load_limit_J": 1.0,                # 1 J — unreachable upper bound
}

# 3-point sweep spanning below and above orbital velocity to exercise skip-out detection
# (7978 m/s = circular orbital velocity at 120 km; velocities > 7978 give finite skip-out)
_ABOVE_ORBITAL_SWEEP: tuple[float, ...] = (8000.0, 8250.0, 8500.0)

# Degenerate-corridor threshold (mirrors _DEGENERATE_WIDTH_DEG in entry_corridor.py)
_DEGENERATE_WIDTH_DEG = 0.1


class TestComputeEntryCorridor:
    """Tests for CORR-01 (type + fields), CORR-02 (root-finding + NaN), and integration."""

    def test_compute_entry_corridor_returns_correct_type(self) -> None:
        """CORR-01: return type is CorridorResult (frozen dataclass)."""
        # Use a single-velocity sweep with all constraints to keep this test fast
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints=_REP_CONSTRAINTS,
            velocity_sweep_ms=(8000.0,),
        )
        assert isinstance(r, CorridorResult)

    @pytest.mark.timeout(60)
    def test_corridor_width_positive_for_typical_inputs(self) -> None:
        """CORR-02: corridor_width_deg > 0.1 for representative inputs at super-orbital velocities.

        At velocities above the circular orbital speed at 120 km (~7978 m/s), the
        skip-out boundary is physically reachable, producing a non-degenerate corridor.
        A 3-velocity sweep (8000, 8250, 8500 m/s) is used to keep test runtime under 60s.
        """
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints=_REP_CONSTRAINTS,
            velocity_sweep_ms=_ABOVE_ORBITAL_SWEEP,
        )
        assert r.corridor_width_deg > _DEGENERATE_WIDTH_DEG, (
            f"Expected corridor_width_deg > {_DEGENERATE_WIDTH_DEG}, "
            f"got {r.corridor_width_deg}"
        )

    def test_boundary_curves_length_matches_sweep(self) -> None:
        """CORR-01: all 4 boundary tuples have the same length as velocity_sweep_ms."""
        sweep = (6500.0, 7000.0, 7500.0, 8000.0)
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints=_REP_CONSTRAINTS,
            velocity_sweep_ms=sweep,
        )
        assert len(r.velocity_sweep_ms) == 4
        assert len(r.fpa_decel_deg) == 4
        assert len(r.fpa_heat_flux_deg) == 4
        assert len(r.fpa_heat_load_deg) == 4
        assert len(r.fpa_skip_out_deg) == 4

    def test_nan_where_no_root(self) -> None:
        """CORR-02: float('nan') stored (never None) when constraint is unreachable.

        payload_decel_limit_g=200.0 is physically unreachable for a 120 kg, 0.6 m vehicle
        entering at 8500 m/s — peak decel is always far below 200 g. The brentq bracket
        will have the same sign on both ends, returning float('nan').
        """
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints={"payload_decel_limit_g": 200.0},
            velocity_sweep_ms=(8500.0,),
        )
        assert math.isnan(r.fpa_decel_deg[0]), (
            f"Expected NaN for unreachable decel constraint, got {r.fpa_decel_deg[0]}"
        )
        # Confirm it's actually NaN (not None — the field type is float)
        assert r.fpa_decel_deg[0] is not None

    @pytest.mark.timeout(60)
    def test_nominal_fpa_within_corridor(self) -> None:
        """CORR-01: nominal FPA is between skip-out (shallow) and the steepest active constraint.

        Uses the above-orbital sweep where skip-out is finite. At the nominal velocity
        index, verifies ordering when all four
        boundaries are finite. Falls back to partial assertion when some are NaN.
        """
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints=_REP_CONSTRAINTS,
            velocity_sweep_ms=_ABOVE_ORBITAL_SWEEP,
        )
        # Find nominal velocity index in sweep
        i_nom = min(range(len(r.velocity_sweep_ms)),
                    key=lambda i: abs(r.velocity_sweep_ms[i] - r.nominal_velocity_ms))

        skip_fpa = r.fpa_skip_out_deg[i_nom]
        decel_fpa = r.fpa_decel_deg[i_nom]
        hf_fpa = r.fpa_heat_flux_deg[i_nom]
        hl_fpa = r.fpa_heat_load_deg[i_nom]
        nom_fpa = r.nominal_fpa_deg

        if (math.isfinite(skip_fpa) and math.isfinite(decel_fpa)
                and math.isfinite(hf_fpa) and math.isfinite(hl_fpa)):
            # Full assertion: nominal must be between skip-out (shallower = greater value)
            # and the most constraining active boundary (steeper = most negative = minimum)
            # FPA sign convention: less negative = shallower = greater numeric value
            most_constraining = min(decel_fpa, hf_fpa, hl_fpa)  # most negative = steepest
            assert skip_fpa > nom_fpa, (
                f"skip_fpa={skip_fpa:.3f} should be > nominal_fpa_deg={nom_fpa:.3f} "
                "(skip-out is shallower than nominal)"
            )
            assert nom_fpa > most_constraining, (
                f"nominal_fpa_deg={nom_fpa:.3f} should be > most_constraining={most_constraining:.3f} "
                "(nominal should be inside corridor)"
            )
        else:
            # Partial: at minimum skip-out must be finite and shallower than nominal
            assert math.isfinite(skip_fpa), (
                "skip_fpa should be finite for above-orbital velocities"
            )
            assert skip_fpa > nom_fpa, (
                f"skip_fpa={skip_fpa:.3f} should be > nominal_fpa_deg={nom_fpa:.3f}"
            )

    def test_nominal_velocity_uses_transfer_solved_target_when_supplied(self) -> None:
        """Phase 1 acceptance: nominal corridor margins key off the solved EIP speed."""
        sweep = (7600.0, 7800.0, 7925.0, 8050.0)
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints={},
            velocity_sweep_ms=sweep,
            nominal_velocity_ms=7920.0,
        )

        assert r.nominal_velocity_ms == 7925.0


class TestTPSDesignDriver:
    """Tests for CORR-03: tps_design_driver resolution and degenerate corridor fallback."""

    @pytest.mark.timeout(60)
    def test_tps_design_driver_is_hf_or_hl_sizing(self) -> None:
        """CORR-03: tps_design_driver is exactly one of ('hf_sizing', 'hl_sizing')."""
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints=_REP_CONSTRAINTS,
            velocity_sweep_ms=_ABOVE_ORBITAL_SWEEP,
        )
        assert r.tps_design_driver in ("hf_sizing", "hl_sizing"), (
            f"Expected 'hf_sizing' or 'hl_sizing', got {r.tps_design_driver!r}"
        )

    def test_degenerate_corridor_returns_zero_width(self) -> None:
        """CORR-03: degenerate corridor (all constraints unreachable) → width=0.0 + hf_sizing.

        _DEGENERATE_CONSTRAINTS uses limits that are physically impossible at any entry FPA
        (0.5 g decel limit, 1 W/m^2 heat flux limit, 1 J heat load limit).
        Single-velocity sweep to keep test fast.
        """
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints=_DEGENERATE_CONSTRAINTS,
            velocity_sweep_ms=(7800.0,),
        )
        assert r.corridor_width_deg == 0.0, (
            f"Expected corridor_width_deg == 0.0 for degenerate constraints, "
            f"got {r.corridor_width_deg}"
        )
        assert r.tps_design_driver == "hf_sizing", (
            f"Expected tps_design_driver == 'hf_sizing' for degenerate corridor, "
            f"got {r.tps_design_driver!r}"
        )


class TestHelperCoverage:
    """Targeted tests for defensive code paths in private helpers.

    These ensure >= 95% branch coverage of knowledge/entry_corridor.py by exercising
    error-handling branches that are not hit by the main integration tests.
    """

    def test_absent_constraints_produce_nan_boundaries(self) -> None:
        """Missing constraint keys produce all-NaN boundary tuples (no integrate_3dof called).

        Covers the else-branch for each absent constraint in compute_entry_corridor.
        """
        # Call with empty constraints — all 3 constraint boundaries should be NaN
        r = compute_entry_corridor(
            mass_kg=_REP_MASS_KG,
            diameter_m=_REP_DIAMETER_M,
            cd=_REP_CD,
            constraints={},         # no constraints — all boundaries are NaN
            velocity_sweep_ms=(8000.0, 8500.0),
        )
        assert all(math.isnan(v) for v in r.fpa_decel_deg)
        assert all(math.isnan(v) for v in r.fpa_heat_flux_deg)
        assert all(math.isnan(v) for v in r.fpa_heat_load_deg)
        # Result must still be a valid CorridorResult
        assert isinstance(r, CorridorResult)
        assert r.tps_design_driver in ("hf_sizing", "hl_sizing")

    def test_helper_peak_decel_g_infeasible_returns_zero(self) -> None:
        """_peak_decel_g returns 0.0 for infeasible TrajectoryResult."""
        from analyses.astrodynamics.entry_corridor import _peak_decel_g
        from analyses.types import TrajectoryResult
        infeasible = TrajectoryResult(
            peak_decel_g=50.0,
            peak_heating_alt_km=0.0,
            peak_heating_vel_ms=0.0,
            rho_stag_peak_kg_m3=0.0,
            heat_load_proxy_J=0.0,
            shear_proxy_Pa=0.0,
            feasible=False,
            constraint_violated="test",
            time_series=None,
        )
        assert _peak_decel_g(infeasible) == 0.0

    def test_helper_peak_heat_flux_none_series_returns_zero(self) -> None:
        """_peak_heat_flux_W_m2 returns 0.0 when time_series is None."""
        from analyses.astrodynamics.entry_corridor import _peak_heat_flux_W_m2
        from analyses.types import TrajectoryResult
        result = TrajectoryResult(
            peak_decel_g=5.0,
            peak_heating_alt_km=70.0,
            peak_heating_vel_ms=7000.0,
            rho_stag_peak_kg_m3=1e-4,
            heat_load_proxy_J=1e6,
            shear_proxy_Pa=1e4,
            feasible=True,
            constraint_violated=None,
            time_series=None,
        )
        assert _peak_heat_flux_W_m2(result) == 0.0

    def test_helper_heat_load_none_series_returns_zero(self) -> None:
        """_heat_load_J returns 0.0 when time_series is None."""
        from analyses.astrodynamics.entry_corridor import _heat_load_J
        from analyses.types import TrajectoryResult
        result = TrajectoryResult(
            peak_decel_g=5.0,
            peak_heating_alt_km=70.0,
            peak_heating_vel_ms=7000.0,
            rho_stag_peak_kg_m3=1e-4,
            heat_load_proxy_J=1e6,
            shear_proxy_Pa=1e4,
            feasible=True,
            constraint_violated=None,
            time_series=None,
        )
        assert _heat_load_J(result) == 0.0

    def test_helper_impacts_surface_infeasible_returns_false(self) -> None:
        """_impacts_surface returns False for infeasible trajectory."""
        from analyses.astrodynamics.entry_corridor import _impacts_surface
        from analyses.types import TrajectoryResult
        infeasible = TrajectoryResult(
            peak_decel_g=0.0,
            peak_heating_alt_km=0.0,
            peak_heating_vel_ms=0.0,
            rho_stag_peak_kg_m3=0.0,
            heat_load_proxy_J=0.0,
            shear_proxy_Pa=0.0,
            feasible=False,
            constraint_violated="solver_failed",
            time_series=None,
        )
        assert _impacts_surface(infeasible) is False

    def test_helper_impacts_surface_none_series_returns_false(self) -> None:
        """_impacts_surface returns False for feasible trajectory with None time_series."""
        from analyses.astrodynamics.entry_corridor import _impacts_surface
        from analyses.types import TrajectoryResult
        result = TrajectoryResult(
            peak_decel_g=5.0,
            peak_heating_alt_km=70.0,
            peak_heating_vel_ms=7000.0,
            rho_stag_peak_kg_m3=1e-4,
            heat_load_proxy_J=1e6,
            shear_proxy_Pa=1e4,
            feasible=True,
            constraint_violated=None,
            time_series=None,
        )
        assert _impacts_surface(result) is False

    def test_helper_peak_decel_g_nonfinite_returns_zero(self) -> None:
        """_peak_decel_g returns 0.0 when peak_decel_g is not finite (e.g. nan)."""
        from analyses.astrodynamics.entry_corridor import _peak_decel_g
        from analyses.types import TrajectoryResult
        result = TrajectoryResult(
            peak_decel_g=float("nan"),
            peak_heating_alt_km=0.0,
            peak_heating_vel_ms=0.0,
            rho_stag_peak_kg_m3=0.0,
            heat_load_proxy_J=0.0,
            shear_proxy_Pa=0.0,
            feasible=True,
            constraint_violated=None,
            time_series=None,
        )
        assert _peak_decel_g(result) == 0.0

    def test_helper_heat_load_single_point_returns_zero(self) -> None:
        """_heat_load_J returns 0.0 when time_series has only 1 point (can't integrate)."""
        from analyses.astrodynamics.entry_corridor import _heat_load_J
        from analyses.types import TrajectoryResult, TrajectoryTimeSeries
        single_point_ts = TrajectoryTimeSeries(
            time_s=(0.0,),
            alt_km=(100.0,),
            vel_ms=(7800.0,),
            fpa_deg=(-1.8,),
            heating_rate_W_m2=(1e6,),
        )
        result = TrajectoryResult(
            peak_decel_g=5.0,
            peak_heating_alt_km=70.0,
            peak_heating_vel_ms=7000.0,
            rho_stag_peak_kg_m3=1e-4,
            heat_load_proxy_J=1e6,
            shear_proxy_Pa=1e4,
            feasible=True,
            constraint_violated=None,
            time_series=single_point_ts,
        )
        assert _heat_load_J(result) == 0.0

    def test_find_fpa_for_constraint_nan_on_nonfinite_residual(self) -> None:
        """_find_fpa_for_constraint returns nan when metric_fn returns non-finite values."""
        from analyses.astrodynamics.entry_corridor import _find_fpa_for_constraint
        # A metric that returns infinity — should return nan
        result = _find_fpa_for_constraint(
            metric_fn=lambda fpa: float("inf"),
            limit=0.0,
            fpa_lo=-5.0,
            fpa_hi=-0.5,
        )
        assert math.isnan(result)


class TestModuleHygiene:
    """Architectural guard tests: import isolation for knowledge/entry_corridor.py."""

    def test_no_deorbit_import_in_entry_corridor_module(self) -> None:
        """D-01 anti-pattern: entry_corridor.py MUST NOT import from forbidden siblings.

        Source-greps the file (excluding comments) to enforce architectural separation.
        Positive guards confirm required imports ARE present.
        """
        src = Path("analyses/astrodynamics/entry_corridor.py").read_text()
        body = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
        # Forbidden siblings
        assert "from analyses.astrodynamics.deorbit" not in body
        assert "from analyses.astrodynamics.orbit" not in body
        assert "from analyses.power.power_budget" not in body
        assert "from analyses.adcs.adcs" not in body
        assert "from analyses.comms.comms" not in body
        assert "from analyses.structures.thermal_orbital" not in body
        # Allowed imports — assert they ARE present (positive guard)
        assert "from analyses.astrodynamics.trajectory import integrate_3dof" in body
        assert "from analyses.types import" in body and "CorridorResult" in body


class TestCorridorResultThermalFields:
    """Phase 25 / Plan 25-01 / D-02: CorridorResult exposes q_peak_W_m2 and Q_total_J_m2.

    These two optional fields are the missing thermal outputs needed by Section D2 of
    the Hosted_IOD Step 2 view (HARLEM L1 TPS sizing). Both default to None and live
    at the END of the dataclass to preserve positional construction in existing tests.
    """

    def _build_minimal_cr_kwargs(self) -> dict[str, object]:
        """Return the 13 existing required fields for CorridorResult construction."""
        return dict(
            velocity_sweep_ms=(7000.0,),
            fpa_decel_deg=(float("nan"),),
            fpa_heat_flux_deg=(float("nan"),),
            fpa_heat_load_deg=(float("nan"),),
            fpa_skip_out_deg=(-2.0,),
            corridor_width_deg=1.0,
            margin_decel_deg=0.5,
            margin_heat_flux_deg=0.5,
            margin_heat_load_deg=0.5,
            margin_skip_out_deg=0.5,
            nominal_fpa_deg=-1.8,
            nominal_velocity_ms=7800.0,
            tps_design_driver="hf_sizing",
        )

    def test_corridor_result_constructs_without_thermal_fields_and_defaults_none(self) -> None:
        """Test 1: CorridorResult built with 13 required fields; q_peak/Q_total default to None."""
        cr = CorridorResult(**self._build_minimal_cr_kwargs())  # type: ignore[arg-type]
        assert cr.q_peak_W_m2 is None
        assert cr.Q_total_J_m2 is None

    def test_corridor_result_accepts_explicit_thermal_field_values(self) -> None:
        """Test 2: CorridorResult accepts explicit float values for q_peak/Q_total."""
        kwargs = self._build_minimal_cr_kwargs()
        cr = CorridorResult(
            **kwargs,  # type: ignore[arg-type]
            q_peak_W_m2=1234567.0,
            Q_total_J_m2=4.5e8,
        )
        assert cr.q_peak_W_m2 == 1234567.0
        assert cr.Q_total_J_m2 == 4.5e8

    def test_asdict_includes_thermal_field_keys(self) -> None:
        """Test 3: dataclasses.asdict(cr) includes both new keys."""
        import dataclasses

        cr = CorridorResult(**self._build_minimal_cr_kwargs())  # type: ignore[arg-type]
        d = dataclasses.asdict(cr)
        assert "q_peak_W_m2" in d
        assert "Q_total_J_m2" in d

    def test_asdict_returns_none_when_thermal_fields_unset(self) -> None:
        """Test 4: When fields are None, asdict returns them as None (JSON null)."""
        import dataclasses

        cr = CorridorResult(**self._build_minimal_cr_kwargs())  # type: ignore[arg-type]
        d = dataclasses.asdict(cr)
        assert d["q_peak_W_m2"] is None
        assert d["Q_total_J_m2"] is None


class TestThermalFieldExposure:
    """Phase 25 / Plan 25-01 / D-02: compute_entry_corridor() populates q_peak/Q_total
    from the sizing trajectory selected by tps_design_driver.

    Uses _ABOVE_ORBITAL_SWEEP (3-point velocity sweep) to keep runtime under 60s per
    the existing TestComputeEntryCorridor pattern (lines 57–66).
    """

    # Representative inputs (mirror the module-level _REP_* constants but kept local
    # for readability of the Section D2 sizing intent).
    _MASS_KG = _REP_MASS_KG
    _DIAMETER_M = _REP_DIAMETER_M
    _CD = _REP_CD
    _CONSTRAINTS = _REP_CONSTRAINTS

    @pytest.mark.timeout(60)
    def test_compute_entry_corridor_populates_thermal_fields_for_typical_input(self) -> None:
        """Test 1: For a typical non-degenerate corridor, both new fields are non-None floats > 0."""
        result = compute_entry_corridor(
            mass_kg=self._MASS_KG,
            diameter_m=self._DIAMETER_M,
            cd=self._CD,
            constraints=self._CONSTRAINTS,
            velocity_sweep_ms=_ABOVE_ORBITAL_SWEEP,
        )
        if result.corridor_width_deg > 0.0:
            assert result.q_peak_W_m2 is not None
            assert result.Q_total_J_m2 is not None
            assert result.q_peak_W_m2 > 0.0
            assert result.Q_total_J_m2 > 0.0
        else:
            pytest.skip(
                "Representative inputs unexpectedly produced degenerate corridor — "
                "see Test 2 for the degenerate-case contract."
            )

    @pytest.mark.timeout(60)
    def test_compute_entry_corridor_thermal_fields_are_none_or_float_when_degenerate(self) -> None:
        """Test 2: With a degenerate corridor (corridor_width_deg == 0.0), thermal fields
        may be None (no sizing trajectory available). The contract: each is either None
        or a float — never another type.
        """
        result = compute_entry_corridor(
            mass_kg=self._MASS_KG,
            diameter_m=self._DIAMETER_M,
            cd=self._CD,
            constraints=_DEGENERATE_CONSTRAINTS,
            velocity_sweep_ms=_ABOVE_ORBITAL_SWEEP,
        )
        # Confirm degenerate corridor was actually triggered.
        assert result.corridor_width_deg == 0.0
        # Contract: both fields are either None or float.
        assert result.q_peak_W_m2 is None or isinstance(result.q_peak_W_m2, float)
        assert result.Q_total_J_m2 is None or isinstance(result.Q_total_J_m2, float)

    @pytest.mark.timeout(120)
    def test_compute_entry_corridor_thermal_fields_come_from_sizing_trajectory(self) -> None:
        """Test 3: q_peak/Q_total correspond to the sizing trajectory selected by tps_design_driver.

        Reconstruct hf_traj and hl_traj at +/-half corridor width around nominal_fpa_deg,
        evaluate _peak_heat_flux_W_m2 / _heat_load_J on each, and confirm the result fields
        match the one named by tps_design_driver.
        """
        from analyses.astrodynamics.entry_corridor import (
            _heat_load_J,
            _peak_heat_flux_W_m2,
        )
        from analyses.astrodynamics.trajectory import integrate_3dof

        result = compute_entry_corridor(
            mass_kg=self._MASS_KG,
            diameter_m=self._DIAMETER_M,
            cd=self._CD,
            constraints=self._CONSTRAINTS,
            velocity_sweep_ms=_ABOVE_ORBITAL_SWEEP,
        )
        if result.corridor_width_deg == 0.0:
            pytest.skip("Degenerate corridor — no sizing trajectory to verify against.")

        half = 0.5 * result.corridor_width_deg
        hf_traj = integrate_3dof(
            mass_kg=self._MASS_KG,
            diameter_m=self._DIAMETER_M,
            cd=self._CD,
            fpa_deg=result.nominal_fpa_deg + half,
            velocity_ms=result.nominal_velocity_ms,
        )
        hl_traj = integrate_3dof(
            mass_kg=self._MASS_KG,
            diameter_m=self._DIAMETER_M,
            cd=self._CD,
            fpa_deg=result.nominal_fpa_deg - half,
            velocity_ms=result.nominal_velocity_ms,
        )
        sizing_traj = hf_traj if result.tps_design_driver == "hf_sizing" else hl_traj
        expected_q_peak = _peak_heat_flux_W_m2(sizing_traj)
        expected_Q_total = _heat_load_J(sizing_traj)

        if expected_q_peak > 0.0:
            assert result.q_peak_W_m2 is not None
            assert math.isclose(result.q_peak_W_m2, expected_q_peak, rel_tol=1e-6)
        if expected_Q_total > 0.0:
            assert result.Q_total_J_m2 is not None
            assert math.isclose(result.Q_total_J_m2, expected_Q_total, rel_tol=1e-6)
