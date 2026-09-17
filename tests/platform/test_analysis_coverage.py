from __future__ import annotations

from pathlib import Path

import pytest

from process.platform.coverage import build_analysis_coverage, coverage_is_complete
from process.platform.registry import AnalysisRegistry
from process.platform.result_store import ResultStore
from process.platform.runner import PlatformRunner, _configuration_source_reference
from process.platform.stack import load_stack
from schema.analysis_contracts import (
    AnalysisDomain,
    AnalysisFidelity,
    AnalysisModuleSpec,
    AnalysisResultRecord,
    AnalysisStatus,
)


class _Module:
    spec = AnalysisModuleSpec(
        id="mission.coverage_test.low",
        domain=AnalysisDomain.mission,
        discipline="test",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        outputs=["mission.coverage_test"],
    )

    def applies_to(self, context: object) -> bool:  # pragma: no cover - test double
        return True

    def evaluate(self, context: object) -> AnalysisResultRecord:  # pragma: no cover
        raise AssertionError("not used by coverage tests")


class _AccountingModule:
    def __init__(self, module_id: str, output_id: str) -> None:
        self.spec = AnalysisModuleSpec(
            id=module_id,
            domain=AnalysisDomain.shared,
            discipline="coverage_test",
            fidelity=AnalysisFidelity.low,
            version="1.0",
            outputs=[output_id],
        )

    def applies_to(self, context: object) -> bool:
        return True

    def evaluate(self, context: object) -> AnalysisResultRecord:
        return AnalysisResultRecord(
            id=self.spec.outputs[0],
            module_id=self.spec.id,
            status=AnalysisStatus.valid,
            provenance={"source": "coverage-test"},
        )


def _accounting_runner_for_default_stack() -> PlatformRunner:
    stack = load_stack(Path("data/analysis_stacks/default.yaml"))
    modules = [
        _AccountingModule(module_id, f"coverage.{index}") for index, module_id in enumerate(stack.module_ids(), start=1)
    ]
    return PlatformRunner(
        registry=AnalysisRegistry(modules),
        enforce_claim_coverage=False,
    )


@pytest.mark.parametrize(
    (
        "scenario_key",
        "definition_path",
        "catalogue_sources",
        "expected_module_count",
    ),
    [
        (
            {"slug": "hosted_reentry", "configuration": "data_only"},
            "data/scenarios/hosted_reentry.data_only.yaml",
            (
                "data/catalogue/biology/envelopes.yaml",
                "data/catalogue/biology/science_return_assumptions.yaml",
                "data/catalogue/thermal/host_optics.yaml",
                "data/ground_stations.yaml",
                "data/operations/profiles.yaml",
            ),
            20,
        ),
        (
            {"slug": "upper_stage_entry_demo", "configuration": "nominal"},
            "data/scenarios/upper_stage_entry_demo.nominal.yaml",
            (),
            18,
        ),
        (
            {"slug": "bus_capsule_return", "configuration": "mira"},
            "data/scenarios/bus_capsule_return.mira.yaml",
            ("data/catalogue/carriers/bus_capsule_return.yaml",),
            22,
        ),
        (
            {"slug": "bus_capsule_return", "configuration": "pioneer"},
            "data/scenarios/bus_capsule_return.pioneer.yaml",
            ("data/catalogue/carriers/bus_capsule_return.yaml",),
            13,
        ),
        (
            {"slug": "integrated_return_vehicle", "configuration": "replaceable_tps"},
            "data/scenarios/integrated_return_vehicle.replaceable_tps.yaml",
            (
                "data/catalogue/propulsion/integrated_return_vehicle.yaml",
                "data/catalogue/reuse/integrated_return_vehicle.yaml",
                "data/catalogue/system/integrated_return_vehicle_pbs.yaml",
            ),
            22,
        ),
    ],
)
def test_runner_accounts_for_every_default_stack_module_for_current_selection(
    scenario_key: dict[str, str],
    definition_path: str,
    catalogue_sources: tuple[str, ...],
    expected_module_count: int,
) -> None:
    store = _accounting_runner_for_default_stack().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": scenario_key["slug"],
            "scenario_configuration": scenario_key["configuration"],
        },
    )

    report = store.run_metadata["analysis_coverage"]

    assert coverage_is_complete(report)
    assert report["unaccounted_module_ids"] == []
    assert report["ambiguous_module_ids"] == []
    assert report["configuration_sources"] == [
        "MISSION.yaml",
        "data/analysis_stacks/default.yaml",
        *catalogue_sources,
        definition_path,
    ]
    assert store.run_metadata["selected_scenario"] == scenario_key
    assert [entry["slug"] for entry in store.run_metadata["available_scenarios"]] == [
        "hosted_reentry",
        "hosted_reentry",
        "hosted_reentry",
        "hosted_reentry",
        "hosted_reentry",
        "hosted_reentry",
        "upper_stage_entry_demo",
        "bus_capsule_return",
        "integrated_return_vehicle",
        "integrated_return_vehicle",
        "bus_capsule_return",
    ]
    assert len(report["configured_module_ids"]) == expected_module_count
    assert {entry["module_id"] for entry in report["entries"]} == set(report["configured_module_ids"])
    assert all(len(entry["record_ids"]) == 1 for entry in report["entries"])
    assert all(
        entry["disposition"] in {"executed", "not_applicable", "blocked", "failed"} for entry in report["entries"]
    )


@pytest.mark.slow
@pytest.mark.parametrize(
    "scenario_key",
    [
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
        {"scenario_slug": "upper_stage_entry_demo", "scenario_configuration": "nominal"},
        {"scenario_slug": "bus_capsule_return", "scenario_configuration": "mira"},
        {"scenario_slug": "bus_capsule_return", "scenario_configuration": "pioneer"},
        {
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "replaceable_tps",
        },
    ],
)
def test_real_default_stack_coverage_baseline_for_current_selection(
    scenario_key: dict[str, str],
) -> None:
    """P0 baseline: run real modules; excluded from the fast delivery tier."""
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        scenario_key,
    )

    report = store.run_metadata["analysis_coverage"]

    assert coverage_is_complete(report)
    assert all(len(entry["record_ids"]) == 1 for entry in report["entries"])


@pytest.mark.slow
def test_default_stack_accounts_for_analytic_thermal_provider_branch() -> None:
    """P0 provider guard: an explicit analytic request remains executable."""
    selection = {
        "scenario_slug": "hosted_reentry",
        "scenario_configuration": "data_only",
        "thermal_fidelity": "analytic_orbital_flux",
    }

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        selection,
    )

    thermal = store.require("system.payload_thermal_control")
    assert coverage_is_complete(store.run_metadata["analysis_coverage"])
    assert thermal.values["thermal_fidelity_method"] == "analytic_orbital_flux"


def test_configuration_source_reference_is_portable_for_project_paths() -> None:
    assert _configuration_source_reference(Path("MISSION.yaml").resolve()) == "MISSION.yaml"
    assert _configuration_source_reference(Path("data/analysis_stacks/default.yaml").resolve()) == (
        "data/analysis_stacks/default.yaml"
    )


def test_coverage_reports_a_missing_selected_module() -> None:
    report = build_analysis_coverage(
        modules=[_Module()],
        result_store=ResultStore(),
        configuration_sources=["MISSION.yaml"],
    )

    assert not coverage_is_complete(report)
    assert report["unaccounted_module_ids"] == ["mission.coverage_test.low"]
    assert report["entries"][0]["disposition"] == "unaccounted"


def test_coverage_reports_multiple_records_for_one_selected_module() -> None:
    store = ResultStore()
    store.add(
        AnalysisResultRecord(
            id="mission.coverage_test.one",
            module_id="mission.coverage_test.low",
            status=AnalysisStatus.valid,
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.coverage_test.two",
            module_id="mission.coverage_test.low",
            status=AnalysisStatus.valid,
        )
    )

    report = build_analysis_coverage(modules=[_Module()], result_store=store)

    assert not coverage_is_complete(report)
    assert report["ambiguous_module_ids"] == ["mission.coverage_test.low"]
    assert report["entries"][0]["disposition"] == "ambiguous"


def test_coverage_treats_not_applicable_as_accounted_but_not_executed() -> None:
    store = ResultStore()
    store.add(
        AnalysisResultRecord(
            id="mission.coverage_test",
            module_id="mission.coverage_test.low",
            status=AnalysisStatus.not_applicable,
            warnings=["module applicability check returned false"],
        )
    )

    report = build_analysis_coverage(modules=[_Module()], result_store=store)

    assert coverage_is_complete(report)
    assert report["entries"][0]["disposition"] == "not_applicable"
