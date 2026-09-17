"""Phase 25 / D-06 — TPS catalogue schema validation."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml


_CATALOGUE_PATH = Path("data/catalogue/tps/ablative_materials.yaml")
_L2_CATALOGUE_PATH = Path("data/catalogue/tps/l2_material_kinetics.yaml")
_REQUIRED_KEYS = [
    "material", "density_g_cm3", "h_abl_MJ_kg", "rec_rate_um_s",
    "trl", "heritage", "l1_available", "status",
]


@pytest.fixture
def catalogue() -> dict:
    return yaml.safe_load(_CATALOGUE_PATH.read_text())


def test_catalogue_loads(catalogue: dict) -> None:
    assert isinstance(catalogue, dict)
    assert catalogue.get("category") == "tps_ablative"
    assert isinstance(catalogue.get("products"), list)


def test_catalogue_has_nine_products(catalogue: dict) -> None:
    assert len(catalogue["products"]) == 9


def test_every_product_has_d06_required_keys(catalogue: dict) -> None:
    for product in catalogue["products"]:
        tag = product.get("tag", "<unknown>")
        for key in _REQUIRED_KEYS:
            assert key in product, f"product {tag!r} missing D-06 key {key!r}"


def test_harlem_l1_available_and_baseline(catalogue: dict) -> None:
    harlem_list = [p for p in catalogue["products"] if p.get("tag") == "harlem"]
    assert len(harlem_list) == 1, "exactly one HARLEM entry expected"
    h = harlem_list[0]
    assert h["l1_available"] is True
    assert h["status"] == "baseline"
    assert h["material"] == "HARLEM"


def test_harlem_locked_d03_values(catalogue: dict) -> None:
    h = [p for p in catalogue["products"] if p.get("tag") == "harlem"][0]
    assert abs(h["density_g_cm3"] - 0.27) < 1e-3
    assert abs(h["h_abl_MJ_kg"] - 417.0) < 1e-2
    assert abs(h["rec_rate_um_s"] - 48.0) < 1e-2


def test_harlem_nested_performance_preserved(catalogue: dict) -> None:
    """DB/KB compatibility — nested performance: keys still readable by analyses/structures/thermal.py."""
    h = [p for p in catalogue["products"] if p.get("tag") == "harlem"][0]
    perf = h.get("performance", {})
    assert perf.get("density_kg_m3") == 270
    assert perf.get("H_abl_J_kg") == 417000000
    assert perf.get("emissivity") == 0.88
    assert perf.get("bondline_allowable_temperature_k") == 523.15
    assert perf.get("payload_temperature_limit_k") == 310.0


def test_l2_kinetics_placeholder_catalogue_has_expected_material_keys() -> None:
    payload = yaml.safe_load(_L2_CATALOGUE_PATH.read_text())
    assert isinstance(payload, dict)
    assert payload.get("schema_version") == "1.0"
    materials = payload.get("materials")
    assert isinstance(materials, dict)
    for key in ("HARLEM", "ZURAM", "ASTERM", "P50"):
        assert key in materials


def test_active_tps_candidates_have_current_physics_fields() -> None:
    payload = yaml.safe_load(_CATALOGUE_PATH.read_text())
    assert isinstance(payload, dict)
    products = payload.get("products")
    assert isinstance(products, list)
    by_material = {
        str(product.get("material")): product
        for product in products
        if isinstance(product, dict)
    }
    required_materials = ("HARLEM", "ZURAM", "ASTERM", "P50")
    required_perf = (
        "density_kg_m3",
        "k_W_mK",
        "cp_J_kgK",
        "H_abl_J_kg",
        "emissivity",
        "min_gauge_m",
        "bondline_m",
        "bondline_allowable_temperature_k",
        "payload_temperature_limit_k",
    )

    for material in required_materials:
        assert material in by_material, f"{material} must exist in TPS catalogue"
        entry = by_material[material]
        perf = entry.get("performance")
        assert isinstance(perf, dict), f"{material} must expose performance block"
        for key in required_perf:
            assert key in perf, f"{material} missing physics field {key}"
            assert perf[key] is not None, f"{material} has null physics field {key}"
        assert entry.get("rec_rate_um_s") is not None, f"{material} missing rec_rate_um_s"


def test_new_material_locked_reference_values() -> None:
    payload = yaml.safe_load(_CATALOGUE_PATH.read_text())
    assert isinstance(payload, dict)
    products = payload.get("products")
    assert isinstance(products, list)
    by_material = {
        str(product.get("material")): product
        for product in products
        if isinstance(product, dict)
    }

    zuram = by_material["ZURAM"]
    assert abs(float(zuram["density_g_cm3"]) - 0.38) < 1e-6
    assert abs(float(zuram["h_abl_MJ_kg"]) - 318.0) < 1e-6
    assert abs(float(zuram["rec_rate_um_s"]) - 43.0) < 1e-6
    assert float(zuram["performance"]["surface_T_K"]) == 3200.0

    asterm = by_material["ASTERM"]
    assert abs(float(asterm["density_g_cm3"]) - 0.35) < 1e-6
    assert abs(float(asterm["h_abl_MJ_kg"]) - 464.3) < 1e-6
    assert abs(float(asterm["rec_rate_um_s"]) - 32.0) < 1e-6
    assert float(asterm["performance"]["surface_T_K"]) == 2775.0

    p50 = by_material["P50"]
    assert abs(float(p50["density_g_cm3"]) - 0.273) < 1e-6
    assert abs(float(p50["h_abl_MJ_kg"]) - 120.0) < 1e-6
    assert abs(float(p50["rec_rate_um_s"]) - 89.0) < 1e-6
    assert float(p50["performance"]["surface_T_K"]) == 2488.0
