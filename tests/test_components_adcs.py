from __future__ import annotations

"""Tests for components.adcs — ReactionWheel typed subclass (SUPPLY-01)."""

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


def test_reaction_wheel_is_component_subclass() -> None:
    """Test 1: ReactionWheel(tag='rw') is an instance of Component."""
    from components.adcs import ReactionWheel
    from components.base import Component

    rw = ReactionWheel(tag="rw")
    assert isinstance(rw, Component)


def test_reaction_wheel_avg_power_raises_when_unbound() -> None:
    """Test 2: Unbound ReactionWheel.avg_power_W raises UnboundComponentError."""
    from components.adcs import ReactionWheel
    from components.base import UnboundComponentError

    rw = ReactionWheel(tag="rw")
    with pytest.raises(UnboundComponentError):
        _ = rw.avg_power_W


def test_reaction_wheel_avg_power_from_product() -> None:
    """Test 3: Bound ReactionWheel.from_product returns correct avg_power_W."""
    from components.adcs import ReactionWheel

    product = _make_product(tag="rw_prod", avg_power_W=0.4)
    rw = ReactionWheel.from_product("rw", product)
    assert rw.avg_power_W == pytest.approx(0.4)


def test_reaction_wheel_all_performance_properties() -> None:
    """Test 4: Bound ReactionWheel returns peak_power_W, momentum_capacity_mNms, max_torque_mNm."""
    from components.adcs import ReactionWheel

    product = _make_product(
        tag="rw_prod",
        avg_power_W=0.4,
        peak_power_W=2.3,
        momentum_capacity_mNms=10.0,
        max_torque_mNm=0.5,
    )
    rw = ReactionWheel.from_product("rw", product)
    assert rw.peak_power_W == pytest.approx(2.3)
    assert rw.momentum_capacity_mNms == pytest.approx(10.0)
    assert rw.max_torque_mNm == pytest.approx(0.5)
