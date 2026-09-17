"""Unit tests for knowledge/trades.py."""
from __future__ import annotations

import pytest

from analyses.trades.trades import ahp_weights, maut_score, sensitivity, utility
from analyses.types import AHPConsistencyError


class TestUtility:
    def test_linear_midpoint_is_half(self) -> None:
        cfg = {"min": 0.0, "max": 1.0, "shape": "linear"}
        assert utility(0.5, cfg) == pytest.approx(0.5, rel=1e-9)

    def test_concave_midpoint(self) -> None:
        cfg = {"min": 0.0, "max": 1.0, "shape": "concave"}
        # x=0.5; concave = 1 - (1-0.5)^2 = 1 - 0.25 = 0.75
        assert utility(0.5, cfg) == pytest.approx(0.75, rel=1e-9)

    def test_convex_midpoint(self) -> None:
        cfg = {"min": 0.0, "max": 1.0, "shape": "convex"}
        # x=0.5; convex = 0.5^2 = 0.25
        assert utility(0.5, cfg) == pytest.approx(0.25, rel=1e-9)

    def test_clamp_below_min(self) -> None:
        cfg = {"min": 1.0, "max": 5.0, "shape": "linear"}
        assert utility(0.0, cfg) == pytest.approx(0.0)

    def test_clamp_above_max(self) -> None:
        cfg = {"min": 1.0, "max": 5.0, "shape": "linear"}
        assert utility(10.0, cfg) == pytest.approx(1.0)

    def test_invalid_shape_raises(self) -> None:
        cfg = {"min": 0.0, "max": 1.0, "shape": "sigmoid"}
        with pytest.raises(ValueError, match="shape"):
            utility(0.5, cfg)

    def test_default_shape_is_concave(self) -> None:
        cfg_no_shape = {"min": 0.0, "max": 1.0}
        cfg_concave = {"min": 0.0, "max": 1.0, "shape": "concave"}
        assert utility(0.5, cfg_no_shape) == pytest.approx(utility(0.5, cfg_concave))


class TestMautScore:
    def test_single_moe(self) -> None:
        moes = [{"name": "mass", "min": 0.0, "max": 100.0, "shape": "linear"}]
        weights = [1.0]
        dp = {"mass": 50.0}
        score = maut_score(dp, moes, weights)
        assert score == pytest.approx(0.5, rel=1e-9)

    def test_weighted_sum(self) -> None:
        moes = [
            {"name": "mass", "min": 0.0, "max": 100.0, "shape": "linear"},
            {"name": "cost", "min": 0.0, "max": 100.0, "shape": "linear"},
        ]
        weights = [0.6, 0.4]
        dp = {"mass": 100.0, "cost": 0.0}
        # mass utility = 1.0, cost utility = 0.0
        score = maut_score(dp, moes, weights)
        assert score == pytest.approx(0.6, rel=1e-9)

    def test_mismatched_lengths_raises(self) -> None:
        moes = [{"name": "mass", "min": 0.0, "max": 1.0}]
        with pytest.raises(ValueError, match="length"):
            maut_score({"mass": 0.5}, moes, [0.5, 0.5])

    def test_default_shape_concave_used(self) -> None:
        # moe without 'shape' key defaults to concave
        moes = [{"name": "x", "min": 0.0, "max": 1.0}]
        score = maut_score({"x": 0.5}, moes, [1.0])
        # concave: 1 - (1-0.5)^2 = 0.75
        assert score == pytest.approx(0.75, rel=1e-9)


class TestAhpWeights:
    def test_2x2_identity_equal_weights(self) -> None:
        weights, cr = ahp_weights([[1.0, 1.0], [1.0, 1.0]])
        assert sum(weights) == pytest.approx(1.0, rel=1e-6)
        assert cr == pytest.approx(0.0, abs=1e-9)
        assert all(w >= 0.0 for w in weights)

    def test_consistent_3x3_weights_sum_to_1(self) -> None:
        A = [[1.0, 2.0, 4.0], [0.5, 1.0, 2.0], [0.25, 0.5, 1.0]]  # noqa: N806  # A = pairwise matrix
        weights, cr = ahp_weights(A)
        assert sum(weights) == pytest.approx(1.0, rel=1e-6)
        assert cr < 0.10

    def test_inconsistent_raises_by_default(self) -> None:
        A = [[1.0, 9.0, 1 / 9], [1 / 9, 1.0, 9.0], [9.0, 1 / 9, 1.0]]  # noqa: N806  # A = pairwise matrix
        with pytest.raises(AHPConsistencyError) as exc_info:
            ahp_weights(A)
        assert exc_info.value.cr > 0.10

    def test_allow_inconsistent_flag(self) -> None:
        A = [[1.0, 9.0, 1 / 9], [1 / 9, 1.0, 9.0], [9.0, 1 / 9, 1.0]]  # noqa: N806  # A = pairwise matrix
        weights, cr = ahp_weights(A, allow_inconsistent=True)
        assert sum(weights) == pytest.approx(1.0, rel=1e-3)
        assert cr > 0.10

    def test_n_less_than_2_raises(self) -> None:
        with pytest.raises(ValueError):
            ahp_weights([[1.0]])

    def test_non_square_raises(self) -> None:
        with pytest.raises(ValueError):
            ahp_weights([[1.0, 2.0], [1.0]])


@pytest.mark.timeout(300)
class TestSensitivity:
    def test_returns_empty_dict_fewer_than_3_rows(self) -> None:
        import pandas as pd
        df = pd.DataFrame({"x": [1.0, 2.0], "y": [2.0, 4.0]})
        result = sensitivity(df, "y", ["x"])
        assert result == {}

    def test_positive_correlation(self) -> None:
        import pandas as pd
        df = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0, 5.0], "y": [2.0, 4.0, 6.0, 8.0, 10.0]})
        result = sensitivity(df, "y", ["x"])
        assert "x" in result
        assert result["x"] > 0.9

    def test_missing_col_silently_excluded(self) -> None:
        import pandas as pd
        df = pd.DataFrame({"x": [1.0, 2.0, 3.0], "y": [1.0, 2.0, 3.0]})
        result = sensitivity(df, "y", ["x", "z_absent"])
        assert "z_absent" not in result
        assert "x" in result

    def test_multiple_input_cols(self) -> None:
        import pandas as pd
        df = pd.DataFrame(
            {
                "a": [1.0, 2.0, 3.0, 4.0, 5.0],
                "b": [5.0, 4.0, 3.0, 2.0, 1.0],
                "y": [1.0, 2.0, 3.0, 4.0, 5.0],
            }
        )
        result = sensitivity(df, "y", ["a", "b"])
        assert "a" in result
        assert "b" in result
