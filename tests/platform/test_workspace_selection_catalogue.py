from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from process.platform.api.app import create_app
from process.platform.workspace_selection_catalogue import (
    WorkspaceSelectionCandidate,
    build_workspace_selection_catalogue,
)


_FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "workspace_selection_catalogue"
    / "r1b_family_cases.json"
)


def _fixture_candidates(name: str) -> list[WorkspaceSelectionCandidate]:
    payload = json.loads(_FIXTURE.read_text())
    return [WorkspaceSelectionCandidate(**item) for item in payload[name]]


def test_workspace_selection_catalogue_groups_complete_reviewed_family() -> None:
    catalogue = build_workspace_selection_catalogue(
        _fixture_candidates("complete")
    )

    assert len(catalogue) == 1
    assert catalogue[0].family == "Hosted Demonstrator Return"
    assert catalogue[0].default_scenario_configuration == "koonibba"
    assert [item.scenario_configuration for item in catalogue[0].configurations] == [
        "azores",
        "koonibba",
    ]


@pytest.mark.parametrize(
    ("fixture_name", "message"),
    [
        ("missing_default", "expected exactly one default"),
        ("ambiguous_default", "expected exactly one default"),
        ("missing_family", "has no scenario family"),
    ],
)
def test_workspace_selection_catalogue_rejects_missing_or_ambiguous_family(
    fixture_name: str,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        build_workspace_selection_catalogue(_fixture_candidates(fixture_name))


def test_workspace_selection_options_projects_each_family_once() -> None:
    root = Path(__file__).resolve().parents[2]
    client = TestClient(create_app(root / "outputs" / "platform_result_store.json"))

    response = client.get("/api/v2/workspace/selection-options")

    assert response.status_code == 200
    payload = response.json()
    hosted = next(item for item in payload["families"] if item["family"] == "Hosted Demonstrator Return")
    assert hosted["default_scenario"] == {
        "slug": "hosted_reentry",
        "configuration": "controlled_land_recovery",
    }
    assert [item["scenario"]["configuration"] for item in hosted["configurations"]] == [
        "controlled_land_recovery",
        "controlled_recovery_azores_synthetic",
        "controlled_recovery_azores_targeting_synthetic",
        "controlled_recovery_koonibba_synthetic",
        "controlled_recovery_koonibba_targeting_synthetic",
    ]
