"""Schema validation for every product in data/catalogue/**/*.yaml (SUPPLY-04)."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import yaml
import pytest


_CATALOGUE_ROOT = Path("data/catalogue")
_KNOWN_CATEGORIES = {
    "adcs_bundle",
    "adcs_reaction_wheel",
    "comms_uhf",
    "comms_sband",
    "propulsion_cold_gas",
    "propulsion_monoprop",
    "tps_ablative",
    "launch_vehicle",
}


def _catalogue_files() -> list[Path]:
    """Supply-catalogue YAMLs only.

    Phase 27 (Plan 27-02) introduced a new v6 ``programme/`` subtree under
    ``data/catalogue/`` for programme-level metadata (capability_staircase,
    operator_posture). Those files follow a different schema (no ``category``,
    no ``products``) and are validated by tests/test_catalogue_v6_tree.py.
    The supply-product schema tests below scope to supply subdirectories
    only (adcs/, comms/, launch/, propulsion/, tps/).
    """
    _SUPPLY_SUBDIRS = {"adcs", "comms", "launch", "propulsion", "tps"}
    candidates = (
        p for p in _CATALOGUE_ROOT.rglob("*.yaml")
        if p.parent != _CATALOGUE_ROOT
        and any(part in _SUPPLY_SUBDIRS for part in p.parts)
    )
    product_catalogues: list[Path] = []
    for path in candidates:
        payload = yaml.safe_load(path.read_text()) or {}
        if isinstance(payload, dict) and isinstance(payload.get("products"), list):
            product_catalogues.append(path)
    return sorted(product_catalogues)


def test_catalogue_yaml_parseable() -> None:
    files = _catalogue_files()
    assert len(files) >= 11, f"Expected at least 11 catalogue files, found {len(files)}"
    for path in files:
        with path.open() as f:
            data = yaml.safe_load(f)
        assert isinstance(data, dict), f"{path} did not parse to a dict"


def test_catalogue_yaml_known_category() -> None:
    for path in _catalogue_files():
        with path.open() as f:
            data = yaml.safe_load(f)
        category = data.get("category")
        assert category in _KNOWN_CATEGORIES, (
            f"{path}: unknown category '{category}'. Expected one of {_KNOWN_CATEGORIES}"
        )


def test_catalogue_products_have_required_fields() -> None:
    from supply.base import Product
    required_fields = {
        f.name for f in dataclasses.fields(Product)
        if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING  # type: ignore[misc]
    }
    for path in _catalogue_files():
        with path.open() as f:
            data = yaml.safe_load(f)
        for p in data.get("products", []) or []:
            for field_name in required_fields:
                assert field_name in p, (
                    f"{path}: product '{p.get('tag', '?')}' missing required field '{field_name}'"
                )


def test_catalogue_export_classifications_valid() -> None:
    from supply.base import ExportClassification
    valid_values = {e.value for e in ExportClassification}
    for path in _catalogue_files():
        with path.open() as f:
            data = yaml.safe_load(f)
        for p in data.get("products", []) or []:
            ec = p.get("export_classification")
            assert ec in valid_values, (
                f"{path}: product '{p.get('tag', '?')}' has invalid export_classification '{ec}'"
            )


def test_catalogue_product_tags_unique() -> None:
    seen: dict[str, Path] = {}
    for path in _catalogue_files():
        with path.open() as f:
            data = yaml.safe_load(f)
        for p in data.get("products", []) or []:
            tag = p.get("tag")
            assert tag not in seen, (
                f"Duplicate product tag '{tag}' in {path} (first seen in {seen[tag]})"
            )
            seen[tag] = path


def test_rocketlab_electron_parity() -> None:
    path = _CATALOGUE_ROOT / "launch" / "rocketlab_electron.yaml"
    with path.open() as f:
        data = yaml.safe_load(f)
    products = {p["tag"]: p for p in data.get("products", [])}
    assert "rocketlab_electron" in products
    sd = products["rocketlab_electron"]["performance"]["stage_disposal"]
    assert sd["disposal_alt_km"] == 300
    assert sd["nominal_disposal_fpa_deg"] == pytest.approx(-1.5)


def test_catalogue_interface_has_required_keys() -> None:
    for path in _catalogue_files():
        with path.open() as f:
            data = yaml.safe_load(f)
        for p in data.get("products", []) or []:
            iface = p.get("interface", {}) or {}
            for key in ("mechanical", "electrical", "data"):
                assert key in iface, (
                    f"{path}: product '{p.get('tag', '?')}' interface missing key '{key}'"
                )
