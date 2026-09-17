"""Phase 19b / Plan 08 — process/arch_select.py public API (TRADES-01 / PRD §Part 5)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml


# ─── Fixtures ────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def nominal_results():
    """Run MDA.run() once per architecture, with arch_evidence loaded."""
    from analyses.arch_evidence import load_arch_evidence
    from process.mda import MDA
    from process.run import (
        _build_mission_for_concept,
        _build_phase18_analyses,
        _build_vehicle_from_concept,
    )
    from process.validate import validate_mission
    from supply.registry import SupplyRegistry

    mission_model = validate_mission("MISSION.yaml")
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    raw_by_name = {c["name"]: c for c in raw["missions"]}

    analyses = _build_phase18_analyses()
    # Load arch_evidence for each architecture from MISSION.yaml
    for concept in mission_model.missions:
        concept.shared = mission_model.shared
        aes = load_arch_evidence(raw_by_name[concept.name])
        analyses.arch_evidence[str(concept.architecture)] = aes

    registry = SupplyRegistry(Path("data/catalogue"))
    results: dict[str, Any] = {}
    for concept in mission_model.missions:
        vehicle = _build_vehicle_from_concept(concept)
        mission = _build_mission_for_concept(concept)
        mr = MDA(analyses).run(vehicle, mission, registry=registry)
        results[str(concept.architecture)] = mr
    return results


# ─── Constant tests ──────────────────────────────────────────────────────

def test_driver_groups_shape() -> None:
    """Test 1: DRIVER_GROUPS mirrors canonical driver catalogue grouping."""
    from analyses.regulatory.driver_list import load_driver_list
    from process.arch_select import DRIVER_GROUPS

    expected_groups = {d.group for d in load_driver_list()}
    assert set(DRIVER_GROUPS.keys()) == expected_groups
    total = sum(len(v) for v in DRIVER_GROUPS.values())
    assert total == len(load_driver_list()), (
        f"Expected {len(load_driver_list())} total drivers across groups, got {total}"
    )


def test_physics_drivers_set_size() -> None:
    """Test 2: PHYSICS_DRIVERS has exactly 7 entries."""
    from process.arch_select import PHYSICS_DRIVERS
    assert isinstance(PHYSICS_DRIVERS, set)
    assert len(PHYSICS_DRIVERS) == 7


def test_na_rules_includes_known_cells() -> None:
    """Test 3: _NA_RULES encodes expected structural N/A cells."""
    from process.arch_select import _NA_RULES
    assert ("stage_ride", "expected_casualties") in _NA_RULES
    assert ("hosted_cubelab_iod", "expected_casualties") in _NA_RULES


def test_na_rules_stage_ride_infeasible_cells_per_prd() -> None:
    """Test 3b (PRD §Part 5): Stage_Ride biology_minimum + sample_return = INFEASIBLE."""
    from process.arch_select import _NA_RULES
    bio = _NA_RULES.get(("stage_ride", "biology_minimum"))
    assert bio is not None, "Missing _NA_RULES entry for (stage_ride, biology_minimum)"
    assert bio[1] == "INFEASIBLE", f"Expected INFEASIBLE status, got {bio[1]}"
    sr = _NA_RULES.get(("stage_ride", "sample_return"))
    assert sr is not None, "Missing _NA_RULES entry for (stage_ride, sample_return)"
    assert sr[1] == "INFEASIBLE", f"Expected INFEASIBLE status, got {sr[1]}"


# ─── build_driver_closure_table tests ────────────────────────────────────

def test_driver_closure_table_shape(nominal_results) -> None:
    """Test 4: build_driver_closure_table returns N rows × 5 architectures."""
    from analyses.regulatory.driver_list import load_driver_list
    from process.arch_select import build_driver_closure_table
    tbl = build_driver_closure_table(nominal_results, {})
    assert len(tbl.rows) == len(load_driver_list())
    assert tbl.architectures == sorted(nominal_results.keys())
    assert len(tbl.architectures) == 5


def test_driver_closure_table_every_cell_has_evidence_type(nominal_results) -> None:
    """Test 5: every cell has evidence_type in {COMPUTED, ASSERTED} (PRD §Part 5)."""
    from process.arch_select import build_driver_closure_table
    tbl = build_driver_closure_table(nominal_results, {})
    for row in tbl.rows:
        for arch, cell in row.cells.items():
            assert cell.evidence_type in {"COMPUTED", "ASSERTED"}, (
                f"Driver {row.driver} arch {arch}: evidence_type={cell.evidence_type}"
            )


def test_na_cell_materialises(nominal_results) -> None:
    """Test 6: Cells in _NA_RULES with N/A status render with status='N/A'."""
    from process.arch_select import build_driver_closure_table
    tbl = build_driver_closure_table(nominal_results, {})
    rows_by_driver = {row.driver: row for row in tbl.rows}
    cell = rows_by_driver["expected_casualties"].cells["stage_ride"]
    assert cell.status == "N/A", f"Expected N/A, got {cell.status}"


def test_stage_ride_biology_minimum_is_infeasible_asserted(nominal_results) -> None:
    """Test 6b (PRD §Part 5): Stage_Ride biology_minimum cell = INFEASIBLE/ASSERTED."""
    from process.arch_select import build_driver_closure_table
    tbl = build_driver_closure_table(nominal_results, {})
    rows_by_driver = {row.driver: row for row in tbl.rows}
    cell = rows_by_driver["biology_minimum"].cells["stage_ride"]
    assert cell.status == "INFEASIBLE", f"Expected INFEASIBLE, got {cell.status}"
    assert cell.evidence_type == "ASSERTED", f"Expected ASSERTED, got {cell.evidence_type}"


def test_stage_ride_sample_return_is_infeasible_asserted(nominal_results) -> None:
    """Test 6c (PRD §Part 5): Stage_Ride sample_return cell = INFEASIBLE/ASSERTED."""
    from process.arch_select import build_driver_closure_table
    tbl = build_driver_closure_table(nominal_results, {})
    rows_by_driver = {row.driver: row for row in tbl.rows}
    cell = rows_by_driver["sample_return"].cells["stage_ride"]
    assert cell.status == "INFEASIBLE", f"Expected INFEASIBLE, got {cell.status}"
    assert cell.evidence_type == "ASSERTED", f"Expected ASSERTED, got {cell.evidence_type}"


def test_asserted_cell_carries_evidence_quality(nominal_results) -> None:
    """Test 7: ASSERTED cells populate evidence_source and evidence_quality from EvidenceRecord."""
    from process.arch_select import build_driver_closure_table
    tbl = build_driver_closure_table(nominal_results, {})
    rows_by_driver = {row.driver: row for row in tbl.rows}
    # Free_Flyer_Inhouse has operator_licence quality CONFIRMED per MISSION.yaml §3.6
    cell = rows_by_driver["operator_licence"].cells["free_flyer_inhouse"]
    assert cell.evidence_type == "ASSERTED"
    assert cell.evidence_quality == "CONFIRMED", f"Got {cell.evidence_quality}"
    assert cell.evidence_source is not None


def test_missing_evidence_falls_through_to_infeasible() -> None:
    """Test 8: When arch_evidence is missing for a non-physics driver, cell defaults to INFEASIBLE/ASSERTED."""
    from analyses.base import DriverClosureTable
    from analyses.arch_evidence import ArchitectureEvidenceSet
    from process.arch_select import build_driver_closure_table
    from process.mda import MissionResults
    # Build a stripped MissionResults with empty arch_evidence
    mr = MissionResults(tag="t", architecture="stage_ride")
    mr.arch_evidence = ArchitectureEvidenceSet(architecture_tag="stage_ride", records={})
    tbl = build_driver_closure_table({"stage_ride": mr}, {})
    assert isinstance(tbl, DriverClosureTable)
    rows_by_driver = {row.driver: row for row in tbl.rows}
    cell = rows_by_driver["programme_cost"].cells["stage_ride"]
    assert cell.status == "INFEASIBLE"
    assert cell.evidence_type == "ASSERTED"
    assert cell.value is None


# ─── build_engagement_checklist tests ────────────────────────────────────

def test_engagement_checklist_has_at_least_12_items(nominal_results) -> None:
    """Test 9: build_engagement_checklist returns ≥12 items aggregated across 5 architectures (PRD §Part 5)."""
    from process.arch_select import build_engagement_checklist
    items = build_engagement_checklist(nominal_results)
    assert len(items) >= 12, f"Got only {len(items)} items"


def test_engagement_checklist_sorted_by_owner(nominal_results) -> None:
    """Test 10: build_engagement_checklist results sorted by owner (then arch, driver)."""
    from process.arch_select import build_engagement_checklist
    items = build_engagement_checklist(nominal_results)
    owners = [it["owner"] for it in items]
    assert owners == sorted(owners), "Items must be sorted by owner"


# ─── Phase 21 / Plan 02: write_driver_closure_table tests ────────────────

def test_DRIVER_THRESHOLDS_has_15_entries() -> None:
    """Test 11: _DRIVER_THRESHOLDS has one entry per canonical driver."""
    from analyses.regulatory.driver_list import load_driver_list
    from process.arch_select import _DRIVER_THRESHOLDS
    assert len(_DRIVER_THRESHOLDS) == len(load_driver_list())


# P41.Bundle-B — retired tests:
#   - test_write_driver_closure_table_emits_full_cell_schema (Test 12)
#   - test_retirement_path_infeasible_with_no_record_returns_structural_hint (Test 13)
#
# Both tests covered process.arch_select.write_driver_closure_table and
# its helper process.arch_select._retirement_path, both of which retired
# in P41.Bundle-B alongside the JSON pipeline. The retirement-path
# semantics are ported to app/callbacks/step1_dct.py::_derive_retirement_path
# (verbatim logic; new caller) and tested via the live cell-click
# callback flow rather than as an isolated helper.
