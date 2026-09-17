"""supply/registry.py — SupplyRegistry (Phase 19, SUPPLY-04).

Loads every data/catalogue/**/*.yaml file at construction. Skips root-level files
in catalogue_dir per CONTEXT.md Decision 1c. Provides O(1) product lookup by tag,
O(1) category lookup, and supplier health derivation.

Immutable after construction — public API is read-only.

Imports: stdlib + supply/base.py only. No analyses/, missions/, process/, core/.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from supply.base import (
    ExportClassification,
    InterfaceSpec,
    ProcurementStatus,
    Product,
    Supplier,
)


def _parse_interface(raw: dict[str, Any]) -> InterfaceSpec:
    return InterfaceSpec(
        mechanical=str(raw.get("mechanical", "")),
        electrical=str(raw.get("electrical", "")),
        data=str(raw.get("data", "")),
        thermal=raw.get("thermal"),
    )


class SupplyRegistry:
    """Immutable catalogue registry — loads at construction, serves from memory.

    Constructed once per process; safe to construct inside multiprocessing workers
    (deterministic load order via sorted(rglob)).
    """

    def __init__(self, catalogue_dir: Path) -> None:
        self._products: dict[str, Product] = {}
        self._by_category: dict[str, list[Product]] = {}
        self._suppliers: dict[str, Supplier] = {}
        self._load(catalogue_dir)

    def _load(self, catalogue_dir: Path) -> None:
        for path in sorted(catalogue_dir.rglob("*.yaml")):
            if path.parent == catalogue_dir:
                continue  # skip catalogue_dir/*.yaml root-level files (Decision 1c)
            self._load_file(path)

    def _load_file(self, path: Path) -> None:
        raw = yaml.safe_load(path.read_text())
        if not isinstance(raw, dict):
            return
        category = str(raw.get("category", path.parent.name))

        for sup_raw in raw.get("suppliers", []) or []:
            tag = str(sup_raw["tag"])
            if tag in self._suppliers:
                continue
            self._suppliers[tag] = Supplier(
                tag=tag,
                entity=str(sup_raw.get("entity", tag)),
                country=str(sup_raw.get("country", "unknown")),
                status=ProcurementStatus(sup_raw.get("status", "identified")),
                contact=sup_raw.get("contact"),
                last_contact_date=sup_raw.get("last_contact_date"),
                next_action=sup_raw.get("next_action"),
            )

        for p_raw in raw.get("products", []) or []:
            product = Product(
                tag=str(p_raw["tag"]),
                supplier_tag=str(p_raw.get("supplier_tag", "")),
                model=str(p_raw.get("model", "")),
                mass_kg=float(p_raw["mass_kg"]),
                volume_m3=float(p_raw.get("volume_m3", 0.0)),
                cost_gbp=float(p_raw.get("cost_gbp", 0.0)),
                lead_time_weeks=int(p_raw.get("lead_time_weeks", 0)),
                trl=int(p_raw.get("trl", 0)),
                export_classification=ExportClassification(
                    p_raw.get("export_classification", "EAR99")
                ),
                interface=_parse_interface(p_raw.get("interface", {}) or {}),
                performance=dict(p_raw.get("performance", {}) or {}),
                heritage=p_raw.get("heritage"),
                notes=p_raw.get("notes"),
            )
            self._products[product.tag] = product
            self._by_category.setdefault(category, []).append(product)

            sup_tag = product.supplier_tag
            if sup_tag and sup_tag not in self._suppliers:
                self._suppliers[sup_tag] = Supplier(
                    tag=sup_tag,
                    entity=sup_tag,
                    country="unknown",
                    status=ProcurementStatus.IDENTIFIED,
                )

    def product(self, tag: str) -> Product:
        try:
            return self._products[tag]
        except KeyError as exc:
            raise KeyError(f"SupplyRegistry: no product with tag '{tag}'") from exc

    def candidates(self, category: str, *, min_trl: int = 0) -> list[Product]:
        return [p for p in self._by_category.get(category, []) if p.trl >= min_trl]

    def all_suppliers(self) -> dict[str, Supplier]:
        return dict(self._suppliers)
