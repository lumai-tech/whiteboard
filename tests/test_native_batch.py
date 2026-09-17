from __future__ import annotations

import pytest

from process.native_batch import NativeBatchExecutionServices
from process.platform.data_access import load_mission
from process.run import _native_batch_services


def test_native_batch_services_are_immutable() -> None:
    services = NativeBatchExecutionServices(
        concept=object(),
        registry=object(),
        build_vehicle=lambda concept: concept,
        build_mission=lambda concept: concept,
        build_analyses=lambda: object(),
        run_mda=lambda analyses, vehicle, mission, registry: object(),
    )

    with pytest.raises(AttributeError):
        services.registry = None  # type: ignore[misc]


def test_batch_runner_captures_stage_ride_native_services() -> None:
    mission = load_mission("MISSION.yaml")
    concept = next(item for item in mission.missions if item.architecture == "stage_ride")

    services = _native_batch_services(concept, registry=object())

    assert services.concept is concept
    assert services.registry is not None
    assert callable(services.build_vehicle)
    assert callable(services.build_mission)
    assert callable(services.build_analyses)
    assert callable(services.run_mda)
