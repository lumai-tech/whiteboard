"""Tests for DATA-01: verify all data stub files load without error."""
from __future__ import annotations

from pathlib import Path

import yaml


def test_ground_stations_loads() -> None:
    """DATA-01: data/ground_stations.yaml exists and parses with expected key."""
    data = yaml.safe_load(Path("data/ground_stations.yaml").read_text())
    assert isinstance(data, dict)
    assert "ground_stations" in data
    assert isinstance(data["ground_stations"], list)
    assert len(data["ground_stations"]) >= 1


def test_wbs_template_loads() -> None:
    """DATA-01 / Phase 16 / D-01: data/wbs_template.yaml is a 6-track A–F dict."""
    data = yaml.safe_load(Path("data/wbs_template.yaml").read_text())
    assert isinstance(data, dict)
    assert "wbs_template" in data
    # Phase 16: top-level is now a dict keyed A–F (was list in earlier phases)
    assert isinstance(data["wbs_template"], dict)
    assert len(data["wbs_template"]) == 6


def test_wbs_template_has_tracks_a_through_f() -> None:
    """Phase 16 / D-01: wbs_template top-level keys are exactly A through F."""
    data = yaml.safe_load(Path("data/wbs_template.yaml").read_text())
    assert set(data["wbs_template"].keys()) == {"A", "B", "C", "D", "E", "F"}


def test_wbs_template_track_has_work_packages() -> None:
    """Phase 16 / D-01: each track has id, label, and work_packages list."""
    data = yaml.safe_load(Path("data/wbs_template.yaml").read_text())
    for track_id, track in data["wbs_template"].items():
        assert track["id"] == track_id, f"track {track_id} self-id mismatch"
        assert isinstance(track["label"], str) and track["label"]
        assert isinstance(track["work_packages"], list)
        assert len(track["work_packages"]) >= 1
        for wp in track["work_packages"]:
            for key in ("id", "subsystem_ref", "priority", "labour_hours", "hardware_cost_GBP"):
                assert key in wp, f"track {track_id} wp missing {key}"
            assert wp["priority"] in {"floor", "deferred", "full"}


def test_pbs_template_has_acquisition_fields() -> None:
    """Phase 16 / D-02: PBS-01 has acquisition_type and coupling_index."""
    data = yaml.safe_load(Path("data/pbs_template.yaml").read_text())
    assert "pbs_template" in data
    rows = data["pbs_template"]
    assert isinstance(rows, list) and len(rows) == 9
    pbs01 = next(r for r in rows if r["id"] == "PBS-01")
    assert "acquisition_type" in pbs01
    assert "coupling_index" in pbs01
    assert pbs01["acquisition_type"] == "custom"
    assert pbs01["coupling_index"] == 2


def test_pbs_template_pbs05_has_concept_overrides() -> None:
    """Phase 16 / D-02: PBS-05 has concept_overrides.Free_Flyer block (others do not)."""
    data = yaml.safe_load(Path("data/pbs_template.yaml").read_text())
    rows = data["pbs_template"]
    pbs05 = next(r for r in rows if r["id"] == "PBS-05")
    assert "concept_overrides" in pbs05
    assert "Free_Flyer" in pbs05["concept_overrides"]
    ff = pbs05["concept_overrides"]["Free_Flyer"]
    assert ff["acquisition_type"] == "adapted"
    assert ff["coupling_index"] == 2
    # All other rows must NOT have concept_overrides
    for row in rows:
        if row["id"] != "PBS-05":
            assert "concept_overrides" not in row, (
                f"{row['id']} should not have concept_overrides"
            )


def test_uncertainty_models_loads() -> None:
    """DATA-01: data/uncertainty_models.yaml exists with the 6 baseline sigmas (D-21).

    Post-P32.T3: file migrated from flat-key format to typed format per
    analyses/_uncertainty_models_loader.py. The 6 baseline DATA-07 / D-21
    sigmas now live as typed entries under their natural sections (eip,
    aerodynamic, atmospheric, mass_properties) carrying value + units +
    source + rationale. Backward-compat flat-dict projection (the
    `eip_fpa_sigma_deg` etc. keys) is provided by
    DispersionsConfig.legacy_flat() and tested in
    tests/test_uncertainty_models_loader.py — DATA-01 contract preserved
    end-to-end.
    """
    data = yaml.safe_load(Path("data/uncertainty_models.yaml").read_text())
    assert isinstance(data, dict)
    assert "uncertainty_models" in data

    um = data["uncertainty_models"]
    # The 6 baseline DATA-07 / D-21 sigmas, located in their typed sections.
    expected_entries: list[tuple[str, str, float]] = [
        ("eip",             "fpa",       0.3),
        ("eip",             "velocity",  50.0),
        ("eip",             "altitude",  2.0),
        ("mass_properties", "mass",      3.0),
        ("aerodynamic",     "cd",        5.0),
        ("atmospheric",     "density",   15.0),
    ]
    for section, entry_name, expected_value in expected_entries:
        assert section in um, f"missing section: {section}"
        assert entry_name in um[section], f"missing entry: {section}.{entry_name}"
        entry = um[section][entry_name]
        assert isinstance(entry, dict)
        assert entry.get("value") == expected_value, (
            f"{section}.{entry_name}: expected value={expected_value}, "
            f"got {entry.get('value')}"
        )
        # Migration contract: every typed entry carries provenance.
        assert "units" in entry, f"{section}.{entry_name}: missing units"
        assert "source" in entry, f"{section}.{entry_name}: missing source"
        assert "rationale" in entry, f"{section}.{entry_name}: missing rationale"


def test_mission_yaml_has_phase_11_blocks() -> None:
    """DEORBIT-02 schema integration: MISSION.yaml at repo root has mission_phases + recovery_zone."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    assert "mission_phases" in data
    assert isinstance(data["mission_phases"], list)
    assert len(data["mission_phases"]) >= 5
    ids = [p["id"] for p in data["mission_phases"]]
    for required in ("launch", "orbit", "deorbit", "entry", "descent"):
        assert required in ids

    assert "recovery_zone" in data
    rz = data["recovery_zone"]
    assert rz["id"] == "azores_maritime_recovery_zone"
    assert rz["centre_lat_deg"] == 36.35
    assert rz["centre_lon_deg"] == -24.65
    assert rz["max_radius_km"] == 30.0
    assert len(rz["boundary"]) >= 3
    assert rz["maturity"] == "provisional_screening"
    assert rz["containment_probability_threshold"] == 0.95


# ── Phase 16 (COST-06) — Optional cost block validation ────────────────────


def test_mission_yaml_has_phase16_blocks() -> None:
    """Phase 16 / COST-06: all 4 optional cost blocks present at top level."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    for key in ("staffing_profile", "cost_rates_GBP", "launch", "wbs_tracks"):
        assert key in data, f"missing Phase 16 block: {key}"


def test_mission_yaml_staffing_profile_8_roles() -> None:
    """Phase 16 / D-03: staffing_profile has exactly 8 FTE roles."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    sp = data["staffing_profile"]
    assert isinstance(sp, list)
    assert len(sp) == 8


def test_mission_yaml_staffing_profile_has_rate_gbp_day() -> None:
    """Phase 16 / D-03: every staffing_profile entry has rate_GBP_day."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    for entry in data["staffing_profile"]:
        assert "rate_GBP_day" in entry, f"role {entry.get('role')!r} missing rate_GBP_day"
        assert isinstance(entry["rate_GBP_day"], (int, float))
        assert entry["rate_GBP_day"] > 0


def test_mission_yaml_wbs_tracks_keyed_af() -> None:
    """Phase 16 / D-01: wbs_tracks keys are exactly the strings A, B, C, D, E, F."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    tracks = data["wbs_tracks"]
    assert isinstance(tracks, dict)
    assert set(tracks.keys()) == {"A", "B", "C", "D", "E", "F"}
    # Verify keys are strings (not integers — YAML parses bare A–F as strings,
    # but a regression here would silently break compute_bottomup track iteration).
    for key in tracks.keys():
        assert isinstance(key, str)


def test_mission_yaml_launch_block_complete() -> None:
    """Phase 16 / D-03: launch block has all 5 required fields."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    launch = data["launch"]
    for key in ("provider", "schedule", "rideshare", "itar_restricted", "cost_GBP"):
        assert key in launch, f"launch block missing {key}"
    assert launch["rideshare"] is True
    assert launch["itar_restricted"] is False


def test_mission_yaml_programme_launch_cost_unchanged() -> None:
    """Phase 16 / D-03 critical guard: programme.launch_cost_GBP MUST remain
    at 250000 — compute_topdown() v1 reads it from the programme block, not
    from the launch block. Both must coexist."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    assert data["programme"]["launch_cost_GBP"] == 250000


def test_mission_yaml_cost_rates_block() -> None:
    """Phase 16 / D-03: cost_rates_GBP has the 4 fields used by view layer."""
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    cr = data["cost_rates_GBP"]
    assert cr["blended_GBP_hr"] == 468.75
    assert cr["contingency_pct"] == 20.0
    assert cr["overhead_rate_pct"] == 15.0
    assert cr["test_campaign_day_rate_GBP"] == 2500


def test_schema_validates_phase16_mission_yaml() -> None:
    """Phase 16 / COST-06: full MissionModel.model_validate() round-trip on
    MISSION.yaml — staffing_profile, cost_rates_GBP, launch, wbs_tracks
    all parsed into typed fields with the correct values."""
    from schema.mission_model import MissionModel  # noqa: PLC0415  # local import keeps test independent

    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    m = MissionModel.model_validate(data)

    assert m.staffing_profile is not None
    assert len(m.staffing_profile) == 8
    # First entry: systems_engineer / fte=1.0 / rate_GBP_day=600
    se = m.staffing_profile[0]
    assert se.role == "systems_engineer"
    assert se.fte == 1.0
    assert se.rate_GBP_day == 600

    assert m.cost_rates_GBP is not None
    assert m.cost_rates_GBP.contingency_pct == 20.0
    assert m.cost_rates_GBP.overhead_rate_pct == 15.0
    assert m.cost_rates_GBP.test_campaign_day_rate_GBP == 2500

    assert m.launch is not None
    assert m.launch.provider == "SpaceX"
    assert m.launch.schedule == "2027-Q3"
    assert m.launch.rideshare is True
    assert m.launch.itar_restricted is False
    assert m.launch.cost_GBP == 250000

    assert m.wbs_tracks is not None
    assert set(m.wbs_tracks.keys()) == {"A", "B", "C", "D", "E", "F"}


def test_compute_bottomup_runs_on_phase16_mission_yaml() -> None:
    """Phase 16 integration: knowledge.cost_v2.compute_bottomup() succeeds on
    the populated MISSION.yaml + data/pbs_template.yaml without raising
    CostInputMissing or KeyError. Smoke-only — exact totals are exercised in
    tests/test_cost_v2.py."""
    from analyses.cost.cost_v2 import compute_bottomup  # noqa: PLC0415

    mission = yaml.safe_load(Path("MISSION.yaml").read_text())
    pbs = yaml.safe_load(Path("data/pbs_template.yaml").read_text())["pbs_template"]

    result = compute_bottomup(mission["wbs_tracks"], "Stage_Ride", pbs)
    # 6 tracks rolled up; total > 0 since we have non-zero hardware costs
    assert len(result.tracks) == 6
    assert result.total_GBP > 0
    # full = floor + deferred + full (cumulative)
    assert result.full_total_GBP >= result.deferred_total_GBP >= result.floor_total_GBP
