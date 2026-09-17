from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from process.platform.modules import default_modules
from process.platform.registry import AnalysisRegistry
from process.platform.runner import PlatformRunner
from process.platform.scenario_compiler import (
    _canonical_definition_payload,
    compile_legacy_scenarios,
    validate_claim_coverage,
)
from schema.analysis_contracts import (
    AnalysisDomain,
    AnalysisFidelity,
    AnalysisModuleSpec,
    AnalysisResultRecord,
    AnalysisStatus,
)
from schema.scenario_model import (
    NativeOutputBinding,
    NativeOutputContract,
    NotApplicableClaim,
    ScenarioDefinition,
    SuccessClaim,
    SuccessModel,
)


def test_compiler_projects_all_current_scenario_keys() -> None:
    compiled = compile_legacy_scenarios()

    assert [item.resolved.key.model_dump() for item in compiled] == [
        {"slug": "hosted_reentry", "configuration": "data_only"},
        {"slug": "hosted_reentry", "configuration": "controlled_land_recovery"},
        {"slug": "hosted_reentry", "configuration": "controlled_recovery_koonibba_synthetic"},
        {"slug": "hosted_reentry", "configuration": "controlled_recovery_azores_synthetic"},
        {"slug": "hosted_reentry", "configuration": "controlled_recovery_koonibba_targeting_synthetic"},
        {"slug": "hosted_reentry", "configuration": "controlled_recovery_azores_targeting_synthetic"},
        {"slug": "upper_stage_entry_demo", "configuration": "nominal"},
        {"slug": "bus_capsule_return", "configuration": "pioneer"},
        {"slug": "integrated_return_vehicle", "configuration": "replaceable_tps"},
        {"slug": "integrated_return_vehicle", "configuration": "reusable_tps"},
        {"slug": "bus_capsule_return", "configuration": "mira"},
    ]
    assert [item.selection for item in compiled] == [
        item.resolved.key.model_dump() for item in compiled
    ]
    assert {item.resolved.instance.scenario_family for item in compiled} == {
        "Hosted Demonstrator",
        "Hosted Demonstrator Return",
        "Upper-stage Demonstrator",
        "Bus + Capsule Return",
        "Integrated Return Vehicle",
    }
    assert sum(item.resolved.instance.family_default for item in compiled) == 5


def test_native_landing_area_matches_terminal_disposition_recovery_reference() -> None:
    definition = next(
        scenario.resolved.definition
        for scenario in compile_legacy_scenarios()
        if scenario.resolved.key.slug == "hosted_reentry"
        and scenario.resolved.key.configuration
        == "controlled_recovery_koonibba_synthetic"
    )
    payload = definition.model_dump(mode="json")
    controlled = next(
        profile
        for profile in payload["terminal_dispositions"]
        if profile["kind"] == "controlled_recovery"
    )
    controlled["recovery_zone_ref"] = "open:unrelated_recovery_area"

    with pytest.raises(
        ValueError,
        match="recovery_area.area_id must exactly match",
    ):
        ScenarioDefinition.model_validate(payload)


def test_compiler_is_deterministic_and_records_portable_source() -> None:
    first = compile_legacy_scenarios()
    second = compile_legacy_scenarios()

    assert [item.resolved.content_hash for item in first] == [
        item.resolved.content_hash for item in second
    ]
    assert all(item.resolved.configuration_sources[0] == "MISSION.yaml" for item in first)
    assert all(
        item.resolved.configuration_sources[1] == item.resolved.instance.definition_path
        for item in first
    )


def test_empty_legacy_adapter_contract_is_scenario_identity_neutral() -> None:
    compiled = compile_legacy_scenarios()
    data_only = next(
        item.resolved.definition
        for item in compiled
        if item.resolved.key.configuration == "data_only"
    )
    mira = next(
        item.resolved.definition
        for item in compiled
        if item.resolved.key.configuration == "mira"
    )

    assert "legacy_adapter_contract" not in _canonical_definition_payload(data_only)
    assert _canonical_definition_payload(mira)["legacy_adapter_contract"] == {
        "adapters": ["controlled_return_v1"]
    }


def test_hosted_data_only_declares_catalogue_sources_and_no_sample_return() -> None:
    hosted = next(
        item.resolved
        for item in compile_legacy_scenarios()
        if item.resolved.key.configuration == "data_only"
    )

    assert hosted.configuration_sources == (
        "MISSION.yaml",
        "data/scenarios/hosted_reentry.data_only.yaml",
        "data/catalogue/biology/envelopes.yaml",
        "data/catalogue/biology/science_return_assumptions.yaml",
        "data/catalogue/thermal/host_optics.yaml",
        "data/ground_stations.yaml",
        "data/operations/profiles.yaml",
    )
    assert hosted.definition.success.not_applicable[0].model_dump() == {
        "claim_id": "sample_return",
        "reason": (
            "Data-only mission returns telemetry only; no recovery or physical "
            "sample-return objective is declared."
        ),
    }


def test_terminal_dispositions_are_declared_per_body_and_path() -> None:
    profiles = {
        (scenario.resolved.key.slug, scenario.resolved.key.configuration): [
            (profile.body_id, profile.terminal_node_id, profile.kind.value)
            for profile in scenario.resolved.definition.terminal_dispositions
        ]
        for scenario in compile_legacy_scenarios()
    }

    assert profiles[("hosted_reentry", "data_only")] == [
        ("primary", "p_disposal", "passive_decay")
    ]
    assert profiles[("upper_stage_entry_demo", "nominal")] == [
        ("primary", "p_entry", "burn_dictated_reentry")
    ]
    assert profiles[("bus_capsule_return", "mira")] == [
        ("bus", "p_bus_disposal", "passive_decay"),
        ("capsule", "p_capsule_recovery", "controlled_recovery"),
    ]


def test_runner_carries_resolved_terminal_profiles_on_analysis_context(tmp_path: Path) -> None:
    class _ContextProbe:
        spec = AnalysisModuleSpec(
            id="mission.context_probe.low",
            domain=AnalysisDomain.mission,
            discipline="context_probe",
            fidelity=AnalysisFidelity.low,
            version="1.0",
            outputs=["mission.context_probe"],
        )

        def applies_to(self, context):
            return True

        def evaluate(self, context):
            return AnalysisResultRecord(
                id="mission.context_probe",
                module_id=self.spec.id,
                status=AnalysisStatus.valid,
                values={
                    "profiles": [
                        (profile.body_id, profile.terminal_node_id, profile.kind.value)
                        for profile in context.terminal_dispositions
                    ]
                },
            )

    stack_path = tmp_path / "stack.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\nname: test\nmodules:\n  mission:\n"
        "    context_probe: mission.context_probe.low\n"
    )
    store = PlatformRunner(
        registry=AnalysisRegistry([_ContextProbe()]), enforce_claim_coverage=False
    ).run(
        "MISSION.yaml",
        stack_path,
        {"scenario_slug": "bus_capsule_return", "scenario_configuration": "mira"},
    )

    assert store.require("mission.context_probe").values["profiles"] == [
        ("bus", "p_bus_disposal", "passive_decay"),
        ("capsule", "p_capsule_recovery", "controlled_recovery"),
    ]


def test_compiler_projects_declared_mission_concepts_without_mission_block(tmp_path: Path) -> None:
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    mission_path = tmp_path / "scenario-only-mission.yaml"
    mission_path.write_text(yaml.safe_dump(raw, sort_keys=False))

    for scenario in compile_legacy_scenarios(mission_path):
        assert scenario.legacy_block["name"] == scenario.resolved.instance.mission_concept
        assert scenario.legacy_block["architecture"] == scenario.legacy_architecture


def test_compiler_rejects_a_fixture_without_scenario_instances(tmp_path: Path) -> None:
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    raw.pop("scenario_instances")
    legacy_path = tmp_path / "MISSION.yaml"
    legacy_path.write_text(yaml.safe_dump(raw, sort_keys=False))

    with pytest.raises(ValueError, match="scenario_instances is required"):
        compile_legacy_scenarios(legacy_path)


def test_compiler_requires_one_default_configuration_per_family(tmp_path: Path) -> None:
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    raw["scenario_instances"][0]["family_default"] = False
    path = tmp_path / "MISSION.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))

    with pytest.raises(ValueError, match="exactly one family_default"):
        compile_legacy_scenarios(path)


def test_compiler_claims_link_to_selected_default_stack_outputs() -> None:
    for scenario in compile_legacy_scenarios():
        validate_claim_coverage(
            scenario,
            default_modules(),
            configuration_sources=("MISSION.yaml", "data/analysis_stacks/default.yaml"),
        )


def test_compiler_claim_coverage_rejects_missing_source_or_output() -> None:
    scenario = compile_legacy_scenarios()[0]
    with pytest.raises(ValueError, match="configuration sources"):
        validate_claim_coverage(scenario, default_modules(), configuration_sources=())
    with pytest.raises(ValueError, match="no selected output"):
        validate_claim_coverage(scenario, (), configuration_sources=("MISSION.yaml",))


def test_compiler_claim_coverage_excludes_explicit_not_applicable_claims() -> None:
    scenario = compile_legacy_scenarios()[0]
    definition = scenario.resolved.definition.model_copy(
        update={
            "success": SuccessModel(
                claims=[SuccessClaim(id="sample_return", required_outputs=["recovery.missing"])],
                not_applicable=[
                    NotApplicableClaim(
                        claim_id="sample_return",
                        reason="data-only mission has no recovery objective",
                    )
                ],
            )
        }
    )
    scenario = replace(
        scenario,
        resolved=scenario.resolved.model_copy(update={"definition": definition}),
    )

    validate_claim_coverage(scenario, (), configuration_sources=("MISSION.yaml",))


def test_compiler_claim_coverage_accepts_declared_native_output_contract() -> None:
    scenario = compile_legacy_scenarios()[0]
    definition = scenario.resolved.definition.model_copy(
        update={
            "native_output_contract": NativeOutputContract(
                bindings=(
                    NativeOutputBinding(
                        output_id="mission.entry_trajectory",
                        evidence_ids=("mission.entry_trajectory.primary",),
                    ),
                    NativeOutputBinding(
                        output_id="safety.expected_casualty_ec",
                        evidence_ids=("safety.expected_casualty_ec.primary",),
                    ),
                    NativeOutputBinding(
                        output_id="system.payload_thermal_control",
                        evidence_ids=("system.payload_thermal_control.primary",),
                    ),
                    NativeOutputBinding(
                        output_id="system.science_return",
                        evidence_ids=("system.science_return.primary",),
                    ),
                    NativeOutputBinding(
                        output_id="programme.risk_gate_readiness",
                        evidence_ids=("programme.risk_gate_readiness.primary",),
                    ),
                )
            )
        }
    )
    scenario = replace(
        scenario,
        resolved=scenario.resolved.model_copy(update={"definition": definition}),
    )

    validate_claim_coverage(scenario, (), configuration_sources=("MISSION.yaml",))
