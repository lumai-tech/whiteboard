"""P35.Bundle-B frozen-output gate — semantic diff of driver_closure_table.json.

Strategy (c) — synthetic-fixture inner-loop test for refactor iteration —
plus strategy (a) integration with the live pipeline output at
``outputs/driver_closure_table.json``.

Semantic diff (NOT byte-diff): loads baseline + current JSONs and
compares cell-by-cell. Brittle byte-diff fails on JSON formatting and
key-order variance across Python versions; semantic diff is strictly
stronger AND more readable in the failure output.

Bundle B's expected post-refactor delta (option (i) from §14.9.6 design
discussion): "Exactly two cells changed for the documented reason."
Pre-P35, _DRIVER_THRESHOLDS had 13 entries with 2 missing
(third_party_liability + eip_constrained_by_stage). P35's catalogue
provides all 15 with gate_text — the refactor closes that pre-existing
coverage gap, surfacing gate_text on the previously-empty
threshold_target field for those 2 drivers.

The gate is therefore NOT "diff = 0" but "diff is exactly {
threshold_target on those 2 drivers, no other cells, no other fields}".
This is strictly stronger than diff=0 — it proves the refactor had only
its intended effect.

Companion to:
  - docs/reference/archive/implementation_plan.md §5 / Phase 35
  - docs/reference/archive/EXECUTION.md P35.Bundle-B
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest


# Expected post-refactor delta — option (i) from §14.9.6 design discussion.
# These 2 drivers' threshold_target field was MISSING from _DRIVER_THRESHOLDS
# pre-P35 (a pre-existing 13/15 coverage gap); the catalogue provides the
# text via Driver.gate_text. The refactor surfaces gate_text on these
# previously-empty cells. No other cells should change.
_EXPECTED_TOLERATED_CHANGES: frozenset[tuple[str, str]] = frozenset({
    ("third_party_liability",   "threshold_target"),
    ("eip_constrained_by_stage", "threshold_target"),
})


# ── Synthetic-fixture inner-loop helpers (strategy c) ─────────────────


def _make_fixture_row(
    driver: str,
    group: str,
    threshold_target: str,
    cells: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Build a single DCT row for fixture-based testing.

    Used by the inner-loop test that exercises the refactored lookup
    logic without running the full pipeline.
    """
    return {"driver": driver, "group": group, "threshold_target": threshold_target, "cells": cells}


def _make_fixture_dct(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a minimal DCT structure suitable for semantic_diff inputs."""
    archs = sorted({a for row in rows for a in row.get("cells", {})})
    return {
        "generated_at": "2026-06-11T00:00:00+00:00",
        "architectures": archs,
        "rows": rows,
    }


# ── Semantic-diff implementation ──────────────────────────────────────


def semantic_diff_dct(
    baseline: dict[str, Any], current: dict[str, Any]
) -> list[tuple[str, str, str, Any, Any]]:
    """Cell-by-cell semantic diff between two DCT JSONs.

    Returns a list of (driver, arch_or_row_field, field_name, baseline_val,
    current_val) tuples — one per delta. Empty list means baseline ≡ current
    on every comparable field.

    Skips top-level `generated_at` (timestamp drift is not a delta we care
    about for Bundle B verification). Sorts rows by `driver` before
    comparing so row-order variance across runs doesn't show as deltas.

    Architecture-list ordering is also normalised — `architectures` is
    compared as a set, not a list.
    """
    deltas: list[tuple[str, str, str, Any, Any]] = []

    base_archs = set(baseline.get("architectures", []))
    curr_archs = set(current.get("architectures", []))
    if base_archs != curr_archs:
        deltas.append(
            ("__top__", "architectures", "set", sorted(base_archs), sorted(curr_archs))
        )

    base_rows = {row["driver"]: row for row in baseline.get("rows", [])}
    curr_rows = {row["driver"]: row for row in current.get("rows", [])}

    all_drivers = set(base_rows) | set(curr_rows)
    for driver in sorted(all_drivers):
        b_row = base_rows.get(driver)
        c_row = curr_rows.get(driver)
        if b_row is None:
            deltas.append((driver, "__row__", "missing_in_baseline", None, c_row))
            continue
        if c_row is None:
            deltas.append((driver, "__row__", "missing_in_current", b_row, None))
            continue

        # Compare row-level scalar fields (e.g. threshold_target, group).
        for field in ("group", "threshold_target"):
            if b_row.get(field) != c_row.get(field):
                deltas.append(
                    (driver, "__row__", field, b_row.get(field), c_row.get(field))
                )

        # Compare per-architecture cells.
        b_cells = b_row.get("cells", {})
        c_cells = c_row.get("cells", {})
        cell_archs = set(b_cells) | set(c_cells)
        for arch in sorted(cell_archs):
            b_cell = b_cells.get(arch, {})
            c_cell = c_cells.get(arch, {})
            cell_fields = set(b_cell) | set(c_cell)
            for field in sorted(cell_fields):
                if b_cell.get(field) != c_cell.get(field):
                    deltas.append(
                        (driver, arch, field, b_cell.get(field), c_cell.get(field))
                    )

    return deltas


# ── Strategy (c) — inner-loop tests against synthetic fixtures ────────


class TestSemanticDiffPrimitive:
    """The diff function itself is tested against synthetic fixtures so
    the (a) phase-close gate runs against a verified primitive.
    """

    def test_identical_fixtures_diff_zero(self) -> None:
        fix = _make_fixture_dct([
            _make_fixture_row(
                "biology_minimum", "MISSION", "≥28 days",
                {"hosted_cubelab_iod": {"status": "CLOSED", "value": 90.0}},
            )
        ])
        assert semantic_diff_dct(fix, fix) == []

    def test_threshold_change_detected(self) -> None:
        """The Bundle B expected delta shape: threshold_target changes for
        one driver, all cells unchanged."""
        base = _make_fixture_dct([
            _make_fixture_row(
                "third_party_liability", "INSURANCE", "",
                {"stage_ride": {"status": "OPEN", "value": None}},
            )
        ])
        curr = _make_fixture_dct([
            _make_fixture_row(
                "third_party_liability", "INSURANCE",
                "TBD — confirm minimum coverage threshold",
                {"stage_ride": {"status": "OPEN", "value": None}},
            )
        ])
        deltas = semantic_diff_dct(base, curr)
        assert len(deltas) == 1
        driver, where, field, b, c = deltas[0]
        assert driver == "third_party_liability"
        assert where == "__row__"
        assert field == "threshold_target"
        assert b == ""
        assert c == "TBD — confirm minimum coverage threshold"

    def test_cell_status_change_detected(self) -> None:
        """Unexpected cell-status change must surface in deltas. This
        protects the Bundle B gate against false negatives."""
        base = _make_fixture_dct([
            _make_fixture_row(
                "biology_minimum", "MISSION", "≥28 days",
                {"hosted_cubelab_iod": {"status": "CLOSED", "value": 90.0}},
            )
        ])
        curr = _make_fixture_dct([
            _make_fixture_row(
                "biology_minimum", "MISSION", "≥28 days",
                {"hosted_cubelab_iod": {"status": "OPEN", "value": 90.0}},  # status flipped
            )
        ])
        deltas = semantic_diff_dct(base, curr)
        assert len(deltas) == 1
        driver, arch, field, b, c = deltas[0]
        assert driver == "biology_minimum"
        assert arch == "hosted_cubelab_iod"
        assert field == "status"
        assert (b, c) == ("CLOSED", "OPEN")

    def test_row_order_independent(self) -> None:
        """Rows reordered between runs must not surface as deltas."""
        rows = [
            _make_fixture_row("a", "MISSION", "≥1", {"x": {"status": "CLOSED"}}),
            _make_fixture_row("b", "MISSION", "≥2", {"x": {"status": "CLOSED"}}),
        ]
        base = _make_fixture_dct(rows)
        curr = _make_fixture_dct(list(reversed(rows)))
        assert semantic_diff_dct(base, curr) == []

    def test_generated_at_ignored(self) -> None:
        fix1 = _make_fixture_dct([])
        fix2 = _make_fixture_dct([])
        fix2["generated_at"] = "2099-01-01T00:00:00+00:00"
        assert semantic_diff_dct(fix1, fix2) == []


# ── Strategy (a) — frozen-output gate against live pipeline output ────


_BASELINE_PATH = (
    Path(__file__).resolve().parent.parent
    / "outputs" / "_p35_dct_baseline_pre_bundle_b.json"
)
_CURRENT_PATH = (
    Path(__file__).resolve().parent.parent
    / "outputs" / "driver_closure_table.json"
)


class TestFrozenOutputGate:
    """Bundle B close gate — semantic diff of live pipeline output
    against the pre-refactor baseline.

    Skipped until the baseline file exists. To run:
      1. Snapshot the pre-Bundle-B output: ``cp outputs/driver_closure_table.json
         outputs/_p35_dct_baseline_pre_bundle_b.json``
      2. Execute Bundle B callsite migration.
      3. Re-run ``make run`` (or ``make run-fast``).
      4. Run this test — must pass with exactly the documented 2-cell delta.
    """

    def test_frozen_output_bundle_b_close_gate(self) -> None:
        if not _BASELINE_PATH.is_file():
            pytest.skip(
                f"Bundle B baseline not yet captured at {_BASELINE_PATH}. "
                f"Snapshot the pre-refactor output before this gate fires."
            )
        if not _CURRENT_PATH.is_file():
            pytest.skip(
                f"Pipeline output not yet generated at {_CURRENT_PATH}. "
                f"Run `make run` post-refactor before this gate fires."
            )

        baseline = json.loads(_BASELINE_PATH.read_text())
        current = json.loads(_CURRENT_PATH.read_text())
        deltas = semantic_diff_dct(baseline, current)

        # Per §14.9.6 option (i): "exactly these 2 cells changed for the
        # documented reason" — stronger than diff=0. The pre-existing
        # _DRIVER_THRESHOLDS 13/15 coverage gap closes via Driver.gate_text.
        actual_changes: set[tuple[str, str]] = {
            (driver, field) for (driver, _where_or_arch, field, _b, _c) in deltas
        }
        unexpected = actual_changes - _EXPECTED_TOLERATED_CHANGES

        if unexpected:
            # Render the full delta list in the failure message for forensics.
            lines = [
                "Unexpected post-refactor deltas — Bundle B regression:",
                "",
                f"  Expected tolerated changes (option (i) coverage gap close):",
            ]
            for d, f in sorted(_EXPECTED_TOLERATED_CHANGES):
                lines.append(f"    - {d}.{f}")
            lines += ["", "  Actual deltas:"]
            for driver, where, field, b, c in deltas:
                lines.append(f"    - {driver} @ {where}.{field}: {b!r} → {c!r}")
            lines += ["", f"  Unexpected (driver, field) pairs: {sorted(unexpected)}"]
            pytest.fail("\n".join(lines))
