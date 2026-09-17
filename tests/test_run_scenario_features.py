"""P2 batch-runner scenario-feature projection tests."""
from __future__ import annotations

from process.platform.data_access import load_mission
from process.run import (
    _batch_scenario_routes,
    _canonical_batch_scenarios,
    _scenario_features_by_architecture,
)
from schema.scenario_model import ScenarioFeature


def test_batch_runner_projects_declared_service_features_by_legacy_architecture() -> None:
    features = _scenario_features_by_architecture()

    assert features["hosted_cubelab_iod"] == frozenset(
        {
            ScenarioFeature.uses_free_surface_thermal,
            ScenarioFeature.uses_host_regulated_thermal,
        }
    )
    assert features["stage_ride"] == frozenset(
        {
            ScenarioFeature.has_entry,
            ScenarioFeature.uses_provider_supplied_service,
        }
    )
    for architecture in ("free_flyer_tug", "free_flyer_bus"):
        assert features[architecture] == frozenset(
            {
                ScenarioFeature.has_entry,
                ScenarioFeature.has_recovery,
                ScenarioFeature.has_separation,
                ScenarioFeature.is_multibody,
                ScenarioFeature.uses_free_surface_thermal,
                ScenarioFeature.uses_onboard_power,
                ScenarioFeature.uses_provider_supplied_service,
            }
        )
    assert features["free_flyer_inhouse"] == frozenset(
        {
            ScenarioFeature.has_entry,
            ScenarioFeature.has_recovery,
            ScenarioFeature.uses_free_surface_thermal,
            ScenarioFeature.uses_onboard_power,
        }
    )


def test_current_batch_routes_route_bus_capsule_topologies_natively() -> None:
    routes = _batch_scenario_routes()

    assert len(routes.legacy_adapters) == 3
    assert routes.native_only_architectures == frozenset(
        {"free_flyer_bus", "free_flyer_tug"}
    )


def test_normal_batch_jobs_use_only_declared_active_scenario_defaults() -> None:
    scenarios = _canonical_batch_scenarios(load_mission("MISSION.yaml"))

    assert [scenario.name for scenario in scenarios] == [
        "Hosted Demonstrator",
        "Upper-stage Demonstrator",
        "Bus + Capsule Return",
        "Integrated Return Vehicle",
    ]
