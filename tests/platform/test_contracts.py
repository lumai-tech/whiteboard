from __future__ import annotations

from types import SimpleNamespace

import pytest

import process.platform.data_access as data_access
from process.platform.api import models as api_models
from process.platform.data_access import (
    selection_for_scenario_family,
)
from process.platform.scenario_compiler import compile_legacy_scenarios
from schema.analysis_contracts import (
    AnalysisDomain,
    AnalysisFidelity,
    AnalysisModuleSpec,
    AnalysisResultRecord,
    AnalysisStackSpec,
    AnalysisStatus,
    ResultStorePayload,
)


def test_analysis_contracts_round_trip() -> None:
    spec = AnalysisModuleSpec(
        id="mission.demo.low",
        domain=AnalysisDomain.mission,
        discipline="demo",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=["mission.input"],
        outputs=["mission.output"],
        assumptions=["demo assumption"],
        capabilities={"sampling": False},
    )
    record = AnalysisResultRecord(
        id="mission.output",
        module_id=spec.id,
        status=AnalysisStatus.valid,
        values={"x": 1.0},
        units={"x": "m"},
        assumptions=spec.assumptions,
        provenance={"source": "test"},
    )
    payload = ResultStorePayload(
        run_metadata={"run": "unit"},
        stack_metadata={"stack": "unit"},
        results=[record],
    )

    restored = ResultStorePayload.model_validate_json(payload.model_dump_json())

    assert restored.results[0].id == "mission.output"
    assert restored.results[0].status is AnalysisStatus.valid
    assert spec.model_dump(mode="json")["domain"] == "mission"


def test_analysis_stack_module_ids_preserve_domain_order() -> None:
    stack = AnalysisStackSpec(
        modules={
            "mission": {"lifetime": "mission.orbital_lifetime.low"},
            "system": {"comms": "system.comms_link_margin.low"},
            "regulatory": {"debris": "regulatory.debris_lifetime.low"},
        }
    )

    assert stack.module_ids() == [
        "mission.orbital_lifetime.low",
        "system.comms_link_margin.low",
        "regulatory.debris_lifetime.low",
    ]


def test_selection_for_scenario_family_maps_to_canonical_runner_key() -> None:
    assert selection_for_scenario_family("Bus + Capsule Return") == {
        "scenario_slug": "bus_capsule_return",
        "scenario_configuration": "pioneer",
    }


def test_selection_for_scenario_family_resolves_hosted_return_default() -> None:
    assert selection_for_scenario_family("Hosted Demonstrator Return") == {
        "scenario_slug": "hosted_reentry",
        "scenario_configuration": "controlled_land_recovery",
    }


@pytest.mark.parametrize("legacy_alias", ["stage_ride", "free_flyer_tug"])
def test_selection_for_scenario_family_rejects_legacy_factory_aliases(
    legacy_alias: str,
) -> None:
    with pytest.raises(KeyError, match="unknown scenario family"):
        selection_for_scenario_family(legacy_alias)


def test_every_declared_family_has_one_resolvable_scenario_key() -> None:
    compiled = compile_legacy_scenarios()
    families = {scenario.resolved.instance.scenario_family for scenario in compiled}

    for family in families:
        matches = [
            scenario
            for scenario in compiled
            if scenario.resolved.instance.scenario_family == family
        ]
        assert len(matches) == 1 or sum(
            scenario.resolved.instance.family_default for scenario in matches
        ) == 1, family

        selection = selection_for_scenario_family(family)
        assert any(
            selection
            == {
                "scenario_slug": scenario.resolved.key.slug,
                "scenario_configuration": scenario.resolved.key.configuration,
            }
            for scenario in matches
        ), family


def test_selection_for_scenario_family_rejects_ambiguous_default(monkeypatch) -> None:
    def scenario(configuration: str) -> SimpleNamespace:
        return SimpleNamespace(
            resolved=SimpleNamespace(
                key=SimpleNamespace(slug="hosted", configuration=configuration),
                instance=SimpleNamespace(
                    active_concept="Duplicate",
                    mission_concept="Shared",
                    scenario_family="Duplicate family",
                    family_default=False,
                    batch_default=False,
                ),
            )
        )

    monkeypatch.setattr(
        data_access,
        "compile_legacy_scenarios",
        lambda _mission_path: [scenario("one"), scenario("two")],
    )

    with pytest.raises(KeyError, match="requires one unambiguous scenario key"):
        selection_for_scenario_family("Duplicate family")


def test_v2_evidence_contracts_exclude_legacy_architecture_identity() -> None:
    """The public v2 surface is scenario-keyed even while legacy builders remain internal."""
    v2_models = [
        value
        for name, value in vars(api_models).items()
        if name.endswith("V2Response") and hasattr(value, "model_fields")
    ]

    assert v2_models
    assert all("selected_architecture" not in model.model_fields for model in v2_models)
