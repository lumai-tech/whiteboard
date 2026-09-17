"""Unit tests for knowledge/cost.py."""
from __future__ import annotations

import pytest

from analyses.cost.cost import cost_reconciliation, parametric_cost, wbs_cost
from analyses.types import WBSCostResult, WBSItem


class TestParametricCost:
    def test_basic_formula(self) -> None:
        # team_burn = 2 * 6 * 100.0 * 160 = 192_000
        # test_cost = 192_000 * 0.15 = 28_800
        # subtotal = 192_000 + 50_000 + 28_800 = 270_800
        # margin = 270_800 * 0.20 = 54_160
        # total = 270_800 + 54_160 = 324_960
        r = parametric_cost(2.0, 6.0, 100.0, 50_000.0)
        assert r.team_burn_GBP == pytest.approx(192_000.0, rel=1e-9)
        assert r.programme_margin_GBP == pytest.approx(54_160.0, rel=1e-9)
        assert r.total_GBP == pytest.approx(324_960.0, rel=1e-9)

    def test_zero_launch_cost(self) -> None:
        r = parametric_cost(1.0, 12.0, 50.0, 0.0)
        assert r.total_GBP > 0.0
        assert r.launch_cost_GBP == pytest.approx(0.0)

    def test_custom_test_burden_fraction(self) -> None:
        r_default = parametric_cost(2.0, 6.0, 100.0, 0.0)
        r_custom = parametric_cost(2.0, 6.0, 100.0, 0.0, test_burden_fraction=0.30)
        assert r_custom.test_cost_GBP > r_default.test_cost_GBP

    def test_programme_margin_is_20pct_of_subtotal(self) -> None:
        r = parametric_cost(1.0, 1.0, 1000.0, 0.0)
        subtotal = r.team_burn_GBP + r.launch_cost_GBP + r.test_cost_GBP
        assert r.programme_margin_GBP == pytest.approx(subtotal * 0.20, rel=1e-9)


class TestWBSCost:
    def test_single_item(self) -> None:
        item = WBSItem(
            wbs_id="1.1",
            description="Structures",
            labour_hours=100.0,
            rate_GBP_per_hour=80.0,
            hardware_cost_GBP=5_000.0,
        )
        r = wbs_cost([item])
        assert r.total_GBP == pytest.approx(100.0 * 80.0 + 5_000.0, rel=1e-9)

    def test_multiple_items_sum(self) -> None:
        items = [
            WBSItem(wbs_id="1.1", description="A", labour_hours=50.0,
                    rate_GBP_per_hour=100.0, hardware_cost_GBP=0.0),
            WBSItem(wbs_id="1.2", description="B", labour_hours=50.0,
                    rate_GBP_per_hour=100.0, hardware_cost_GBP=1_000.0),
        ]
        r = wbs_cost(items)
        assert r.total_GBP == pytest.approx(11_000.0, rel=1e-9)

    def test_empty_list_returns_zero(self) -> None:
        r = wbs_cost([])
        assert r.total_GBP == pytest.approx(0.0)

    def test_items_stored_as_tuple(self) -> None:
        item = WBSItem(wbs_id="1.1", description="X", labour_hours=1.0, rate_GBP_per_hour=1.0, hardware_cost_GBP=0.0)
        r = wbs_cost([item])
        assert isinstance(r.items, tuple)


class TestCostReconciliation:
    def test_agreement_zero_delta(self) -> None:
        p = parametric_cost(1.0, 1.0, 1000.0, 0.0)
        w = WBSCostResult(items=(), total_GBP=p.total_GBP)
        r = cost_reconciliation(p, w)
        assert r.delta_fraction == pytest.approx(0.0, abs=1e-9)
        assert r.high_uncertainty is False

    def test_high_uncertainty_when_delta_exceeds_30pct(self) -> None:
        p = parametric_cost(5.0, 12.0, 200.0, 100_000.0)
        w = WBSCostResult(items=(), total_GBP=p.total_GBP * 0.50)
        r = cost_reconciliation(p, w)
        assert abs(r.delta_fraction) > 0.30
        assert r.high_uncertainty is True

    def test_zero_wbs_total_guard(self) -> None:
        p = parametric_cost(1.0, 1.0, 100.0, 0.0)
        w = WBSCostResult(items=(), total_GBP=0.0)
        r = cost_reconciliation(p, w)
        # max(0.0, 1.0) guard prevents ZeroDivisionError
        assert r.delta_fraction == pytest.approx(p.total_GBP / 1.0, rel=1e-6)
