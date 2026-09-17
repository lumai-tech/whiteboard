"""P2 integration tests for the controlled Hosted CubeSat screening scenario."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analyses.astrodynamics.oed_burn import screen_finite_burn_orbital_access
from process.platform.api import create_app
from process.platform.api._mission import (
    _build_burn_execution_evidence,
    _build_geographic_entry_evidence,
    _build_orbit_access_evidence,
)
from process.platform.controlled_return import build_controlled_return_decision_evidence
from process.platform.native_outputs import resolve_native_output
from process.platform.registry import AnalysisRegistry
from process.platform.result_store import ResultStore
from process.platform.runner import PlatformRunner
from process.platform.scenario_compiler import compile_legacy_scenarios
from schema.oed import FiniteBurnScreeningRequest


def _runtime_budget_ms() -> int:
    """Allow modest CI headroom without hiding a product-runtime regression."""
    environment_scale = int(os.environ.get("PYTEST_TIMEOUT_SCALE", "1"))
    return 60_000 * min(environment_scale, 2)


def _native_only_runner() -> PlatformRunner:
    return PlatformRunner(registry=AnalysisRegistry([]))


_NATIVE_ONLY_STACK = Path("tests/fixtures/analysis_stacks/native_only.yaml")


def test_p2_controlled_hosted_scenario_emits_only_body_scoped_native_access_evidence(
    tmp_path: Path,
) -> None:
    store = _native_only_runner().run(
        Path("MISSION.yaml"),
        _NATIVE_ONLY_STACK,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "controlled_land_recovery",
        },
    )

    access = store.require("mission.orbit_access.reentry_cubesat")
    opportunities = store.require("mission.deorbit_opportunities.reentry_cubesat")
    finite_burn = store.require("mission.burn_execution.reentry_cubesat")
    insertion_acceptance = store.require("mission.insertion_acceptance.reentry_cubesat")
    entry_interface = store.require("mission.entry_interface.reentry_cubesat")
    geographic_entry = store.require("mission.entry_descent.reentry_cubesat")
    geographic_descent = store.require("safety.landing_containment.reentry_cubesat")

    assert access.status.value == "warning"
    assert access.values["body_id"] == "reentry_cubesat"
    assert access.values["mode"] == "architecture_envelope_screening"
    assert access.values["reachable_opportunity_count"] == 0
    assert store.run_metadata["execution_profile"]["total_ms"] <= _runtime_budget_ms()
    assert opportunities.values["attempted_candidate_count"] == (
        opportunities.values["reachable_opportunity_count"] + opportunities.values["rejected_opportunity_count"]
    )
    assert opportunities.values["rejected_opportunity_count"] == opportunities.values["attempted_candidate_count"]
    assert finite_burn.values["model_version"] == "oed-p3-finite-burn-v2"
    assert len(finite_burn.values["opportunities"]) == 10_440
    assert finite_burn.values["physical_allocation"]["commanded_delta_v_m_s"] == 120.0
    assert finite_burn.values["programme_contingency"]["delta_v_m_s"] == 12.0
    assert finite_burn.provenance["supersedes_result_ids"] == ["mission.orbit_access.reentry_cubesat"]
    assert [case["case_id"] for case in finite_burn.values["execution_cases"]] == [
        "nominal",
        "low_performance_alignment_delay",
        "minimum_impulse_floor",
    ]
    delayed = next(
        item
        for item in finite_burn.values["opportunities"]
        if item["execution_case_id"] == "low_performance_alignment_delay"
    )
    assert delayed["ignition_epoch_utc"] > delayed["burn_epoch_utc"]
    assert finite_burn.values["reachable_opportunity_count"] + finite_burn.values["rejected_opportunity_count"] == len(
        finite_burn.values["opportunities"]
    )
    assert finite_burn.values["reachable_opportunity_count"] == 55
    assert finite_burn.values["eligible_opportunity_count"] == 6_960
    assert finite_burn.values["corridor_eligible_opportunity_count"] == 3_480
    assert insertion_acceptance.dependencies == ["mission.burn_execution.reentry_cubesat"]
    assert insertion_acceptance.values["launch_envelope"]["vehicle_tag"] == "falcon9_transporter"
    assert insertion_acceptance.values["launch_envelope"]["catalogue_source"] == (
        "data/catalogue/launch/falcon9_transporter.yaml"
    )
    assert len(insertion_acceptance.values["cells"]) == 9
    assert all(
        cell["attempted_opportunity_count"]
        == cell["reachable_opportunity_count"] + cell["rejected_opportunity_count"]
        for cell in insertion_acceptance.values["cells"]
    )
    fine_request = FiniteBurnScreeningRequest.model_validate(finite_burn.values["screening_input"])
    refined_request = fine_request.model_copy(
        update={"injection_envelope": fine_request.injection_envelope.model_copy(update={"candidate_spacing_s": 300.0})}
    )
    refined = screen_finite_burn_orbital_access(refined_request)
    fine_reachable_cases = {
        (str(item["injection_case_id"]), str(item["execution_case_id"]), float(item["delta_v_error_m_s"]))
        for item in finite_burn.values["opportunities"]
        if item["status"] == "reachable"
    }
    refined_reachable_cases = {
        (item.injection_case_id, item.execution_case_id, item.delta_v_error_m_s)
        for item in refined.opportunities
        if item.status == "reachable"
    }
    assert refined.reachable_opportunity_count > 0
    # Raw epoch counts scale with the sample interval.  The positive decision is
    # robust only when every declared-grid reachable case remains reachable on
    # a half-spacing refinement; refinement may legitimately reveal more cases.
    assert fine_reachable_cases
    assert fine_reachable_cases <= refined_reachable_cases
    assert entry_interface.values["accepted_eip_count"] == 55
    assert entry_interface.values["reference_frame"] == "WGS84_EARTH_FIXED"
    assert entry_interface.dependencies == ["mission.burn_execution.reentry_cubesat"]
    assert geographic_entry.values["attempted_sample_count"] == 55
    assert geographic_entry.values["model_version"] == "oed-p4-geographic-entry-v2"
    assert geographic_entry.values["reference_frame"] == "WGS84_EARTH_FIXED"
    assert (
        sum(
            geographic_entry.values[key]
            for key in (
                "surface_intercept_count",
                "skip_out_count",
                "duration_limit_exceeded_count",
                "stability_rejection_count",
                "solver_failure_count",
            )
        )
        == geographic_entry.values["attempted_sample_count"]
    )
    comparison = geographic_entry.values["eip_corridor_intercept_comparison"]
    assert comparison["surface_intercept_count"] == 55
    assert comparison["surface_intercept_inside_eip_corridor_count"] == 0
    assert comparison["surface_intercept_downrange_min_m"] == pytest.approx(2_050_000.0, abs=5_000.0)
    assert comparison["surface_intercept_downrange_max_m"] == pytest.approx(2_934_000.0, abs=5_000.0)
    assert all(sample["outcome"] for sample in geographic_entry.values["samples"])
    assert all(sample["eip_reference_frame"] == "J2000" for sample in geographic_entry.values["samples"])
    assert geographic_descent.dependencies == ["mission.entry_descent.reentry_cubesat"]
    assert geographic_descent.values["model_version"] == "oed-p5-parachute-descent-v1"
    assert geographic_descent.values["attempted_sample_count"] == 55
    assert geographic_descent.values["recovery_area"]["status"] == "open"
    assert geographic_descent.values["recovery_linked_eip_envelope"]["status"] == "blocked_recovery_geometry_open"
    assert geographic_entry.provenance["entry_interface_record_id"] == entry_interface.id
    assert "integrate_3dof parity" in geographic_entry.provenance["longitudinal_comparison"]
    assert not store.has("mission.recovery_targeting")
    assert not store.has("mission.deorbit_disposal")
    assert store.run_metadata["scenario_graph_execution"]["status"] == "complete"
    definition = next(
        scenario.resolved.definition
        for scenario in compile_legacy_scenarios()
        if scenario.resolved.definition.key.slug == "hosted_reentry"
        and scenario.resolved.definition.key.configuration == "controlled_land_recovery"
    )
    assert {
        output_id: tuple(record.id for record in resolved.records)
        for output_id in (
            "mission.orbit_access",
            "mission.burn_execution",
            "mission.entry_interface",
            "mission.entry_descent",
            "safety.landing_containment",
            "mission.coupled_dispersion",
        )
        for resolved in (
            resolve_native_output(
                definition,
                store,
                output_id,
                expected_body_id="reentry_cubesat",
            ),
        )
    } == {
        "mission.orbit_access": ("mission.orbit_access.reentry_cubesat",),
        "mission.burn_execution": ("mission.burn_execution.reentry_cubesat",),
        "mission.entry_interface": ("mission.entry_interface.reentry_cubesat",),
        "mission.entry_descent": ("mission.entry_descent.reentry_cubesat",),
        "safety.landing_containment": ("safety.landing_containment.reentry_cubesat",),
        "mission.coupled_dispersion": ("mission.coupled_dispersion.reentry_cubesat",),
    }
    decision_evidence = build_controlled_return_decision_evidence(definition, store)
    assert decision_evidence.body_id == "reentry_cubesat"
    assert decision_evidence.populations.entry_descent_lineage_count == 55
    assert decision_evidence.populations.coupled_parent_lineage_count == 55
    assert decision_evidence.populations.coupled_sample_count == 128
    assert decision_evidence.recovery.area_id == "open:koonibba_region_australia"
    assert decision_evidence.recovery.geometry_status == "open"
    assert decision_evidence.recovery.containment_status == "blocked_recovery_geometry_open"
    assert len(decision_evidence.group_digest) == 64

    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)
    client = TestClient(create_app(result_store_path=store_path))
    response = client.get("/api/v2/mission/closure-evidence")
    assert response.status_code == 200
    closure = response.json()
    assert closure["evidence_authority"] == "native"
    assert closure["verdict"] == "HOLD"
    assert closure["critical_blocker"] == "Recovery geometry"
    assert closure["controlled_return"]["group_digest"] == decision_evidence.group_digest
    assert closure["controlled_return"]["populations"] == {
        "entry_descent_lineage_count": 55,
        "coupled_parent_lineage_count": 55,
        "coupled_sample_count": 128,
    }
    closure_evidence = " ".join(row["evidence"] for row in closure["driver_rows"])
    assert "mission.deorbit_disposal" not in closure_evidence
    assert "mission.orbital_lifetime" not in closure_evidence
    assert "safety.reentry_dispersion" not in closure_evidence

    safety_response = client.get("/api/v2/safety/reentry-evidence")
    assert safety_response.status_code == 200
    safety = safety_response.json()
    assert safety["evidence_authority"] == "native"
    assert safety["verdict"] == "HOLD"
    assert safety["controlled_return"]["group_digest"] == decision_evidence.group_digest
    assert safety["dispersion_result_id"] == "mission.coupled_dispersion.reentry_cubesat"
    assert safety["sample_count"] == 128
    assert safety["ellipse_major_axis_m"] is None
    assert safety["ellipse_minor_axis_m"] is None
    assert safety["ellipse_area_km2"] is None
    assert safety["population_zones"] == []
    assert not {
        "mission.deorbit_disposal",
        "mission.entry_corridor",
        "safety.reentry_dispersion",
        "mission.recovery_targeting",
    } & set(safety["eip_source_result_ids"])
    assert {row["key"]: row["status"] for row in safety["decision_drivers"]}[
        "recovery_geometry"
    ] == "blocked"

    safety_plot_response = client.get("/api/v2/plots/safety/reentry-dispersion")
    assert safety_plot_response.status_code == 200
    safety_plot = safety_plot_response.json()
    assert safety_plot["plot_id"] == "mission.coupled_dispersion"
    assert any("not an authorised landing ellipse" in note for note in safety_plot["notes"])
    assert not any(
        trace.get("name") in {"Recovery Zone", "Permitted recovery area"}
        for trace in safety_plot["figure"]["data"]
    )

    gate_response = client.get("/api/v2/closure")
    assert gate_response.status_code == 200
    gate = gate_response.json()
    assert gate["controlled_return"]["run_context"]["run_id"] == (
        decision_evidence.run_context.run_id
    )
    assert gate["controlled_return"]["body_id"] == decision_evidence.body_id
    assert gate["controlled_return"]["group_digest"] == decision_evidence.group_digest
    assert gate["controlled_return"]["populations"] == {
        "entry_descent_lineage_count": 55,
        "coupled_parent_lineage_count": 55,
        "coupled_sample_count": 128,
    }
    assert gate["gate_conclusion"]["controlled_return_status"] == "blocked"
    assert (
        gate["gate_conclusion"]["controlled_return_result_id"]
        == "safety.landing_containment.reentry_cubesat"
    )
    assert "safety.landing_containment.reentry_cubesat" in gate["blockers"]

    incomplete_store = ResultStore(
        run_metadata=dict(store.run_metadata),
        stack_metadata=dict(store.stack_metadata),
    )
    for record in store.records:
        if record.id != "mission.coupled_dispersion.reentry_cubesat":
            incomplete_store.add(record)
    incomplete_store.write_json(store_path)
    incomplete_response = client.get("/api/v2/mission/closure-evidence")
    assert incomplete_response.status_code == 500
    assert "missing bound evidence" in incomplete_response.json()["detail"]
    incomplete_safety_response = client.get("/api/v2/safety/reentry-evidence")
    assert incomplete_safety_response.status_code == 500
    assert "missing bound evidence" in incomplete_safety_response.json()["detail"]
    incomplete_gate_response = client.get("/api/v2/closure")
    assert incomplete_gate_response.status_code == 500
    assert "missing bound evidence" in incomplete_gate_response.json()["detail"]


def test_p2_controlled_hosted_scenario_keeps_service_module_and_cubesat_dispositions_separate() -> None:
    store = _native_only_runner().run(
        Path("MISSION.yaml"),
        _NATIVE_ONLY_STACK,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "controlled_land_recovery",
        },
    )

    service = store.require("mission.terminal_disposition.service_module.p_service_disposal")
    cubesat = store.require("mission.terminal_disposition.reentry_cubesat.p_cubesat_recovery")

    assert service.values["disposition_kind"] == "passive_decay"
    assert "recovery_zone_ref" not in service.values
    assert cubesat.values["disposition_kind"] == "controlled_recovery"
    assert cubesat.values["recovery_zone_ref"] == "open:koonibba_region_australia"


def test_p2_orbit_access_api_preserves_body_mode_and_rejection_evidence(tmp_path: Path) -> None:
    store = _native_only_runner().run(
        Path("MISSION.yaml"),
        _NATIVE_ONLY_STACK,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "controlled_land_recovery",
        },
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    client = TestClient(create_app(result_store_path=store_path))
    response = client.get("/api/v2/mission/orbit-access")

    assert response.status_code == 200
    payload = response.json()
    assert payload["body_id"] == "reentry_cubesat"
    assert payload["mode"] == "architecture_envelope_screening"
    assert payload["attempted_candidate_count"] == len(payload["opportunities"])
    assert payload["input_sha256"]

    plot_response = client.get("/api/v2/plots/mission/orbit-access")
    assert plot_response.status_code == 200
    plot = plot_response.json()
    assert plot["plot_id"] == "mission.orbit_access"
    assert plot["mode"] == "architecture_envelope_screening"
    assert len(plot["figure"]["data"]) >= 1

    burn_response = client.get("/api/v2/mission/burn-execution")
    assert burn_response.status_code == 200
    burn = burn_response.json()
    assert burn["body_id"] == "reentry_cubesat"
    assert burn["model_version"] == "oed-p3-finite-burn-v2"
    # The projection no longer forwards the full population: 10,440 opportunities
    # made this endpoint 7.4 MB and mounted 10,440 DOM rows. Exhaustive accounting
    # now lives in the counts and the cross-tab, which must still reconcile.
    assert burn["attempted_candidate_count"] == sum(row["count"] for row in burn["opportunity_summary"])
    assert len(burn["opportunity_summary"]) < burn["attempted_candidate_count"]
    assert len(burn["reachable_opportunities"]) == burn["reachable_opportunity_count"]
    assert all(item["status"] == "reachable" for item in burn["reachable_opportunities"])
    assert burn["commanded_delta_v_m_s"] == 120.0
    assert burn["programme_contingency_delta_v_m_s"] == 12.0
    assert burn["delta_v_error_cases_m_s"] == [-5.0, 0.0, 5.0]
    assert burn["burn_duration_fraction_cases"] == [0.8, 1.0]
    assert [case["case_id"] for case in burn["execution_cases"]] == [
        "nominal",
        "low_performance_alignment_delay",
        "minimum_impulse_floor",
    ]
    assert all(opportunity["ignition_epoch_utc"] for opportunity in burn["reachable_opportunities"])
    assert all(
        opportunity["eip_latitude_deg"] is not None and opportunity["eip_longitude_deg"] is not None
        for opportunity in burn["reachable_opportunities"]
    )
    entry_payload = client.get("/api/v2/mission/geographic-entry").json()
    # Traces are rendered server-side from the record; projecting them made this
    # endpoint 2.6 MB for 55 samples with no consumer reading them.
    assert all("trace" not in sample for sample in entry_payload["samples"])

    burn_plot_response = client.get("/api/v2/plots/mission/finite-burn-access")
    assert burn_plot_response.status_code == 200
    assert burn_plot_response.json()["plot_id"] == "mission.finite_burn_access"

    acceptance_response = client.get("/api/v2/mission/insertion-acceptance")
    assert acceptance_response.status_code == 200
    acceptance = acceptance_response.json()
    assert acceptance["launch_envelope"]["vehicle_tag"] == "falcon9_transporter"
    assert acceptance["recovery_site_id"] == "open:koonibba_region_australia"
    assert len(acceptance["cells"]) == 9
    assert acceptance["reachable_cell_count"] == sum(
        cell["status"] == "reachable" for cell in acceptance["cells"]
    )
    assert all(cell["injection_case_id"] for cell in acceptance["cells"])

    acceptance_plot_response = client.get("/api/v2/plots/mission/insertion-acceptance")
    assert acceptance_plot_response.status_code == 200
    acceptance_plot = acceptance_plot_response.json()
    assert acceptance_plot["plot_id"] == "mission.insertion_acceptance"
    assert len(acceptance_plot["figure"]["data"]) == 1
    assert any("NOT DERIVED" in note for note in acceptance_plot["notes"])

    entry_response = client.get("/api/v2/mission/geographic-entry")
    assert entry_response.status_code == 200
    entry = entry_response.json()
    assert entry["result_id"] == "mission.entry_descent.reentry_cubesat"
    assert entry["entry_interface_result_id"] == "mission.entry_interface.reentry_cubesat"
    assert entry["model_version"] == "oed-p4-geographic-entry-v2"
    assert entry["reference_frame"] == "WGS84_EARTH_FIXED"
    assert entry["attempted_sample_count"] == len(entry["samples"]) == 55
    assert entry["atmosphere_model"] == "exponential"
    assert entry["frame_transform"]
    assert entry["longitudinal_comparison"]
    assert entry["duration_limit_exceeded_count"] == 0
    assert entry["eip_corridor_intercept_comparison"]["surface_intercept_inside_eip_corridor_count"] == 0
    assert all(sample["outcome"] for sample in entry["samples"])

    descent_response = client.get("/api/v2/mission/geographic-descent")
    assert descent_response.status_code == 200
    descent = descent_response.json()
    assert descent["result_id"] == "safety.landing_containment.reentry_cubesat"
    assert descent["entry_descent_result_id"] == "mission.entry_descent.reentry_cubesat"
    assert descent["recovery_area_status"] == "open"
    assert descent["recovery_linked_eip_envelope_status"] == "blocked_recovery_geometry_open"
    assert descent["attempted_sample_count"] == len(descent["samples"]) == 55
    # Caveats are derived server-side so no client authors an engineering claim.
    # Rule-level firing and silence are covered in test_oed_evidence_caveats.py;
    # this asserts the served projection carries them with a named basis.
    # U4 track characterisation. Downrange is the kernel's own per-sample
    # `downrange_m`, projected not recomputed, so it must agree exactly with the
    # P4 comparison the same records already publish.
    assert descent["downrange_min_m"] == pytest.approx(
        entry["eip_corridor_intercept_comparison"]["surface_intercept_downrange_min_m"]
    )
    assert descent["downrange_max_m"] == pytest.approx(
        entry["eip_corridor_intercept_comparison"]["surface_intercept_downrange_max_m"]
    )
    assert descent["track_bearing_median_deg"] == pytest.approx(347.8, abs=0.2)
    assert 0.0 <= descent["track_bearing_median_deg"] < 360.0
    # The recovery closure funnel is derived in the server projection, not by
    # subtracting values in the browser.  It retains each stage's denominator.
    assert descent["funnel"] == {
        "attempted_candidate_count": 10_440,
        "reachable_opportunity_count": 55,
        "corridor_attrition_count": 10_385,
        "surface_intercept_count": 55,
        "surface_attrition_count": 0,
        "touchdown_count": 55,
        "touchdown_attrition_count": 0,
        "touchdown_inside_permitted_area_count": None,
        "containment_attrition_count": None,
    }
    descent_caveats = descent["caveats"]
    assert [caveat["severity"] for caveat in descent_caveats] == ["caution", "info", "info"]
    assert all(caveat["basis_fields"] for caveat in descent_caveats)
    assert any("open:koonibba_region_australia" in caveat["statement"] for caveat in descent_caveats)
    assert any("all 55 lineages" in caveat["statement"] for caveat in descent_caveats)

    coupled_response = client.get("/api/v2/mission/coupled-dispersion")
    assert coupled_response.status_code == 200
    coupled = coupled_response.json()
    assert coupled["result_id"] == "mission.coupled_dispersion.reentry_cubesat"
    assert coupled["attempted_sample_count"] == len(coupled["samples"]) == 128
    assert coupled["parent_population_count"] == 55
    assert coupled["opportunity_count"] == coupled["attempted_sample_count"]
    assert coupled["opportunity_estimator_basis"] == "conditional_on_reachable_parent"
    assert sum(coupled["terminal_outcome_counts"].values()) == coupled["attempted_sample_count"]
    assert coupled["containment_status"] == "blocked_recovery_geometry_open"
    assert coupled["containment_interval"] is None
    assert coupled["opportunity_interval"]["denominator"] == coupled["attempted_sample_count"]
    assert sum(item["variance_fraction"] for item in coupled["error_budget"]) == pytest.approx(1.0)
    assert {item["group"] for item in coupled["error_budget"]} >= {
        "Parent/opportunity selection",
        "Residual and interactions",
    }
    assert coupled["detailed_sample_sha256"]
    coupled_caveats = coupled["caveats"]
    assert len(coupled_caveats) == 5
    assert all(caveat["severity"] == "caution" for caveat in coupled_caveats)
    assert all(caveat["basis_fields"] for caveat in coupled_caveats)
    # The declared-input share is computed from the record, not written into the
    # statement: it must equal the budget rows that carry a standard deviation.
    declared_share = sum(
        item["variance_fraction"] for item in coupled["error_budget"] if item["standard_deviation"] is not None
    )
    assert declared_share < 0.5
    assert any(f"{declared_share * 100:.1f}%" in caveat["statement"] for caveat in coupled_caveats)
    # The conditional denominator and the ceiling are separate caveats: the first
    # stays material below the ceiling, the second does not apply there.
    assert any("128/128 is conditional" in caveat["statement"] for caveat in coupled_caveats)
    assert any("All 128 draws completed the chain" in caveat["statement"] for caveat in coupled_caveats)

    entry_plot_response = client.get("/api/v2/plots/mission/geographic-entry")
    assert entry_plot_response.status_code == 200
    entry_plot = entry_plot_response.json()
    assert entry_plot["plot_id"] == "mission.geographic_entry"
    assert len(entry_plot["figure"]["data"]) == 2

    descent_plot_response = client.get("/api/v2/plots/mission/geographic-descent")
    assert descent_plot_response.status_code == 200
    descent_plot = descent_plot_response.json()
    assert descent_plot["plot_id"] == "mission.geographic_descent"
    assert descent_plot["mode"] == "architecture_envelope_screening"
    # Recovery geometry is OPEN on this scenario, so the touchdown cloud is the
    # only trace: no polygon, no target, no surrogate boundary.
    assert len(descent_plot["figure"]["data"]) == 1
    assert descent_plot["figure"]["data"][0]["type"] == "scattergeo"
    assert len(descent_plot["figure"]["data"][0]["lat"]) == 55
    # The absence is stated on the figure, not left to be inferred.
    annotations = descent_plot["figure"]["layout"].get("annotations", [])
    assert any("declared OPEN" in annotation["text"] for annotation in annotations)
    assert any("No permitted polygon" in annotation["text"] for annotation in annotations)
    assert descent_plot["figure"]["layout"]["paper_bgcolor"] == "#FFFFFF"
    assert descent_plot["figure"]["layout"]["plot_bgcolor"] == "#FFFFFF"
    assert descent_plot["figure"]["layout"]["font"]["family"] == "Inter, sans-serif"
    assert any("source-controlled recovery package" in note for note in descent_plot["notes"])

    dispersion_plot_response = client.get("/api/v2/plots/mission/coupled-dispersion")
    assert dispersion_plot_response.status_code == 200
    dispersion_plot = dispersion_plot_response.json()
    assert dispersion_plot["plot_id"] == "mission.coupled_dispersion"
    assert dispersion_plot["mode"] == "architecture_envelope_screening"
    # Offsets, the 1σ ellipse about the sample mean, that mean, and the parent
    # nominal at the origin.
    assert len(dispersion_plot["figure"]["data"]) == 4
    traces = {trace["name"]: trace for trace in dispersion_plot["figure"]["data"]}
    offsets_trace = next(trace for name, trace in traces.items() if name.startswith("Footprint"))
    assert len(offsets_trace["x"]) == len(offsets_trace["y"]) == 128
    ellipse_trace = next(trace for name, trace in traces.items() if "ellipse" in name)
    assert traces["Parent nominal"]["x"] == [0.0] and traces["Parent nominal"]["y"] == [0.0]
    # The covariance is taken about the sample mean, so the contour must sit
    # there and not on the parent nominal. Midpoint of extremes is the exact
    # centre; a plain average is biased by the polyline's duplicated vertex.
    ellipse_centre_north = (min(ellipse_trace["y"]) + max(ellipse_trace["y"])) / 2
    ellipse_centre_east = (min(ellipse_trace["x"]) + max(ellipse_trace["x"])) / 2
    assert ellipse_centre_north == pytest.approx(traces["Sample mean"]["y"][0], abs=1e-9)
    assert ellipse_centre_east == pytest.approx(traces["Sample mean"]["x"][0], abs=1e-9)
    # On this scenario the population is biased ~0.92 km south of the nominal,
    # which is exactly the displacement that centring on the origin concealed.
    assert ellipse_centre_north == pytest.approx(-0.92, abs=0.02)
    assert any("of the parent nominal" in note for note in dispersion_plot["notes"])
    # Offsets are projected in km, so the spread must be metre-scale/1000.
    assert max(abs(value) for value in offsets_trace["y"]) < 100.0
    layout = dispersion_plot["figure"]["layout"]
    assert layout["paper_bgcolor"] == "#FFFFFF"
    assert layout["plot_bgcolor"] == "#FFFFFF"
    assert layout["xaxis"]["gridcolor"] == "#E5E7EB"
    assert layout["yaxis"]["gridcolor"] == "#E5E7EB"
    # Equal axis scaling: an ellipse read off unequal axes misstates its shape.
    assert layout["yaxis"]["scaleanchor"] == "x"
    assert layout["yaxis"]["scaleratio"] == 1.0


def test_q1_acceptance_grid_uses_selected_bandwagon_product_limits() -> None:
    store = _native_only_runner().run(
        Path("MISSION.yaml"),
        _NATIVE_ONLY_STACK,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "controlled_recovery_azores_synthetic",
            "selected_launch_vehicle": "Falcon 9 Bandwagon",
        },
    )

    acceptance = store.require("mission.insertion_acceptance.reentry_cubesat")
    envelope = acceptance.values["launch_envelope"]
    assert envelope["vehicle_tag"] == "falcon9_bandwagon"
    assert envelope["catalogue_source"] == "data/catalogue/launch/falcon9_bandwagon.yaml"
    assert {
        cell["inclination_deg"] for cell in acceptance.values["cells"]
    } == {45.0}
    assert {cell["altitude_km"] for cell in acceptance.values["cells"]} == {450.0, 500.0, 550.0}
    assert acceptance.values["reachable_cell_count"] == 3
    assert not acceptance.values["whole_envelope_disqualified"]
    targeting = store.require("mission.state_vector_targeting.reentry_cubesat")
    allocation = store.require("mission.control_allocation.reentry_cubesat")
    assert targeting.module_id == "mission.oed_state_vector_targeting.f1"
    assert targeting.status.value == "warning"
    assert targeting.provenance["state_source_kind"] == "synthetic_test"
    assert targeting.dependencies == ["mission.burn_execution.reentry_cubesat"]
    assert targeting.values["model_version"] == "oed-f1r-landing-targeting-v1"
    assert targeting.values["selected_candidate"]["target_miss_m"] > 0.0
    assert targeting.values["selected_candidate"]["touchdown_target_miss_m"] == pytest.approx(
        988_591.079, abs=1.0
    )
    assert allocation.module_id == "mission.oed_control_allocation.f1r"
    assert allocation.provenance["state_source_kind"] == "synthetic_test"
    assert allocation.values["status"] == "screened_envelope_violated"
    assert [term["term"] for term in allocation.values["terms"]] == [
        "nominal",
        "insertion",
        "execution",
        "state",
        "reserve",
    ]
    verifier = allocation.values["verifier"]
    nominal = next(case for case in verifier["cases"] if case["case_id"] == "nominal")
    assert nominal["touchdown_target_miss_m"] == pytest.approx(988_591.079, abs=1.0)
    assert verifier["attempted_case_count"] == 6
    assert verifier["outside_permitted_area_count"] > 0
    assert verifier["touchdown_target_miss_min_m"] is not None


def test_p2_orbit_access_projection_rejects_a_shrunk_or_malformed_population() -> None:
    store = _native_only_runner().run(
        Path("MISSION.yaml"),
        _NATIVE_ONLY_STACK,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "controlled_land_recovery",
        },
    )
    access = store.require("mission.orbit_access.reentry_cubesat")
    shrunk_values = dict(access.values)
    shrunk_values["opportunities"] = list(access.values["opportunities"])[1:]

    with pytest.raises(ValueError, match="population does not match"):
        _build_orbit_access_evidence(access.model_copy(update={"values": shrunk_values}))

    finite_burn = store.require("mission.burn_execution.reentry_cubesat")
    malformed_values = dict(finite_burn.values)
    malformed_opportunity = dict(malformed_values["opportunities"][0])
    malformed_opportunity["execution_case_id"] = "undeclared"
    malformed_values["opportunities"] = [malformed_opportunity, *malformed_values["opportunities"][1:]]

    with pytest.raises(ValueError, match="undeclared execution case"):
        _build_burn_execution_evidence(finite_burn.model_copy(update={"values": malformed_values}))

    geographic_entry = store.require("mission.entry_descent.reentry_cubesat")
    entry_interface = store.require("mission.entry_interface.reentry_cubesat")
    malformed_entry_values = dict(geographic_entry.values)
    malformed_entry_values["samples"] = list(geographic_entry.values["samples"])[1:]
    with pytest.raises(ValueError, match="invalid geographic-entry evidence"):
        _build_geographic_entry_evidence(
            geographic_entry.model_copy(update={"values": malformed_entry_values}),
            entry_interface,
        )

    malformed_interface_values = dict(entry_interface.values)
    malformed_interface_values["eip_states"] = list(entry_interface.values["eip_states"])[1:]
    with pytest.raises(ValueError, match="lineage does not match"):
        _build_geographic_entry_evidence(
            geographic_entry,
            entry_interface.model_copy(update={"values": malformed_interface_values}),
        )
