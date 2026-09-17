"""Unit tests for process/gate_readiness.py — Phase 21 re-mapping (Option A step semantics).

Tests are pinned to the new 4-criterion schema:
  Step 1: "Driver Closure Table populated"
  Step 2: "Engagement items actioned"
  Step 3: "Hardware baseline confirmed"
  Step 4: "SRR gate criteria met"
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest


# ───────── fixtures ─────────

@pytest.fixture
def patched_outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Patch process.gate_readiness._OUTPUTS to tmp_path; return tmp_path."""
    import process.gate_readiness as gr
    monkeypatch.setattr(gr, "_OUTPUTS", tmp_path)
    return tmp_path


# ───────── _step_overall priority (D-03) ─────────

class TestStepOverallPriority:
    def test_empty_list_returns_not_computed(self) -> None:
        from process.gate_readiness import _step_overall
        assert _step_overall([]) == "not_computed"

    def test_any_not_computed_wins(self) -> None:
        from process.gate_readiness import _step_overall
        assert _step_overall(["met", "met", "not_computed"]) == "not_computed"
        assert _step_overall(["not_met", "not_computed"]) == "not_computed"

    def test_not_met_dominates_when_no_not_computed(self) -> None:
        from process.gate_readiness import _step_overall
        assert _step_overall(["met", "not_met", "approaching"]) == "not_met"

    def test_approaching_when_no_blocker(self) -> None:
        from process.gate_readiness import _step_overall
        assert _step_overall(["met", "approaching", "met"]) == "approaching"

    def test_all_met_returns_met(self) -> None:
        from process.gate_readiness import _step_overall
        assert _step_overall(["met", "met", "met"]) == "met"


# ───────── Step 1: Driver Closure Table populated ─────────

class TestStep1DctCriteria:
    def test_no_file_returns_not_computed(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=1)
        assert len(r) == 1
        assert r[0]["text"] == "Driver Closure Table populated"
        assert r[0]["status"] == "not_computed"

    def test_50pct_closed_returns_met(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {
            "trusted_picture": {
                "closed_cells": 2,
                "open_cells": 2,
            },
        }
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=1)
        assert r[0]["status"] == "met"
        assert "2/4" in r[0]["computed_value"]

    def test_25pct_closed_returns_approaching(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {
            "trusted_picture": {
                "closed_cells": 1,
                "open_cells": 3,
            },
        }
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=1)
        assert r[0]["status"] == "approaching"

    def test_10pct_closed_returns_not_met(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {
            "trusted_picture": {
                "closed_cells": 1,
                "open_cells": 9,
            },
        }
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=1)
        assert r[0]["status"] == "not_met"

    def test_missing_counts_returns_not_computed(self, patched_outputs: Path) -> None:
        (patched_outputs / "whiteboard_export.json").write_text(
            json.dumps({"trusted_picture": {}})
        )
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=1)
        assert r[0]["status"] == "not_computed"


# ───────── Step 2: Engagement items actioned ─────────

class TestStep2EngagementCriteria:
    def test_no_file_returns_not_computed(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=2)
        assert len(r) == 1
        assert r[0]["text"] == "Engagement items actioned"
        assert r[0]["status"] == "not_computed"

    def test_all_complete_returns_met(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {
            "external_dependencies": [
                {"engagement_status": "COMPLETE"},
                {"engagement_status": "COMPLETE"},
                {"engagement_status": "COMPLETE"},
            ]
        }
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=2)
        assert r[0]["status"] == "met"
        assert "3/3" in r[0]["computed_value"]

    def test_in_progress_counts_as_actioned(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {
            "external_dependencies": [
                {"engagement_status": "IN_PROGRESS"},
                {"engagement_status": "COMPLETE"},
            ]
        }
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=2)
        assert r[0]["status"] == "met"

    def test_all_na_returns_not_computed(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {
            "external_dependencies": [
                {"engagement_status": "N/A"},
                {"engagement_status": "N/A"},
            ]
        }
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=2)
        assert r[0]["status"] == "not_computed"

    def test_50pct_actioned_returns_approaching(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {
            "external_dependencies": [
                {"engagement_status": "COMPLETE"},
                {"engagement_status": "REQUIRED"},
            ]
        }
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=2)
        assert r[0]["status"] == "approaching"

    def test_below_50pct_returns_not_met(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {
            "external_dependencies": [
                {"engagement_status": "REQUIRED"},
                {"engagement_status": "REQUIRED"},
                {"engagement_status": "REQUIRED"},
                {"engagement_status": "COMPLETE"},
            ]
        }
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=2)
        assert r[0]["status"] == "not_met"


# ───────── Step 3: Hardware baseline confirmed ─────────

class TestStep3HardwareCriteria:
    def test_no_registry_returns_not_computed(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_step
        with patch("supply.registry.SupplyRegistry.__init__", side_effect=OSError("no catalogue")):
            r = evaluate_step(step=3)
        assert len(r) == 1
        assert r[0]["text"] == "Hardware baseline confirmed"
        assert r[0]["status"] == "not_computed"

    def test_5_contracted_returns_met(self, patched_outputs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from supply.base import ProcurementStatus, Product, Supplier
        from supply.base import ExportClassification, InterfaceSpec
        import process.gate_readiness as gr

        def _mock_init(self: Any, catalogue_dir: Path) -> None:
            iface = InterfaceSpec(mechanical="", electrical="", data="")
            p = Product(
                tag="p", supplier_tag="s", model="m",
                mass_kg=1.0, volume_m3=0.001, cost_gbp=1000.0,
                lead_time_weeks=4, trl=7,
                export_classification=ExportClassification.EAR99,
                interface=iface, performance={},
            )
            sup = Supplier(tag="s", entity="E", country="GB",
                           status=ProcurementStatus.CONTRACTED,
                           products=[p, p, p, p, p])
            self._products: dict[str, Any] = {"p": p}
            self._suppliers: dict[str, Any] = {"s": sup}
            self._by_category: dict[str, Any] = {}

        monkeypatch.setattr("supply.registry.SupplyRegistry.__init__", _mock_init)
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=3)
        assert r[0]["status"] == "met"

    def test_no_products_returns_not_computed(self, patched_outputs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from supply.base import ProcurementStatus, Supplier
        import process.gate_readiness as gr

        def _mock_init(self: Any, catalogue_dir: Path) -> None:
            self._products: dict[str, Any] = {}
            self._suppliers: dict[str, Any] = {}
            self._by_category: dict[str, Any] = {}

        monkeypatch.setattr("supply.registry.SupplyRegistry.__init__", _mock_init)
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=3)
        assert r[0]["status"] == "not_computed"


# ───────── Step 4: SRR gate criteria met ─────────

class TestStep4SrrCriteria:
    def test_no_file_returns_not_computed(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=4)
        assert len(r) == 1
        assert r[0]["text"] == "SRR gate criteria met"
        assert r[0]["status"] == "not_computed"

    def test_verdict_ready_returns_met(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {"gate_readiness": {"verdict": "READY"}}
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=4)
        assert r[0]["status"] == "met"

    def test_verdict_approaching_returns_approaching(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {"gate_readiness": {"verdict": "APPROACHING"}}
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=4)
        assert r[0]["status"] == "approaching"

    def test_verdict_not_ready_returns_not_met(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {"gate_readiness": {"verdict": "NOT_READY"}}
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=4)
        assert r[0]["status"] == "not_met"

    def test_verdict_not_assessed_returns_not_computed(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {"gate_readiness": {"verdict": "NOT_ASSESSED"}}
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_step
        r = evaluate_step(step=4)
        assert r[0]["status"] == "not_computed"


# ───────── evaluate_all_steps ─────────

class TestEvaluateAllSteps:
    def test_returns_four_keys(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_all_steps
        r = evaluate_all_steps()
        assert set(r.keys()) == {"1", "2", "3", "4"}

    def test_each_step_has_one_criterion(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_all_steps
        r = evaluate_all_steps()
        for step_key in ("1", "2", "3", "4"):
            assert r[step_key]["total"] == 1, f"Step {step_key} should have total=1"

    def test_missing_outputs_all_not_computed(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_all_steps
        r = evaluate_all_steps()
        for step in ("1", "2", "4"):
            assert r[step]["overall"] == "not_computed", step
            assert r[step]["met"] == 0, step

    def test_met_count_correct(self, patched_outputs: Path) -> None:
        wb: dict[str, Any] = {"gate_readiness": {"verdict": "READY"}}
        (patched_outputs / "whiteboard_export.json").write_text(json.dumps(wb))
        from process.gate_readiness import evaluate_all_steps
        r = evaluate_all_steps()
        assert r["4"]["met"] == 1
        assert r["4"]["overall"] == "met"


# ───────── invalid step numbers ─────────

class TestInvalidStep:
    def test_step_zero_returns_empty(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_step
        assert evaluate_step(step=0) == []

    def test_step_99_returns_empty(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_step
        assert evaluate_step(step=99) == []


# ───────── NaN-safety regression ─────────

class TestNanSafety:
    def test_no_nan_string_in_any_computed_value(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_step
        for step in (1, 2, 4):
            cs = evaluate_step(step=step)
            for c in cs:
                assert "nan" not in c["computed_value"].lower(), (step, c)

    def test_never_raises_on_missing_files(self, patched_outputs: Path) -> None:
        from process.gate_readiness import evaluate_all_steps
        r = evaluate_all_steps(mission=None, concept="")
        assert r is not None
