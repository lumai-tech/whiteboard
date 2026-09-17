"""Focused T8 API projections over a real atomically materialised run."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.entry_descent.materialization import materialize_entry_descent_run
from process.platform.result_store import ResultStore
from schema.entry_descent import EntryDescentRunSelection


@lru_cache(maxsize=3)
def _real_store_payload(
    launch_product_id: str = "falcon9_transporter",
    recovery_package_id: str = "synthetic:koonibba_region_demo_v0",
) -> str:
    store = ResultStore()
    materialize_entry_descent_run(
        store,
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id=launch_product_id,
            recovery_package_id=recovery_package_id,
        ),
    )
    return store.payload().model_dump_json(indent=2)


def _client(
    tmp_path: Path,
    *,
    launch_product_id: str = "falcon9_transporter",
    recovery_package_id: str = "synthetic:koonibba_region_demo_v0",
) -> TestClient:
    store_path = tmp_path / "platform_result_store.json"
    store_path.write_text(_real_store_payload(launch_product_id, recovery_package_id))
    return TestClient(create_app(result_store_path=store_path))


def test_t8_page_figures_and_lazy_evidence_share_one_immutable_run(tmp_path: Path) -> None:
    client = _client(tmp_path)

    page = client.get("/api/v2/mission/entry-descent?body_id=reentry_cubesat")

    assert page.status_code == 200, page.json()
    payload = page.json()
    run_id = payload["context"]["run_id"]
    assert payload["run_context"]["kind"] == "exploratory_child"
    assert payload["run_context"]["run_id"] == run_id
    assert payload["run_context"]["body_id"] == "reentry_cubesat"
    assert page.headers["etag"] == payload["figures"][0]["dependency_digest"]
    assert "decision" not in payload
    assert payload["propulsion_requirement"]["delta_v"]["total_required_m_s"] > 0.0
    q3 = payload["propulsion_requirement"]
    assert q3["decision_evidence"] is not None
    assert {item["source"] for item in q3["decision_evidence"]["entry_state_error_allocations"]} == {
        "burn_magnitude",
        "burn_timing",
        "burn_pointing",
        "state_vector",
        "vehicle_mass",
        "thruster_transient",
    }
    assert q3["decision_evidence"]["reconstructed_interface_requirement"]["required_confidence_level"] == 0.95
    assert q3["decision_evidence"]["design_region"]["state"] == "available"
    assert any(item["code"] == "tps_mass_envelope_reanalysis_required" for item in payload["missing_evidence"])
    assert not any(item["affected_section"] == "recovery_requirements" for item in payload["missing_evidence"])
    assert len(payload["figures"]) == 4
    q2 = payload["entry_landing_response"]
    assert q2["decision_evidence"] is not None
    assert q2["decision_evidence"]["required_landing_ellipse"]["kind"] == "required"
    assert q2["decision_evidence"]["achieved_landing_ellipse"]["kind"] == "achieved"
    assert sum(q2["terminal_outcome_counts"].values()) == q2["attempted_case_count"]
    for figure_reference in payload["figures"]:
        figure = client.get(figure_reference["href"])
        assert figure.status_code == 200, figure.json()
        assert figure.json()["context"]["run_id"] == run_id
        assert figure.json()["run_context"] == payload["run_context"]
        assert figure.json()["dependency_digest"] == page.headers["etag"]
        if figure_reference["figure_id"] == "propulsion_requirement":
            figure_payload = figure.json()["figure"]
            assert figure_payload["layout"]["xaxis"]["title"] == "Required thrust (N)"
            assert figure_payload["layout"]["yaxis"]["title"] == "Allowable burn duration (s)"
            names = {trace["name"] for trace in figure_payload["data"]}
            assert {"Required feasible region", "Outside coupled region"} <= names
            assert any(name.startswith("Required Δv at") for name in names)
            assert q3["decision_evidence"]["design_region"]["cells"]
        if figure_reference["figure_id"] == "orbit_envelope":
            figure_payload = figure.json()["figure"]
            atlas = payload["insertion_orbit_envelope"]["decision_evidence"]["access_atlas"]
            assert atlas["state"] == "available"
            heatmap = next(trace for trace in figure_payload["data"] if trace["type"] == "heatmap")
            assert heatmap["customdata"]
            assert heatmap["customdata"][0][0] in {cell["cell_id"] for cell in atlas["cells"]}
        if figure_reference["figure_id"] == "recovery_map":
            figure_payload = figure.json()["figure"]
            names = {trace["name"] for trace in figure_payload["data"]}
            assert {
                "Recovery boundary",
                "Permitted landing polygon",
                "Keep-out area",
                "Preferred target",
                "Required landing ellipse",
                "Achieved landing ellipse",
                "Inside recovery polygon",
                "Outside range",
            } <= names
            touchdown_markers = [
                trace
                for trace in figure_payload["data"]
                if trace["name"]
                in {"Preferred target zone", "Inside recovery polygon", "Outside range", "In keep-out area"}
            ]
            assert (
                sum(len(trace["lat"]) for trace in touchdown_markers)
                == q2["sampled_landing_statistics"]["touchdown_case_count"]
            )
        if figure_reference["figure_id"] == "entry_angle_sensitivity":
            figure_payload = figure.json()["figure"]
            width_trace = next(
                trace for trace in figure_payload["data"] if trace["name"] == "Propagated footprint width"
            )
            assert width_trace["x"] == [0.002, 0.08]
            assert width_trace["y"][1] > width_trace["y"][0]
            assert figure_payload["layout"]["xaxis"]["title"]["text"] == ("Interface flight-path angle, γ (deg)")
            assert figure_payload["layout"]["yaxis2"]["title"]["text"] == "Footprint width (km)"

    cases = client.get(f"/api/v2/mission/entry-descent/cases?body_id=reentry_cubesat&expected_run_id={run_id}&limit=7")
    assert cases.status_code == 200, cases.json()
    assert cases.json()["run_context"] == payload["run_context"]
    assert cases.json()["total_count"] == 128
    assert len(cases.json()["cases"]) == 7
    case_id = cases.json()["cases"][0]["case_id"]
    detail = client.get(
        f"/api/v2/mission/entry-descent/cases/{case_id}?body_id=reentry_cubesat&expected_run_id={run_id}"
    )
    assert detail.status_code == 200, detail.json()
    assert detail.json()["case"]["case_id"] == case_id

    thermal_lineage = payload["entry_tps"]["decision_evidence"]["lineage_responses"][0]["lineage_id"]
    tps = client.get(
        f"/api/v2/mission/entry-descent/tps?body_id=reentry_cubesat&expected_run_id={run_id}&lineage_id={thermal_lineage}"
    )
    assert tps.status_code == 200, tps.json()
    assert tps.json()["run_context"] == payload["run_context"]
    assert tps.json()["case"]["lineage_id"] == thermal_lineage
    assert tps.json()["case"]["state"] == "evaluated"


def test_changed_launch_and_recovery_project_complete_q1_to_q3_evidence(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        launch_product_id="rocketlab_electron",
        recovery_package_id="synthetic:azores_region_demo_v0",
    )

    page = client.get("/api/v2/mission/entry-descent?body_id=reentry_cubesat")

    assert page.status_code == 200, page.json()
    payload = page.json()
    run_id = payload["context"]["run_id"]
    assert payload["context"]["launch_product_id"] == "rocketlab_electron"
    assert payload["context"]["recovery_package_id"] == "synthetic:azores_region_demo_v0"
    assert payload["insertion_orbit_envelope"]["state"] == "preliminary"
    assert payload["insertion_orbit_envelope"]["accepted_case_count"] > 0
    assert payload["entry_landing_response"]["state"] == "preliminary"
    assert payload["entry_landing_response"]["attempted_case_count"] == 128
    assert payload["entry_tps"]["state"] == "preliminary"
    assert payload["propulsion_requirement"]["state"] == "preliminary"

    figures = {item["figure_id"]: client.get(item["href"]) for item in payload["figures"]}
    assert all(response.status_code == 200 for response in figures.values())
    recovery_names = {trace["name"] for trace in figures["recovery_map"].json()["figure"]["data"]}
    assert {"Recovery boundary", "Permitted landing polygon", "Outside range"} <= recovery_names
    sensitivity_names = {trace["name"] for trace in figures["entry_angle_sensitivity"].json()["figure"]["data"]}
    assert "Propagated footprint width" in sensitivity_names
    cases = client.get(f"/api/v2/mission/entry-descent/cases?body_id=reentry_cubesat&expected_run_id={run_id}&limit=1")
    assert cases.status_code == 200, cases.json()
    assert cases.json()["total_count"] == 128


def test_t8_page_rejects_stale_run_and_invalid_stored_dependency(tmp_path: Path) -> None:
    client = _client(tmp_path)
    stale = client.get("/api/v2/mission/entry-descent?body_id=reentry_cubesat&expected_run_id=edr-not-the-active-run")
    assert stale.status_code == 409

    store_path = tmp_path / "platform_result_store.json"
    store = ResultStore.load_json(store_path)
    metadata = store.run_metadata["entry_descent_v2"]
    run_id = metadata["selected_exploratory_run_id"]
    summary = store.require(metadata["runs"][run_id]["summary_record_id"])
    summary.provenance["content_digest"] = "0" * 64
    store.write_json(store_path)
    invalid = client.get("/api/v2/mission/entry-descent?body_id=reentry_cubesat")
    assert invalid.status_code == 500
    assert "invalid Entry & Descent stored evidence" in invalid.json()["detail"]


def test_t8_page_rejects_a_mixed_context_primary_dependency(tmp_path: Path) -> None:
    client = _client(tmp_path)
    store_path = tmp_path / "platform_result_store.json"
    store = ResultStore.load_json(store_path)
    primary = next(
        record
        for record in store.records
        if record.module_id == "mission.entry_descent_v2.atomic_materialization" and "result" in record.values
    )
    primary.provenance["run_context"]["run_id"] = "edr-other-run"
    store.write_json(store_path)

    response = client.get("/api/v2/mission/entry-descent?body_id=reentry_cubesat")

    assert response.status_code == 500
    assert "run context mismatch" in response.json()["detail"]


def test_t8_selection_uses_stable_ids_and_persists_one_complete_blocked_run(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    client = TestClient(create_app(result_store_path=store_path))

    selected = client.post(
        "/api/v2/mission/entry-descent/select?scenario_key=hosted_reentry&body_id=reentry_cubesat"
        "&launch_product_id=falcon9_bandwagon&recovery_package_id=synthetic:koonibba_region_demo_v0"
    )

    assert selected.status_code == 200, selected.json()
    assert selected.json()["materialization"] == "materialized_run"
    assert selected.json()["elapsed_ms"] >= 0.0
    run_id = selected.json()["context"]["run_id"]
    assert selected.json()["run_context"]["kind"] == "exploratory_child"
    assert selected.json()["run_context"]["run_id"] == run_id
    page = client.get(f"/api/v2/mission/entry-descent?body_id=reentry_cubesat&expected_run_id={run_id}")
    assert page.status_code == 200, page.json()
    assert page.json()["insertion_orbit_envelope"]["state"] == "no_solution"
    assert page.json()["propulsion_requirement"]["state"] == "blocked"

    restored = client.post(
        "/api/v2/mission/entry-descent/select?scenario_key=hosted_reentry&body_id=reentry_cubesat"
        "&launch_product_id=falcon9_bandwagon&recovery_package_id=synthetic:koonibba_region_demo_v0"
    )
    assert restored.status_code == 200, restored.json()
    assert restored.json()["context"]["run_id"] == run_id
    assert restored.json()["materialization"] == "restored_cached_run"
    assert restored.json()["summary_digest"] == selected.json()["summary_digest"]
    assert restored.json()["elapsed_ms"] >= 0.0

    alternate = client.post(
        "/api/v2/mission/entry-descent/select?scenario_key=hosted_reentry&body_id=reentry_cubesat"
        "&launch_product_id=falcon9_bandwagon&recovery_package_id=synthetic:azores_region_demo_v0"
    )
    assert alternate.status_code == 200, alternate.json()
    alternate_run_id = alternate.json()["context"]["run_id"]
    assert alternate_run_id != run_id
    assert (
        client.get(f"/api/v2/mission/entry-descent?body_id=reentry_cubesat&expected_run_id={run_id}").status_code == 200
    )
    assert (
        client.get(
            f"/api/v2/mission/entry-descent?body_id=reentry_cubesat&expected_run_id={alternate_run_id}"
        ).status_code
        == 200
    )
    persisted = ResultStore.load_json(store_path)
    assert len([record for record in persisted.records if record.id.startswith("mission.entry_descent_v2.runs.")]) == 12


def test_t8_selection_ignores_legacy_body_scoped_records_and_materialises_run_namespace(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    legacy = ResultStore()
    store_path.write_text(_real_store_payload())
    current = ResultStore.load_json(store_path)
    for record in current.records:
        legacy_record = record.model_copy(deep=True)
        legacy_record.id = legacy_record.id.replace(
            f"mission.entry_descent_v2.runs.{record.provenance['identity']['run_id']}.",
            "mission.entry_descent_v2.",
        )
        legacy_record.provenance.pop("run_context", None)
        legacy.add(legacy_record)
    legacy.write_json(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    selected = client.post(
        "/api/v2/mission/entry-descent/select?scenario_key=hosted_reentry&body_id=reentry_cubesat"
        "&launch_product_id=falcon9_transporter&recovery_package_id=synthetic:koonibba_region_demo_v0"
    )

    assert selected.status_code == 200, selected.json()
    assert selected.json()["materialization"] == "materialized_run"
    assert selected.json()["summary_record_id"].startswith("mission.entry_descent_v2.runs.")


def test_t9_options_project_reviewed_stable_ids_without_materialising_a_run(tmp_path: Path) -> None:
    client = TestClient(create_app(result_store_path=tmp_path / "platform_result_store.json"))

    response = client.get("/api/v2/mission/entry-descent/options")

    assert response.status_code == 200, response.json()
    payload = response.json()
    assert payload["scenarios"] == [{"scenario_key": "hosted_reentry", "body_id": "reentry_cubesat"}]
    assert {item["product_id"] for item in payload["launch_products"]} == {
        "ariane6_leo",
        "falcon9_bandwagon",
        "falcon9_transporter",
        "rocketlab_electron",
    }
    assert {item["package_id"] for item in payload["recovery_packages"]} == {
        "synthetic:azores_region_demo_v0",
        "synthetic:koonibba_region_demo_v0",
    }
    assert payload["default_selection"] == {
        "scenario_key": "hosted_reentry",
        "body_id": "reentry_cubesat",
        "launch_product_id": "falcon9_transporter",
        "recovery_package_id": "synthetic:koonibba_region_demo_v0",
    }
    assert not (tmp_path / "platform_result_store.json").exists()
