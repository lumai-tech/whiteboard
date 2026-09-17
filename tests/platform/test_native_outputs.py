from __future__ import annotations

import pytest

from process.platform.api._mission import _build_legacy_mission_closure_evidence
from process.platform.api._safety import _build_legacy_safety_reentry_evidence
from process.platform.controlled_return import (
    ControlledReturnProjectionMode,
    has_native_controlled_return_contract,
    resolve_controlled_return_projection,
)
from process.platform.native_outputs import (
    NativeOutputResolutionError,
    resolve_native_output,
)
from process.platform.result_store import ResultStore
from process.platform.scenario_compiler import compile_legacy_scenarios
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus

_CONTROLLED_RETURN_NATIVE_OUTPUTS = (
    "mission.orbit_access",
    "mission.burn_execution",
    "mission.entry_interface",
    "mission.entry_descent",
    "safety.landing_containment",
    "mission.coupled_dispersion",
)
_LEGACY_CONTROLLED_RETURN_SCENARIOS = {
    ("bus_capsule_return", "mira"),
    ("integrated_return_vehicle", "replaceable_tps"),
    ("integrated_return_vehicle", "reusable_tps"),
}


def _hosted_controlled_definition(configuration: str = "controlled_land_recovery"):
    return next(
        scenario.resolved.definition
        for scenario in compile_legacy_scenarios()
        if scenario.resolved.definition.key.slug == "hosted_reentry"
        and scenario.resolved.definition.key.configuration == configuration
    )


def _definition(slug: str, configuration: str):
    return next(
        scenario.resolved.definition
        for scenario in compile_legacy_scenarios()
        if scenario.resolved.definition.key.slug == slug
        and scenario.resolved.definition.key.configuration == configuration
    )


def test_controlled_return_projection_authority_is_explicit_and_exclusive() -> None:
    definitions = [scenario.resolved.definition for scenario in compile_legacy_scenarios()]
    legacy = [
        definition
        for definition in definitions
        if definition.legacy_adapter_contract.permits("controlled_return_v1")
    ]

    assert {
        (item.key.slug, item.key.configuration) for item in legacy
    } == _LEGACY_CONTROLLED_RETURN_SCENARIOS
    assert (
        resolve_controlled_return_projection(_hosted_controlled_definition()).mode
        is ControlledReturnProjectionMode.native
    )
    legacy_selection = resolve_controlled_return_projection(
        _definition("bus_capsule_return", "mira")
    )
    assert legacy_selection.mode is ControlledReturnProjectionMode.legacy_adapter
    assert legacy_selection.legacy_adapter_id == "controlled_return_v1"
    assert (
        resolve_controlled_return_projection(
            _definition("hosted_reentry", "data_only")
        ).mode
        is ControlledReturnProjectionMode.not_applicable
    )


def test_legacy_controlled_return_boundary_has_exactly_three_unmigrated_consumers() -> None:
    definitions = [scenario.resolved.definition for scenario in compile_legacy_scenarios()]
    consumers = {
        (definition.key.slug, definition.key.configuration): definition
        for definition in definitions
        if definition.legacy_adapter_contract.permits("controlled_return_v1")
    }

    assert set(consumers) == _LEGACY_CONTROLLED_RETURN_SCENARIOS
    for definition in consumers.values():
        projection = resolve_controlled_return_projection(definition)
        assert projection.mode is ControlledReturnProjectionMode.legacy_adapter
        assert projection.legacy_adapter_id == "controlled_return_v1"
        assert {
            output_id: definition.native_output_contract.evidence_ids_for(output_id)
            for output_id in _CONTROLLED_RETURN_NATIVE_OUTPUTS
        } == {output_id: None for output_id in _CONTROLLED_RETURN_NATIVE_OUTPUTS}


def test_unmigrated_controlled_return_requires_explicit_legacy_adapter() -> None:
    definition = _definition("bus_capsule_return", "mira")
    undeclared = definition.model_copy(
        update={
            "legacy_adapter_contract": definition.legacy_adapter_contract.model_copy(
                update={"adapters": ()}
            )
        }
    )

    with pytest.raises(ValueError, match="neither a complete native contract"):
        resolve_controlled_return_projection(undeclared)


def test_controlled_return_projection_rejects_dual_authority() -> None:
    definition = _hosted_controlled_definition()
    dual = definition.model_copy(
        update={
            "legacy_adapter_contract": definition.legacy_adapter_contract.model_copy(
                update={"adapters": ("controlled_return_v1",)}
            )
        }
    )

    with pytest.raises(ValueError, match="both native authority"):
        resolve_controlled_return_projection(dual)


def test_legacy_singleton_builders_require_an_approved_adapter_id() -> None:
    store = ResultStore()

    with pytest.raises(ValueError, match="unsupported Mission Closure legacy adapter"):
        _build_legacy_mission_closure_evidence(
            store=store,
            mission={},
            requested_concept=None,
            uq_mode="distribution",
            legacy_adapter_id="native",
        )
    with pytest.raises(ValueError, match="unsupported Re-entry Safety legacy adapter"):
        _build_legacy_safety_reentry_evidence(
            store=store,
            mission={},
            requested_concept=None,
            legacy_adapter_id="native",
        )


def _store_with_coupled_evidence() -> ResultStore:
    store = ResultStore(
        run_metadata={
            "selected_scenario": {
                "slug": "hosted_reentry",
                "configuration": "controlled_land_recovery",
            }
        }
    )
    store.add(
        AnalysisResultRecord(
            id="safety.landing_containment.reentry_cubesat",
            module_id="safety.oed_parachute_descent.screening",
            status=AnalysisStatus.warning,
            values={"body_id": "reentry_cubesat"},
            provenance={"body_id": "reentry_cubesat"},
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.coupled_dispersion.reentry_cubesat",
            module_id="mission.oed_coupled_dispersion.screening",
            status=AnalysisStatus.warning,
            values={"body_id": "reentry_cubesat"},
            provenance={"body_id": "reentry_cubesat"},
            dependencies=["safety.landing_containment.reentry_cubesat"],
        )
    )
    return store


def test_all_hosted_controlled_descriptors_bind_coupled_dispersion() -> None:
    controlled = [
        scenario.resolved.definition
        for scenario in compile_legacy_scenarios()
        if scenario.resolved.definition.key.slug == "hosted_reentry"
        and scenario.resolved.definition.key.configuration.startswith("controlled_")
    ]

    assert len(controlled) == 5
    assert {
        definition.native_output_contract.evidence_ids_for("mission.coupled_dispersion")
        for definition in controlled
    } == {("mission.coupled_dispersion.reentry_cubesat",)}


def test_native_controlled_return_contract_rejects_partial_migration() -> None:
    definition = _hosted_controlled_definition()
    assert has_native_controlled_return_contract(definition) is True

    partial = definition.model_copy(
        update={
            "native_output_contract": definition.native_output_contract.model_copy(
                update={
                    "bindings": definition.native_output_contract.bindings[:-1],
                }
            )
        }
    )
    with pytest.raises(ValueError, match="contract is incomplete"):
        has_native_controlled_return_contract(partial)


def test_resolve_native_output_returns_only_descriptor_bound_body_evidence() -> None:
    resolved = resolve_native_output(
        _hosted_controlled_definition(),
        _store_with_coupled_evidence(),
        "mission.coupled_dispersion",
        expected_body_id="reentry_cubesat",
    )

    assert resolved.evidence_ids == ("mission.coupled_dispersion.reentry_cubesat",)
    assert [record.id for record in resolved.records] == list(resolved.evidence_ids)


def test_resolve_native_output_rejects_missing_dependency() -> None:
    store = ResultStore(
        run_metadata={
            "selected_scenario": {
                "slug": "hosted_reentry",
                "configuration": "controlled_land_recovery",
            }
        }
    )
    store.add(
        AnalysisResultRecord(
            id="mission.coupled_dispersion.reentry_cubesat",
            module_id="mission.oed_coupled_dispersion.screening",
            status=AnalysisStatus.warning,
            values={"body_id": "reentry_cubesat"},
            dependencies=["safety.landing_containment.reentry_cubesat"],
        )
    )

    with pytest.raises(NativeOutputResolutionError, match="missing dependencies"):
        resolve_native_output(
            _hosted_controlled_definition(),
            store,
            "mission.coupled_dispersion",
            expected_body_id="reentry_cubesat",
        )


def test_resolve_native_output_rejects_wrong_body_or_scenario() -> None:
    store = _store_with_coupled_evidence()
    with pytest.raises(NativeOutputResolutionError, match="expected 'capsule'"):
        resolve_native_output(
            _hosted_controlled_definition(),
            store,
            "mission.coupled_dispersion",
            expected_body_id="capsule",
        )

    store.run_metadata["selected_scenario"] = {
        "slug": "bus_capsule_return",
        "configuration": "pioneer",
    }
    with pytest.raises(NativeOutputResolutionError, match="does not match selected scenario"):
        resolve_native_output(
            _hosted_controlled_definition(),
            store,
            "mission.coupled_dispersion",
        )


def test_resolve_native_output_never_uses_an_unbound_direct_record() -> None:
    store = ResultStore()
    store.add(
        AnalysisResultRecord(
            id="safety.reentry_dispersion",
            module_id="safety.reentry_dispersion.low",
            status=AnalysisStatus.valid,
        )
    )

    with pytest.raises(NativeOutputResolutionError, match="does not bind"):
        resolve_native_output(
            _hosted_controlled_definition(),
            store,
            "safety.reentry_dispersion",
        )
