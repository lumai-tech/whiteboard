from __future__ import annotations

from dataclasses import dataclass

from schema.scenario_model import ScenarioFeature


@dataclass(frozen=True)
class ReentryControlProfile:
    regime: str
    nominal_entry_fpa_deg: float
    fpa_sigma_deg: float
    velocity_sigma_ms: float
    mass_sigma_pct: float
    cd_sigma_pct: float
    density_scale_sigma: float
    crosstrack_sigma_m: float
    authority_ratio: float | None
    notes: tuple[str, ...]


def _clamp(value: float, *, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _regime_baseline(regime: str) -> dict[str, float]:
    if regime == "precision_controlled":
        return {
            "fpa_offset_deg": -0.25,
            "fpa_sigma_deg": 0.12,
            "velocity_sigma_ms": 20.0,
            "mass_sigma_pct": 2.0,
            "cd_sigma_pct": 5.0,
            "density_scale_sigma": 0.08,
            "crosstrack_sigma_m": 120.0,
        }
    if regime == "controlled":
        return {
            "fpa_offset_deg": -0.12,
            "fpa_sigma_deg": 0.18,
            "velocity_sigma_ms": 35.0,
            "mass_sigma_pct": 3.0,
            "cd_sigma_pct": 6.0,
            "density_scale_sigma": 0.10,
            "crosstrack_sigma_m": 220.0,
        }
    if regime == "host_assisted":
        return {
            "fpa_offset_deg": 0.18,
            "fpa_sigma_deg": 0.32,
            "velocity_sigma_ms": 60.0,
            "mass_sigma_pct": 3.0,
            "cd_sigma_pct": 8.0,
            "density_scale_sigma": 0.14,
            "crosstrack_sigma_m": 750.0,
        }
    if regime == "host_constrained_natural_decay":
        return {
            "fpa_offset_deg": 0.35,
            "fpa_sigma_deg": 0.58,
            "velocity_sigma_ms": 120.0,
            "mass_sigma_pct": 4.0,
            "cd_sigma_pct": 12.0,
            "density_scale_sigma": 0.22,
            "crosstrack_sigma_m": 2200.0,
        }
    if regime == "passive_stage_ride":
        return {
            "fpa_offset_deg": 0.15,
            "fpa_sigma_deg": 0.40,
            "velocity_sigma_ms": 75.0,
            "mass_sigma_pct": 3.0,
            "cd_sigma_pct": 10.0,
            "density_scale_sigma": 0.16,
            "crosstrack_sigma_m": 1000.0,
        }
    return {
        "fpa_offset_deg": 0.28,
        "fpa_sigma_deg": 0.45,
        "velocity_sigma_ms": 85.0,
        "mass_sigma_pct": 4.0,
        "cd_sigma_pct": 10.0,
        "density_scale_sigma": 0.18,
        "crosstrack_sigma_m": 1200.0,
    }


def _resolve_regime(
    *,
    features: frozenset[ScenarioFeature],
    execution_model: str,
    authority_ratio: float | None,
    spiral_duration_days: float | None,
) -> str:
    if (
        ScenarioFeature.uses_provider_supplied_service in features
        and ScenarioFeature.uses_onboard_power not in features
    ):
        return "passive_stage_ride"

    if ScenarioFeature.uses_host_regulated_thermal in features:
        if execution_model == "continuous_low_thrust_spiral":
            if spiral_duration_days is None or spiral_duration_days >= 30.0:
                return "host_constrained_natural_decay"
            if authority_ratio is None or authority_ratio < 2.0:
                return "host_constrained_natural_decay"
            return "host_assisted"
        if authority_ratio is None or authority_ratio < 1.20:
            return "host_constrained_natural_decay"
        return "host_assisted"

    if {
        ScenarioFeature.uses_free_surface_thermal,
        ScenarioFeature.uses_onboard_power,
    }.issubset(features):
        if authority_ratio is not None and authority_ratio >= 1.20:
            return "precision_controlled"
        if authority_ratio is not None and authority_ratio >= 1.0:
            return "controlled"
        return "under_authority"

    if authority_ratio is not None and authority_ratio >= 1.0:
        return "controlled"
    return "under_authority"


def derive_reentry_control_profile(
    *,
    features: frozenset[ScenarioFeature],
    base_entry_fpa_deg: float,
    deorbit_execution_model: str | None,
    required_delta_v_ms: float | None,
    host_delta_v_capacity_ms: float | None,
    burn_duration_per_maneuver_s: float | None,
    spiral_duration_days: float | None,
) -> ReentryControlProfile:
    required_delta_v = (
        float(required_delta_v_ms)
        if required_delta_v_ms is not None and required_delta_v_ms > 0.0
        else None
    )
    host_delta_v = (
        float(host_delta_v_capacity_ms)
        if host_delta_v_capacity_ms is not None and host_delta_v_capacity_ms > 0.0
        else None
    )
    authority_ratio = (
        (host_delta_v / required_delta_v)
        if host_delta_v is not None and required_delta_v is not None
        else None
    )
    execution_model = str(deorbit_execution_model or "impulsive_burn")
    regime = _resolve_regime(
        features=features,
        execution_model=execution_model,
        authority_ratio=authority_ratio,
        spiral_duration_days=spiral_duration_days,
    )
    baseline = _regime_baseline(regime)

    loosen_factor = 1.0
    tighten_factor = 1.0
    if authority_ratio is not None:
        if authority_ratio > 1.3:
            tighten_factor *= _clamp(1.0 - (authority_ratio - 1.3) * 0.22, lo=0.65, hi=1.0)
        elif authority_ratio < 1.0:
            loosen_factor *= _clamp(1.0 + (1.0 - authority_ratio) * 0.65, lo=1.0, hi=1.8)

    if burn_duration_per_maneuver_s is not None and burn_duration_per_maneuver_s > 900.0:
        loosen_factor *= _clamp(1.0 + (burn_duration_per_maneuver_s - 900.0) / 3600.0, lo=1.0, hi=1.4)

    if (
        execution_model == "continuous_low_thrust_spiral"
        and spiral_duration_days is not None
        and spiral_duration_days > 0.0
    ):
        loosen_factor *= _clamp(1.0 + spiral_duration_days / 2200.0, lo=1.0, hi=1.6)

    combined_factor = loosen_factor * tighten_factor
    nominal_entry_fpa = _clamp(
        float(base_entry_fpa_deg) + baseline["fpa_offset_deg"],
        lo=-3.5,
        hi=-0.6,
    )
    notes: list[str] = [
        f"control regime: {regime}",
        (
            f"authority ratio={authority_ratio:.2f}"
            if authority_ratio is not None
            else "authority ratio unresolved (host capability unavailable)"
        ),
        f"execution model: {execution_model}",
    ]
    if (
        execution_model == "continuous_low_thrust_spiral"
        and spiral_duration_days is not None
    ):
        notes.append(f"spiral duration={spiral_duration_days:.1f} days")

    return ReentryControlProfile(
        regime=regime,
        nominal_entry_fpa_deg=nominal_entry_fpa,
        fpa_sigma_deg=_clamp(baseline["fpa_sigma_deg"] * combined_factor, lo=0.08, hi=0.95),
        velocity_sigma_ms=_clamp(baseline["velocity_sigma_ms"] * combined_factor, lo=12.0, hi=180.0),
        mass_sigma_pct=_clamp(baseline["mass_sigma_pct"] * combined_factor, lo=1.5, hi=8.0),
        cd_sigma_pct=_clamp(baseline["cd_sigma_pct"] * combined_factor, lo=3.0, hi=18.0),
        density_scale_sigma=_clamp(
            baseline["density_scale_sigma"] * combined_factor,
            lo=0.05,
            hi=0.35,
        ),
        crosstrack_sigma_m=_clamp(
            baseline["crosstrack_sigma_m"] * combined_factor,
            lo=80.0,
            hi=3500.0,
        ),
        authority_ratio=authority_ratio,
        notes=tuple(notes),
    )
