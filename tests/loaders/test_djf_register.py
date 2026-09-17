"""Phase 29 / Plan 01 — DJF register loader coverage (D-11, D-12).

The Decision.category enum (D-11) is a fail-load required field on the Pydantic
schema. This module asserts that all 12 M1 decisions in
data/catalogue/system/M1/decisions.yaml carry a valid category and that the
distribution covers all three architectural viewpoints (functional / logical /
physical) with sum = 12. Regression tests prove that omitting or invalidating
the category surfaces as a ValidationError, preserving the fail-load contract
that the v2 tab modules (29-04/05/06) rely on to filter DJF cards.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from schema.system_architecture_schema import Decision, SystemArchitecture


_M1_DECISIONS = Path("data/catalogue/system/M1/decisions.yaml")
_ALLOWED = {"functional", "logical", "physical"}


def _load_decisions() -> list[dict]:
    data = yaml.safe_load(_M1_DECISIONS.read_text())
    return data["decisions"]


class TestDjfRegisterCategory:
    """D-11 + D-12 — every M1 decision must carry a valid category."""

    def test_all_12_decisions_parse_via_pydantic(self) -> None:
        rows = _load_decisions()
        assert len(rows) == 12, f"M1 must have exactly 12 decisions, got {len(rows)}"
        arch = SystemArchitecture(decisions=[Decision(**r) for r in rows])
        assert len(arch.decisions) == 12

    def test_every_category_is_valid_enum(self) -> None:
        for r in _load_decisions():
            cat = r.get("category")
            assert cat in _ALLOWED, f"{r['id']}: category {cat!r} not in {_ALLOWED}"

    def test_distribution_covers_all_three(self) -> None:
        counts: dict[str, int] = {"functional": 0, "logical": 0, "physical": 0}
        for r in _load_decisions():
            counts[r["category"]] += 1
        assert counts["functional"] >= 1, f"category counts: {counts}"
        assert counts["logical"] >= 1, f"category counts: {counts}"
        assert counts["physical"] >= 1, f"category counts: {counts}"
        assert sum(counts.values()) == 12, f"sum of counts ({counts}) != 12"

    def test_omitting_category_raises(self) -> None:
        from pydantic import ValidationError
        rows = _load_decisions()
        row = dict(rows[0])
        row.pop("category", None)
        with pytest.raises(ValidationError):
            Decision(**row)

    def test_invalid_category_raises(self) -> None:
        from pydantic import ValidationError
        rows = _load_decisions()
        row = dict(rows[0])
        row["category"] = "not_a_category"
        with pytest.raises(ValidationError):
            Decision(**row)
