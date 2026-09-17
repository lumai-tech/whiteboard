from __future__ import annotations

import pytest

from analyses.comms.data_budget import compute_data_budget


def test_data_budget_balanced_case_closes_mvp_and_limits_storage_fill() -> None:
    result = compute_data_budget(
        generation_kbps_by_tier={"l0": 0.05, "l1": 0.05, "l2": 0.20, "l3": 0.20},
        downlink_rate_kbps=12.0,
        contact_windows_per_day=6.0,
        contact_duration_min=12.0,
        storage_capacity_gb=2.0,
        mission_duration_days=30.0,
        orbits_per_day=15.0,
    )

    assert result.cadence_known is True
    assert result.mvp_returns is True
    assert result.net_per_orbit_mb is not None
    assert result.net_per_orbit_mb < 0.0
    assert result.storage_peak_pct is not None
    assert result.storage_peak_pct < 5.0
    assert result.tier_return_fraction["l0"] == pytest.approx(1.0, abs=1e-9)
    assert result.tier_return_fraction["l2"] == pytest.approx(1.0, abs=1e-9)


def test_data_budget_overflow_sheds_l3_first_and_can_leave_mvp_open() -> None:
    result = compute_data_budget(
        generation_kbps_by_tier={"l0": 0.10, "l1": 0.40, "l2": 1.50, "l3": 2.00},
        downlink_rate_kbps=0.8,
        contact_windows_per_day=3.0,
        contact_duration_min=5.0,
        storage_capacity_gb=0.02,
        mission_duration_days=15.0,
        orbits_per_day=15.0,
    )

    assert result.cadence_known is True
    assert result.storage_peak_pct is not None
    assert result.storage_peak_pct <= 100.0 + 1e-9
    assert result.dropped_mb_by_tier["l3"] > 0.0
    assert result.tier_return_fraction["l3"] is not None
    assert result.tier_return_fraction["l2"] is not None
    assert result.tier_return_fraction["l3"] <= result.tier_return_fraction["l2"]
    assert result.dropped_mb_by_tier["l3"] >= result.dropped_mb_by_tier["l2"]  # L3 sheds first
    assert result.mvp_returns is False


def test_data_budget_unknown_cadence_is_indeterminate_not_zero() -> None:
    result = compute_data_budget(
        generation_kbps_by_tier={"l0": 0.05, "l1": 0.05, "l2": 0.2, "l3": 0.2},
        downlink_rate_kbps=9.6,
        contact_windows_per_day=None,
        contact_duration_min=None,
        storage_capacity_gb=2.0,
        mission_duration_days=90.0,
        orbits_per_day=15.0,
    )

    assert result.cadence_known is False
    assert result.downlink_per_orbit_mb is None
    assert result.net_per_orbit_mb is None
    assert result.storage_peak_pct is not None
    assert result.storage_peak_pct > 0.0
    assert result.mvp_returns is None
    assert len(result.storage_series) > 1
    assert result.storage_series[0].day == pytest.approx(0.0)
    assert result.storage_series[-1].day == pytest.approx(90.0)
    assert result.storage_series[-1].fill_mb > 0.0
    assert sum(result.generated_mb_by_tier.values()) > 0.0
    assert sum(result.backlog_mb_by_tier.values()) > 0.0
    assert all(value is None for value in result.tier_return_fraction.values())
