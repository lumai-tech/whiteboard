"""Unit tests for knowledge/adcs.py (PHYS-33)."""
from __future__ import annotations

import pytest

from analyses.adcs.adcs import AVAILABLE_METHODS, select_adcs
from analyses.types import AdcsResult

SAMPLE_CATALOGUE: list[dict[str, object]] = [
    {
        "mode": "spin",
        "name": "magnetorquer-set",
        "mass_kg": 1.5,
        "avg_power_W": 2.0,
        "peak_power_W": 5.0,
        "trl": 8,
    },
    {
        "mode": "3axis",
        "name": "rw-star-tracker-bundle",
        "mass_kg": 5.2,
        "avg_power_W": 8.0,
        "peak_power_W": 18.0,
        "trl": 7,
    },
]


class TestSelectAdcs:
    def test_returns_adcs_result(self) -> None:
        r = select_adcs("spin", SAMPLE_CATALOGUE)
        assert isinstance(r, AdcsResult)

    def test_spin_mode_selects_magnetorquer(self) -> None:
        r = select_adcs("spin", SAMPLE_CATALOGUE)
        assert r.component_name == "magnetorquer-set"
        assert r.mass_kg == pytest.approx(1.5, rel=1e-9)
        assert r.avg_power_W == pytest.approx(2.0, rel=1e-9)
        assert r.peak_power_W == pytest.approx(5.0, rel=1e-9)
        assert r.trl == 8

    def test_3axis_mode_selects_rw_bundle(self) -> None:
        r = select_adcs("3axis", SAMPLE_CATALOGUE)
        assert r.component_name == "rw-star-tracker-bundle"
        assert r.mass_kg == pytest.approx(5.2, rel=1e-9)
        assert r.peak_power_W == pytest.approx(18.0, rel=1e-9)

    def test_first_matching_entry_returned(self) -> None:
        cat: list[dict[str, object]] = [
            {"mode": "spin", "name": "first", "mass_kg": 1.0,
             "avg_power_W": 1.0, "peak_power_W": 2.0, "trl": 5},
            {"mode": "spin", "name": "second", "mass_kg": 2.0,
             "avg_power_W": 2.0, "peak_power_W": 4.0, "trl": 6},
        ]
        r = select_adcs("spin", cat)
        assert r.component_name == "first"

    def test_invalid_mode_raises_valueerror(self) -> None:
        with pytest.raises(ValueError, match="must be one of"):
            select_adcs("gravity_gradient", SAMPLE_CATALOGUE)

    def test_no_matching_entry_raises_valueerror(self) -> None:
        cat_no_3axis: list[dict[str, object]] = [
            {"mode": "spin", "name": "only-spin", "mass_kg": 1.0,
             "avg_power_W": 1.0, "peak_power_W": 2.0, "trl": 5},
        ]
        with pytest.raises(ValueError, match="no catalogue entry"):
            select_adcs("3axis", cat_no_3axis)

    def test_empty_catalogue_raises_valueerror(self) -> None:
        with pytest.raises(ValueError, match="no catalogue entry"):
            select_adcs("spin", [])

    def test_missing_optional_fields_default_to_zero(self) -> None:
        cat: list[dict[str, object]] = [
            {"mode": "spin", "name": "minimal", "mass_kg": 1.0,
             "avg_power_W": 1.5, "trl": 4},
        ]
        r = select_adcs("spin", cat)
        assert r.peak_power_W == 0.0
        assert r.component_name == "minimal"


class TestAvailableMethods:
    def test_registry_contains_select_adcs(self) -> None:
        assert "select_adcs" in AVAILABLE_METHODS
        assert callable(AVAILABLE_METHODS["select_adcs"])
