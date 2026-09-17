"""Fast regression tests for the cold/warm output comparator."""

from __future__ import annotations

from scripts.verify_cold_warm import _compare_outputs


def test_compare_outputs_detects_changed_and_one_sided_outputs() -> None:
    changed, cold_only, warm_only = _compare_outputs(
        {"same.json": "a", "changed.json": "b", "cold.json": "c"},
        {"same.json": "a", "changed.json": "d", "warm.json": "e"},
    )

    assert changed == ["changed.json"]
    assert cold_only == ["cold.json"]
    assert warm_only == ["warm.json"]
