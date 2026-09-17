"""Unit tests for knowledge/deorbit.py compute_deorbit_budget (DEORBIT-01).

All formulas are sourced from .planning/phases/11-.../11-CONTEXT.md decisions
D-09 through D-15 and Phase 11 RESEARCH.md Physics Documentation section.
"""
from __future__ import annotations

import math

import pytest

from analyses.astrodynamics.deorbit import compute_deorbit_budget, deorbit_coast_arc
from analyses.types import DeorbitResult


# Representative Lumai Gen-1 inputs
_REP_ORBIT_ALT_KM = 400.0
_REP_EIP_ALT_KM = 120.0
_REP_EIP_FPA_DEG = -1.8
_REP_MASS_KG = 120.0
_REP_ISP_S_FREEFLYER = 220.0


class TestDeorbitBudget:
    def test_returns_deorbit_result(self) -> None:
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=_REP_ISP_S_FREEFLYER,
        )
        assert isinstance(r, DeorbitResult)

    def test_total_exceeds_altitude_component(self) -> None:
        """Success criterion 1: total ΔV > altitude-lowering component."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=_REP_ISP_S_FREEFLYER,
        )
        assert r.delta_v_total_ms > r.delta_v_altitude_ms
        assert r.delta_v_total_ms > 0.0
        assert r.delta_v_altitude_ms > 0.0

    def test_stage_ride_zero_propellant(self) -> None:
        """D-14: isp_s=None ⇒ Stage_Ride passive deorbit ⇒ propellant_mass_kg == 0.0."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        assert r.propellant_mass_kg == 0.0

    def test_free_flyer_propellant_positive(self) -> None:
        """D-14: isp_s=220.0 ⇒ Tsiolkovsky returns positive propellant mass."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=_REP_ISP_S_FREEFLYER,
        )
        assert r.propellant_mass_kg > 0.0
        # Sanity: should be a small fraction of dry mass for ~100 m/s ΔV total
        assert r.propellant_mass_kg < _REP_MASS_KG  # propellant cannot exceed dry mass for low-ΔV deorbit

    def test_no_plane_change_zero_dv_plane(self) -> None:
        """D-10: inclination_change_deg=0.0 ⇒ delta_v_plane_ms == 0.0."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        assert r.delta_v_plane_ms == pytest.approx(0.0, abs=1e-9)

    def test_eip_velocity_positive(self) -> None:
        """EIP velocity from transfer-crossing state is positive and finite."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        assert r.eip_velocity_ms > 0.0
        # 400 km -> EIP 120 km with -1.8 deg entry FPA should be near 7.875 km/s.
        assert r.eip_velocity_ms == pytest.approx(7875.0, abs=80.0)
        assert r.entry_fpa_deg == pytest.approx(_REP_EIP_FPA_DEG, abs=1e-9)

    def test_coast_duration_positive(self) -> None:
        """Coast duration to EIP crossing is positive and bounded."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        assert r.coast_duration_min > 0.0
        assert 15.0 < r.coast_duration_min < 60.0

    def test_transfer_perigee_tracks_requested_entry_fpa(self) -> None:
        """Steeper requested entry FPA yields a lower solved transfer perigee."""
        shallow = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=-1.0,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        steep = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=-2.5,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        assert shallow.transfer_perigee_alt_km is not None
        assert steep.transfer_perigee_alt_km is not None
        assert float(steep.transfer_perigee_alt_km) < float(shallow.transfer_perigee_alt_km)

    def test_targeting_floor_min_10ms(self) -> None:
        """D-11: delta_v_targeting_ms >= 10.0 m/s floor."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        assert r.delta_v_targeting_ms >= 10.0

    def test_margin_is_15pct_of_subtotal(self) -> None:
        """D-12: delta_v_margin_ms == 0.15 * (altitude + plane + targeting)."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        expected = 0.15 * (r.delta_v_altitude_ms + r.delta_v_plane_ms + r.delta_v_targeting_ms)
        assert r.delta_v_margin_ms == pytest.approx(expected, rel=1e-9)

    def test_no_trajectory_import_in_deorbit_module(self) -> None:
        """D-09 anti-pattern: analyses/astrodynamics/deorbit.py MUST NOT import from trajectory."""
        from pathlib import Path

        src = Path("analyses/astrodynamics/deorbit.py").read_text()
        body = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
        assert "from analyses.astrodynamics.trajectory" not in body
        assert "import analyses.astrodynamics.trajectory" not in body

    def test_total_equals_sum_of_components(self) -> None:
        """D-13: delta_v_total_ms == altitude + plane + targeting + margin."""
        r = compute_deorbit_budget(
            orbit_alt_km=_REP_ORBIT_ALT_KM,
            inclination_change_deg=0.0,
            eip_alt_km=_REP_EIP_ALT_KM,
            eip_fpa_deg=_REP_EIP_FPA_DEG,
            mass_kg=_REP_MASS_KG,
            isp_s=None,
        )
        expected = (
            r.delta_v_altitude_ms
            + r.delta_v_plane_ms
            + r.delta_v_targeting_ms
            + r.delta_v_margin_ms
        )
        assert r.delta_v_total_ms == pytest.approx(expected, rel=1e-9)

    def test_higher_orbit_more_altitude_dv(self) -> None:
        """Sanity: 600 km → 120 km requires more altitude ΔV than 400 km → 120 km."""
        r_low = compute_deorbit_budget(
            orbit_alt_km=400.0, inclination_change_deg=0.0,
            eip_alt_km=120.0, eip_fpa_deg=-1.8,
            mass_kg=120.0, isp_s=None,
        )
        r_high = compute_deorbit_budget(
            orbit_alt_km=600.0, inclination_change_deg=0.0,
            eip_alt_km=120.0, eip_fpa_deg=-1.8,
            mass_kg=120.0, isp_s=None,
        )
        assert r_high.delta_v_altitude_ms > r_low.delta_v_altitude_ms


class TestDeorbitCoastArc:
    def test_endpoints_match_altitudes(self) -> None:
        """First point altitude = orbit_alt_km; last point altitude = eip_alt_km."""
        arc = deorbit_coast_arc(400.0, 120.0, n_points=30)
        assert arc[0][1] == pytest.approx(400.0, abs=0.1)
        assert arc[-1][1] == pytest.approx(120.0, abs=0.1)

    def test_last_point_at_eip(self) -> None:
        """Last point has t=0 (EIP crossing)."""
        arc = deorbit_coast_arc(400.0, 120.0, n_points=30)
        assert arc[-1][0] == pytest.approx(0.0, abs=1.0)

    def test_burn_time_matches_coast_duration(self) -> None:
        """First point t equals -coast_duration_s from compute_deorbit_budget."""
        arc = deorbit_coast_arc(400.0, 120.0, n_points=30)
        r = compute_deorbit_budget(
            orbit_alt_km=400.0, inclination_change_deg=0.0,
            eip_alt_km=120.0, eip_fpa_deg=-1.8,
            mass_kg=120.0, isp_s=None,
        )
        expected_burn_t = -(r.coast_duration_min * 60.0)
        assert arc[0][0] == pytest.approx(expected_burn_t, rel=1e-6)

    def test_altitude_monotonically_decreasing(self) -> None:
        """Altitude decreases monotonically from apogee to EIP."""
        arc = deorbit_coast_arc(400.0, 120.0, n_points=40)
        alts = [pt[1] for pt in arc]
        assert all(alts[i] >= alts[i + 1] for i in range(len(alts) - 1))

    def test_time_monotonically_increasing(self) -> None:
        """Time increases monotonically from burn to EIP."""
        arc = deorbit_coast_arc(400.0, 120.0, n_points=40)
        times = [pt[0] for pt in arc]
        assert all(times[i] < times[i + 1] for i in range(len(times) - 1))

    def test_higher_orbit_longer_coast(self) -> None:
        """Higher parking orbit produces a longer coast duration."""
        arc_low = deorbit_coast_arc(400.0, 120.0)
        arc_high = deorbit_coast_arc(600.0, 120.0)
        assert arc_high[0][0] < arc_low[0][0]
