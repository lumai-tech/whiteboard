"""Unit tests for knowledge/comms.py (PHYS-34)."""
from __future__ import annotations

import math

import pytest

from analyses.comms.comms import AVAILABLE_METHODS, link_margin, select_comms
from analyses.types import CommsResult

SAMPLE_CATALOGUE: list[dict[str, object]] = [
    {
        "link_type": "uhf",
        "name": "uhf-patch-trx",
        "mass_kg": 0.6,
        "avg_power_W": 1.5,
        "peak_power_W": 6.0,
        "freq_MHz": 435.0,
        "trl": 9,
    },
    {
        "link_type": "sband",
        "name": "sband-patch-trx",
        "mass_kg": 1.4,
        "avg_power_W": 4.0,
        "peak_power_W": 18.0,
        "freq_MHz": 2200.0,
        "trl": 8,
    },
]


class TestSelectComms:
    def test_returns_comms_result(self) -> None:
        r = select_comms("uhf", SAMPLE_CATALOGUE)
        assert isinstance(r, CommsResult)

    def test_uhf_selects_uhf_patch(self) -> None:
        r = select_comms("uhf", SAMPLE_CATALOGUE)
        assert r.component_name == "uhf-patch-trx"
        assert r.mass_kg == pytest.approx(0.6, rel=1e-9)
        assert r.freq_MHz == pytest.approx(435.0, rel=1e-9)
        assert r.trl == 9

    def test_sband_selects_sband_patch(self) -> None:
        r = select_comms("sband", SAMPLE_CATALOGUE)
        assert r.component_name == "sband-patch-trx"
        assert r.freq_MHz == pytest.approx(2200.0, rel=1e-9)
        assert r.peak_power_W == pytest.approx(18.0, rel=1e-9)

    def test_invalid_link_type_raises(self) -> None:
        with pytest.raises(ValueError, match="must be one of"):
            select_comms("xband", SAMPLE_CATALOGUE)

    def test_no_matching_entry_raises(self) -> None:
        cat_uhf_only: list[dict[str, object]] = [SAMPLE_CATALOGUE[0]]
        with pytest.raises(ValueError, match="no catalogue entry"):
            select_comms("sband", cat_uhf_only)

    def test_empty_catalogue_raises(self) -> None:
        with pytest.raises(ValueError, match="no catalogue entry"):
            select_comms("uhf", [])

    def test_first_matching_entry(self) -> None:
        # Two UHF entries — first wins.
        cat: list[dict[str, object]] = [
            {"link_type": "uhf", "name": "first", "mass_kg": 0.5,
             "avg_power_W": 1.0, "peak_power_W": 4.0, "freq_MHz": 437.0, "trl": 7},
            {"link_type": "uhf", "name": "second", "mass_kg": 0.7,
             "avg_power_W": 2.0, "peak_power_W": 8.0, "freq_MHz": 437.0, "trl": 8},
        ]
        r = select_comms("uhf", cat)
        assert r.component_name == "first"


class TestLinkMargin:
    def test_finite_real_value(self) -> None:
        m = link_margin(2200.0, 1000.0, 13.0, 5.0, 100_000.0)
        assert math.isfinite(m)

    def test_higher_eirp_increases_margin(self) -> None:
        m_low = link_margin(2200.0, 1000.0, 10.0, 5.0, 100_000.0)
        m_high = link_margin(2200.0, 1000.0, 20.0, 5.0, 100_000.0)
        assert m_high > m_low
        # 10 dB EIRP increase => 10 dB margin increase (closed-form check)
        assert (m_high - m_low) == pytest.approx(10.0, rel=1e-9)

    def test_higher_data_rate_decreases_margin(self) -> None:
        m_low_rate = link_margin(2200.0, 1000.0, 13.0, 5.0, 9600.0)
        m_high_rate = link_margin(2200.0, 1000.0, 13.0, 5.0, 96000.0)
        assert m_low_rate > m_high_rate
        # 10x rate increase => 10 dB margin decrease
        assert (m_low_rate - m_high_rate) == pytest.approx(10.0, rel=1e-9)

    def test_higher_range_decreases_margin(self) -> None:
        m_close = link_margin(2200.0, 500.0, 13.0, 5.0, 100_000.0)
        m_far = link_margin(2200.0, 5000.0, 13.0, 5.0, 100_000.0)
        assert m_close > m_far

    def test_zero_data_rate_raises(self) -> None:
        with pytest.raises(ValueError, match="data_rate_bps"):
            link_margin(2200.0, 1000.0, 13.0, 5.0, 0.0)

    def test_negative_data_rate_raises(self) -> None:
        with pytest.raises(ValueError, match="data_rate_bps"):
            link_margin(2200.0, 1000.0, 13.0, 5.0, -1.0)


class TestAvailableMethods:
    def test_registry_keys(self) -> None:
        assert set(AVAILABLE_METHODS.keys()) == {"select_comms", "link_margin", "link_budget"}

    def test_all_callable(self) -> None:
        for fn in AVAILABLE_METHODS.values():
            assert callable(fn)
