"""analyses.power.power_budget — v2 power sizing functions (segment MDA path).

WARNING: this module exports a ``size_battery`` function with a DIFFERENT
signature from the one in ``analyses.power.power`` (v1):

  power_budget.py  size_battery(energy_required_Wh, dod_fraction, ...)
  power.py         size_battery(average_power_W, mission_duration_hours, ...)

Callers:
  missions/segments/on_orbit.py  — uses THIS module (v2)
  process/run.py                 — uses THIS module (v2)

Do NOT import from this module in:
  process/mda_kernel.py — uses power.py (v1) for backward-compat parity
  app/                  — use analyses.fast_path (import-linter enforced)
"""
from __future__ import annotations

from collections.abc import Callable

from analyses.types import BatteryResultV2, PowerBudgetResult, SolarArrayResultV2

# Module constants (PHYS-32). Same physical values as knowledge/power.py
# so v1 and v2 sizing agree to within rounding for unchanged inputs.
_PRIMARY_CELL_DENSITY_WH_KG = 400.0      # Wh/kg — Li-SOCl2 representative (D-05; primary cells, no recharge)
_BATTERY_SPECIFIC_ENERGY_WH_KG = 150.0   # Wh/kg — representative Li-ion (matches power.py PHYS-16)
_SOLAR_SPECIFIC_MASS_KG_M2 = 1.5         # kg/m^2 — representative rigid panel (matches power.py PHYS-17)
_SOLAR_CONSTANT_W_M2 = 1361.0            # W/m^2 — AM0 at 1 AU (matches power.py size_solar_array)


def size_battery(
    energy_required_Wh: float,  # noqa: N803  # Wh = Watt-hours energy unit
    dod_fraction: float = 0.8,
    margin_fraction: float = 0.2,
    specific_energy_Wh_kg: float = _BATTERY_SPECIFIC_ENERGY_WH_KG,  # noqa: N803  # Wh/kg = energy density
) -> BatteryResultV2:
    """Size battery from a stated energy requirement. PHYS-32 (v2 sizing).

    capacity_Wh = energy_required_Wh / dod_fraction * (1 + margin_fraction)
    mass_kg     = capacity_Wh / specific_energy_Wh_kg
    power_margin_fraction = margin_fraction (echoed for traceability)

    Distinct from v1 knowledge/power.py size_battery which sizes by
    average_power_W * mission_duration_hours. The v2 version takes
    energy directly so callers can compose it with compute_power_modes
    output (energy_Wh).

    Pass `specific_energy_Wh_kg=_PRIMARY_CELL_DENSITY_WH_KG` (400.0) for primary
    Li-SOCl2 cells used in `primary_battery` power architectures (Stage-Ride).
    Default is the secondary Li-ion value (150 Wh/kg) for `solar_battery` architectures.

    Parameters
    ----------
    energy_required_Wh:
        Total energy demand over the storage interval, Wh (>= 0).
    dod_fraction:
        Maximum depth-of-discharge fraction (default 0.8 = 80%).
    margin_fraction:
        Design margin fraction on capacity (default 0.2 = 20%).
    specific_energy_Wh_kg:
        Cell specific energy, Wh/kg. Default is 150.0 (Li-ion secondary).
        Pass _PRIMARY_CELL_DENSITY_WH_KG (400.0) for primary cells.

    Returns
    -------
    BatteryResultV2
    """
    capacity_Wh = (energy_required_Wh / dod_fraction) * (1.0 + margin_fraction)  # noqa: N806  # Wh = Watt-hours energy unit
    mass_kg = capacity_Wh / specific_energy_Wh_kg
    return BatteryResultV2(
        capacity_Wh=capacity_Wh,
        mass_kg=mass_kg,
        power_margin_fraction=margin_fraction,
    )


def size_solar_array(
    power_required_W: float,  # noqa: N803  # W = Watts power unit
    eclipse_fraction: float,
    efficiency: float = 0.28,
    degradation: float = 0.03,
) -> SolarArrayResultV2:
    """Size solar array for orbital recharge. PHYS-32 (v2 sizing).

    power_eol_W      = power_required_W / (1.0 - degradation)
    daylight_fraction = 1.0 - eclipse_fraction
    area_m2          = power_eol_W / (1361 * efficiency * daylight_fraction)
    mass_kg          = area_m2 * 1.5 kg/m^2
    peak_power_W     = power_eol_W (ICA peak — sized for end-of-life)

    Distinct from v1 power.py size_solar_array which uses a fixed 1.25
    margin and no degradation parameter. v2 makes degradation explicit so
    the caller can supply mission-duration-appropriate values.

    For eclipse_fraction >= 0.99 (no daylight), returns area_m2=0.0 and
    peak_power_W=0.0 — caller must check feasibility externally.

    Parameters
    ----------
    power_required_W:
        Required orbit-average load, W.
    eclipse_fraction:
        Fraction of orbit in eclipse [0, 1] (output of orbit.eclipse_fraction).
    efficiency:
        Cell efficiency at temperature (default 0.28 = 28%).
    degradation:
        EOL degradation fraction (default 0.03 = 3%).

    Returns
    -------
    SolarArrayResultV2
    """
    daylight_fraction = 1.0 - eclipse_fraction
    if daylight_fraction <= 0.01:
        return SolarArrayResultV2(area_m2=0.0, mass_kg=0.0, peak_power_W=0.0)
    power_eol_W = power_required_W / max(1e-12, 1.0 - degradation)  # noqa: N806  # W = Watts power unit
    area_m2 = power_eol_W / (_SOLAR_CONSTANT_W_M2 * efficiency * daylight_fraction)
    mass_kg = area_m2 * _SOLAR_SPECIFIC_MASS_KG_M2
    return SolarArrayResultV2(
        area_m2=area_m2,
        mass_kg=mass_kg,
        peak_power_W=power_eol_W,
    )


def compute_power_modes(
    modes: list[dict[str, object]],
    subsystem_powers: dict[str, float],
) -> PowerBudgetResult:
    """Aggregate per-mode power across nominal/safe/peak/eclipse modes. PHYS-32.

    Each entry of `modes` is a dict with required keys:
      - "name" or "mode" (str): mode name e.g. "nominal", "safe", "peak", "eclipse"
      - "duty_cycle_frac" (float): orbit fraction in this mode, [0, 1]
      - "active_subsystems" (list[str]): subset of subsystem_powers keys

    For each mode, mode_power_W = sum(subsystem_powers[s] for s in active_subsystems).
    Outputs:
      peak_W    = max mode_power_W across all modes
      average_W = sum(duty_cycle * mode_power_W for all modes)
      eclipse_W = mode_power_W of the mode whose name == "eclipse" (0.0 if absent)
      energy_Wh = average_W * 1.0 hour (caller scales by orbit_duration_h externally)

    Note: energy_Wh here is the per-hour energy at average load. To get
    energy-per-orbit, the caller multiplies by period_s / 3600.0. This
    decoupling avoids passing period_s into power_budget — keeping it
    independent of orbit.py at function-call level (it remains independent
    of orbit.py at module-import level too — no circular import).

    Parameters
    ----------
    modes:
        List of mode dicts, see schema above.
    subsystem_powers:
        Mapping subsystem-name -> power demand in Watts when active.

    Returns
    -------
    PowerBudgetResult
    """
    mode_powers_W: list[float] = []  # noqa: N806  # W = Watts power unit
    average_W = 0.0  # noqa: N806  # W = Watts power unit
    eclipse_W = 0.0  # noqa: N806  # W = Watts power unit
    for mode in modes:
        name = str(mode.get("name", mode.get("mode", "")))
        duty_cycle_obj = mode.get("duty_cycle_frac", 0.0)
        duty_cycle_frac = float(duty_cycle_obj) if isinstance(duty_cycle_obj, (int, float)) else 0.0
        active_obj = mode.get("active_subsystems", [])
        active = list(active_obj) if isinstance(active_obj, list) else []
        mode_power_W = sum(  # noqa: N806  # W = Watts power unit
            float(subsystem_powers.get(str(s), 0.0)) for s in active
        )
        mode_powers_W.append(mode_power_W)
        average_W += duty_cycle_frac * mode_power_W  # noqa: N806  # W = Watts power unit
        if name == "eclipse":
            eclipse_W = mode_power_W  # noqa: N806  # W = Watts power unit
    peak_W = max(mode_powers_W) if mode_powers_W else 0.0  # noqa: N806  # W = Watts power unit
    energy_Wh = average_W  # noqa: N806  # Wh = Watt-hours per hour at average load
    return PowerBudgetResult(
        peak_W=peak_W,
        average_W=average_W,
        eclipse_W=eclipse_W,
        energy_Wh=energy_Wh,
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "size_battery": size_battery,
    "size_solar_array": size_solar_array,
    "compute_power_modes": compute_power_modes,
}
