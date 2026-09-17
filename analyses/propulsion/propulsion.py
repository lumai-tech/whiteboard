from __future__ import annotations

import math
from typing import Any

from analyses.types import PropulsionOption, PropulsionTradeResult

_G0 = 9.80665  # m/s^2

_CATALOGUE: list[PropulsionOption] = [
    PropulsionOption("Cold Gas (N₂)", isp_s=65.0, thrust_N=1.0, burn_power_W=0.0, tank_type="pressurant", trl=9),
    PropulsionOption("Monoprop Hydrazine", isp_s=220.0, thrust_N=4.0, burn_power_W=5.0, tank_type="blowdown", trl=9),
    PropulsionOption("Green Monoprop (AF-M315E)", isp_s=250.0, thrust_N=1.0, burn_power_W=10.0, tank_type="blowdown", trl=7),
    PropulsionOption("Bipropellant (MMH/NTO)", isp_s=310.0, thrust_N=22.0, burn_power_W=8.0, tank_type="pressurant", trl=8),
    PropulsionOption("Resistojet", isp_s=150.0, thrust_N=0.3, burn_power_W=80.0, tank_type="blowdown", trl=6),
    PropulsionOption("Hall-Effect EP", isp_s=1600.0, thrust_N=0.04, burn_power_W=200.0, tank_type="electric", trl=7),
]


_FALLBACK_WINDOW_S = 600.0  # 10-min default when no visibility data is available


def _longest_window_s(visibility_results: dict[str, Any] | None) -> float:
    """Return the longest single non-unknown contact window duration in seconds."""
    if not visibility_results:
        return _FALLBACK_WINDOW_S
    longest = 0.0
    for station_data in visibility_results.values():
        for w in station_data.get("windows", []):
            phase = w.get("phase", "unknown") if isinstance(w, dict) else getattr(w, "phase", "unknown")
            if phase == "unknown":
                continue
            start = float(w.get("start_s", 0.0) if isinstance(w, dict) else getattr(w, "start_s", 0.0))
            end = float(w.get("end_s", 0.0) if isinstance(w, dict) else getattr(w, "end_s", 0.0))
            longest = max(longest, end - start)
    return longest if longest > 0.0 else _FALLBACK_WINDOW_S


def _contact_covers_burn(
    visibility_results: dict[str, Any] | None,
    burn_epoch_t: float,
    burn_duration_s: float,
) -> bool:
    if visibility_results is None:
        return True
    burn_end = burn_epoch_t + burn_duration_s
    for station_data in visibility_results.values():
        windows = station_data.get("windows", [])
        for w in windows:
            phase = w.get("phase", "unknown") if isinstance(w, dict) else getattr(w, "phase", "unknown")
            if phase == "unknown":
                continue
            start = w.get("start_s", 0.0) if isinstance(w, dict) else getattr(w, "start_s", 0.0)
            end = w.get("end_s", 0.0) if isinstance(w, dict) else getattr(w, "end_s", 0.0)
            if start <= burn_end and end >= burn_epoch_t:
                return True
    return False


def evaluate_deorbit_options(
    delta_v_ms: float,
    entry_mass_kg: float,
    prop_mass_budget_kg: float,
    burn_epoch_t: float,
    visibility_results: dict[str, Any] | None,
    candidates: list[PropulsionOption] | None = None,
    coast_duration_s: float = float("inf"),
) -> list[PropulsionTradeResult]:
    """Evaluate all propulsion candidates against a de-orbit ΔV requirement.

    coast_duration_s: Keplerian half-transfer time from burn to EIP (seconds).
    Used to compute hohmann_compatible — if burn_duration_s > coast_duration_s the
    vehicle would still be burning when it reaches EIP, requiring a spiral de-orbit.
    Defaults to inf (flag always True) when caller does not supply it.
    """
    options = candidates if candidates is not None else _CATALOGUE
    max_window_s = _longest_window_s(visibility_results)
    results: list[PropulsionTradeResult] = []
    for opt in options:
        prop_mass = entry_mass_kg * (1.0 - math.exp(-delta_v_ms / (opt.isp_s * _G0)))
        wet_mass_fraction = prop_mass / entry_mass_kg if entry_mass_kg > 0.0 else 0.0
        accel = opt.thrust_N / entry_mass_kg if entry_mass_kg > 0.0 else 1e-12
        burn_dur = delta_v_ms / accel if accel > 0.0 else float("inf")
        if prop_mass_budget_kg > 0.0:
            dv_achievable = opt.isp_s * _G0 * math.log(
                entry_mass_kg / (entry_mass_kg - prop_mass_budget_kg)
            )
        else:
            dv_achievable = 0.0
        feasible = prop_mass <= prop_mass_budget_kg
        covers = _contact_covers_burn(visibility_results, burn_epoch_t, burn_dur)
        single_pass = math.isfinite(burn_dur) and burn_dur <= max_window_s
        hohmann = math.isfinite(burn_dur) and burn_dur <= coast_duration_s
        results.append(PropulsionTradeResult(
            name=opt.name,
            isp_s=opt.isp_s,
            thrust_N=opt.thrust_N,
            burn_power_W=opt.burn_power_W,
            trl=opt.trl,
            propellant_mass_kg=prop_mass,
            wet_mass_fraction=wet_mass_fraction,
            burn_duration_s=burn_dur,
            delta_v_achievable_ms=dv_achievable,
            feasible=feasible,
            contact_window_covers_burn=covers,
            fits_single_pass=single_pass,
            hohmann_compatible=hohmann,
        ))
    return results


def isp_trade_curve(
    delta_v_ms: float,
    entry_mass_kg: float,
    isp_min: float = 50.0,
    isp_max: float = 2000.0,
    n: int = 100,
) -> list[tuple[float, float]]:
    """Return (isp_s, propellant_mass_kg) pairs over the Isp range."""
    step = (isp_max - isp_min) / (n - 1) if n > 1 else 0.0
    return [
        (
            isp_min + i * step,
            entry_mass_kg * (1.0 - math.exp(-delta_v_ms / ((isp_min + i * step) * _G0))),
        )
        for i in range(n)
    ]
