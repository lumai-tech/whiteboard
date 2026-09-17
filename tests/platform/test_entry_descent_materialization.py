"""Focused T8 atomic same-run materialisation tests."""

from __future__ import annotations

from functools import lru_cache

import pytest

from process.platform.api._entry_descent import load_entry_descent_projection
from process.platform.entry_descent.materialization import (
    build_entry_descent_run,
    materialize_entry_descent_run,
    record_group_prefix,
    summary_record_id,
)
from process.platform.result_store import ResultStore
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.entry_descent import EntryDescentAnalysisSummary, EntryDescentRunSelection


@lru_cache(maxsize=3)
def _built(
    launch_product_id: str = "falcon9_transporter",
    recovery_package_id: str = "synthetic:koonibba_region_demo_v0",
):
    return build_entry_descent_run(
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id=launch_product_id,
            recovery_package_id=recovery_package_id,
        )
    )


def test_t8_builds_six_validated_same_run_records_before_replacing_the_store() -> None:
    materialized = _built()
    store = ResultStore()
    store.add(
        AnalysisResultRecord(
            id="mission.entry_descent.reentry_cubesat",
            module_id="legacy.p4",
            status=AnalysisStatus.warning,
        )
    )

    store.replace_record_group(
        prefix=record_group_prefix(),
        records=list(materialized.records),
        run_metadata_updates={"entry_descent_v2": {"run_id": materialized.identity.run_id}},
    )

    assert store.has("mission.entry_descent.reentry_cubesat")
    assert len([record for record in store.records if record.id.startswith(record_group_prefix())]) == 6
    summary_record = store.require(summary_record_id(materialized.identity))
    summary = EntryDescentAnalysisSummary.model_validate(summary_record.values["summary"])
    assert summary.identity == materialized.identity
    assert [reference.role for reference in summary.dependencies] == [
        "recovery_requirements",
        "insertion_orbit_envelope",
        "entry_descent",
        "entry_tps",
        "propulsion_requirement",
    ]
    for reference in summary.dependencies:
        record = store.require(reference.record_id)
        assert record.provenance["content_digest"] == reference.content_digest
        assert record.provenance["identity"] == materialized.identity.model_dump(mode="json")
        assert record.provenance["run_context"]["kind"] == "exploratory_child"
        assert record.provenance["run_context"]["run_id"] == materialized.identity.run_id
    assert any(
        item["code"] == "tps_mass_envelope_reanalysis_required" for item in summary_record.values["missing_evidence"]
    )


def test_exploratory_launch_runs_coexist_without_record_overwrite() -> None:
    store = ResultStore()
    first = materialize_entry_descent_run(
        store,
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id="falcon9_transporter",
            recovery_package_id="synthetic:koonibba_region_demo_v0",
        ),
    )
    second = materialize_entry_descent_run(
        store,
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id="falcon9_bandwagon",
            recovery_package_id="synthetic:koonibba_region_demo_v0",
        ),
    )

    staged = [record for record in store.records if record.id.startswith(record_group_prefix())]
    assert len(staged) == 12
    assert second.identity.run_id != first.identity.run_id
    assert (
        load_entry_descent_projection(
            store,
            body_id="reentry_cubesat",
            expected_run_id=first.identity.run_id,
        ).identity
        == first.identity
    )
    assert (
        load_entry_descent_projection(
            store,
            body_id="reentry_cubesat",
            expected_run_id=second.identity.run_id,
        ).identity
        == second.identity
    )


def test_exploratory_recovery_package_runs_coexist_without_record_overwrite() -> None:
    store = ResultStore()
    first = materialize_entry_descent_run(
        store,
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id="falcon9_transporter",
            recovery_package_id="synthetic:koonibba_region_demo_v0",
        ),
    )
    second = materialize_entry_descent_run(
        store,
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id="falcon9_transporter",
            recovery_package_id="synthetic:azores_region_demo_v0",
        ),
    )

    staged = [record for record in store.records if record.id.startswith(record_group_prefix())]
    assert len(staged) == 12
    assert second.identity.run_id != first.identity.run_id
    assert second.identity.recovery_package_id == "synthetic:azores_region_demo_v0"
    projections = {
        run_id: load_entry_descent_projection(
            store,
            body_id="reentry_cubesat",
            expected_run_id=run_id,
        )
        for run_id in (first.identity.run_id, second.identity.run_id)
    }
    assert {projection.identity.recovery_package_id for projection in projections.values()} == {
        "synthetic:koonibba_region_demo_v0",
        "synthetic:azores_region_demo_v0",
    }
    azores = projections[second.identity.run_id]
    assert azores.insertion_orbit_envelope.state == "preliminary"
    assert azores.insertion_orbit_envelope.accepted_case_count > 0
    assert azores.entry_landing_response.state == "preliminary"
    assert azores.entry_landing_response.attempted_case_count == 128
    assert azores.entry_landing_response.decision_evidence is not None
    assert azores.entry_landing_response.decision_evidence.entry_angle_sensitivity.state == "available"
    assert azores.entry_tps.state == "preliminary"
    assert azores.entry_tps.decision_evidence is not None
    assert azores.propulsion_requirement.state == "preliminary"
    assert azores.propulsion_requirement.decision_evidence is not None


def test_result_store_group_failure_preserves_the_preexisting_complete_group() -> None:
    store = ResultStore()
    first = _built()
    store.replace_record_group(prefix=record_group_prefix(), records=list(first.records))
    before = store.payload().model_dump(mode="json")

    conflicting = AnalysisResultRecord(
        id="mission.unrelated",
        module_id="unit",
        status=AnalysisStatus.valid,
    )
    with pytest.raises(ValueError, match="beneath the declared prefix"):
        store.replace_record_group(prefix=record_group_prefix(), records=[conflicting])

    assert store.payload().model_dump(mode="json") == before


def test_t8_failed_selection_build_leaves_the_existing_group_untouched() -> None:
    store = ResultStore()
    first = _built()
    store.replace_record_group(prefix=record_group_prefix(), records=list(first.records))
    before = store.payload().model_dump(mode="json")

    with pytest.raises(ValueError, match="unknown launch product ID"):
        materialize_entry_descent_run(
            store,
            EntryDescentRunSelection(
                scenario_key="hosted_reentry",
                body_id="reentry_cubesat",
                launch_product_id="unknown-launch",
                recovery_package_id="synthetic:koonibba_region_demo_v0",
            ),
        )

    assert store.payload().model_dump(mode="json") == before


def test_t8_public_materialiser_adds_selection_metadata_only_after_a_complete_build() -> None:
    store = ResultStore()
    selection = EntryDescentRunSelection(
        scenario_key="hosted_reentry",
        body_id="reentry_cubesat",
        launch_product_id="falcon9_bandwagon",
        recovery_package_id="synthetic:koonibba_region_demo_v0",
    )

    materialized = materialize_entry_descent_run(store, selection)

    metadata = store.run_metadata["entry_descent_v2"]
    assert metadata["selected_exploratory_run_id"] == materialized.identity.run_id
    run_metadata = metadata["runs"][materialized.identity.run_id]
    assert run_metadata["selection"] == selection.model_dump(mode="json")
    assert run_metadata["summary_digest"] == materialized.summary_digest
