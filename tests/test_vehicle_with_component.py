from __future__ import annotations

"""Tests for Vehicle.with_component() + CONTEXT.md Decision 3 enforcement (SUPPLY-01)."""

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


def _make_vehicle():  # type: ignore[return]
    from core.vehicle import Geometry, Payload, Vehicle
    return Vehicle(
        tag="stage_ride",
        geometry=Geometry(diameter_m=0.50, length_m=0.65, Cd=1.05),
        payload=Payload(
            mass_kg=10.0,
            volume_m3=0.001,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )


def test_with_component_returns_new_vehicle() -> None:
    """Test 1: Vehicle.with_component(role, component) returns a NEW Vehicle (identity check)."""
    from components.base import Component

    v = _make_vehicle()
    product = _make_product(tag="adcs_prod", mass_kg=0.130)
    component = Component.from_product("adcs", product)
    v2 = v.with_component("adcs", component)
    assert v2 is not v


def test_with_component_original_unchanged() -> None:
    """Test 2: Original vehicle subsystems unchanged after with_component."""
    from components.base import Component

    v = _make_vehicle()
    product = _make_product(tag="adcs_prod", mass_kg=0.130)
    component = Component.from_product("adcs", product)
    v2 = v.with_component("adcs", component)
    assert "adcs" not in v.subsystems


def test_with_component_new_vehicle_has_component() -> None:
    """Test 3: v2.subsystems['adcs'] IS the exact component instance passed in."""
    from components.base import Component

    v = _make_vehicle()
    product = _make_product(tag="adcs_prod", mass_kg=0.130)
    component = Component.from_product("adcs", product)
    v2 = v.with_component("adcs", component)
    assert v2.subsystems["adcs"] is component


def test_with_component_total_dry_mass() -> None:
    """Test 4: v2.total_dry_mass_kg() equals payload.mass_kg + product.mass_kg."""
    from components.base import Component

    v = _make_vehicle()
    product = _make_product(tag="adcs_prod", mass_kg=0.130)
    component = Component.from_product("adcs", product)
    v2 = v.with_component("adcs", component)
    expected = v.payload.mass_kg + product.mass_kg
    assert v2.total_dry_mass_kg() == pytest.approx(expected)


def test_with_component_twice_binds_both() -> None:
    """Test 5: Calling with_component twice binds both roles independently."""
    from components.base import Component

    v = _make_vehicle()
    product1 = _make_product(tag="adcs_prod", mass_kg=0.130)
    product2 = _make_product(tag="comms_prod", mass_kg=0.150)
    component1 = Component.from_product("adcs", product1)
    component2 = Component.from_product("comms", product2)
    v2 = v.with_component("adcs", component1)
    v3 = v2.with_component("comms", component2)
    assert "adcs" in v3.subsystems
    assert "comms" in v3.subsystems
    assert v3.subsystems["adcs"] is component1
    assert v3.subsystems["comms"] is component2


def test_no_components_reference_in_core_vehicle() -> None:
    """Test 6 (CONTEXT.md Decision 3): core/vehicle.py MUST NOT reference 'components'."""
    from pathlib import Path

    src = Path("core/vehicle.py").read_text()
    # Strip comments to avoid false positives from explanatory prose.
    code_lines = [
        line for line in src.splitlines()
        if not line.lstrip().startswith("#")
    ]
    code = "\n".join(code_lines)
    assert "components" not in code, (
        "CONTEXT.md Decision 3 violated: core/vehicle.py references 'components' "
        "(via import, importlib, or otherwise). The components/ package must remain "
        "invisible to core/vehicle.py."
    )
