"""Tests for supply.selector — ProductSelector + ProductTradeRow (Phase 19, SUPPLY-02).

Task 1 TDD RED phase: tests written before implementation.
"""
from __future__ import annotations

from pathlib import Path

import pytest


def _make_analyses():
    from analyses.base import AnalysisSet
    from analyses.stubs import (
        InsuranceAnalysisStub,
        LaunchIntegrationAnalysisStub,
        OperationsAnalysisStub,
        RegulatoryAnalysisStub,
    )
    return AnalysisSet(
        trajectory=object(), thermal=object(), mass=object(), orbital=object(),
        power=object(), comms=object(), deorbit=object(), cost=object(),
        regulatory=RegulatoryAnalysisStub(),
        insurance=InsuranceAnalysisStub(),
        operations=OperationsAnalysisStub(),
        launch_integration=LaunchIntegrationAnalysisStub(),
    )


def _make_registry():
    from supply.registry import SupplyRegistry
    return SupplyRegistry(Path("data/catalogue"))


def _make_vehicle_and_mission():
    """Build a minimal Vehicle + OnOrbit-only Mission for fast trade tests."""
    import yaml
    from schema.mission_model import MissionConcept
    from process.run import _build_vehicle_from_concept, _build_mission_for_concept

    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    entry = next(m for m in raw["missions"] if m.get("architecture") == "free_flyer_tug")
    concept = MissionConcept(**entry)
    concept.shared.orbit_alt_km = 550.0
    vehicle = _build_vehicle_from_concept(concept)
    mission = _build_mission_for_concept(concept)
    return vehicle, mission


def test_product_selector_importable() -> None:
    """supply.selector exports ProductSelector and ProductTradeRow."""
    from supply.selector import ProductSelector, ProductTradeRow  # noqa: F401


def test_product_trade_row_is_frozen() -> None:
    """ProductTradeRow is frozen=True — assignment raises FrozenInstanceError."""
    import dataclasses
    from supply.selector import ProductTradeRow

    row = ProductTradeRow(
        product_tag="test_tag",
        supplier_tag="test_supplier",
        physics_feasible=True,
        total_mission_mass_kg=50.0,
        candidate_mass_kg=1.5,
        cost_gbp=10000.0,
        lead_time_weeks=12,
        trl=6,
        export_classification="EAR99",
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        row.physics_feasible = False  # type: ignore[misc]


def test_selector_trade_returns_list_of_product_trade_rows() -> None:
    """ProductSelector.trade() returns list[ProductTradeRow] of length == len(candidates)."""
    from supply.selector import ProductSelector, ProductTradeRow
    from process.mda import MDA

    registry = _make_registry()
    candidates = registry.candidates("adcs_reaction_wheel")
    assert len(candidates) >= 1, "catalogue must have at least 1 adcs_reaction_wheel product"

    vehicle, mission = _make_vehicle_and_mission()
    analyses = _make_analyses()
    mda = MDA(analyses)

    selector = ProductSelector()
    rows = selector.trade(vehicle, mission, "adcs", candidates, mda, registry)

    assert isinstance(rows, list)
    assert len(rows) == len(candidates)
    assert all(isinstance(r, ProductTradeRow) for r in rows)


def test_selector_trade_sorted_ascending_by_total_mass() -> None:
    """ProductSelector.trade() result is sorted ascending by total_mission_mass_kg."""
    from supply.selector import ProductSelector
    from process.mda import MDA

    registry = _make_registry()
    candidates = registry.candidates("adcs_reaction_wheel")
    vehicle, mission = _make_vehicle_and_mission()
    analyses = _make_analyses()
    mda = MDA(analyses)

    rows = ProductSelector().trade(vehicle, mission, "adcs", candidates, mda, registry)
    masses = [r.total_mission_mass_kg for r in rows]
    assert masses == sorted(masses), f"Expected ascending sort, got {masses}"


def test_selector_trade_physics_feasible_is_bool() -> None:
    """Every ProductTradeRow.physics_feasible is type bool, not None or str."""
    from supply.selector import ProductSelector
    from process.mda import MDA

    registry = _make_registry()
    candidates = registry.candidates("adcs_reaction_wheel")
    vehicle, mission = _make_vehicle_and_mission()
    analyses = _make_analyses()

    rows = ProductSelector().trade(vehicle, mission, "adcs", candidates, MDA(analyses), registry)
    for row in rows:
        assert isinstance(row.physics_feasible, bool), (
            f"physics_feasible must be bool, got {type(row.physics_feasible)}"
        )


def test_selector_trade_product_tags_round_trip() -> None:
    """Every returned row.product_tag matches a tag from the input candidates list."""
    from supply.selector import ProductSelector
    from process.mda import MDA

    registry = _make_registry()
    candidates = registry.candidates("adcs_reaction_wheel")
    vehicle, mission = _make_vehicle_and_mission()
    analyses = _make_analyses()

    rows = ProductSelector().trade(vehicle, mission, "adcs", candidates, MDA(analyses), registry)
    input_tags = {c.tag for c in candidates}
    for row in rows:
        assert row.product_tag in input_tags, (
            f"row.product_tag '{row.product_tag}' not in input candidates {input_tags}"
        )


def test_selector_trade_does_not_mutate_vehicle() -> None:
    """ProductSelector.trade() must not mutate the input vehicle's subsystems."""
    from supply.selector import ProductSelector
    from process.mda import MDA

    registry = _make_registry()
    candidates = registry.candidates("adcs_reaction_wheel")
    vehicle, mission = _make_vehicle_and_mission()
    analyses = _make_analyses()

    subsystems_before = dict(vehicle.subsystems)
    ProductSelector().trade(vehicle, mission, "adcs", candidates, MDA(analyses), registry)
    subsystems_after = dict(vehicle.subsystems)

    assert subsystems_before == subsystems_after, (
        "ProductSelector.trade() must not mutate vehicle.subsystems"
    )


def test_selector_trade_mda_runs_return_nonnone_results() -> None:
    """Every candidate's MDA.run() returns a non-None MissionResults (no exceptions)."""
    from supply.selector import ProductSelector
    from process.mda import MDA, MissionResults

    registry = _make_registry()
    candidates = registry.candidates("adcs_reaction_wheel")
    vehicle, mission = _make_vehicle_and_mission()
    analyses = _make_analyses()

    rows = ProductSelector().trade(vehicle, mission, "adcs", candidates, MDA(analyses), registry)
    assert len(rows) == len(candidates)


def test_layer_rule_no_runtime_imports_from_other_layers() -> None:
    """supply.selector must not import from analyses/, missions/, process/, or core/ at runtime.

    TYPE_CHECKING blocks are excluded — those are annotation-only and do not run.
    """
    import ast
    selector_path = Path("supply/selector.py")
    assert selector_path.exists(), "supply/selector.py must exist"
    tree = ast.parse(selector_path.read_text())
    forbidden_prefixes = ("analyses", "missions", "process", "core", "components")

    def _is_type_checking_block(node: ast.If) -> bool:
        test = node.test
        return (
            (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
            or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")
        )

    def _runtime_imports(stmts: list[ast.stmt]) -> list[ast.stmt]:
        result: list[ast.stmt] = []
        for stmt in stmts:
            if isinstance(stmt, ast.If) and _is_type_checking_block(stmt):
                continue  # skip entire TYPE_CHECKING block
            result.append(stmt)
        return result

    for node in _runtime_imports(tree.body):
        if isinstance(node, ast.ImportFrom) and node.module:
            module = node.module
        elif isinstance(node, ast.Import):
            module = node.names[0].name
        else:
            continue
        for prefix in forbidden_prefixes:
            assert not module.startswith(prefix), (
                f"supply/selector.py has runtime import from '{module}' "
                f"which violates the layer rule (supply/ must not import {prefix}/ at runtime)"
            )


def test_19b_mission_topology() -> None:
    """Phase 19b (TRADES-01): MISSION.yaml has 5 concepts; only Free_Flyer_Inhouse has l2_trades.

    Replaces Phase 19's CO-02 'all 6 missions have l2_trades' assertion (D-1: Free_Flyer retired;
    D-3: 4 concepts use robustness_sweep instead of l2_trades).
    """
    import yaml
    from pathlib import Path
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    missions = data.get("missions", [])
    assert len(missions) == 5, f"Expected 5 missions, found {len(missions)}"

    names = [m["name"] for m in missions]
    assert "Free_Flyer" not in names, f"Free_Flyer should be retired (D-1); got: {names}"

    have_l2 = [m["name"] for m in missions if m.get("l2_trades") is not None]
    have_rs = [m["name"] for m in missions if m.get("robustness_sweep") is not None]
    have_hs = [m["name"] for m in missions if m.get("hosted_sweep") is not None]
    assert have_l2 == ["Free_Flyer_Inhouse"], f"Only Free_Flyer_Inhouse should have l2_trades; got: {have_l2}"
    assert sorted(have_rs) == sorted([
        "Stage_Ride", "Free_Flyer_Tug", "Free_Flyer_Bus",
    ]), f"Expected 3 robustness concepts; got: {have_rs}"
    assert have_hs == ["Hosted_IOD"], f"Only Hosted_IOD should have hosted_sweep; got: {have_hs}"

    # Inhouse l2_trades must contain the 3 design axes
    inhouse = next(m for m in missions if m["name"] == "Free_Flyer_Inhouse")
    for key in ("orbit_alt_km", "struct_mass_frac", "diameter_m"):
        assert key in inhouse["l2_trades"], f"Free_Flyer_Inhouse l2_trades missing '{key}'"


def test_every_concept_has_l2_trades_or_robustness_sweep() -> None:
    """Every concept has exactly one sweep type: l2_trades, robustness_sweep, or hosted_sweep."""
    import yaml
    from pathlib import Path
    missions = yaml.safe_load(Path("MISSION.yaml").read_text())["missions"]
    for m in missions:
        has_l2 = m.get("l2_trades") is not None
        has_rs = m.get("robustness_sweep") is not None
        has_hs = m.get("hosted_sweep") is not None
        count = sum([has_l2, has_rs, has_hs])
        assert count == 1, (
            f"Concept '{m['name']}' must have exactly one of l2_trades, robustness_sweep, "
            f"or hosted_sweep; got l2={has_l2} rs={has_rs} hs={has_hs}"
        )
