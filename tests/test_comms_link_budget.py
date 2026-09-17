"""Unit tests for knowledge/comms.py link_budget() (VIS-04 / Phase 14)."""
from __future__ import annotations

import math

import pytest

from analyses.comms.comms import link_budget


# ── Representative UHF inputs ─────────────────────────────────────────────
# UHF 437.5 MHz, 1W (0.0 dBW), ground_gain_dBi=12, noise_temp_K=290, bw=12500 Hz
# Slant ranges: 5° elevation ≈ 2290 km (test fixture from PLAN), 30° elevation ≈ 800 km
# Note: actual 5° slant range for 400 km orbit is ~1804 km; test uses 2290 km per spec
_UHF_FREQ_HZ     = 437.5e6
_SLANT_5DEG_M    = 2_290_000.0   # slant range (m) used in spec fixture
_SLANT_30DEG_M   =   800_000.0   # slant range (m) at ~30° elevation, 400 km orbit
_TX_POWER_1W_DBW = 0.0            # dBW = 10*log10(1.0 W)
_TX_GAIN_DBi     = 2.1
_RX_GAIN_DBi     = 12.0
_NOISE_TEMP_K    = 290.0
_BANDWIDTH_HZ    = 12_500.0


class TestLinkBudget:
    def test_returns_float(self) -> None:
        cn = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                         _UHF_FREQ_HZ, _SLANT_5DEG_M, _BANDWIDTH_HZ)
        assert isinstance(cn, float)
        assert math.isfinite(cn)

    def test_higher_power_increases_margin(self) -> None:
        cn_low  = link_budget(0.0, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                               _UHF_FREQ_HZ, _SLANT_5DEG_M, _BANDWIDTH_HZ)
        cn_high = link_budget(10.0, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                               _UHF_FREQ_HZ, _SLANT_5DEG_M, _BANDWIDTH_HZ)
        assert cn_high > cn_low
        assert (cn_high - cn_low) == pytest.approx(10.0, rel=1e-9)

    def test_longer_range_decreases_margin(self) -> None:
        cn_close = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                                _UHF_FREQ_HZ, 500_000.0, _BANDWIDTH_HZ)
        cn_far   = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                                _UHF_FREQ_HZ, 2_000_000.0, _BANDWIDTH_HZ)
        assert cn_close > cn_far

    def test_higher_frequency_decreases_margin(self) -> None:
        # Higher frequency => more free-space path loss
        cn_uhf  = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                               437.5e6, _SLANT_5DEG_M, _BANDWIDTH_HZ)
        cn_sband = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                                2200.0e6, _SLANT_5DEG_M, _BANDWIDTH_HZ)
        assert cn_uhf > cn_sband

    def test_polarisation_loss_mandatory_default_3dB(self) -> None:
        # Default polarisation_loss_dB=3.0; explicitly passing 0 increases margin by 3 dB
        cn_default = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                                  _UHF_FREQ_HZ, _SLANT_5DEG_M, _BANDWIDTH_HZ)
        cn_no_pol  = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, _NOISE_TEMP_K,
                                  _UHF_FREQ_HZ, _SLANT_5DEG_M, _BANDWIDTH_HZ, polarisation_loss_dB=0.0)
        assert (cn_no_pol - cn_default) == pytest.approx(3.0, rel=1e-9)

    def test_g_over_t_is_not_numeric_ratio(self) -> None:
        # G/T = rx_gain_dBi - 10*log10(noise_temp_K) in dBK^-1 — NOT G/T_s numerically.
        # Verify: doubling noise_temp_K reduces C/N by ~3 dB (10*log10(2) ≈ 3.01 dB)
        cn_290 = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, 290.0,
                              _UHF_FREQ_HZ, _SLANT_5DEG_M, _BANDWIDTH_HZ)
        cn_580 = link_budget(_TX_POWER_1W_DBW, _TX_GAIN_DBi, _RX_GAIN_DBi, 580.0,
                              _UHF_FREQ_HZ, _SLANT_5DEG_M, _BANDWIDTH_HZ)
        assert (cn_290 - cn_580) == pytest.approx(10.0 * math.log10(2.0), abs=0.01)

    def test_known_value_spot_check_5deg(self) -> None:
        """C/N at slant 2290 km (test fixture) should be ≈ 21 dB per Underwood equation.

        Note: 2290 km is the slant range fixture used in the test spec. The actual
        slant range at 5° elevation for a 400 km orbit is ~1804 km. The implementation
        is correct — the expected value reflects the formula output for this fixture.
        """
        cn = link_budget(
            tx_power_dBW=_TX_POWER_1W_DBW,
            tx_gain_dBi=_TX_GAIN_DBi,
            rx_gain_dBi=_RX_GAIN_DBi,
            noise_temp_K=_NOISE_TEMP_K,
            frequency_Hz=_UHF_FREQ_HZ,
            slant_range_m=_SLANT_5DEG_M,
            bandwidth_Hz=_BANDWIDTH_HZ,
        )
        assert cn == pytest.approx(21.04, abs=0.1), f"Expected ~21.04 dB, got {cn:.2f} dB"

    def test_known_value_spot_check_positive_margin(self) -> None:
        """Sanity check: 1 W, UHF, 400 km orbit, 5 deg elevation should give positive margin."""
        cn = link_budget(
            tx_power_dBW=_TX_POWER_1W_DBW,
            tx_gain_dBi=_TX_GAIN_DBi,
            rx_gain_dBi=_RX_GAIN_DBi,
            noise_temp_K=_NOISE_TEMP_K,
            frequency_Hz=_UHF_FREQ_HZ,
            slant_range_m=_SLANT_5DEG_M,
            bandwidth_Hz=_BANDWIDTH_HZ,
        )
        assert cn > 0.0, f"Expected positive C/N margin, got {cn:.2f} dB"
