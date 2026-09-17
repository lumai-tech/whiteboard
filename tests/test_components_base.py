from __future__ import annotations

"""Tests for components.base — Component base class + UnboundComponentError (SUPPLY-01)."""

import pytest


def _make_product(
    tag: str = "test_product",
    avg_power_W: float = 0.4,
    peak_power_W: float = 2.3,
    momentum_capacity_mNms: float = 10.0,
    max_torque_mNm: float = 0.5,
    mass_kg: float = 0.185,
):  # type: ignore[return]
    from supply.base import (
        ExportClassification, InterfaceSpec, Product,
    )
    return Product(
        tag=tag, supplier_tag="sup", model="M",
        mass_kg=mass_kg, volume_m3=1e-4, cost_gbp=1000.0,
        lead_time_weeks=10, trl=7,
        export_classification=ExportClassification.EAR99,
        interface=InterfaceSpec(mechanical="m", electrical="e", data="d"),
        performance={
            "avg_power_W": avg_power_W,
            "peak_power_W": peak_power_W,
            "momentum_capacity_mNms": momentum_capacity_mNms,
            "max_torque_mNm": max_torque_mNm,
        },
    )


def test_unbound_component_error_is_runtime_error() -> None:
    """Test 1: UnboundComponentError is a subclass of RuntimeError."""
    from components.base import UnboundComponentError

    assert issubclass(UnboundComponentError, RuntimeError)


def test_component_mass_kg_raises_when_no_product() -> None:
    """Test 2: Component(tag='t') with product=None raises UnboundComponentError on .mass_kg."""
    from components.base import Component, UnboundComponentError

    c = Component(tag="t")
    with pytest.raises(UnboundComponentError) as exc_info:
        _ = c.mass_kg
    assert "Component 't' has no product bound" in str(exc_info.value)


def test_component_performance_raises_when_no_product() -> None:
    """Test 3: Component(tag='t') with product=None raises UnboundComponentError on .performance."""
    from components.base import Component, UnboundComponentError

    c = Component(tag="t")
    with pytest.raises(UnboundComponentError):
        _ = c.performance


def test_component_from_product_binds_correctly() -> None:
    """Test 4: Component.from_product('rw', product) returns Component with correct tag and product."""
    from components.base import Component

    product = _make_product(tag="rw_product", mass_kg=0.130)
    c = Component.from_product("rw", product)
    assert c.tag == "rw"
    assert c.product is product
    assert c.mass_kg == pytest.approx(0.130)


def test_component_performance_returns_dict_when_bound() -> None:
    """Test 5: Component.performance returns product.performance dict when bound."""
    from components.base import Component

    product = _make_product(tag="test", avg_power_W=1.5)
    c = Component.from_product("comp", product)
    perf = c.performance
    assert isinstance(perf, dict)
    assert perf["avg_power_W"] == pytest.approx(1.5)
