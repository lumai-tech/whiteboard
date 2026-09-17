"""Isolated capture check for the canonical batch whiteboard export."""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

from process.export import ExportPayloadV4

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE_PATH = _REPO_ROOT / "tests/fixtures/mission_scenarios/batch_whiteboard_export.json"
_ENTRY_ANALYSIS_REL_TOLERANCE = 1.5e-3
_BATCH_SERIALIZATION_REL_TOLERANCE = 2e-11


def _capture_batch_export(tmp_path: Path) -> dict[str, object]:
    """Run batch in a disposable workspace and return canonical export content."""
    (tmp_path / "MISSION.yaml").symlink_to(_REPO_ROOT / "MISSION.yaml")
    (tmp_path / "data").symlink_to(_REPO_ROOT / "data", target_is_directory=True)
    (tmp_path / "outputs").mkdir()
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(_REPO_ROOT)
    environment["MC_SHOTS"] = "10"

    completed = subprocess.run(
        [sys.executable, str(_REPO_ROOT / "process" / "run.py"), "--workers", "1"],
        cwd=tmp_path,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
        timeout=20 * 60,
    )

    if completed.returncode != 0:
        raise AssertionError(completed.stdout + completed.stderr)
    export_path = tmp_path / "outputs" / "whiteboard_export.json"
    payload = ExportPayloadV4.model_validate_json(export_path.read_text()).model_dump(mode="json")
    payload.pop("timestamp_utc", None)
    payload.pop("snapshot_hash", None)
    return payload


def _regenerate_batch_baseline() -> None:
    """Explicit one-shot capture; never invoked by a normal test run."""
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as raw_tmp:
        payload = _capture_batch_export(Path(raw_tmp))
    _FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _FIXTURE_PATH.write_text(json.dumps(payload, indent=2, sort_keys=True))


def _batch_diff(expected: dict[str, object], actual: dict[str, object]) -> list[str]:
    mismatches: list[str] = []
    _compare_batch_values(expected, actual, path="$", mismatches=mismatches)
    return mismatches


def _compare_batch_values(
    expected: object,
    actual: object,
    *,
    path: str,
    mismatches: list[str],
) -> None:
    if isinstance(expected, float) and isinstance(actual, float):
        tolerance = (
            _ENTRY_ANALYSIS_REL_TOLERANCE
            if _is_entry_analysis_path(path)
            else _BATCH_SERIALIZATION_REL_TOLERANCE
        )
        if math.isclose(expected, actual, rel_tol=tolerance, abs_tol=0.0):
            return
        if expected != actual:
            mismatches.append(f"{path}: expected {expected!r}, got {actual!r}")
        return
    if isinstance(expected, dict) and isinstance(actual, dict):
        expected_keys = set(expected)
        actual_keys = set(actual)
        if expected_keys != actual_keys:
            mismatches.append(f"{path}: keys differ; expected={sorted(expected_keys)}, got={sorted(actual_keys)}")
        for key in sorted(expected_keys & actual_keys):
            _compare_batch_values(expected[key], actual[key], path=f"{path}.{key}", mismatches=mismatches)
        return
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            mismatches.append(f"{path}: length differs; expected={len(expected)}, got={len(actual)}")
        for index, (expected_item, actual_item) in enumerate(zip(expected, actual)):
            _compare_batch_values(
                expected_item,
                actual_item,
                path=f"{path}[{index}]",
                mismatches=mismatches,
            )
        return
    if expected != actual:
        mismatches.append(f"{path}: expected {expected!r}, got {actual!r}")


def _is_entry_analysis_path(path: str) -> bool:
    """Allow only derived entry-analysis floats to vary across solver platforms."""
    return path.startswith("$.architecture_budgets.") and ".entry_analysis." in path


@pytest.mark.slow
@pytest.mark.snapshot
def test_batch_pipeline_writes_valid_v4_export_in_isolated_workspace(tmp_path: Path) -> None:
    """Exercise the batch path without ever creating repository `outputs/` files."""
    payload = _capture_batch_export(tmp_path)
    assert payload["schema_version"] == "4.0"


@pytest.mark.slow
@pytest.mark.snapshot
def test_batch_export_matches_p0_baseline(tmp_path: Path) -> None:
    if not _FIXTURE_PATH.is_file():
        pytest.skip("batch P0 fixture is not captured; run _regenerate_batch_baseline()")
    expected = json.loads(_FIXTURE_PATH.read_text())
    assert _batch_diff(expected, _capture_batch_export(tmp_path)) == []


def test_batch_diff_detects_decision_content_mutation() -> None:
    expected: dict[str, object] = {"trusted_picture": {"gate_status": "AMBER"}}
    actual: dict[str, object] = {"trusted_picture": {"gate_status": "RED"}}
    assert _batch_diff(expected, actual)


def test_batch_diff_tolerates_only_derived_entry_analysis_floats() -> None:
    expected: dict[str, object] = {
        "architecture_budgets": {
            "Hosted_IOD": {
                "entry_analysis": {"peak_decel_g": 8.0, "stability_stable": False},
                "mass_budget": {"entry_mass_kg": 12.0},
            }
        }
    }
    within_tolerance: dict[str, object] = {
        "architecture_budgets": {
            "Hosted_IOD": {
                "entry_analysis": {"peak_decel_g": 8.01, "stability_stable": False},
                "mass_budget": {"entry_mass_kg": 12.0},
            }
        }
    }
    static_mutation: dict[str, object] = {
        "architecture_budgets": {
            "Hosted_IOD": {
                "entry_analysis": {"peak_decel_g": 8.0, "stability_stable": False},
                "mass_budget": {"entry_mass_kg": 12.01},
            }
        }
    }

    assert _batch_diff(expected, within_tolerance) == []
    assert "entry_mass_kg" in _batch_diff(expected, static_mutation)[0]


def test_batch_diff_bounds_serialization_rounding_allowance() -> None:
    expected: dict[str, object] = {"trusted_picture": {"nominal_total_mass_kg": 0.0144870479115}}
    ulp_scale_drift: dict[str, object] = {
        "trusted_picture": {"nominal_total_mass_kg": 0.0144870479114}
    }
    material_drift: dict[str, object] = {
        "trusted_picture": {"nominal_total_mass_kg": 0.014487047915}
    }

    assert _batch_diff(expected, ulp_scale_drift) == []
    assert "nominal_total_mass_kg" in _batch_diff(expected, material_drift)[0]
