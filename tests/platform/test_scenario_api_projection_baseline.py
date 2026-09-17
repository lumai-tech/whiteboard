"""Consumer-level replay checks for frozen P0 platform result fixtures."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.export import assemble_platform_canonical_export
from process.platform.result_store import ResultStore
from tests.platform.test_scenario_result_baseline import (
    _BASELINE_CASES,
    BaselineCase,
    _fixture_path,
    _remove_volatile_metadata,
    _snapshot_diff,
)

_FIXTURE_DIR = Path("tests/fixtures/mission_scenarios")


def _api_fixture_path(case: BaselineCase) -> Path:
    return _FIXTURE_DIR / f"api_projection_{case.fixture_slug}.json"


def _api_projection_payload(payload: dict[str, Any], tmp_path: Path) -> dict[str, Any]:
    store_path = tmp_path / "platform_result_store.json"
    store_path.write_text(json.dumps(payload, indent=2, sort_keys=True))

    client = TestClient(create_app(result_store_path=store_path))
    summary = client.get("/api/v2/run/summary")
    modules = client.get("/api/v2/modules")
    results = client.get("/api/v2/results")

    assert summary.status_code == modules.status_code == results.status_code == 200
    projection = {
        "summary": summary.json(),
        "modules": modules.json(),
        "results": results.json(),
        "export": assemble_platform_canonical_export(ResultStore.load_json(store_path)),
    }
    projection["modules"]["modules"] = sorted(
        projection["modules"]["modules"], key=lambda row: row["module_id"]
    )
    projection["results"]["results"] = sorted(
        projection["results"]["results"], key=lambda row: row["id"]
    )
    return _remove_volatile_metadata(projection)


def _regenerate_api_projection_baselines(
    cases: tuple[BaselineCase, ...] = _BASELINE_CASES,
) -> None:
    """Explicit one-shot capture; never invoked by a normal test run."""
    _FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for case in cases:
        payload = json.loads(_fixture_path(case).read_text())
        with TemporaryDirectory() as raw_tmp:
            projection = _api_projection_payload(payload, Path(raw_tmp))
        path = _api_fixture_path(case)
        path.write_text(json.dumps(projection, indent=2, sort_keys=True))
        print(f"wrote {path}")


@pytest.mark.snapshot
@pytest.mark.parametrize("case", _BASELINE_CASES, ids=lambda case: case.fixture_slug)
def test_frozen_result_fixture_replays_through_api_and_v4_export(
    case: BaselineCase,
    tmp_path: Path,
) -> None:
    payload = json.loads(_fixture_path(case).read_text())
    actual = _api_projection_payload(payload, tmp_path)
    baseline_path = _api_fixture_path(case)
    if not baseline_path.is_file():
        pytest.skip(
            f"P0 API baseline not captured: {baseline_path}. "
            "Run _regenerate_api_projection_baselines() and review the fixture."
        )
    expected = json.loads(baseline_path.read_text())
    diff = _snapshot_diff(expected, actual)
    if diff:
        pytest.fail(f"P0 API projection baseline drift for {case.fixture_slug}:\n{diff}")

    assert "selected_architecture" not in actual["summary"]["run_metadata"]
    assert actual["export"]["schema_version"] == "4.0"
    assert actual["export"]["trusted_picture"]["selected_scenario"]
