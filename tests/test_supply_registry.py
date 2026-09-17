"""Tests for SupplyRegistry (SUPPLY-04)."""
from __future__ import annotations

import pytest


def test_registry_constructs(catalogue_dir) -> None:  # type: ignore[no-untyped-def]
    from supply.registry import SupplyRegistry
    SupplyRegistry(catalogue_dir)


def test_product_electron_tag(registry) -> None:  # type: ignore[no-untyped-def]
    p = registry.product("rocketlab_electron")
    assert p.tag == "rocketlab_electron"


def test_product_electron_disposal_alt(registry) -> None:  # type: ignore[no-untyped-def]
    p = registry.product("rocketlab_electron")
    assert p.performance["stage_disposal"]["disposal_alt_km"] == 300


def test_product_electron_disposal_fpa(registry) -> None:  # type: ignore[no-untyped-def]
    p = registry.product("rocketlab_electron")
    assert p.performance["stage_disposal"]["nominal_disposal_fpa_deg"] == pytest.approx(-1.5)


def test_product_unknown_raises_key_error(registry) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(KeyError, match="unknown_tag_xyz"):
        registry.product("unknown_tag_xyz")


def test_candidates_reaction_wheel_count(registry) -> None:  # type: ignore[no-untyped-def]
    candidates = registry.candidates("adcs_reaction_wheel")
    assert len(candidates) >= 3
    for p in candidates:
        assert "avg_power_W" in p.performance
        assert "momentum_capacity_mNms" in p.performance


def test_candidates_adcs_bundle_modes(registry) -> None:  # type: ignore[no-untyped-def]
    bundles = registry.candidates("adcs_bundle")
    assert len(bundles) == 2
    modes = {p.performance["mode"] for p in bundles}
    assert modes == {"spin", "3axis"}


def test_candidates_min_trl_filter(registry) -> None:  # type: ignore[no-untyped-def]
    all_rw = registry.candidates("adcs_reaction_wheel")
    high_trl = registry.candidates("adcs_reaction_wheel", min_trl=8)
    assert len(high_trl) <= len(all_rw)
    for p in high_trl:
        assert p.trl >= 8


def test_all_suppliers_health(registry) -> None:  # type: ignore[no-untyped-def]
    from supply.base import Supplier
    suppliers = registry.all_suppliers()
    assert len(suppliers) >= 3
    for sup in suppliers.values():
        assert isinstance(sup, Supplier)
        assert sup.health in {"GREEN", "AMBER", "RED"}


def test_no_public_mutation_methods(registry) -> None:  # type: ignore[no-untyped-def]
    for name in dir(registry):
        if name.startswith(("add_", "set_", "register_")):
            assert name.startswith("_"), f"SupplyRegistry should not expose public mutation method: {name}"


def test_candidates_launch_vehicle_count(registry) -> None:  # type: ignore[no-untyped-def]
    lvs = registry.candidates("launch_vehicle")
    assert len(lvs) >= 4
    tags = {p.tag for p in lvs}
    assert "rocketlab_electron" in tags


def test_root_level_files_skipped(catalogue_dir) -> None:  # type: ignore[no-untyped-def]
    from pathlib import Path
    from supply.registry import SupplyRegistry

    skip_file = catalogue_dir / "_phase19_skip_test.yaml"
    skip_file.write_text("category: launch_vehicle\nproducts:\n  - tag: _skip_test_product\n    supplier_tag: x\n    model: X\n    mass_kg: 0.0\n    volume_m3: 0.0\n    cost_gbp: 0.0\n    lead_time_weeks: 0\n    trl: 0\n    export_classification: EAR99\n    interface:\n      mechanical: x\n      electrical: x\n      data: x\n    performance: {}\n")
    try:
        r = SupplyRegistry(catalogue_dir)
        with pytest.raises(KeyError):
            r.product("_skip_test_product")
    finally:
        if skip_file.exists():
            skip_file.unlink()
