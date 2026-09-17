"""Focused coverage for the synthetic F1 state-vector targeter."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from analyses.astrodynamics.oed_targeting import (
    LandingEvaluation,
    control_allocation_verification_inputs,
    prepare_control_allocation,
    select_landing_targeted_candidate,
    target_state_vector,
)
from process.platform.api import create_app
from process.platform.hosted_controlled_recovery import _control_allocation_landing_verifier
from process.platform.result_store import ResultStore
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.oed import (
    ControlAllocationLandingVerifier,
    ControlAllocationRequest,
    ControlAllocationResult,
    ControlAllocationVerifierCase,
    EntryVehicleModel,
    EnvironmentModel,
    FiniteBurnScreeningRequest,
    GeographicEntryCase,
    GeographicEntryRequest,
    StateVectorTargetingRequest,
    StateVectorTargetingResult,
    StateVectorTargetingCandidate,
    GeographicVertex,
)
from schema.scenario_model import BodyPhase


def _synthetic_f1_inputs() -> tuple[StateVectorTargetingRequest, FiniteBurnScreeningRequest]:
    scenario = yaml.safe_load(
        Path("data/scenarios/hosted_reentry.controlled_recovery_azores_synthetic.yaml").read_text()
    )
    phase = next(item for item in scenario["phases"] if item["id"] == "p_service_deorbit")
    return (
        StateVectorTargetingRequest.model_validate(phase["state"]["state_vector_targeting"]),
        FiniteBurnScreeningRequest.model_validate(phase["state"]["finite_burn_screening"]),
    )


def _synthetic_f1r_request() -> tuple[ControlAllocationRequest, FiniteBurnScreeningRequest]:
    scenario = yaml.safe_load(
        Path("data/scenarios/hosted_reentry.controlled_recovery_azores_synthetic.yaml").read_text()
    )
    phase = next(item for item in scenario["phases"] if item["id"] == "p_service_deorbit")
    targeting_request = StateVectorTargetingRequest.model_validate(phase["state"]["state_vector_targeting"])
    return (
        ControlAllocationRequest.model_validate(
            {"targeting_request": targeting_request.model_dump(mode="json"), **phase["state"]["control_allocation"]}
        ),
        FiniteBurnScreeningRequest.model_validate(phase["state"]["finite_burn_screening"]),
    )


def _synthetic_f1r_phase() -> BodyPhase:
    scenario = yaml.safe_load(
        Path("data/scenarios/hosted_reentry.controlled_recovery_azores_synthetic.yaml").read_text()
    )
    raw_phase = next(item for item in scenario["phases"] if item["id"] == "p_service_deorbit")
    return BodyPhase.model_validate(raw_phase)


@pytest.fixture(scope="module")
def synthetic_f1_result() -> StateVectorTargetingResult:
    request, finite_burn = _synthetic_f1_inputs()
    return target_state_vector(request=request, burn_execution=finite_burn.burn_execution)


def test_synthetic_f1_targeter_selects_and_characterises_a_bounded_eip_candidate(
    synthetic_f1_result: StateVectorTargetingResult,
) -> None:
    result = synthetic_f1_result

    assert result.fidelity_rung == "F1"
    assert result.state_source.kind == "synthetic_test"
    assert result.attempted_candidate_count == 3_334
    assert result.feasible_candidate_count == 3_016
    assert result.selected_candidate is not None
    assert result.selected_candidate.search_stage == "refined"
    assert result.selected_candidate.commanded_delta_v_m_s == 100.0
    assert result.selected_candidate.in_plane_pointing_offset_deg == 15.0
    # This is a targeter-contract demonstration, not a recovery result.  It
    # should nevertheless improve the earlier F0 bounded miss of 778.849 km.
    assert result.selected_candidate.target_miss_m == pytest.approx(652_333.582, abs=1.0)
    assert len(result.sensitivities) == 6
    assert {item.component for item in result.sensitivities} == {"x", "y", "z", "vx", "vy", "vz"}
    assert any("synthetic_test" in limitation for limitation in result.limitations)


def test_landing_selector_is_invariant_to_the_eip_only_ranking() -> None:
    request, finite_burn = _synthetic_f1_inputs()

    def evaluate_landing(candidate: StateVectorTargetingCandidate) -> LandingEvaluation:
        offset_s = (candidate.burn_epoch_utc - request.initial_state.epoch_utc).total_seconds()
        # Deliberately unrelated to the EIP aim point: this synthetic objective
        # has a unique landing optimum at 120 m/s, zero pointing, 3,600 s.
        miss = (
            10_000.0
            + abs(candidate.commanded_delta_v_m_s - 120.0) * 100.0
            + abs(candidate.in_plane_pointing_offset_deg) * 100.0
            + abs(offset_s - 3_600.0)
        )
        return LandingEvaluation(1.0, 2.0, miss, False, False)

    def select(target_longitude_deg: float):
        return select_landing_targeted_candidate(
            request=request.model_copy(
                update={"target_eip": GeographicVertex(latitude_deg=-70.0, longitude_deg=target_longitude_deg)}
            ),
            burn_execution=finite_burn.burn_execution,
            coarse_epoch_spacing_s=1_800.0,
            is_p3_admissible=lambda _: True,
            evaluate_landing=evaluate_landing,
        )

    near_eip = select(-20.0)
    remote_eip = select(120.0)
    assert near_eip.selected_candidate is not None
    assert remote_eip.selected_candidate is not None
    assert near_eip.selected_candidate.burn_epoch_utc == remote_eip.selected_candidate.burn_epoch_utc
    assert near_eip.selected_candidate.commanded_delta_v_m_s == remote_eip.selected_candidate.commanded_delta_v_m_s
    assert near_eip.selected_candidate.in_plane_pointing_offset_deg == remote_eip.selected_candidate.in_plane_pointing_offset_deg
    assert near_eip.selected_candidate.touchdown_target_miss_m == 10_000.0
    assert remote_eip.selected_candidate.touchdown_target_miss_m == 10_000.0


def test_synthetic_f1_api_projects_stored_selection_without_retargeting(
    synthetic_f1_result: StateVectorTargetingResult,
    tmp_path: Path,
) -> None:
    store = ResultStore()
    store.add(
        AnalysisResultRecord(
            id="mission.state_vector_targeting.reentry_cubesat",
            module_id="mission.oed_state_vector_targeting.f1",
            status=AnalysisStatus.warning,
            values=synthetic_f1_result.model_dump(mode="json"),
            warnings=["Synthetic test input only."],
            provenance={"input_sha256": "a" * 64},
        )
    )
    store_path = tmp_path / "synthetic-f1-store.json"
    store.write_json(store_path)

    response = TestClient(create_app(result_store_path=store_path)).get(
        "/api/v2/mission/state-vector-targeting?body_id=reentry_cubesat"
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["fidelity_rung"] == "F1"
    assert payload["state_source_kind"] == "synthetic_test"
    assert payload["selected_candidate"]["target_miss_m"] == pytest.approx(652_333.6650292332)
    assert payload["attempted_candidate_count"] == 3_334
    assert len(payload["sensitivities"]) == 6

    absent_path = tmp_path / "no-f1-store.json"
    ResultStore().write_json(absent_path)
    absent = TestClient(create_app(result_store_path=absent_path)).get(
        "/api/v2/mission/state-vector-targeting"
    )
    assert absent.status_code == 404
    assert absent.json()["detail"] == "F1 state-vector-targeting evidence is not available"


def test_f1_rejects_a_source_validity_window_that_ends_before_the_search() -> None:
    request, _ = _synthetic_f1_inputs()
    raw = request.model_dump(mode="json")
    raw["state_source"]["valid_until_utc"] = "2030-01-01T12:00:00Z"

    with pytest.raises(ValueError, match="validity must cover"):
        StateVectorTargetingRequest.model_validate(raw)


def test_f1_rejects_partial_landing_control_refinement_declaration() -> None:
    request, _ = _synthetic_f1_inputs()
    raw = request.model_dump(mode="json")
    raw["controls"]["landing_refinement_delta_v_spacing_m_s"] = 5.0

    with pytest.raises(ValueError, match="requires both delta-v and pointing"):
        StateVectorTargetingRequest.model_validate(raw)


def test_f1r_derives_an_ordered_five_term_ledger_and_preserves_covariance_cross_terms(
    synthetic_f1_result: StateVectorTargetingResult,
) -> None:
    request, finite_burn = _synthetic_f1r_request()
    prepared = prepare_control_allocation(
        request=request,
        burn_execution=finite_burn.burn_execution,
        targeting_result=synthetic_f1_result,
    )

    assert prepared is not None
    assert [term.term for term in prepared.terms] == ["nominal", "insertion", "execution", "state", "reserve"]
    assert prepared.terms[0].delta_v_m_s == pytest.approx(95.787, abs=0.01)
    assert prepared.terms[0].delta_v_m_s != finite_burn.burn_execution.physical_allocation.commanded_delta_v_m_s
    assert prepared.terms[2].delta_v_m_s > 0.0
    assert prepared.terms[-1].delta_v_m_s == 12.0
    assert prepared.required_capability_delta_v_m_s == pytest.approx(
        sum(term.delta_v_m_s for term in prepared.terms)
    )
    assert prepared.usable_capability_delta_v_m_s > prepared.required_capability_delta_v_m_s

    raw = request.model_dump(mode="json")
    raw["targeting_request"]["injection_covariance"]["matrix"][0][3] = 1.0
    raw["targeting_request"]["injection_covariance"]["matrix"][3][0] = 1.0
    correlated = ControlAllocationRequest.model_validate(raw)
    correlated_prepared = prepare_control_allocation(
        request=correlated,
        burn_execution=finite_burn.burn_execution,
        targeting_result=synthetic_f1_result,
    )
    assert correlated_prepared is not None
    assert correlated_prepared.terms[1].delta_v_m_s != prepared.terms[1].delta_v_m_s


def test_f1r_fails_closed_when_the_insertion_state_partition_is_not_declared() -> None:
    request, finite_burn = _synthetic_f1r_request()
    raw = request.model_dump(mode="json")
    raw["covariance_partition"] = {"mode": "unknown", "source": "No correlation evidence."}
    raw.pop("navigation_covariance")
    raw.pop("navigation_source")
    unpartitioned = ControlAllocationRequest.model_validate(raw)

    assert prepare_control_allocation(request=unpartitioned, burn_execution=finite_burn.burn_execution) is None


def test_f1r_rejects_an_indefinite_declared_covariance() -> None:
    request, _ = _synthetic_f1r_request()
    raw = request.model_dump(mode="json")
    # sqrt(10,000 * 0.01) = 10, so this position/velocity covariance cannot
    # describe a positive-semidefinite Cartesian uncertainty ellipsoid.
    raw["targeting_request"]["injection_covariance"]["matrix"][0][3] = 20.0
    raw["targeting_request"]["injection_covariance"]["matrix"][3][0] = 20.0

    with pytest.raises(ValueError, match="positive semidefinite"):
        ControlAllocationRequest.model_validate(raw)


def test_f1r_api_projects_a_stored_ledger_without_reallocation(
    synthetic_f1_result: StateVectorTargetingResult, tmp_path: Path
) -> None:
    request, finite_burn = _synthetic_f1r_request()
    prepared = prepare_control_allocation(
        request=request,
        burn_execution=finite_burn.burn_execution,
        targeting_result=synthetic_f1_result,
    )
    assert prepared is not None
    verifier = ControlAllocationLandingVerifier(
        status="screened_envelope_violated",
        cases=(
            ControlAllocationVerifierCase(
                case_id="nominal",
                source_group="nominal",
                outcome="touchdown_outside_permitted_area",
                touchdown_latitude_deg=37.0,
                touchdown_longitude_deg=-28.0,
                touchdown_target_miss_m=75_000.0,
                touchdown_boundary_margin_m=-25_000.0,
                inside_permitted_area=False,
            ),
        ),
        attempted_case_count=1,
        inside_permitted_area_count=0,
        outside_permitted_area_count=1,
        touchdown_target_miss_min_m=75_000.0,
        touchdown_boundary_margin_min_m=-25_000.0,
        governing_case_id="nominal",
    )
    allocation = ControlAllocationResult(
        body_id=request.targeting_request.body_id,
        recovery_site_id=request.targeting_request.recovery_site_id,
        mode="f1r_deterministic_control_allocation",
        model_version="test-v1",
        state_source=request.targeting_request.state_source,
        covariance_partition=request.covariance_partition,
        confidence_sigma=request.confidence_sigma,
        status="screened_envelope_violated",
        selected_candidate=prepared.selected_candidate,
        terms=prepared.terms,
        required_capability_delta_v_m_s=prepared.required_capability_delta_v_m_s,
        usable_capability_delta_v_m_s=prepared.usable_capability_delta_v_m_s,
        capability_margin_delta_v_m_s=prepared.capability_margin_delta_v_m_s,
        capability_status="margin_retained",
        verifier=verifier,
    )
    store = ResultStore()
    store.add(
        AnalysisResultRecord(
            id="mission.control_allocation.reentry_cubesat",
            module_id="mission.oed_control_allocation.f1r",
            status=AnalysisStatus.warning,
            values=allocation.model_dump(mode="json"),
            provenance={"input_sha256": "b" * 64},
        )
    )
    store_path = tmp_path / "f1r-store.json"
    store.write_json(store_path)

    response = TestClient(create_app(result_store_path=store_path)).get(
        "/api/v2/mission/control-allocation?body_id=reentry_cubesat"
    )
    assert response.status_code == 200
    payload = response.json()
    assert [term["term"] for term in payload["terms"]] == [
        "nominal",
        "insertion",
        "execution",
        "state",
        "reserve",
    ]
    assert payload["allocation_status"] == "screened_envelope_violated"
    assert payload["capability_status"] == "margin_retained"
    assert payload["verifier_touchdown_target_miss_min_m"] == 75_000.0
    assert payload["verifier_touchdown_boundary_margin_min_m"] == -25_000.0
    assert payload["verifier_governing_case_id"] == "nominal"

    verification_inputs = control_allocation_verification_inputs(
        request=request,
        burn_execution=finite_burn.burn_execution,
        selected=prepared.selected_candidate,
    )
    assert [item.source_group for item in verification_inputs] == [
        "nominal",
        "execution",
        "insertion",
        "insertion",
        "state",
        "state",
    ]


def test_f1r_p3_to_p5_verifier_distinguishes_a_real_polygon_hit_from_a_miss(
    synthetic_f1_result: StateVectorTargetingResult,
) -> None:
    request, finite_burn = _synthetic_f1r_request()
    prepared = prepare_control_allocation(
        request=request,
        burn_execution=finite_burn.burn_execution,
        targeting_result=synthetic_f1_result,
    )
    assert prepared is not None
    phase = _synthetic_f1r_phase()
    geographic_entry = phase.state["geographic_entry"]
    assert isinstance(geographic_entry, dict)
    entry_request = GeographicEntryRequest(
        body_id=request.targeting_request.body_id,
        cases=(
            GeographicEntryCase(
                lineage_id="nominal",
                eip_state=prepared.selected_candidate.eip_state,
            ),
        ),
        vehicle=EntryVehicleModel.model_validate(geographic_entry["vehicle"]),
        environment=EnvironmentModel.model_validate(geographic_entry["environment"]),
    )
    nominal_input = control_allocation_verification_inputs(
        request=request,
        burn_execution=finite_burn.burn_execution,
        selected=prepared.selected_candidate,
    )[:1]
    violated = _control_allocation_landing_verifier(
        verification_inputs=nominal_input,
        entry_request=entry_request,
        phase=phase,
    )
    assert violated.status == "screened_envelope_violated"
    touchdown = violated.cases[0]
    assert touchdown.touchdown_latitude_deg is not None
    assert touchdown.touchdown_longitude_deg is not None

    state = dict(phase.state)
    geographic_descent = dict(state["geographic_descent"])
    recovery_area = dict(geographic_descent["recovery_area"])
    latitude = touchdown.touchdown_latitude_deg
    longitude = touchdown.touchdown_longitude_deg
    recovery_area.update(
        {
            "permitted_polygon": [
                {"latitude_deg": latitude + 1.0, "longitude_deg": longitude - 1.0},
                {"latitude_deg": latitude + 1.0, "longitude_deg": longitude + 1.0},
                {"latitude_deg": latitude - 1.0, "longitude_deg": longitude + 1.0},
                {"latitude_deg": latitude - 1.0, "longitude_deg": longitude - 1.0},
            ],
            "exclusion_polygons": [],
            "target": {"latitude_deg": latitude, "longitude_deg": longitude},
        }
    )
    geographic_descent["recovery_area"] = recovery_area
    state["geographic_descent"] = geographic_descent
    retained = _control_allocation_landing_verifier(
        verification_inputs=nominal_input,
        entry_request=entry_request,
        phase=phase.model_copy(update={"state": state}),
    )
    assert retained.status == "screened_margin_retained"
    assert retained.inside_permitted_area_count == 1
    assert retained.touchdown_boundary_margin_min_m is not None
    assert retained.touchdown_boundary_margin_min_m > 0.0
