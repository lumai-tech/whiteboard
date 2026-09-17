"""Delivery-only generated cross-route matrix for Hosted controlled return."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.controlled_return import (
    ControlledReturnProjectionMode,
    resolve_controlled_return_projection,
)
from process.platform.runner import PlatformRunner
from process.platform.scenario_compiler import compile_legacy_scenarios

_CONFIGURATIONS = (
    "controlled_land_recovery",
    "controlled_recovery_azores_synthetic",
    "controlled_recovery_azores_targeting_synthetic",
    "controlled_recovery_koonibba_synthetic",
    "controlled_recovery_koonibba_targeting_synthetic",
)
_IDENTITY_ROUTES = (
    "/api/v2/run/summary",
    "/api/v2/conops",
    "/api/v2/architecture/compatibility",
    "/api/v2/mission/terminal-dispositions",
    "/api/v2/mission/closure-evidence",
    "/api/v2/system/physical-evidence",
    "/api/v2/payload/survival-evidence",
    "/api/v2/payload/science-return",
)
_FORBIDDEN_NATIVE_SINGLETONS = {
    "mission.deorbit_disposal",
    "mission.entry_corridor",
    "mission.recovery_targeting",
    "safety.reentry_dispersion",
}
_DEFINITIONS = {
    scenario.resolved.key.configuration: scenario.resolved.definition
    for scenario in compile_legacy_scenarios()
    if scenario.resolved.key.slug == "hosted_reentry"
}


def _payload(client: TestClient, route: str) -> dict[str, object]:
    response = client.get(route)
    assert response.status_code == 200, f"{route}: {response.text}"
    payload = response.json()
    assert isinstance(payload, dict)
    return payload


@pytest.mark.delivery_gate
@pytest.mark.parametrize("configuration", _CONFIGURATIONS)
def test_generated_hosted_controlled_return_routes_share_one_authority(
    configuration: str,
    tmp_path: Path,
) -> None:
    """Generate each supported configuration and prove cross-route identity."""

    definition = _DEFINITIONS[configuration]
    projection = resolve_controlled_return_projection(definition)
    assert projection.mode is ControlledReturnProjectionMode.native
    assert projection.legacy_adapter_id is None

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": configuration,
        },
    )
    assert not _FORBIDDEN_NATIVE_SINGLETONS & {record.id for record in store.records}

    store_path = tmp_path / f"{configuration}.json"
    store.write_json(store_path)
    client = TestClient(
        create_app(result_store_path=store_path, mission_path=Path("MISSION.yaml"))
    )
    payloads = {route: _payload(client, route) for route in _IDENTITY_ROUTES}

    expected_identity = {
        "slug": "hosted_reentry",
        "configuration": configuration,
    }
    summary = payloads["/api/v2/run/summary"]
    context = summary["run_context"]
    assert isinstance(context, dict)
    assert context["kind"] == "active_workspace"
    assert context["scenario_key"] == "hosted_reentry"
    assert context["scenario_configuration"] == configuration
    for route, payload in payloads.items():
        assert payload["selected_scenario"] == expected_identity, route
        assert "selected_architecture" not in payload, route

    conops = payloads["/api/v2/conops"]
    assert conops["evidence_authority"] == "scenario_definition"
    assert conops["legacy_adapter_id"] is None
    visibility = conops["visibility_readiness"]
    assert isinstance(visibility, dict)
    assert visibility["run_context"] == context

    science = payloads["/api/v2/payload/science-return"]
    assert visibility["contact_windows_per_day"] == science["contact_windows_per_day"]
    assert visibility["contact_minutes_per_window"] == science["contact_duration_min"]
    assert visibility["contact_minutes_per_day"] == science["contact_minutes_per_day"]
    assert visibility["time_basis"] == science["contact_time_basis"]

    physical = payloads["/api/v2/system/physical-evidence"]
    survival = payloads["/api/v2/payload/survival-evidence"]
    thermal = physical["thermal_closure"]
    assert isinstance(thermal, dict)
    assert survival["hot_margin_k"] == thermal["hot_margin_k"]
    assert survival["cold_margin_k"] == thermal["cold_margin_k"]

    closure = _payload(client, "/api/v2/closure")
    mission = payloads["/api/v2/mission/closure-evidence"]
    safety = _payload(client, "/api/v2/safety/reentry-evidence")
    assert closure["run_context"] == context
    assert mission["evidence_authority"] == "native"
    assert mission["legacy_adapter_id"] is None
    assert safety["evidence_authority"] == "native"
    assert safety["legacy_adapter_id"] is None
    groups = (
        closure["controlled_return"],
        mission["controlled_return"],
        safety["controlled_return"],
    )
    assert all(isinstance(group, dict) for group in groups)
    assert len({group["group_digest"] for group in groups}) == 1
    assert {group["body_id"] for group in groups} == {"reentry_cubesat"}
    assert {group["run_context"]["run_id"] for group in groups} == {
        context["run_id"]
    }

    safety_plot = _payload(client, "/api/v2/plots/safety/reentry-dispersion")
    assert safety_plot["plot_id"] == "mission.coupled_dispersion"
    assert not any(
        trace.get("name") in {"Recovery Zone", "Permitted recovery area"}
        for trace in safety_plot["figure"]["data"]
    )
