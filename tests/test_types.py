"""Unit tests for knowledge/types.py — Phase 13 UncertaintyModel dataclass."""
from __future__ import annotations

import dataclasses

import pytest


def test_uncertainty_model_imports() -> None:
    from analyses.types import UncertaintyModel
    assert UncertaintyModel is not None


def test_uncertainty_model_default_construction() -> None:
    from analyses.types import UncertaintyModel
    um = UncertaintyModel()
    assert um.eip_fpa_sigma_deg == 0.3
    assert um.eip_velocity_sigma_ms == 50.0
    assert um.eip_altitude_sigma_km == 2.0
    assert um.mass_sigma_pct == 3.0
    assert um.cd_sigma_pct == 5.0
    assert um.density_sigma_pct == 15.0
    assert um.mc_seed == 42


def test_uncertainty_model_has_seven_fields() -> None:
    from analyses.types import UncertaintyModel
    fields = {f.name for f in dataclasses.fields(UncertaintyModel)}
    expected = {
        "eip_fpa_sigma_deg",
        "eip_velocity_sigma_ms",
        "eip_altitude_sigma_km",
        "mass_sigma_pct",
        "cd_sigma_pct",
        "density_sigma_pct",
        "mc_seed",
    }
    assert fields == expected


def test_uncertainty_model_is_frozen() -> None:
    from analyses.types import UncertaintyModel
    um = UncertaintyModel()
    with pytest.raises(dataclasses.FrozenInstanceError):
        um.eip_fpa_sigma_deg = 0.5  # type: ignore[misc]


def test_uncertainty_model_custom_values() -> None:
    from analyses.types import UncertaintyModel
    um = UncertaintyModel(eip_fpa_sigma_deg=0.5, mc_seed=99)
    assert um.eip_fpa_sigma_deg == 0.5
    assert um.mc_seed == 99
    assert um.eip_velocity_sigma_ms == 50.0  # other fields keep defaults
