"""Public contract coverage for the standalone synthetic Q1 campaign evidence."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from process.platform.api import create_app
from schema.oed import (
    CartesianState,
    LaunchInsertionEnvelope,
    StateVectorTargetingCandidate,
    SyntheticTargetingCampaignCell,
    SyntheticTargetingCampaignResult,
)


def _state() -> CartesianState:
    return CartesianState(
        epoch_utc=datetime(2030, 1, 1, tzinfo=UTC),
        reference_frame="J2000",
        position_m=(6_878_137.0, 0.0, 0.0),
        velocity_m_s=(0.0, 7_600.0, 0.0),
    )


def _campaign() -> SyntheticTargetingCampaignResult:
    state = _state()
    envelope = LaunchInsertionEnvelope(
        vehicle_tag="test_product",
        vehicle_name="Test product",
        catalogue_source="test/catalogue.yaml",
        altitude_min_km=400.0,
        altitude_nominal_km=500.0,
        altitude_max_km=600.0,
        inclination_min_deg=45.0,
        inclination_nominal_deg=45.0,
        inclination_max_deg=45.0,
    )
    selected = StateVectorTargetingCandidate(
        burn_epoch_utc=state.epoch_utc,
        commanded_delta_v_m_s=180.0,
        in_plane_pointing_offset_deg=0.0,
        burn_direction_rtn_unit_vector=(0.0, -1.0, 0.0),
        burn_duration_s=60.0,
        delivered_delta_v_m_s=180.0,
        eip_state=state,
        eip_latitude_deg=54.0,
        eip_longitude_deg=-20.0,
        target_miss_m=50_000.0,
        search_stage="coarse",
        touchdown_latitude_deg=38.0,
        touchdown_longitude_deg=-28.0,
        touchdown_target_miss_m=20_000.0,
        touchdown_inside_permitted_area=True,
        touchdown_exclusion_violated=False,
    )
    shared = {
        "campaign_version": "test-campaign-v1",
        "launch_envelope": envelope,
        "inclination_axis": "nominal",
        "inclination_deg": 45.0,
        "synthetic_raan_deg": 0.0,
        "initial_state": state,
        "coarse_epoch_spacing_s": 600.0,
        "refinement_epoch_spacing_s": 30.0,
        "local_delta_v_pointing_refinement": False,
        "commanded_delta_v_m_s": (160.0, 180.0),
        "in_plane_pointing_offset_deg": (-15.0, 0.0, 15.0),
        "input_sha256": "a" * 64,
        "model_versions": ("test-model-v1",),
    }
    hit = SyntheticTargetingCampaignCell(
        recovery_site_id="synthetic:azores",
        altitude_axis="nominal",
        altitude_km=500.0,
        attempted_candidate_count=20,
        p3_admissible_candidate_count=4,
        p4_attempted_candidate_count=4,
        p5_touchdown_candidate_count=4,
        outcome="inside_preliminary_polygon",
        selected_candidate=selected,
        **shared,
    )
    no_p3 = SyntheticTargetingCampaignCell(
        recovery_site_id="synthetic:koonibba",
        altitude_axis="minimum",
        altitude_km=400.0,
        attempted_candidate_count=20,
        p3_admissible_candidate_count=0,
        p4_attempted_candidate_count=0,
        p5_touchdown_candidate_count=0,
        outcome="no_p3_opportunity",
        **shared,
    )
    return SyntheticTargetingCampaignResult(
        campaign_version="test-campaign-v1",
        cells=(hit, no_p3),
        elapsed_ms=123,
        cache_status="disabled",
    )


def test_recovery_targeting_campaign_api_uses_bundled_evidence_and_keeps_raw_cells_on_demand(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LUMAI_RECOVERY_TARGETING_EVIDENCE_PATH", raising=False)
    artifact_path = tmp_path / "campaign.json"
    artifact_path.write_text(json.dumps(_campaign().model_dump(mode="json")))
    client = TestClient(create_app(recovery_targeting_evidence_path=artifact_path))

    summary = client.get("/api/v2/mission/synthetic-targeting-campaign?raan_deg=0")
    assert summary.status_code == 200
    payload = summary.json()
    assert payload["total_cell_count"] == 2
    assert len(payload["grid_cells"]) == 2
    assert len(payload["nominal_hits"]) == 1
    assert payload["site_summaries"] == [
        {
            "recovery_site_id": "synthetic:azores",
            "inside_preliminary_polygon_count": 1,
            "within_200_km_screening_gate_count": 0,
            "target_miss_count": 0,
            "no_p3_opportunity_count": 0,
        },
        {
            "recovery_site_id": "synthetic:koonibba",
            "inside_preliminary_polygon_count": 0,
            "within_200_km_screening_gate_count": 0,
            "target_miss_count": 0,
            "no_p3_opportunity_count": 1,
        },
    ]

    azores_summary = client.get(
        "/api/v2/mission/synthetic-targeting-campaign?raan_deg=0&recovery_site_id=synthetic%3Aazores"
    )
    assert azores_summary.status_code == 200
    assert azores_summary.json()["total_cell_count"] == 1
    assert azores_summary.json()["site_summaries"] == [payload["site_summaries"][0]]
    assert [cell["recovery_site_id"] for cell in azores_summary.json()["grid_cells"]] == [
        "synthetic:azores"
    ]

    azores_raw = client.get(
        "/api/v2/mission/synthetic-targeting-campaign/raw?recovery_site_id=synthetic%3Aazores"
    )
    assert azores_raw.status_code == 200
    assert [cell["recovery_site_id"] for cell in azores_raw.json()["campaign"]["cells"]] == [
        "synthetic:azores"
    ]

    figure = client.get("/api/v2/plots/mission/synthetic-targeting-campaign?raan_deg=0")
    assert figure.status_code == 200
    assert figure.json()["plot_id"] == "mission.synthetic_targeting_campaign"
    assert figure.json()["figure"]["data"]

    raw = client.get("/api/v2/mission/synthetic-targeting-campaign/raw")
    assert raw.status_code == 200
    assert len(raw.json()["campaign"]["cells"]) == 2
    default_summary = TestClient(create_app()).get("/api/v2/mission/synthetic-targeting-campaign")
    assert default_summary.status_code == 200
    assert default_summary.json()["total_cell_count"] == 720
    assert default_summary.json()["artifact_sha256"] == (
        "ba9008bc3c22e25d78ad16278ba6488031f3e1778e9cb55faf64cf8d50014383"
    )
    assert (
        TestClient(
            create_app(recovery_targeting_evidence_path=tmp_path / "missing-campaign.json")
        ).get("/api/v2/mission/synthetic-targeting-campaign").status_code
        == 404
    )
    monkeypatch.setenv("LUMAI_RECOVERY_TARGETING_EVIDENCE_PATH", str(artifact_path))
    assert TestClient(create_app()).get("/api/v2/mission/synthetic-targeting-campaign?raan_deg=0").status_code == 200
