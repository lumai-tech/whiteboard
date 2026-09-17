"""T3 recovery requirement synthesis contracts."""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from process.platform.entry_descent_context import resolve_entry_descent_context
from process.platform.entry_descent_recovery_requirements import compile_recovery_requirements
from schema.entry_descent import EntryDescentRunSelection

_ROOT = Path(__file__).resolve().parents[2]


def _context(recovery_package_id: str, *, root: Path = _ROOT):
    return resolve_entry_descent_context(
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id="falcon9_transporter",
            recovery_package_id=recovery_package_id,
        ),
        root=root,
    )


def test_reviewed_package_compiles_exact_geometry_and_retains_the_boundary_domain() -> None:
    resolved = _context("synthetic:koonibba_region_demo_v0")
    compiled = compile_recovery_requirements(resolved)

    assert compiled.result.identity == resolved.context.identity
    assert compiled.recovery_area == resolved.recovery_inputs.recovery_area
    assert compiled.recovery_area.area_id == "synthetic:koonibba_region_demo_v0"
    assert len(compiled.recovery_area.permitted_polygon) == 4
    assert len(compiled.recovery_area.exclusion_polygons) == 1
    assert compiled.interface_boundary_domain.status == "derived"
    assert len(compiled.interface_boundary_domain.vertices) == 8
    assert [level.state for level in compiled.result.levels] == [
        "available",
        "available",
        "available",
        "available",
        "available",
        "not_derived",
    ]
    ellipse = next(
        quantity
        for quantity in compiled.result.levels[3].quantities
        if quantity.label == "required circular landing-ellipse semi-axis"
    )
    heading = next(
        quantity
        for quantity in compiled.result.levels[4].quantities
        if quantity.label == "interface ground-track heading"
    )
    assert 0.0 < ellipse.interval.lower < 13_676.0
    assert heading.interval.lower < heading.interval.upper
    assert "ground-track bearing" in heading.confidence_basis


def test_selected_recovery_package_changes_every_t3_requirement_input() -> None:
    koonibba = compile_recovery_requirements(_context("synthetic:koonibba_region_demo_v0"))
    azores = compile_recovery_requirements(_context("synthetic:azores_region_demo_v0"))

    assert koonibba.result.identity.run_id != azores.result.identity.run_id
    assert koonibba.recovery_area.area_id != azores.recovery_area.area_id
    assert koonibba.interface_boundary_domain.vertices != azores.interface_boundary_domain.vertices
    assert koonibba.result.levels[2].quantities != azores.result.levels[2].quantities


def test_open_recovery_geometry_blocks_without_borrowing_a_synthetic_package(tmp_path: Path) -> None:
    shutil.copytree(_ROOT / "data", tmp_path / "data")
    package_path = tmp_path / "data/catalogue/recovery/entry_descent_packages.yaml"
    packages = yaml.safe_load(package_path.read_text())
    packages["recovery_packages"] = [
        {
            "id": "open:koonibba_region_australia",
            "display_name": "Open Koonibba recovery package",
            "maturity": "open",
            "scenario_keys": ["hosted_reentry"],
            "body_ids": ["reentry_cubesat"],
            "scenario_path": "data/scenarios/hosted_reentry.controlled_land_recovery.yaml",
        }
    ]
    packages["default_selection"]["recovery_package_id"] = "open:koonibba_region_australia"
    package_path.write_text(yaml.safe_dump(packages, sort_keys=False))

    compiled = compile_recovery_requirements(_context("open:koonibba_region_australia", root=tmp_path))

    assert compiled.recovery_area.status == "open"
    assert compiled.interface_boundary_domain.status == "blocked_recovery_geometry_open"
    assert not compiled.interface_boundary_domain.vertices
    assert all(level.state == "blocked" for level in compiled.result.levels[:5])
    assert all(not level.quantities for level in compiled.result.levels)


def test_non_open_package_with_missing_assumption_is_explicitly_blocked(tmp_path: Path) -> None:
    shutil.copytree(_ROOT / "data", tmp_path / "data")
    package_path = tmp_path / "data/catalogue/recovery/entry_descent_packages.yaml"
    packages = yaml.safe_load(package_path.read_text())
    del packages["recovery_packages"][0]["interface_heading_policy"]
    package_path.write_text(yaml.safe_dump(packages, sort_keys=False))

    compiled = compile_recovery_requirements(_context("synthetic:koonibba_region_demo_v0", root=tmp_path))

    assert compiled.result.levels[2].state == "available"
    assert compiled.result.levels[3].state == "blocked"
    assert "interface-heading policy" in (compiled.result.levels[4].blocked_reason or "")
