"""Unit tests for knowledge/risk.py."""
from __future__ import annotations

import pytest

from analyses.requirements_risk.risk import format_risk_statement, risk_score, trl_gap


class TestRiskScore:
    def test_red_zone(self) -> None:
        r = risk_score(5, 5)
        assert r.colour == "red"
        assert r.action_level == "immediate"
        assert r.score == 25

    def test_orange_zone(self) -> None:
        r = risk_score(4, 2)
        assert r.colour == "orange"
        assert r.action_level == "monitor"

    def test_yellow_zone(self) -> None:
        r = risk_score(3, 2)
        assert r.colour == "yellow"
        assert r.action_level == "monitor"

    def test_green_zone(self) -> None:
        r = risk_score(1, 1)
        assert r.colour == "green"
        assert r.action_level == "accept"

    def test_score_is_probability_times_impact(self) -> None:
        r = risk_score(3, 4)
        assert r.score == 12

    def test_out_of_range_probability_raises(self) -> None:
        with pytest.raises(ValueError, match="probability"):
            risk_score(0, 3)

    def test_out_of_range_impact_raises(self) -> None:
        with pytest.raises(ValueError, match="impact"):
            risk_score(3, 6)

    def test_boundary_1_5(self) -> None:
        r = risk_score(1, 5)
        assert r.colour in {"orange", "red", "yellow"}  # per _COLOUR_MAP

    def test_boundary_5_1(self) -> None:
        r = risk_score(5, 1)
        assert r.colour in {"orange", "red", "yellow"}  # per _COLOUR_MAP


class TestFormatRiskStatement:
    def test_exact_format(self) -> None:
        result = format_risk_statement("the thermal shield fails", "capsule burns up")
        assert result == "IF the thermal shield fails, THEN capsule burns up."

    def test_ends_with_period(self) -> None:
        result = format_risk_statement("X", "Y")
        assert result.endswith(".")

    def test_if_then_structure(self) -> None:
        result = format_risk_statement("A", "B")
        assert result.startswith("IF ")
        assert ", THEN " in result


class TestTRLGap:
    def test_mcr_threshold_is_2(self) -> None:
        r = trl_gap(1, "MCR")
        assert r.required_trl == 2
        assert r.gap == 1
        assert r.meets_threshold is False

    def test_meets_threshold_when_current_gte_required(self) -> None:
        r = trl_gap(3, "MCR")
        assert r.meets_threshold is True
        assert r.gap == -1

    def test_all_gate_thresholds(self) -> None:
        assert trl_gap(0, "MCR").required_trl == 2
        assert trl_gap(0, "CoDR").required_trl == 3
        assert trl_gap(0, "SRR").required_trl == 4
        assert trl_gap(0, "PDR").required_trl == 5

    def test_invalid_gate_raises(self) -> None:
        with pytest.raises(ValueError, match="gate"):
            trl_gap(3, "FDR")
