from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from process.platform.parity import (
    compare_canonical_and_platform_adapter,
    compare_export_files,
    evaluate_parity,
    semantic_deltas,
)


def _payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": "4.0",
        "timestamp_utc": "2026-01-01T00:00:00+00:00",
        "snapshot_hash": "abc123",
        "trusted_picture": {
            "selected_scenario": {"slug": "bus_capsule_return", "configuration": "mira"},
            "nominal_total_mass_kg": 120.5,
            "physics_feasible": True,
            "open_cells": 2,
            "closed_cells": 8,
            "gate_status": "AMBER",
        },
        "this_lap": [],
        "blockers": [],
        "gate_readiness": [
            {
                "id": "CR-01",
                "dimension": "physics",
                "description": "d1",
                "status": "CLOSED",
                "evidence": "e1",
                "owner": "platform",
            }
        ],
        "external_dependencies": [],
        "architecture_budgets": {
            "free_flyer_tug": {
                "mass_budget": {},
                "power_budget": {},
                "link_budget": {},
                "conops_segments": {},
                "cog_budget": {},
                "thermal_budget": {},
                "pointing_budget": {},
                "volume_budget": {},
                "entry_analysis": {},
            }
        },
    }
    base.update(overrides)
    return base


def test_compare_canonical_and_platform_adapter_passes_for_v4_shape_parity() -> None:
    canonical = _payload()
    adapter = _payload(
        trusted_picture={
                "selected_scenario": {"slug": "upper_stage_entry_demo", "configuration": "nominal"},
            "nominal_total_mass_kg": 95.0,
            "physics_feasible": False,
            "open_cells": 5,
            "closed_cells": 6,
            "gate_status": "AMBER",
        },
        snapshot_hash="def456",
    )
    mismatches = compare_canonical_and_platform_adapter(canonical, adapter)
    assert mismatches == []


def test_compare_canonical_and_platform_adapter_reports_missing_keys() -> None:
    canonical = _payload()
    adapter = _payload()
    del adapter["architecture_budgets"]
    mismatches = compare_canonical_and_platform_adapter(canonical, adapter)
    assert any("architecture_budgets" in mismatch for mismatch in mismatches)


def test_compare_export_files_reads_paths_and_returns_shape_mismatches(tmp_path: Path) -> None:
    canonical_path = tmp_path / "whiteboard_export.json"
    adapter_path = tmp_path / "whiteboard_export.platform_adapter.json"
    canonical_path.write_text(json.dumps(_payload()))
    broken_adapter = _payload()
    broken_adapter["gate_readiness"][0]["status"] = "BROKEN_STATUS"
    adapter_path.write_text(json.dumps(broken_adapter))

    mismatches = compare_export_files(canonical_path, adapter_path)
    assert any("invalid status" in mismatch for mismatch in mismatches)


def test_semantic_deltas_reports_expected_differences() -> None:
    canonical = _payload()
    adapter = _payload(
        trusted_picture={
                "selected_scenario": {"slug": "upper_stage_entry_demo", "configuration": "nominal"},
            "nominal_total_mass_kg": 95.0,
            "physics_feasible": False,
            "open_cells": 5,
            "closed_cells": 6,
            "gate_status": "AMBER",
        },
        external_dependencies=[{"entity": "Supplier"}],
    )

    deltas = semantic_deltas(canonical, adapter)
    assert "selected_scenario_differs" in deltas
    assert "external_dependencies_count_differs" in deltas


def test_evaluate_parity_flags_unexpected_semantic_delta() -> None:
    canonical = _payload()
    adapter = _payload()
    adapter["gate_readiness"][0]["status"] = "OPEN"
    report = evaluate_parity(
        canonical,
        adapter,
        allowed_semantic_deltas=set(),
    )
    assert report["mismatches"] == []
    assert "gate_readiness_status_vector_differs" in report["unexpected_semantic_deltas"]
