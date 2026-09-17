from __future__ import annotations

from process.platform.native_execution import NativeScenarioExecutionRegistry
from process.platform.scenario_compiler import compile_legacy_scenarios


def _execute(configuration: str):
    scenario = next(
        item
        for item in compile_legacy_scenarios("MISSION.yaml")
        if item.resolved.key.slug == "integrated_return_vehicle"
        and item.resolved.key.configuration == configuration
    )
    request = NativeScenarioExecutionRegistry.default().request_for(scenario.resolved.definition)
    assert request is not None
    execution = request.executor.execute(request.graph)
    return next(
        record
        for node in execution.records
        for record in node.analysis_records
        if getattr(record, "id", "") == "scenario.integrated_return_vehicle.reuse_screening"
    )


def test_replaceable_and_reusable_integrated_returns_are_native_and_comparable() -> None:
    replaceable = _execute("replaceable_tps")
    reusable = _execute("reusable_tps")

    assert replaceable.status.value == reusable.status.value == "warning"
    assert replaceable.values["tps_strategy"] == "replaceable"
    assert reusable.values["tps_strategy"] == "reusable"
    assert replaceable.values["cost_break_even"] is False
    assert reusable.values["cost_break_even"] is True
    assert reusable.values["amortized_tps_cost_per_flight_gbp"] < reusable.values[
        "replaceable_tps_cost_per_flight_gbp"
    ]
