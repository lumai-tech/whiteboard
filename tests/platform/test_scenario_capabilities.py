from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.result_store import ResultStore


def _client(tmp_path: Path, selected: dict[str, str] | None = None) -> TestClient:
    store_path = tmp_path / "platform_result_store.json"
    ResultStore(
        run_metadata={"selected_scenario": selected} if selected is not None else {}
    ).write_json(store_path)
    return TestClient(create_app(result_store_path=store_path))


def _by_key(payload: dict, slug: str, configuration: str) -> dict:
    return next(
        row
        for row in payload["scenarios"]
        if row["scenario"] == {"slug": slug, "configuration": configuration}
    )


def _module_ids(row: dict, field: str) -> set[str]:
    return {analysis["module_id"] for analysis in row[field]}


def test_scenario_capability_api_exposes_all_structural_architecture_patterns(
    tmp_path: Path,
) -> None:
    response = _client(
        tmp_path,
        {"slug": "hosted_reentry", "configuration": "data_only"},
    ).get("/api/v2/scenarios")

    assert response.status_code == 200
    payload = response.json()
    assert payload["selected_scenario"] == {
        "slug": "hosted_reentry",
        "configuration": "data_only",
    }
    assert len(payload["scenarios"]) == 11
    assert {row["family"] for row in payload["scenarios"]} == {
        "Hosted Demonstrator",
        "Hosted Demonstrator Return",
        "Upper-stage Demonstrator",
        "Bus + Capsule Return",
        "Integrated Return Vehicle",
    }
    assert "stage_ride" not in response.text
    assert "free_flyer_tug" not in response.text
    defaults = [row for row in payload["scenarios"] if row["family_default"]]
    assert {row["family"] for row in defaults} == {
        "Hosted Demonstrator",
        "Hosted Demonstrator Return",
        "Upper-stage Demonstrator",
        "Bus + Capsule Return",
        "Integrated Return Vehicle",
    }
    assert {
        row["architecture_pattern"] for row in payload["scenarios"]
    } == {
        "passive_decay_mission",
        "burn_dictated_entry",
        "integrated_controlled_recovery",
        "separated_controlled_recovery",
    }


def test_passive_hosted_payload_excludes_recovery_only_analyses(tmp_path: Path) -> None:
    payload = _client(tmp_path).get("/api/v2/scenarios").json()
    hosted = _by_key(payload, "hosted_reentry", "data_only")
    active = _module_ids(hosted, "active_analyses")
    inactive = _module_ids(hosted, "inactive_analyses")

    assert hosted["architecture_pattern"] == "passive_decay_mission"
    assert hosted["terminal_paths"] == [
        {
            "body_id": "primary",
            "terminal_node_id": "p_disposal",
            "disposition_kind": "passive_decay",
            "recovery_intent": "none",
            "recoverable": False,
            "recovery_zone_ref": None,
        }
    ]
    assert "mission.orbital_lifetime.low" in active
    assert {
        "mission.recovery_targeting.low",
        "system.return_vehicle_mass_fraction.low",
        "system.return_vehicle_subsystem_survivability.screening",
        "safety.return_vehicle_guidance_targeting.screening",
    } <= inactive
    assert not ({"mission.recovery_targeting.low"} & active)


def test_controlled_and_burn_dictated_scenarios_select_distinct_analyses(
    tmp_path: Path,
) -> None:
    payload = _client(tmp_path).get("/api/v2/scenarios").json()
    controlled = _by_key(payload, "integrated_return_vehicle", "replaceable_tps")
    upper_stage = _by_key(payload, "upper_stage_entry_demo", "nominal")

    controlled_active = _module_ids(controlled, "active_analyses")
    upper_active = _module_ids(upper_stage, "active_analyses")
    assert controlled["architecture_pattern"] == "integrated_controlled_recovery"
    assert "mission.recovery_targeting.low" in controlled_active
    assert "mission.orbital_lifetime.low" not in controlled_active
    assert upper_stage["architecture_pattern"] == "burn_dictated_entry"
    assert "mission.recovery_targeting.low" not in upper_active
    assert "mission.entry_trajectory.low" in upper_active
    assert any(
        control["selection_field"] == "selected_propulsion_system_key"
        and control["required"] is False
        and control["default_value"]
        for control in controlled["parameter_controls"]
    )


def test_native_scenarios_reuse_shared_stack_and_expose_declared_inputs(
    tmp_path: Path,
) -> None:
    payload = _client(tmp_path).get("/api/v2/scenarios").json()
    hosted = _by_key(payload, "hosted_reentry", "controlled_land_recovery")
    pioneer = _by_key(payload, "bus_capsule_return", "pioneer")

    hosted_active = _module_ids(hosted, "active_analyses")
    assert "system.power_budget.low" in hosted_active
    assert "programme.risk_gate_readiness.screening" in hosted_active
    assert "mission.recovery_targeting.low" not in hosted_active
    assert {binding["output_id"] for binding in hosted["native_outputs"]} >= {
        "mission.orbit_access",
        "mission.burn_execution",
        "mission.entry_interface",
        "mission.entry_descent",
        "safety.landing_containment",
    }
    assert {item["input_set_id"] for item in hosted["declared_input_sets"]} >= {
        "orbital_access_screening",
        "finite_burn_screening",
        "geographic_entry",
        "geographic_descent",
        "coupled_dispersion",
    }

    pioneer_active = _module_ids(pioneer, "active_analyses")
    assert "mission.visibility_contact_windows.low" in pioneer_active
    assert "system.science_return.low" in pioneer_active
    visibility = next(
        item
        for item in pioneer["active_analyses"]
        if item["module_id"] == "mission.visibility_contact_windows.low"
    )
    assert visibility["fidelity"] == "low"
    assert visibility["required_input_refs"]
    assert visibility["output_ids"] == ["mission.visibility_contact_windows"]
