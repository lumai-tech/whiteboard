from __future__ import annotations

"""Tests for supply.base — ProcurementStatus, ExportClassification, Product, InterfaceSpec, Supplier."""

import pytest


def test_procurement_status_values() -> None:
    from supply.base import ProcurementStatus

    assert ProcurementStatus.IDENTIFIED.value == "identified"
    assert ProcurementStatus.ENGAGED.value == "engaged"
    assert ProcurementStatus.QUOTED.value == "quoted"
    assert ProcurementStatus.CONTRACTED.value == "contracted"
    assert ProcurementStatus.DELIVERED.value == "delivered"


def test_export_classification_values() -> None:
    from supply.base import ExportClassification

    assert ExportClassification.EAR99.value == "EAR99"
    assert ExportClassification.ECCN_5E002.value == "ECCN_5E002"
    assert ExportClassification.ITAR_USML.value == "ITAR_USML"
    assert ExportClassification.UK_ML.value == "UK_ML"
    assert ExportClassification.DUAL_USE.value == "dual_use"


def test_product_is_frozen() -> None:
    import dataclasses

    from supply.base import (
        ExportClassification,
        InterfaceSpec,
        Product,
    )

    p = Product(
        tag="t1",
        supplier_tag="sup1",
        model="M1",
        mass_kg=1.0,
        volume_m3=1e-4,
        cost_gbp=1000.0,
        lead_time_weeks=10,
        trl=7,
        export_classification=ExportClassification.EAR99,
        interface=InterfaceSpec(mechanical="m", electrical="e", data="d"),
        performance={"avg_power_W": 1.0},
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.mass_kg = 99.0  # type: ignore[misc]


def test_interface_spec_default_thermal() -> None:
    import dataclasses

    from supply.base import InterfaceSpec

    spec = InterfaceSpec(mechanical="m", electrical="e", data="d")
    assert spec.thermal is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.mechanical = "changed"  # type: ignore[misc]


def test_supplier_health_identified_is_red() -> None:
    from supply.base import ProcurementStatus, Supplier

    s = Supplier(tag="t", entity="T", country="UK", status=ProcurementStatus.IDENTIFIED)
    assert s.health == "RED"


def test_supplier_health_engaged_is_amber() -> None:
    from supply.base import ProcurementStatus, Supplier

    s = Supplier(tag="t", entity="T", country="UK", status=ProcurementStatus.ENGAGED)
    assert s.health == "AMBER"


def test_supplier_health_quoted_is_amber() -> None:
    from supply.base import ProcurementStatus, Supplier

    s = Supplier(tag="t", entity="T", country="UK", status=ProcurementStatus.QUOTED)
    assert s.health == "AMBER"


def test_supplier_health_contracted_is_green() -> None:
    from supply.base import ProcurementStatus, Supplier

    s = Supplier(tag="t", entity="T", country="UK", status=ProcurementStatus.CONTRACTED)
    assert s.health == "GREEN"


def test_supplier_health_delivered_is_green() -> None:
    from supply.base import ProcurementStatus, Supplier

    s = Supplier(tag="t", entity="T", country="UK", status=ProcurementStatus.DELIVERED)
    assert s.health == "GREEN"


def test_supplier_products_default_empty_and_mutable() -> None:
    from supply.base import ProcurementStatus, Supplier

    s = Supplier(tag="t", entity="T", country="UK", status=ProcurementStatus.IDENTIFIED)
    assert s.products == []
    # Supplier is mutable — append should succeed without error
    from supply.base import ExportClassification, InterfaceSpec, Product

    p = Product(
        tag="p1",
        supplier_tag="t",
        model="M1",
        mass_kg=0.5,
        volume_m3=5e-5,
        cost_gbp=500.0,
        lead_time_weeks=8,
        trl=6,
        export_classification=ExportClassification.EAR99,
        interface=InterfaceSpec(mechanical="m", electrical="e", data="d"),
        performance={},
    )
    s.products.append(p)
    assert len(s.products) == 1
