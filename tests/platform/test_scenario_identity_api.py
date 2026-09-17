from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.api._run import _scenario_content_hash_for_selection
from process.platform.api._support import (
    _platform_candidate_blocks,
    _selected_scenario_features,
    _selection_cache_key,
)
from process.platform.result_store import ResultStore
from process.platform.scenario_compiler import compile_legacy_scenarios
from schema.scenario_model import ScenarioFeature


def test_run_summary_exposes_additive_scenario_identity(tmp_path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_scenario": {"slug": "hosted_reentry", "configuration": "data_only"},
            "available_scenarios": [
                {"slug": "hosted_reentry", "configuration": "data_only"},
                {"slug": "upper_stage_entry_demo", "configuration": "nominal"},
            ],
        }
    )
    path = tmp_path / "platform_result_store.json"
    store.write_json(path)

    response = TestClient(create_app(result_store_path=path)).get("/api/v2/run/summary")

    assert response.status_code == 200
    payload = response.json()
    assert "selected_architecture" not in payload["run_metadata"]
    assert payload["selected_scenario"] == {
        "slug": "hosted_reentry",
        "configuration": "data_only",
    }
    assert payload["available_scenarios"][1]["slug"] == "upper_stage_entry_demo"


def test_selection_cache_key_includes_compiled_scenario_content_hash() -> None:
    selection = {
        "scenario_slug": "hosted_reentry",
        "scenario_configuration": "data_only",
    }
    scenario_hash = _scenario_content_hash_for_selection(
        selection=selection,
        mission_path=Path("MISSION.yaml"),
    )
    expected_hash = next(
        item.resolved.content_hash
        for item in compile_legacy_scenarios()
        if item.resolved.key.slug == "hosted_reentry"
        and item.resolved.key.configuration == "data_only"
    )

    assert scenario_hash == expected_hash
    assert _selection_cache_key(
        selection=selection,
        mission_path=Path("MISSION.yaml"),
        stack_path=Path("data/analysis_stacks/default.yaml"),
        scenario_content_hash=scenario_hash,
    ) != _selection_cache_key(
        selection=selection,
        mission_path=Path("MISSION.yaml"),
        stack_path=Path("data/analysis_stacks/default.yaml"),
        scenario_content_hash="changed",
    )


def test_platform_candidates_are_selected_from_typed_scenario_features() -> None:
    assert _platform_candidate_blocks(
        frozenset({ScenarioFeature.uses_host_regulated_thermal})
    ) == ("cubesat_platforms",)
    assert _platform_candidate_blocks(
        frozenset(
            {
                ScenarioFeature.uses_free_surface_thermal,
                ScenarioFeature.uses_onboard_power,
            }
        )
    ) == ("spacecraft_bus_options",)


def test_api_resolves_older_metadata_through_the_scenario_key() -> None:
    assert _selected_scenario_features(
        {
            "selected_scenario": {
                "slug": "hosted_reentry",
                "configuration": "data_only",
            }
        }
    ) == frozenset(
        {
            ScenarioFeature.uses_free_surface_thermal,
            ScenarioFeature.uses_host_regulated_thermal,
        }
    )
