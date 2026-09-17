"""Unit tests for knowledge/cost_v2.py.

Covers all 4 public functions, the CostInputMissing exception, and the
implied_campaign() lookup helper. Float comparisons use pytest.approx with
rel=1e-9 (matches existing test_cost.py convention).

Each numeric test carries a comment showing the manual arithmetic so the
expected value is self-documenting.
"""
from __future__ import annotations

from typing import Any

import pytest

from analyses.cost.cost_v2 import (
    CostInputMissing,
    compute_bottomup,
    compute_reconciliation,
    compute_topdown,
    implied_campaign,
    verification_burden,
)
from analyses.types import (
    BottomUpResult,
    ReconciliationV2Result,
    TopDownResult,
    TrackCostResult,
)

# ---------------------------------------------------------------------------
# Fixtures — minimal MISSION-shaped inputs for the topdown / bottomup tests.
# ---------------------------------------------------------------------------


def _minimal_mission() -> dict[str, Any]:
    """team_size=8, schedule=18mo, blended=£75k/yr, launch=£250k, fund=£3M."""
    return {
        "programme": {
            "team_size": 8,
            "schedule_months": 18.0,
            "blended_rate_GBP": 75_000,
            "launch_cost_GBP": 250_000.0,
            "funding_envelope_GBP": 3_000_000.0,
        }
    }


def _minimal_pbs() -> list[dict[str, Any]]:
    return [
        {"id": "PBS-01", "subsystem": "structure", "trl": 9,
         "acquisition_type": "custom", "coupling_index": 2},
        {"id": "PBS-05", "subsystem": "power", "trl": 9,
         "acquisition_type": "cots", "coupling_index": 1,
         "concept_overrides": {
             "Free_Flyer": {"acquisition_type": "adapted", "coupling_index": 2}
         }},
    ]


def _minimal_wbs_tracks() -> dict[str, Any]:
    """One track A with one work package — labour 100 hrs @ £600/day, no hardware."""
    return {
        "A": {
            "id": "A",
            "label": "Systems Engineering & Mission Assurance",
            "work_packages": [
                {
                    "id": "A-01",
                    "subsystem_ref": "PBS-01",
                    "priority": "floor",
                    "labour_hours": 100.0,
                    "rate_GBP_day": 600.0,
                    "hardware_cost_GBP": 0.0,
                },
            ],
        }
    }


# ---------------------------------------------------------------------------
# compute_topdown
# ---------------------------------------------------------------------------


class TestComputeTopdown:
    def test_basic_formula(self) -> None:
        """Hand arithmetic verifies P50.

        day_rate    = 75000 / 220     = 340.909090909...
        working_dy  = 18 * 220 / 12   = 330
        labour      = 8 * 330 * dr    = 900_000
        hardware    = labour * 0.40   = 360_000
        subtotal    = 900k + 360k + 250k = 1_510_000
        p50         = subtotal * 1.15 = 1_736_500
        """
        td = compute_topdown(_minimal_mission())
        assert td.team_burn_GBP == pytest.approx(900_000.0, rel=1e-9)
        assert td.launch_cost_GBP == pytest.approx(250_000.0, rel=1e-9)
        assert td.p50_GBP == pytest.approx(1_736_500.0, rel=1e-9)

    def test_p10_p90_factors(self) -> None:
        """P10 = P50 × 0.75; P90 = P50 × 1.50."""
        td = compute_topdown(_minimal_mission())
        assert td.p10_GBP == pytest.approx(td.p50_GBP * 0.75, rel=1e-9)
        assert td.p90_GBP == pytest.approx(td.p50_GBP * 1.50, rel=1e-9)

    def test_test_overhead_is_15pct_of_subtotal(self) -> None:
        """test_overhead = subtotal × 0.15 (matches contingency portion)."""
        td = compute_topdown(_minimal_mission())
        # subtotal = 1_510_000; expected overhead = 226_500
        assert td.test_overhead_GBP == pytest.approx(226_500.0, rel=1e-9)

    def test_programme_margin_equals_p50_minus_subtotal(self) -> None:
        """margin = p50 − subtotal (= subtotal × 0.15)."""
        td = compute_topdown(_minimal_mission())
        # p50 1_736_500 − subtotal 1_510_000 = 226_500
        assert td.programme_margin_GBP == pytest.approx(226_500.0, rel=1e-9)

    def test_day_rate_derivation_uses_220_not_160(self) -> None:
        """Regression guard for D-03: blended_rate_GBP is £/year ÷ 220, not £/mo × 160."""
        td = compute_topdown(_minimal_mission())
        # If wrong (treated as monthly × 160 hrs), labour would be ~1.92 BILLION
        # Correct calculation gives team_burn = 900_000
        assert td.team_burn_GBP < 10_000_000  # sanity floor
        assert td.team_burn_GBP == pytest.approx(900_000.0, rel=1e-9)

    def test_zero_launch_cost_default(self) -> None:
        """launch_cost_GBP missing from programme → defaults to 0.0."""
        m = _minimal_mission()
        del m["programme"]["launch_cost_GBP"]
        td = compute_topdown(m)
        assert td.launch_cost_GBP == pytest.approx(0.0)

    def test_staffing_detail_populated_when_profile_present(self) -> None:
        """staffing_profile present → staffing_detail tuple populated per role."""
        m = _minimal_mission()
        m["staffing_profile"] = [
            {"role": "systems_engineer", "fte": 1.0, "rate_GBP_day": 600},
            {"role": "project_manager", "fte": 1.0, "rate_GBP_day": 700},
        ]
        td = compute_topdown(m)
        assert td.staffing_detail is not None
        assert len(td.staffing_detail) == 2
        # First row: 1.0 FTE × 330 days × £600/day = £198_000
        assert td.staffing_detail[0]["role"] == "systems_engineer"
        assert td.staffing_detail[0]["total_GBP"] == pytest.approx(198_000.0, rel=1e-9)

    def test_staffing_detail_none_when_profile_absent(self) -> None:
        """staffing_profile absent → staffing_detail is None."""
        td = compute_topdown(_minimal_mission())
        assert td.staffing_detail is None

    def test_staffing_detail_fallback_rate_when_role_missing_rate(self) -> None:
        """Role missing rate_GBP_day → fallback to blended_rate / 220 (D-03 one fallback)."""
        m = _minimal_mission()
        m["staffing_profile"] = [
            {"role": "qa", "fte": 0.5},  # no rate_GBP_day
        ]
        td = compute_topdown(m)
        assert td.staffing_detail is not None
        assert len(td.staffing_detail) == 1
        # fallback rate = 75000 / 220 = 340.909...
        # row total = 0.5 × 330 × 340.909... = 56_250
        assert td.staffing_detail[0]["rate_GBP_day"] == pytest.approx(
            75_000 / 220, rel=1e-9
        )
        assert td.staffing_detail[0]["total_GBP"] == pytest.approx(56_250.0, rel=1e-9)

    def test_staffing_detail_skips_malformed_rows(self) -> None:
        """Rows missing 'role' or 'fte' are silently skipped (no fabrication)."""
        m = _minimal_mission()
        m["staffing_profile"] = [
            {"role": "good", "fte": 1.0, "rate_GBP_day": 500},
            {"role": "no_fte"},  # malformed
            {"fte": 0.5},        # malformed
        ]
        td = compute_topdown(m)
        assert td.staffing_detail is not None
        assert len(td.staffing_detail) == 1

    def test_staffing_profile_empty_list_returns_none(self) -> None:
        """Empty staffing_profile list → staffing_detail None (not empty tuple)."""
        m = _minimal_mission()
        m["staffing_profile"] = []
        td = compute_topdown(m)
        assert td.staffing_detail is None

    def test_staffing_profile_all_malformed_returns_none(self) -> None:
        """All rows malformed → staffing_detail None (not empty tuple)."""
        m = _minimal_mission()
        m["staffing_profile"] = [{"role": "x"}, {"fte": 1.0}]
        td = compute_topdown(m)
        assert td.staffing_detail is None

    def test_raises_on_missing_programme(self) -> None:
        with pytest.raises(CostInputMissing) as exc:
            compute_topdown({})
        assert exc.value.block_name == "programme"
        assert "programme" in str(exc.value)

    def test_raises_on_none_programme(self) -> None:
        with pytest.raises(CostInputMissing):
            compute_topdown({"programme": None})

    def test_raises_on_missing_team_size(self) -> None:
        m = _minimal_mission()
        del m["programme"]["team_size"]
        with pytest.raises(CostInputMissing) as exc:
            compute_topdown(m)
        assert "team_size" in exc.value.block_name

    def test_raises_on_missing_schedule_months(self) -> None:
        m = _minimal_mission()
        del m["programme"]["schedule_months"]
        with pytest.raises(CostInputMissing) as exc:
            compute_topdown(m)
        assert "schedule_months" in exc.value.block_name

    def test_raises_on_missing_blended_rate(self) -> None:
        m = _minimal_mission()
        del m["programme"]["blended_rate_GBP"]
        with pytest.raises(CostInputMissing) as exc:
            compute_topdown(m)
        assert "blended_rate_GBP" in exc.value.block_name

    def test_returns_topdown_result_dataclass(self) -> None:
        td = compute_topdown(_minimal_mission())
        assert isinstance(td, TopDownResult)


# ---------------------------------------------------------------------------
# compute_bottomup
# ---------------------------------------------------------------------------


class TestComputeBottomup:
    def test_single_track_single_wp(self) -> None:
        """One WP: 100 hrs × £600/day ÷ 8 hrs/day = £7500 labour, no hardware."""
        bu = compute_bottomup(_minimal_wbs_tracks(), "Stage_Ride", _minimal_pbs())
        assert isinstance(bu, BottomUpResult)
        assert len(bu.tracks) == 1
        track = bu.tracks[0]
        assert track.track_id == "A"
        assert track.labour_GBP == pytest.approx(7_500.0, rel=1e-9)
        assert track.procurement_GBP == pytest.approx(0.0, rel=1e-9)
        assert track.total_GBP == pytest.approx(7_500.0, rel=1e-9)

    def test_floor_priority_rolls_into_floor_total(self) -> None:
        """Single 'floor' WP → floor_GBP equals WP total; deferred = floor; full = floor."""
        bu = compute_bottomup(_minimal_wbs_tracks(), "Stage_Ride", _minimal_pbs())
        track = bu.tracks[0]
        # one WP, priority=floor → floor_track = 7500, deferred = 7500, full = 7500
        assert track.floor_GBP == pytest.approx(7_500.0, rel=1e-9)
        assert track.deferred_GBP == pytest.approx(7_500.0, rel=1e-9)
        assert track.full_GBP == pytest.approx(7_500.0, rel=1e-9)

    def test_cumulative_tiers_floor_deferred_full(self) -> None:
        """floor < deferred < full when WPs span all three tiers."""
        wbs = {
            "A": {
                "id": "A", "label": "A",
                "work_packages": [
                    {"subsystem_ref": "PBS-01", "priority": "floor",
                     "labour_hours": 80, "rate_GBP_day": 600, "hardware_cost_GBP": 0},
                    {"subsystem_ref": "PBS-01", "priority": "deferred",
                     "labour_hours": 80, "rate_GBP_day": 600, "hardware_cost_GBP": 0},
                    {"subsystem_ref": "PBS-01", "priority": "full",
                     "labour_hours": 80, "rate_GBP_day": 600, "hardware_cost_GBP": 0},
                ],
            }
        }
        bu = compute_bottomup(wbs, "Stage_Ride", _minimal_pbs())
        # Each WP: 80 × 600 / 8 = 6000
        track = bu.tracks[0]
        assert track.floor_GBP == pytest.approx(6_000.0, rel=1e-9)
        assert track.deferred_GBP == pytest.approx(12_000.0, rel=1e-9)  # floor + deferred
        assert track.full_GBP == pytest.approx(18_000.0, rel=1e-9)      # floor + def + full
        # Aggregate mirrors track for single-track case
        assert bu.floor_total_GBP == pytest.approx(6_000.0, rel=1e-9)
        assert bu.deferred_total_GBP == pytest.approx(12_000.0, rel=1e-9)
        assert bu.full_total_GBP == pytest.approx(18_000.0, rel=1e-9)

    def test_concept_overrides_apply_to_pbs_lookup(self) -> None:
        """PBS-05 has Free_Flyer override (cots → adapted); resolution happens in cost_v2."""
        # We don't directly observe the override in the BottomUpResult for cost_v2 (since
        # acquisition_type doesn't affect cost), but resolution must not crash.
        # To verify, build a WBS that references PBS-05 and call with both concepts.
        wbs = {
            "A": {
                "id": "A", "label": "A",
                "work_packages": [
                    {"subsystem_ref": "PBS-05", "priority": "full",
                     "labour_hours": 80, "rate_GBP_day": 500, "hardware_cost_GBP": 1_000},
                ],
            }
        }
        bu_sr = compute_bottomup(wbs, "Stage_Ride", _minimal_pbs())
        bu_ff = compute_bottomup(wbs, "Free_Flyer", _minimal_pbs())
        # Same labour + hardware regardless of concept (acq_type doesn't change cost arithmetic)
        assert bu_sr.total_GBP == pytest.approx(bu_ff.total_GBP, rel=1e-9)

    def test_concept_without_override_returns_base_row(self) -> None:
        """Concept name absent from concept_overrides → base PBS row used."""
        # PBS-01 has no concept_overrides — call with arbitrary concept name.
        bu = compute_bottomup(_minimal_wbs_tracks(), "Some_Other_Concept", _minimal_pbs())
        assert bu.tracks[0].total_GBP == pytest.approx(7_500.0, rel=1e-9)

    def test_hardware_cost_GBP_rolls_into_procurement(self) -> None:  # noqa: N802
        """hardware_cost_GBP per WP sums into procurement_GBP."""
        wbs = {
            "B": {
                "id": "B", "label": "B",
                "work_packages": [
                    {"subsystem_ref": "PBS-01", "priority": "full",
                     "labour_hours": 0, "hardware_cost_GBP": 50_000},
                ],
            }
        }
        bu = compute_bottomup(wbs, "Stage_Ride", _minimal_pbs())
        assert bu.tracks[0].procurement_GBP == pytest.approx(50_000.0, rel=1e-9)
        assert bu.tracks[0].labour_GBP == pytest.approx(0.0, rel=1e-9)
        assert bu.tracks[0].total_GBP == pytest.approx(50_000.0, rel=1e-9)

    def test_test_campaigns_and_overhead_with_cost_rates(self) -> None:
        """cost_rates_GBP supplies test day rate and overhead pct."""
        wbs = {
            "F": {
                "id": "F", "label": "F",
                "work_packages": [
                    {"subsystem_ref": "PBS-01", "priority": "full",
                     "labour_hours": 80, "rate_GBP_day": 600, "hardware_cost_GBP": 0,
                     "test_campaign_days": 4},
                ],
            }
        }
        rates = {"test_campaign_day_rate_GBP": 2500.0, "overhead_rate_pct": 15.0}
        bu = compute_bottomup(wbs, "Stage_Ride", _minimal_pbs(), cost_rates=rates)
        track = bu.tracks[0]
        # labour = 80 * 600 / 8 = 6000
        # test_campaigns = 4 * 2500 = 10000
        # overhead = (6000 + 0 + 10000) * 0.15 = 2400
        assert track.labour_GBP == pytest.approx(6_000.0, rel=1e-9)
        assert track.test_campaigns_GBP == pytest.approx(10_000.0, rel=1e-9)
        assert track.process_overhead_GBP == pytest.approx(2_400.0, rel=1e-9)
        # total = 6000 + 0 + 10000 + 2400 = 18400
        assert track.total_GBP == pytest.approx(18_400.0, rel=1e-9)

    def test_default_priority_is_full_when_missing(self) -> None:
        """WP missing 'priority' field → defaults to 'full' tier."""
        wbs = {
            "A": {
                "id": "A", "label": "A",
                "work_packages": [
                    {"subsystem_ref": "PBS-01",
                     "labour_hours": 80, "rate_GBP_day": 600, "hardware_cost_GBP": 0},
                ],
            }
        }
        bu = compute_bottomup(wbs, "Stage_Ride", _minimal_pbs())
        track = bu.tracks[0]
        assert track.floor_GBP == pytest.approx(0.0)
        assert track.deferred_GBP == pytest.approx(0.0)
        assert track.full_GBP == pytest.approx(6_000.0, rel=1e-9)

    def test_track_iteration_is_sorted_by_id(self) -> None:
        """Tracks emit in alphabetical order (byte-identical reproducibility)."""
        wbs = {
            "B": {"id": "B", "label": "B", "work_packages": []},
            "A": {"id": "A", "label": "A", "work_packages": []},
            "C": {"id": "C", "label": "C", "work_packages": []},
        }
        bu = compute_bottomup(wbs, "X", _minimal_pbs())
        ids = [t.track_id for t in bu.tracks]
        assert ids == ["A", "B", "C"]

    def test_track_with_no_work_packages_yields_zero_total(self) -> None:
        wbs = {"A": {"id": "A", "label": "Empty", "work_packages": []}}
        bu = compute_bottomup(wbs, "Stage_Ride", _minimal_pbs())
        assert bu.tracks[0].total_GBP == pytest.approx(0.0)

    def test_track_with_none_work_packages_treated_as_empty(self) -> None:
        wbs = {"A": {"id": "A", "label": "Empty", "work_packages": None}}
        bu = compute_bottomup(wbs, "Stage_Ride", _minimal_pbs())
        assert bu.tracks[0].total_GBP == pytest.approx(0.0)

    def test_pbs_template_skips_rows_without_id(self) -> None:
        """Rows without 'id' silently skipped from lookup."""
        pbs = [
            {"subsystem": "no_id", "trl": 9},  # no 'id'
            {"id": "PBS-01", "subsystem": "x", "trl": 9,
             "acquisition_type": "custom", "coupling_index": 2},
        ]
        bu = compute_bottomup(_minimal_wbs_tracks(), "Stage_Ride", pbs)
        # Should not crash; total computed from PBS-01 lookup
        assert bu.tracks[0].total_GBP == pytest.approx(7_500.0, rel=1e-9)

    def test_day_rate_falls_back_to_pbs_rate(self) -> None:
        """WP missing rate_GBP_day → use pbs_lookup rate_GBP_day."""
        wbs = {
            "A": {
                "id": "A", "label": "A",
                "work_packages": [
                    {"subsystem_ref": "PBS-01", "priority": "full",
                     "labour_hours": 80, "hardware_cost_GBP": 0},  # no rate_GBP_day
                ],
            }
        }
        pbs = [{"id": "PBS-01", "subsystem": "x", "trl": 9,
                "acquisition_type": "custom", "coupling_index": 2,
                "rate_GBP_day": 500}]
        bu = compute_bottomup(wbs, "Stage_Ride", pbs)
        # 80 * 500 / 8 = 5000
        assert bu.tracks[0].labour_GBP == pytest.approx(5_000.0, rel=1e-9)

    def test_day_rate_falls_back_to_blended_hourly(self) -> None:
        """No rate at WP or PBS → derive from cost_rates.blended_GBP_hr × 8."""
        wbs = {
            "A": {
                "id": "A", "label": "A",
                "work_packages": [
                    {"subsystem_ref": "PBS-01", "priority": "full",
                     "labour_hours": 8, "hardware_cost_GBP": 0},
                ],
            }
        }
        pbs = [{"id": "PBS-01", "subsystem": "x", "trl": 9,
                "acquisition_type": "custom", "coupling_index": 2}]
        rates = {"blended_GBP_hr": 100.0}  # day rate = 800
        bu = compute_bottomup(wbs, "X", pbs, cost_rates=rates)
        # 8 hours of labour × (100 × 8 / 8) = 8 × 100 = 800
        assert bu.tracks[0].labour_GBP == pytest.approx(800.0, rel=1e-9)

    def test_day_rate_with_no_subsystem_ref_uses_blended_fallback(self) -> None:
        """WP without subsystem_ref skips PBS lookup, falls through to cost_rates."""
        wbs = {
            "A": {
                "id": "A", "label": "A",
                "work_packages": [
                    {"priority": "full",  # no subsystem_ref
                     "labour_hours": 8, "hardware_cost_GBP": 0},
                ],
            }
        }
        rates = {"blended_GBP_hr": 50.0}  # day rate = 400
        bu = compute_bottomup(wbs, "X", _minimal_pbs(), cost_rates=rates)
        # 8 hours × 400/day ÷ 8 = 400
        assert bu.tracks[0].labour_GBP == pytest.approx(400.0, rel=1e-9)

    def test_day_rate_with_unknown_subsystem_ref_uses_blended_fallback(self) -> None:
        """WP with unknown subsystem_ref skips PBS lookup, falls through to cost_rates."""
        wbs = {
            "A": {
                "id": "A", "label": "A",
                "work_packages": [
                    {"subsystem_ref": "PBS-UNKNOWN", "priority": "full",
                     "labour_hours": 8, "hardware_cost_GBP": 0},
                ],
            }
        }
        rates = {"blended_GBP_hr": 75.0}  # day rate = 600
        bu = compute_bottomup(wbs, "X", _minimal_pbs(), cost_rates=rates)
        # 8 hours × 600/day ÷ 8 = 600
        assert bu.tracks[0].labour_GBP == pytest.approx(600.0, rel=1e-9)

    def test_day_rate_zero_when_no_source(self) -> None:
        """No rate anywhere → day_rate = 0 → labour cost = 0 (only hardware contributes)."""
        wbs = {
            "A": {
                "id": "A", "label": "A",
                "work_packages": [
                    {"subsystem_ref": "PBS-01", "priority": "full",
                     "labour_hours": 100, "hardware_cost_GBP": 5_000},
                ],
            }
        }
        pbs = [{"id": "PBS-01", "subsystem": "x", "trl": 9,
                "acquisition_type": "custom", "coupling_index": 2}]
        bu = compute_bottomup(wbs, "X", pbs)  # no cost_rates
        assert bu.tracks[0].labour_GBP == pytest.approx(0.0)
        assert bu.tracks[0].procurement_GBP == pytest.approx(5_000.0, rel=1e-9)

    def test_raises_on_empty_wbs_tracks(self) -> None:
        with pytest.raises(CostInputMissing) as exc:
            compute_bottomup({}, "X", _minimal_pbs())
        assert exc.value.block_name == "wbs_tracks"

    def test_raises_on_none_wbs_tracks(self) -> None:
        with pytest.raises(CostInputMissing) as exc:
            compute_bottomup(None, "X", _minimal_pbs())
        assert exc.value.block_name == "wbs_tracks"

    def test_raises_on_empty_pbs_template(self) -> None:
        with pytest.raises(CostInputMissing) as exc:
            compute_bottomup(_minimal_wbs_tracks(), "X", [])
        assert exc.value.block_name == "pbs_template"

    def test_raises_on_none_pbs_template(self) -> None:
        with pytest.raises(CostInputMissing) as exc:
            compute_bottomup(_minimal_wbs_tracks(), "X", None)
        assert exc.value.block_name == "pbs_template"

    def test_track_label_falls_back_to_id_when_missing(self) -> None:
        """Track without 'label' field → label defaults to track_id string."""
        wbs = {"A": {"work_packages": []}}
        bu = compute_bottomup(wbs, "X", _minimal_pbs())
        assert bu.tracks[0].label == "A"

    def test_track_value_none_treated_as_empty_dict(self) -> None:
        """track value None treated as empty dict (defensive)."""
        wbs = {"A": None}
        bu = compute_bottomup(wbs, "X", _minimal_pbs())
        assert bu.tracks[0].total_GBP == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# compute_reconciliation
# ---------------------------------------------------------------------------


class TestComputeReconciliation:
    def _td(self, p50: float = 1_000_000.0) -> TopDownResult:
        return TopDownResult(
            team_burn_GBP=p50 * 0.5, hardware_GBP=p50 * 0.2, launch_cost_GBP=0.0,
            test_overhead_GBP=p50 * 0.1, programme_margin_GBP=p50 * 0.1,
            p50_GBP=p50, p10_GBP=p50 * 0.75, p90_GBP=p50 * 1.5,
            staffing_detail=None,
        )

    def _bu(self, total: float = 1_000_000.0) -> BottomUpResult:
        return BottomUpResult(tracks=(), total_GBP=total,
                              floor_total_GBP=0.0, deferred_total_GBP=0.0,
                              full_total_GBP=0.0)

    def test_zero_divergence_when_equal(self) -> None:
        """topdown.p50 == bottomup.total → divergence_fraction = 0."""
        recon = compute_reconciliation(self._td(1_000_000), self._bu(1_000_000), 3_000_000)
        assert recon.divergence_fraction == pytest.approx(0.0, abs=1e-9)
        assert recon.divergence_pct == pytest.approx(0.0, abs=1e-9)

    def test_divergence_fraction_formula(self) -> None:
        """fraction = (td − bu) / max(bu, 1.0); pct = abs(fraction) × 100."""
        recon = compute_reconciliation(self._td(1_500_000), self._bu(1_000_000), 0.0)
        # (1.5M − 1M) / 1M = 0.5
        assert recon.divergence_fraction == pytest.approx(0.5, rel=1e-9)
        assert recon.divergence_pct == pytest.approx(50.0, rel=1e-9)

    def test_divergence_pct_is_abs_of_fraction(self) -> None:
        """topdown < bottomup → negative fraction → positive pct."""
        recon = compute_reconciliation(self._td(800_000), self._bu(1_000_000), 0.0)
        # (0.8M − 1M) / 1M = −0.2
        assert recon.divergence_fraction == pytest.approx(-0.2, rel=1e-9)
        assert recon.divergence_pct == pytest.approx(20.0, rel=1e-9)

    def test_zero_bottomup_guard(self) -> None:
        """bottomup = 0 → max(0, 1.0) prevents ZeroDivisionError."""
        recon = compute_reconciliation(self._td(500_000), self._bu(0.0), 1_000_000)
        # divisor = max(0, 1.0) = 1.0; fraction = 500_000
        assert recon.divergence_fraction == pytest.approx(500_000.0, rel=1e-6)

    def test_programme_margin_pct_formula(self) -> None:
        """margin_pct = (funding − topdown.p50) / funding × 100 when funding > 0."""
        recon = compute_reconciliation(self._td(2_100_000), self._bu(2_100_000), 3_000_000)
        # (3M − 2.1M) / 3M × 100 = 30.0
        assert recon.programme_margin_pct == pytest.approx(30.0, rel=1e-9)

    def test_programme_margin_pct_zero_when_no_funding(self) -> None:
        """funding_envelope ≤ 0 → programme_margin_pct = 0.0."""
        recon = compute_reconciliation(self._td(1_000_000), self._bu(1_000_000), 0.0)
        assert recon.programme_margin_pct == pytest.approx(0.0)

    def test_returns_reconciliation_v2_result(self) -> None:
        recon = compute_reconciliation(self._td(), self._bu(), 0.0)
        assert isinstance(recon, ReconciliationV2Result)


# ---------------------------------------------------------------------------
# verification_burden
# ---------------------------------------------------------------------------


class TestVerificationBurden:
    def test_cots_no_gap_no_coupling(self) -> None:
        """1.3 × 1.0 × 1.0 = 1.3."""
        assert verification_burden("cots", 0, 1) == pytest.approx(1.3, rel=1e-9)

    def test_heritage_baseline(self) -> None:
        assert verification_burden("heritage", 0, 1) == pytest.approx(1.8, rel=1e-9)

    def test_adapted_baseline(self) -> None:
        assert verification_burden("adapted", 0, 1) == pytest.approx(2.5, rel=1e-9)

    def test_custom_baseline(self) -> None:
        assert verification_burden("custom", 0, 1) == pytest.approx(3.5, rel=1e-9)

    def test_novel_critical_baseline(self) -> None:
        assert verification_burden("novel_critical", 0, 1) == pytest.approx(4.5, rel=1e-9)

    @pytest.mark.parametrize("acq_type,expected", [
        ("cots", 1.3),
        ("heritage", 1.8),
        ("adapted", 2.5),
        ("custom", 3.5),
        ("novel_critical", 4.5),
    ])
    def test_all_acquisition_types_baseline(self, acq_type: str, expected: float) -> None:
        assert verification_burden(acq_type, 0, 1) == pytest.approx(expected, rel=1e-9)

    def test_trl_gap_penalty(self) -> None:
        """custom (3.5) × (1 + 0.10×3) × 1.0 = 3.5 × 1.30 = 4.55."""
        assert verification_burden("custom", 3, 1) == pytest.approx(4.55, rel=1e-9)

    def test_coupling_penalty_2(self) -> None:
        """custom (3.5) × 1.0 × 1.08 = 3.78."""
        assert verification_burden("custom", 0, 2) == pytest.approx(3.78, rel=1e-9)

    def test_coupling_penalty_3(self) -> None:
        """custom (3.5) × 1.0 × 1.15 = 4.025."""
        assert verification_burden("custom", 0, 3) == pytest.approx(4.025, rel=1e-9)

    def test_negative_trl_gap_treated_as_zero(self) -> None:
        """trl_gap < 0 (exceeds threshold) → penalty factor 1.0."""
        # cots normally 1.3; with negative gap should still be 1.3
        assert verification_burden("cots", -3, 1) == pytest.approx(1.3, rel=1e-9)
        # custom 3.5 with gap=-5 → 3.5 × 1.0 × 1.0 = 3.5
        assert verification_burden("custom", -5, 1) == pytest.approx(3.5, rel=1e-9)

    def test_unknown_coupling_index_defaults_to_1_0(self) -> None:
        """coupling_index ∉ {1,2,3} → penalty 1.0."""
        # custom 3.5 with coupling=4 → 3.5
        assert verification_burden("custom", 0, 4) == pytest.approx(3.5, rel=1e-9)
        # custom 3.5 with coupling=99 → 3.5
        assert verification_burden("custom", 0, 99) == pytest.approx(3.5, rel=1e-9)

    def test_burden_capped_at_5_0(self) -> None:
        """novel_critical (4.5) × 1.20 × 1.15 = 6.21 → capped at 5.0."""
        assert verification_burden("novel_critical", 2, 3) == pytest.approx(5.0, rel=1e-9)

    def test_extreme_inputs_still_capped(self) -> None:
        """Even with huge trl_gap, output never exceeds 5.0."""
        assert verification_burden("novel_critical", 100, 3) == pytest.approx(5.0, rel=1e-9)

    def test_raises_on_unknown_acquisition_type(self) -> None:
        with pytest.raises(ValueError) as exc:
            verification_burden("unknown_kind", 0, 1)
        assert "unknown_kind" in str(exc.value)

    def test_raises_on_empty_string(self) -> None:
        with pytest.raises(ValueError):
            verification_burden("", 0, 1)


# ---------------------------------------------------------------------------
# implied_campaign
# ---------------------------------------------------------------------------


class TestImpliedCampaign:
    @pytest.mark.parametrize("acq_type,expected", [
        ("cots", "Buy and fly"),
        ("heritage", "Qualification review"),
        ("adapted", "Delta qualification"),
        ("custom", "Full qualification campaign"),
        ("novel_critical", "Full qualification + extended test campaign"),
    ])
    def test_lookup(self, acq_type: str, expected: str) -> None:
        assert implied_campaign(acq_type) == expected

    def test_raises_on_unknown(self) -> None:
        with pytest.raises(ValueError) as exc:
            implied_campaign("unknown_kind")
        assert "unknown_kind" in str(exc.value)


# ---------------------------------------------------------------------------
# CostInputMissing
# ---------------------------------------------------------------------------


class TestCostInputMissing:
    def test_block_name_attribute(self) -> None:
        exc = CostInputMissing("wbs_tracks")
        assert exc.block_name == "wbs_tracks"

    def test_str_representation_contains_block_name(self) -> None:
        exc = CostInputMissing("staffing_profile")
        assert "staffing_profile" in str(exc)

    def test_is_exception_subclass(self) -> None:
        assert issubclass(CostInputMissing, Exception)

    def test_can_be_raised_and_caught(self) -> None:
        with pytest.raises(CostInputMissing) as info:
            raise CostInputMissing("X")
        assert info.value.block_name == "X"


# ---------------------------------------------------------------------------
# Track-level smoke for TrackCostResult shape (frozen guarantee)
# ---------------------------------------------------------------------------


class TestTrackCostResultShape:
    def test_track_result_frozen(self) -> None:
        """TrackCostResult is frozen — mutation raises FrozenInstanceError."""
        bu = compute_bottomup(_minimal_wbs_tracks(), "Stage_Ride", _minimal_pbs())
        track = bu.tracks[0]
        from dataclasses import FrozenInstanceError
        with pytest.raises(FrozenInstanceError):
            track.total_GBP = 0.0  # type: ignore[misc]
        assert isinstance(track, TrackCostResult)
