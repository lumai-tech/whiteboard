"""Cross-route semantic invariants over the frozen full-result scenario matrix."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.controlled_return import (
    ControlledReturnProjectionMode,
    resolve_controlled_return_projection,
)
from process.platform.entry_descent_context import entry_descent_selection_options
from process.platform.result_store import ResultStore
from process.platform.scenario_compiler import compile_legacy_scenarios
from schema.scenario_model import TerminalDispositionKind
from tests.platform.test_scenario_result_baseline import (
    _BASELINE_CASES,
    BaselineCase,
    _fixture_path,
)

_SHARED_IDENTITY_ROUTES = (
    "/api/v2/run/summary",
    "/api/v2/conops",
    "/api/v2/architecture/compatibility",
    "/api/v2/mission/terminal-dispositions",
    "/api/v2/mission/closure-evidence",
    "/api/v2/system/physical-evidence",
    "/api/v2/payload/survival-evidence",
    "/api/v2/payload/science-return",
)

_DEFINITIONS = {
    (scenario.resolved.key.slug, scenario.resolved.key.configuration): (
        scenario.resolved.definition
    )
    for scenario in compile_legacy_scenarios()
}

_HOSTED_CONTROLLED_CONFIGURATIONS = {
    "controlled_land_recovery",
    "controlled_recovery_azores_synthetic",
    "controlled_recovery_azores_targeting_synthetic",
    "controlled_recovery_koonibba_synthetic",
    "controlled_recovery_koonibba_targeting_synthetic",
}


def _payload(client: TestClient, route: str) -> dict[str, object]:
    response = client.get(route)
    assert response.status_code == 200, f"{route}: {response.text}"
    payload = response.json()
    assert isinstance(payload, dict)
    return payload


@pytest.mark.slow
@pytest.mark.parametrize("case", _BASELINE_CASES, ids=lambda case: case.fixture_slug)
def test_frozen_scenario_routes_share_one_semantic_context_and_values(
    case: BaselineCase,
    tmp_path: Path,
) -> None:
    """Every board must project the selected scenario without reconciling in React."""

    source_payload = json.loads(_fixture_path(case).read_text())
    store_path = tmp_path / "platform_result_store.json"
    store_path.write_text(json.dumps(source_payload, indent=2, sort_keys=True))
    client = TestClient(create_app(result_store_path=store_path))

    payloads = {route: _payload(client, route) for route in _SHARED_IDENTITY_ROUTES}
    summary = payloads["/api/v2/run/summary"]
    expected_identity = summary["selected_scenario"]
    assert isinstance(expected_identity, dict)

    for route, payload in payloads.items():
        assert payload["selected_scenario"] == expected_identity, route
        assert "selected_architecture" not in payload, route

    run_context = summary["run_context"]
    assert isinstance(run_context, dict)
    assert run_context["kind"] == "active_workspace"
    assert run_context["scenario_key"] == expected_identity["slug"]
    assert (
        run_context["scenario_configuration"]
        == expected_identity["configuration"]
    )
    assert "selected_architecture" not in summary["run_metadata"]

    closure = _payload(client, "/api/v2/closure")
    conops = payloads["/api/v2/conops"]
    visibility = conops["visibility_readiness"]
    assert isinstance(visibility, dict)
    assert closure["run_context"] == run_context
    assert visibility["run_context"] == run_context
    assert conops["evidence_authority"] == "scenario_definition"
    assert conops["legacy_adapter_id"] is None

    science = payloads["/api/v2/payload/science-return"]
    assert visibility["contact_windows_per_day"] == science["contact_windows_per_day"]
    assert visibility["contact_minutes_per_window"] == science["contact_duration_min"]
    assert visibility["contact_minutes_per_day"] == science["contact_minutes_per_day"]
    assert visibility["time_basis"] == science["contact_time_basis"]

    system = payloads["/api/v2/system/physical-evidence"]
    payload = payloads["/api/v2/payload/survival-evidence"]
    thermal = system["thermal_closure"]
    assert isinstance(thermal, dict)
    assert payload["hot_margin_k"] == thermal["hot_margin_k"]
    assert payload["cold_margin_k"] == thermal["cold_margin_k"]

    identity_key = (
        str(expected_identity["slug"]),
        str(expected_identity["configuration"]),
    )
    definition = _DEFINITIONS[identity_key]
    authority = resolve_controlled_return_projection(definition).mode
    mission_closure = payloads["/api/v2/mission/closure-evidence"]
    safety_response = client.get("/api/v2/safety/reentry-evidence")

    if authority is ControlledReturnProjectionMode.not_applicable:
        assert mission_closure["evidence_authority"] == "legacy_adapter"
        assert safety_response.status_code == 404
        assert safety_response.json()["detail"] == (
            "Re-entry Safety is not applicable to the selected scenario"
        )
        assert closure["controlled_return"] is None
        return

    assert safety_response.status_code == 200, safety_response.text
    safety = safety_response.json()
    assert safety["selected_scenario"] == expected_identity
    assert "selected_architecture" not in safety

    if authority is ControlledReturnProjectionMode.legacy_adapter:
        assert mission_closure["evidence_authority"] == "legacy_adapter"
        assert mission_closure["legacy_adapter_id"] == "controlled_return_v1"
        assert safety["evidence_authority"] == "legacy_adapter"
        assert safety["legacy_adapter_id"] == "controlled_return_v1"
        assert closure["controlled_return"] is None
        return

    assert authority is ControlledReturnProjectionMode.native
    assert mission_closure["evidence_authority"] == "native"
    assert mission_closure["legacy_adapter_id"] is None
    assert safety["evidence_authority"] == "native"
    assert safety["legacy_adapter_id"] is None
    controlled_groups = (
        closure["controlled_return"],
        mission_closure["controlled_return"],
        safety["controlled_return"],
    )
    assert all(isinstance(group, dict) for group in controlled_groups)
    assert len({group["group_digest"] for group in controlled_groups}) == 1


def test_all_hosted_controlled_return_configurations_have_native_authority() -> None:
    """The family has five native configurations; none may fall into an adapter."""

    definitions = {
        configuration: definition
        for (slug, configuration), definition in _DEFINITIONS.items()
        if slug == "hosted_reentry" and configuration != "data_only"
    }
    assert set(definitions) == _HOSTED_CONTROLLED_CONFIGURATIONS

    for definition in definitions.values():
        projection = resolve_controlled_return_projection(definition)
        assert projection.mode is ControlledReturnProjectionMode.native
        assert projection.legacy_adapter_id is None
        controlled_profiles = [
            profile
            for profile in definition.terminal_dispositions
            if profile.kind is TerminalDispositionKind.controlled_recovery
        ]
        assert len(controlled_profiles) == 1
        assert controlled_profiles[0].body_id == "reentry_cubesat"


def test_entry_descent_packages_pin_two_reviewed_native_configurations() -> None:
    """A family-level explorer selection is anchored to an exact descriptor file."""

    options = entry_descent_selection_options()
    package_configurations: dict[str, str] = {}
    for package in options.recovery_packages:
        scenario = yaml.safe_load(Path(package.source_path).read_text())
        assert scenario["key"]["slug"] == "hosted_reentry"
        configuration = scenario["key"]["configuration"]
        assert configuration in _HOSTED_CONTROLLED_CONFIGURATIONS
        assert (
            resolve_controlled_return_projection(
                _DEFINITIONS[("hosted_reentry", configuration)]
            ).mode
            is ControlledReturnProjectionMode.native
        )
        package_configurations[package.package_id] = configuration

    assert package_configurations == {
        "synthetic:azores_region_demo_v0": (
            "controlled_recovery_azores_targeting_synthetic"
        ),
        "synthetic:koonibba_region_demo_v0": (
            "controlled_recovery_koonibba_targeting_synthetic"
        ),
    }


@pytest.mark.slow
def test_entry_descent_child_cannot_change_active_workspace_semantics(
    tmp_path: Path,
) -> None:
    """Route-local exploration stays outside the active gate and board context."""

    hosted_case = next(
        case for case in _BASELINE_CASES if case.fixture_slug == "hosted_cubelab_iod"
    )
    store_path = tmp_path / "platform_result_store.json"
    store_path.write_text(_fixture_path(hosted_case).read_text())
    client = TestClient(create_app(result_store_path=store_path))

    before_summary = _payload(client, "/api/v2/run/summary")
    before_closure = _payload(client, "/api/v2/closure")
    before_conops = _payload(client, "/api/v2/conops")
    parent_context = before_summary["run_context"]
    assert isinstance(parent_context, dict)

    selected = client.post(
        "/api/v2/mission/entry-descent/select",
        params={
            "scenario_key": "hosted_reentry",
            "body_id": "reentry_cubesat",
            "launch_product_id": "falcon9_transporter",
            "recovery_package_id": "synthetic:koonibba_region_demo_v0",
        },
    )
    assert selected.status_code == 200, selected.text
    child = selected.json()
    child_context = child["run_context"]
    assert child_context["kind"] == "exploratory_child"
    assert child_context["run_id"] == child["context"]["run_id"]
    assert child_context["body_id"] == "reentry_cubesat"
    assert child_context["parent_run_id"] == parent_context["run_id"]

    page = _payload(
        client,
        "/api/v2/mission/entry-descent"
        f"?body_id=reentry_cubesat&expected_run_id={child_context['run_id']}",
    )
    assert page["run_context"] == child_context
    assert all(
        figure["run_id"] == child_context["run_id"]
        for figure in page["figures"]
    )

    after_summary = _payload(client, "/api/v2/run/summary")
    after_closure = _payload(client, "/api/v2/closure")
    after_conops = _payload(client, "/api/v2/conops")
    assert after_summary["selected_scenario"] == before_summary["selected_scenario"]
    assert after_summary["run_context"] == parent_context
    assert after_closure["run_context"] == parent_context
    assert after_closure["gate_conclusion"] == before_closure["gate_conclusion"]
    assert (
        after_conops["visibility_readiness"]["run_context"]
        == before_conops["visibility_readiness"]["run_context"]
        == parent_context
    )


@pytest.mark.parametrize(
    "route",
    (
        "/api/v2/conops",
        "/api/v2/architecture/compatibility",
    ),
)
def test_declared_unresolvable_scenario_cannot_use_global_phase_adapter(
    route: str,
    tmp_path: Path,
) -> None:
    """The legacy phase adapter is available only when no scenario is declared."""

    store = ResultStore(
        run_metadata={
            "selected_scenario": {
                "slug": "missing_scenario",
                "configuration": "missing_configuration",
            }
        }
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(
        create_app(result_store_path=store_path, mission_path=Path("MISSION.yaml"))
    ).get(route)

    assert response.status_code == 422
    assert "cannot choose an authority" in response.json()["detail"]
    assert "mission_phases_v1" not in response.text
