"""analyses.power.power — v1 power sizing functions (legacy MDA kernel path).

WARNING: this module exports a ``size_battery`` function with a DIFFERENT
signature from the one in ``analyses.power.power_budget`` (v2):

  power.py         size_battery(average_power_W, mission_duration_hours, ...)
  power_budget.py  size_battery(energy_required_Wh, dod_fraction, ...)

Callers:
  process/mda_kernel.py  — uses THIS module (v1, primary-cell / solar-battery sizing)

Do NOT import from this module in:
  missions/segments/  — use power_budget.py (v2)
  process/run.py      — use power_budget.py (v2)
  app/               — use analyses.fast_path (import-linter enforced)
"""
from __future__ import annotations

import math
from collections.abc import Callable

from analyses.types import BatteryResult, SolarResult

# Module constants
_BATTERY_SPECIFIC_ENERGY_WH_KG = 150.0  # Wh/kg — representative Li-ion (PHYS-16)
_SOLAR_SPECIFIC_MASS_KG_M2 = 1.5        # kg/m² — representative rigid panel (PHYS-17)


def eclipse_fraction(
    orbit_alt_km: float,
    inclination_deg: float,
    methods: object = None,
) -> float:
    """Geometric eclipse fraction for circular LEO orbit.

    Computes the fraction of one orbital period spent in Earth's shadow
    using a geometric half-angle model valid for inclination < 90°.

    Parameters
    ----------
    orbit_alt_km:
        Circular orbit altitude above Earth's surface, km.
    inclination_deg:
        Orbital inclination, degrees. Accepted but not used in v1 geometric
        model (placeholder for inclination-aware tabular model in v2).
    methods:
        Dispatch hook for v2 tabular model — accepted but ignored.

    Returns
    -------
    float
        Eclipse fraction in [0.0, 0.99].

    PHYS-14.
    """
    R_EARTH_KM = 6371.0  # noqa: N806  # standard geodetic constant, KM suffix = kilometres
    r_orbit = R_EARTH_KM + orbit_alt_km
    rho = math.asin(R_EARTH_KM / r_orbit)  # half-angle subtended by Earth, radians
    ef = rho / math.pi
    return max(0.0, min(0.99, ef))


def heater_power(
    setpoint_c: float,
    sink_temp_c: float,
    conductance_W_per_K: float,  # noqa: N803  # W/K = thermal conductance unit
) -> float:
    """Steady-state heater power for CTQ temperature setpoint. PHYS-15.

    P = conductance × (setpoint_c - sink_temp_c)

    Returns max(0.0, P) — no negative heater power (heater cannot cool).

    Parameters
    ----------
    setpoint_c:
        Required temperature setpoint, °C.
    sink_temp_c:
        External thermal sink temperature, °C.
    conductance_W_per_K:
        Thermal conductance between heater and sink, W/K.

    Returns
    -------
    float
        Required heater power, W (≥ 0).
    """
    p = conductance_W_per_K * (setpoint_c - sink_temp_c)
    return max(0.0, p)


def size_battery(
    average_power_W: float,  # noqa: N803  # W = Watts power unit
    mission_duration_hours: float,
    dod_limit: float = 0.8,
    margin: float = 1.2,
    struct_mass_budget_kg: float | None = None,
) -> BatteryResult:
    """Size battery for Scenario A (battery-only, no solar). PHYS-16.

    capacity_Wh = average_power_W × mission_duration_hours × margin / dod_limit
    mass_kg     = capacity_Wh / _BATTERY_SPECIFIC_ENERGY_WH_KG

    Feasibility check: mass_kg must not exceed 35% of structural mass budget
    (proxy for volume/mass budget constraint within capsule).

    Parameters
    ----------
    average_power_W:
        Average spacecraft power demand, W (from MISSION.yaml shared.average_power_W).
    mission_duration_hours:
        Mission duration requiring battery power, hours.
    dod_limit:
        Maximum depth-of-discharge fraction (default 0.8 = 80%).
    margin:
        Design margin multiplier on energy requirement (default 1.2 = 20%).
    struct_mass_budget_kg:
        Structural mass budget, kg. If provided, used for 35% feasibility check.

    Returns
    -------
    BatteryResult
    """
    capacity_Wh = average_power_W * mission_duration_hours * margin / dod_limit  # noqa: N806  # Wh = Watt-hours energy unit
    mass_kg = capacity_Wh / _BATTERY_SPECIFIC_ENERGY_WH_KG

    if struct_mass_budget_kg is not None and mass_kg > 0.35 * struct_mass_budget_kg:
        limit_kg = 0.35 * struct_mass_budget_kg
        feasible = False
        constraint_violated = (
            f"battery_mass_{mass_kg:.2f}kg_exceeds_35pct_struct_budget_{limit_kg:.2f}kg"
        )
    else:
        feasible = True
        constraint_violated = None

    return BatteryResult(
        capacity_Wh=capacity_Wh,
        mass_kg=mass_kg,
        feasible=feasible,
        constraint_violated=constraint_violated,
    )


def size_solar_array(
    average_power_W: float,  # noqa: N803  # W = Watts power unit
    eclipse_fraction: float,
    efficiency: float = 0.28,
    margin: float = 1.25,
) -> SolarResult:
    """Size solar array for Scenario B (solar + battery, free-flyer). PHYS-17.

    power_eol_W      = average_power_W × margin
    daylight_fraction = 1.0 - eclipse_fraction
    area_m2          = power_eol_W / (efficiency × 1361.0 × daylight_fraction)
    mass_kg          = area_m2 × _SOLAR_SPECIFIC_MASS_KG_M2

    Solar constant: 1361 W/m² (AM0 at 1 AU).
    No hard feasibility constraint at v1 (always feasible unless daylight_fraction ≤ 0.01).

    Parameters
    ----------
    average_power_W:
        Average spacecraft power demand, W (from MISSION.yaml shared.average_power_W).
    eclipse_fraction:
        Fraction of orbit in eclipse, [0, 1] (output of eclipse_fraction()).
    efficiency:
        Solar cell efficiency (default 0.28 = 28%, representative GaAs EOL).
    margin:
        Design margin on power requirement (default 1.25 = 25%).

    Returns
    -------
    SolarResult
    """
    SOLAR_CONSTANT_W_M2 = 1361.0  # noqa: N806  # W/m² solar irradiance constant at 1 AU

    daylight_fraction = 1.0 - eclipse_fraction

    # Guard: if nearly all eclipse, no solution possible
    if daylight_fraction <= 0.01:
        return SolarResult(
            array_area_m2=0.0,
            mass_kg=0.0,
            feasible=False,
            constraint_violated="eclipse_fraction_too_high_no_daylight",
        )

    power_eol_W = average_power_W * margin  # noqa: N806  # W = Watts power unit
    area_m2 = power_eol_W / (efficiency * SOLAR_CONSTANT_W_M2 * daylight_fraction)
    mass_kg = area_m2 * _SOLAR_SPECIFIC_MASS_KG_M2

    return SolarResult(
        array_area_m2=area_m2,
        mass_kg=mass_kg,
        feasible=True,
        constraint_violated=None,
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "eclipse_fraction": eclipse_fraction,
    "heater_power": heater_power,
    "size_battery": size_battery,
    "size_solar_array": size_solar_array,
}
