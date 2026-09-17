"""SUPPLY-01 closure tests: pipeline-built vehicles have default product-bound Components."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml


def _load_concept(architecture: str):  # type: ignore[return]
    from schema.mission_model import MissionConcept
    data = yaml.safe_load(Path("MISSION.yaml").read_text())
    entry = next(m for m in data["missions"] if m.get("architecture") == architecture)
    return MissionConcept(**entry)


@pytest.mark.parametrize("arch", [
    "stage_ride",
    "hosted_cubelab_iod",
    "free_flyer_tug",
    "free_flyer_bus",
    "free_flyer_inhouse",
])
def test_adcs_default_product_bound(arch: str) -> None:
    """SUPPLY-01: every pipeline-built vehicle has a product-bound adcs Component."""
    from process.run import _build_vehicle_from_concept
    concept = _load_concept(arch)
    vehicle = _build_vehicle_from_concept(concept)
    adcs = vehicle.subsystems.get("adcs")
    assert adcs is not None, f"adcs subsystem missing for {arch}"
    assert getattr(adcs, "product", None) is not None, (
        f"adcs product unbound for {arch}; expected a Product-backed Component"
    )


@pytest.mark.parametrize("arch", [
    "stage_ride",
    "hosted_cubelab_iod",
    "free_flyer_tug",
    "free_flyer_bus",
    "free_flyer_inhouse",
])
def test_tps_default_product_bound(arch: str) -> None:
    """SUPPLY-01: every pipeline-built vehicle has a product-bound tps Component."""
    from process.run import _build_vehicle_from_concept
    concept = _load_concept(arch)
    vehicle = _build_vehicle_from_concept(concept)
    tps = vehicle.subsystems.get("tps")
    assert tps is not None, f"tps subsystem missing for {arch}"
    assert getattr(tps, "product", None) is not None, (
        f"tps product unbound for {arch}; expected a Product-backed Component"
    )


@pytest.mark.parametrize("arch", [
    "free_flyer_tug",
    "free_flyer_bus",
    "free_flyer_inhouse",
])
def test_propulsion_default_product_bound(arch: str) -> None:
    """SUPPLY-01: free-flyer vehicles have a product-bound propulsion Component."""
    from process.run import _build_vehicle_from_concept
    concept = _load_concept(arch)
    vehicle = _build_vehicle_from_concept(concept)
    prop = vehicle.subsystems.get("propulsion")
    assert prop is not None, f"propulsion subsystem missing for {arch}"
    assert getattr(prop, "product", None) is not None, (
        f"propulsion product unbound for {arch}; expected a Product-backed Component"
    )


@pytest.mark.parametrize("arch,expected_adcs_tag", [
    ("stage_ride", "adcs_bundle_spin_representative"),
    ("hosted_cubelab_iod", "adcs_bundle_spin_representative"),
    ("free_flyer_tug", "adcs_bundle_3axis_representative"),
    ("free_flyer_bus", "adcs_bundle_3axis_representative"),
    ("free_flyer_inhouse", "adcs_bundle_3axis_representative"),
])
def test_adcs_product_tag_matches_default_map(arch: str, expected_adcs_tag: str) -> None:
    """SUPPLY-01: adcs product tag matches _DEFAULT_PRODUCTS_BY_ARCH for each architecture."""
    from process.run import _build_vehicle_from_concept
    concept = _load_concept(arch)
    vehicle = _build_vehicle_from_concept(concept)
    adcs = vehicle.subsystems.get("adcs")
    assert adcs is not None
    product = getattr(adcs, "product", None)
    assert product is not None
    assert product.tag == expected_adcs_tag, (
        f"{arch}: expected adcs product tag '{expected_adcs_tag}', "
        f"got '{product.tag}'"
    )
