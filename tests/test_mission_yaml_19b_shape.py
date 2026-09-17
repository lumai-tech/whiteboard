"""Phase 19b / Plan 05 — MISSION.yaml structural assertions (TRADES-01 / PRD §Part 5)."""
from __future__ import annotations

from pathlib import Path

import yaml


def _load() -> dict:
    return yaml.safe_load(Path("MISSION.yaml").read_text())


def test_free_flyer_concept_retired() -> None:
    """Test 1: Free_Flyer concept is absent from missions list (D-1)."""
    data = _load()
    names = [c["name"] for c in data["missions"]]
    assert "Free_Flyer" not in names, f"Free_Flyer should be retired; missions: {names}"


def test_exactly_five_concepts_remain() -> None:
    """Test 2: missions list has exactly 5 entries with the expected names."""
    data = _load()
    names = [c["name"] for c in data["missions"]]
    assert names == ["Stage_Ride", "Hosted_IOD", "Free_Flyer_Tug",
                     "Free_Flyer_Bus", "Free_Flyer_Inhouse"], f"Got: {names}"


def test_inhouse_is_sole_l2_concept() -> None:
    """Test 3: Free_Flyer_Inhouse is the only concept with l2_trades AND trade_level: L2 (D-1)."""
    data = _load()
    l2_concepts = [c for c in data["missions"] if c.get("trade_level") == "L2"]
    assert len(l2_concepts) == 1 and l2_concepts[0]["name"] == "Free_Flyer_Inhouse"

    have_l2_trades = [c["name"] for c in data["missions"] if c.get("l2_trades") is not None]
    assert have_l2_trades == ["Free_Flyer_Inhouse"], f"Got: {have_l2_trades}"


def test_four_concepts_have_robustness_sweep() -> None:
    """Test 4: Stage_Ride, FF_Tug, FF_Bus have robustness_sweep; Hosted_IOD uses hosted_sweep."""
    data = _load()
    have_rs = [c["name"] for c in data["missions"] if c.get("robustness_sweep") is not None]
    assert sorted(have_rs) == sorted(["Stage_Ride", "Free_Flyer_Tug", "Free_Flyer_Bus"])
    # Hosted_IOD uses hosted_sweep (multi-axis full-factorial) instead of robustness_sweep
    hosted = next(c for c in data["missions"] if c["name"] == "Hosted_IOD")
    assert hosted.get("robustness_sweep") is None
    assert hosted.get("hosted_sweep") is not None
    # Free_Flyer_Inhouse must NOT have robustness_sweep (it uses l2_trades instead)
    ffi = next(c for c in data["missions"] if c["name"] == "Free_Flyer_Inhouse")
    assert ffi.get("robustness_sweep") is None


def test_robustness_sweep_shape() -> None:
    """Test 5: Each robustness_sweep has axis, values (list), threshold {metric, operator, value}."""
    data = _load()
    expected_axes = {
        "Stage_Ride": "entry_vel_offset_kms",
        "Hosted_IOD": "mission_duration_days",
        "Free_Flyer_Tug": "orbit_alt_km",
        "Free_Flyer_Bus": "bus_power_allocation_w",
    }
    expected_value_counts = {
        "Stage_Ride": 5, "Hosted_IOD": 6,
        "Free_Flyer_Tug": 5, "Free_Flyer_Bus": 5,
    }
    for c in data["missions"]:
        rs = c.get("robustness_sweep")
        if rs is None:
            continue
        assert rs["axis"] == expected_axes[c["name"]], (
            f"{c['name']}: expected axis {expected_axes[c['name']]}, got {rs['axis']}")
        assert isinstance(rs["values"], list)
        assert len(rs["values"]) == expected_value_counts[c["name"]], (
            f"{c['name']}: expected {expected_value_counts[c['name']]} values, got {len(rs['values'])}")
        t = rs["threshold"]
        assert {"metric", "operator", "value"}.issubset(t.keys())
        assert t["operator"] in ("lte", "gte")


def test_all_five_have_arch_evidence_with_min_eight_drivers() -> None:
    """Test 6: All 5 concepts have arch_evidence with at least 8 driver entries (D-4)."""
    data = _load()
    for c in data["missions"]:
        ae = c.get("arch_evidence")
        assert ae is not None, f"{c['name']}: missing arch_evidence block"
        assert len(ae) >= 8, f"{c['name']}: arch_evidence has only {len(ae)} entries (need ≥8)"


def test_arch_evidence_records_have_required_fields() -> None:
    """Test 7: Every arch_evidence record has claim, evidence_source, evidence_quality."""
    data = _load()
    valid_qualities = {"CONFIRMED", "PRELIMINARY", "ASSUMED", "NOT_ASSESSED"}
    for c in data["missions"]:
        ae = c.get("arch_evidence", {})
        for driver, rec in ae.items():
            assert "claim" in rec, f"{c['name']}.{driver}: missing 'claim'"
            assert "evidence_source" in rec, f"{c['name']}.{driver}: missing 'evidence_source'"
            assert "evidence_quality" in rec, f"{c['name']}.{driver}: missing 'evidence_quality'"
            assert rec["evidence_quality"] in valid_qualities, (
                f"{c['name']}.{driver}: invalid quality '{rec['evidence_quality']}'")


def test_all_five_have_physics_check() -> None:
    """Test 8: All 5 concepts have a physics_check block."""
    data = _load()
    for c in data["missions"]:
        assert c.get("physics_check") is not None, f"{c['name']}: missing physics_check"


def test_max_design_points_reduced_to_2000() -> None:
    """Test 9: solution_space.max_design_points reduced from 3500 to 2000 (D-Discretion)."""
    data = _load()
    assert data["solution_space"]["max_design_points"] == 2000
