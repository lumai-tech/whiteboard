"""On-orbit data-budget rollup for payload science-return evidence."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

_DATA_TIERS = ("l0", "l1", "l2", "l3")
_RETURN_PRIORITY = ("l0", "l1", "l2", "l3")
_SHED_PRIORITY = ("l3", "l2", "l1", "l0")
_SECONDS_PER_DAY = 86_400.0
_KBIT_PER_MBIT = 1_000.0
_BYTE_PER_BIT = 8.0
_MB_PER_GB = 1_000.0


@dataclass(frozen=True)
class DataBudgetSeriesPoint:
    """One point on the onboard-storage fill timeline."""

    day: float
    fill_mb: float
    fill_pct: float | None


@dataclass(frozen=True)
class DataBudgetResult:
    """Deterministic on-orbit data-budget result."""

    gen_per_orbit_mb: float
    downlink_per_orbit_mb: float | None
    net_per_orbit_mb: float | None
    storage_peak_pct: float | None
    storage_series: tuple[DataBudgetSeriesPoint, ...]
    tier_return_fraction: dict[str, float | None]
    mvp_returns: bool | None
    cadence_known: bool
    generated_mb_by_tier: dict[str, float]
    returned_mb_by_tier: dict[str, float]
    dropped_mb_by_tier: dict[str, float]
    backlog_mb_by_tier: dict[str, float]


def _mb_per_day(rate_kbps: float) -> float:
    return (max(0.0, rate_kbps) * _SECONDS_PER_DAY) / (_KBIT_PER_MBIT * _BYTE_PER_BIT)


def _normalise_generation_rates(
    generation_kbps_by_tier: Mapping[str, float | int | None],
) -> dict[str, float]:
    rates: dict[str, float] = {}
    for tier in _DATA_TIERS:
        raw_value = generation_kbps_by_tier.get(tier)
        try:
            value = float(raw_value) if raw_value is not None else 0.0
        except (TypeError, ValueError):
            value = 0.0
        rates[tier] = max(0.0, value)
    return rates


def compute_data_budget(
    *,
    generation_kbps_by_tier: Mapping[str, float | int | None],
    downlink_rate_kbps: float | None,
    contact_windows_per_day: float | None,
    contact_duration_min: float | None,
    storage_capacity_gb: float | None,
    mission_duration_days: float,
    orbits_per_day: float,
) -> DataBudgetResult:
    """Roll up generation/downlink/storage over the mission timeline.

    The model executes day-by-day using a strict return priority (`L0 -> L3`) and
    strict shedding priority (`L3 -> L0`) when storage overflows.
    """

    if mission_duration_days <= 0.0:
        raise ValueError("mission_duration_days must be positive")
    if orbits_per_day <= 0.0:
        raise ValueError("orbits_per_day must be positive")

    rates_kbps = _normalise_generation_rates(generation_kbps_by_tier)
    generated_day_mb = {tier: _mb_per_day(rate) for tier, rate in rates_kbps.items()}
    generated_total_day_mb = sum(generated_day_mb.values())
    gen_per_orbit_mb = generated_total_day_mb / orbits_per_day

    cadence_known = (
        downlink_rate_kbps is not None
        and contact_windows_per_day is not None
        and contact_duration_min is not None
        and downlink_rate_kbps >= 0.0
        and contact_windows_per_day >= 0.0
        and contact_duration_min >= 0.0
    )

    generated_total = {tier: 0.0 for tier in _DATA_TIERS}
    returned_total = {tier: 0.0 for tier in _DATA_TIERS}
    dropped_total = {tier: 0.0 for tier in _DATA_TIERS}
    backlog = {tier: 0.0 for tier in _DATA_TIERS}

    storage_capacity_mb = (
        float(storage_capacity_gb) * _MB_PER_GB
        if storage_capacity_gb is not None and storage_capacity_gb > 0.0
        else None
    )

    if not cadence_known:
        # Cadence-unsourced mode: preserve OPEN/indeterminate return verdicts while
        # still exposing a conservative storage-fill trajectory assuming no downlink.
        storage_series: list[DataBudgetSeriesPoint] = [
            DataBudgetSeriesPoint(day=0.0, fill_mb=0.0, fill_pct=0.0 if storage_capacity_mb else None)
        ]
        peak_fill_pct = 0.0

        days_remaining = mission_duration_days
        day_cursor = 0.0
        while days_remaining > 1e-9:
            day_fraction = min(1.0, days_remaining)
            day_cursor += day_fraction

            for tier in _DATA_TIERS:
                generated_mb = generated_day_mb[tier] * day_fraction
                generated_total[tier] += generated_mb
                backlog[tier] += generated_mb

            fill_mb = sum(backlog.values())
            if storage_capacity_mb is not None and fill_mb > storage_capacity_mb:
                overflow_mb = fill_mb - storage_capacity_mb
                for tier in _SHED_PRIORITY:
                    if overflow_mb <= 1e-9:
                        break
                    shed_mb = min(backlog[tier], overflow_mb)
                    backlog[tier] -= shed_mb
                    dropped_total[tier] += shed_mb
                    overflow_mb -= shed_mb
                fill_mb = sum(backlog.values())

            fill_pct = (
                (fill_mb / storage_capacity_mb) * 100.0
                if storage_capacity_mb is not None and storage_capacity_mb > 0.0
                else None
            )
            if fill_pct is not None:
                peak_fill_pct = max(peak_fill_pct, fill_pct)
            storage_series.append(
                DataBudgetSeriesPoint(
                    day=float(day_cursor),
                    fill_mb=float(fill_mb),
                    fill_pct=(float(fill_pct) if fill_pct is not None else None),
                )
            )
            days_remaining -= day_fraction

        tier_return_fraction = {tier: None for tier in _DATA_TIERS}
        return DataBudgetResult(
            gen_per_orbit_mb=float(gen_per_orbit_mb),
            downlink_per_orbit_mb=None,
            net_per_orbit_mb=None,
            storage_peak_pct=(
                float(peak_fill_pct) if storage_capacity_mb is not None else None
            ),
            storage_series=tuple(storage_series),
            tier_return_fraction=tier_return_fraction,
            mvp_returns=None,
            cadence_known=False,
            generated_mb_by_tier=generated_total,
            returned_mb_by_tier=returned_total,
            dropped_mb_by_tier=dropped_total,
            backlog_mb_by_tier=backlog,
        )

    assert downlink_rate_kbps is not None
    assert contact_windows_per_day is not None
    assert contact_duration_min is not None
    downlink_day_mb = (
        downlink_rate_kbps * contact_windows_per_day * contact_duration_min * 60.0
    ) / (_KBIT_PER_MBIT * _BYTE_PER_BIT)
    downlink_per_orbit_mb = downlink_day_mb / orbits_per_day
    net_per_orbit_mb = gen_per_orbit_mb - downlink_per_orbit_mb

    storage_series: list[DataBudgetSeriesPoint] = [
        DataBudgetSeriesPoint(day=0.0, fill_mb=0.0, fill_pct=0.0 if storage_capacity_mb else None)
    ]
    peak_fill_pct = 0.0

    days_remaining = mission_duration_days
    day_cursor = 0.0
    while days_remaining > 1e-9:
        day_fraction = min(1.0, days_remaining)
        day_cursor += day_fraction

        for tier in _DATA_TIERS:
            generated_mb = generated_day_mb[tier] * day_fraction
            generated_total[tier] += generated_mb
            backlog[tier] += generated_mb

        downlink_capacity_mb = downlink_day_mb * day_fraction
        for tier in _RETURN_PRIORITY:
            if downlink_capacity_mb <= 0.0:
                break
            sent_mb = min(backlog[tier], downlink_capacity_mb)
            backlog[tier] -= sent_mb
            returned_total[tier] += sent_mb
            downlink_capacity_mb -= sent_mb

        fill_mb = sum(backlog.values())
        if storage_capacity_mb is not None and fill_mb > storage_capacity_mb:
            overflow_mb = fill_mb - storage_capacity_mb
            for tier in _SHED_PRIORITY:
                if overflow_mb <= 1e-9:
                    break
                shed_mb = min(backlog[tier], overflow_mb)
                backlog[tier] -= shed_mb
                dropped_total[tier] += shed_mb
                overflow_mb -= shed_mb
            fill_mb = sum(backlog.values())

        fill_pct = (
            (fill_mb / storage_capacity_mb) * 100.0
            if storage_capacity_mb is not None and storage_capacity_mb > 0.0
            else None
        )
        if fill_pct is not None:
            peak_fill_pct = max(peak_fill_pct, fill_pct)
        storage_series.append(
            DataBudgetSeriesPoint(
                day=float(day_cursor),
                fill_mb=float(fill_mb),
                fill_pct=(float(fill_pct) if fill_pct is not None else None),
            )
        )
        days_remaining -= day_fraction

    tier_return_fraction: dict[str, float | None] = {}
    for tier in _DATA_TIERS:
        generated_mb = generated_total[tier]
        if generated_mb <= 0.0:
            tier_return_fraction[tier] = 1.0
            continue
        tier_return_fraction[tier] = max(0.0, min(1.0, returned_total[tier] / generated_mb))

    mvp_returns = all(
        (tier_return_fraction[tier] or 0.0) >= 0.999
        for tier in ("l0", "l1", "l2")
    )

    return DataBudgetResult(
        gen_per_orbit_mb=float(gen_per_orbit_mb),
        downlink_per_orbit_mb=float(downlink_per_orbit_mb),
        net_per_orbit_mb=float(net_per_orbit_mb),
        storage_peak_pct=float(peak_fill_pct if storage_capacity_mb is not None else math.nan)
        if storage_capacity_mb is not None
        else None,
        storage_series=tuple(storage_series),
        tier_return_fraction=tier_return_fraction,
        mvp_returns=mvp_returns,
        cadence_known=True,
        generated_mb_by_tier=generated_total,
        returned_mb_by_tier=returned_total,
        dropped_mb_by_tier=dropped_total,
        backlog_mb_by_tier=backlog,
    )
