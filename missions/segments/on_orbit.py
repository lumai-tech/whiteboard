"""OnOrbit segment — orbital subsystem convergence loop (Phase 18 / ARCH-01).

Wraps the SAME knowledge/ functions used by process/mda_kernel._solve_orbital_loop.
The convergence loop body is replicated verbatim from mda_kernel lines 338-473 with
only the input/output adapters changed to accept v4 Vehicle/MissionState/AnalysisSet.

CRITICAL: Do NOT import from process/mda_kernel. All physics calls go directly to
knowledge/ modules — this is the invariant that lets Plan 05's SHA-256 gate pass.
"""
from __future__ import annotations

import dataclasses
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import yaml

from core.data import Data
from core.state import MissionState
from analyses.adcs.adcs import select_adcs
from analyses.comms.comms import select_comms
from analyses.astrodynamics.orbit import orbital_period
from analyses.power.power_budget import (
    _PRIMARY_CELL_DENSITY_WH_KG,
    compute_power_modes,
    size_battery,
    size_solar_array,
)
from analyses.structures.thermal_orbital import (
    heater_power,
    orbital_thermal_balance,
    thermal_control_mass,
)
from analyses.types import ConvergenceError
from missions.segments.base import MissionSegment

if TYPE_CHECKING:
    from analyses.base import AnalysisSet
    from core.vehicle import Vehicle

# Convergence constants — copied verbatim from process/mda_kernel.py lines 52-62.
# These must stay in sync to guarantee numerical parity for Plan 05's SHA-256 gate.
MAX_ITERATIONS = 50
CONVERGENCE_TOL = 0.001
_HARNESS_FRACTION = 0.10
_AVIONICS_POWER_W = 5.0
_THERMAL_ABSORPTIVITY = 0.3
_THERMAL_EMISSIVITY = 0.85
_THERMAL_T_MIN_K = 273.0
# GaAs EoL degradation factor (SMAD convention, 10^15 e/cm^2 at 550 km / 2 yr).
# Matches _EOL_FACTOR_GAAS in process/run.py — keep in sync.
_SOLAR_EOL_FACTOR = 0.78


def _load_subsystem_catalogues() -> dict[str, list[dict[str, Any]]]:
    """Load ADCS, comms, and power-modes catalogues from YAML.

    Mirrors the three loads in process/run.py lines 86-94.
    Loads on every evaluate() call — Phase 19 will cache via SupplyRegistry.
    """
    adcs_catalogue: list[dict[str, Any]] = yaml.safe_load(
        Path("data/adcs_components.yaml").read_text()
    )["adcs_components"]
    comms_catalogue: list[dict[str, Any]] = yaml.safe_load(
        Path("data/comms_components.yaml").read_text()
    )["comms_components"]
    power_modes_catalogue: list[dict[str, Any]] = yaml.safe_load(
        Path("data/power_modes.yaml").read_text()
    )["power_modes"]
    return {
        "adcs": adcs_catalogue,
        "comms": comms_catalogue,
        "power": power_modes_catalogue,
    }


class OnOrbit(MissionSegment):
    """Orbital phase — subsystem convergence loop (MDA-01, MDA-02).

    Wraps process/mda_kernel._solve_orbital_loop using the same knowledge/
    functions. Produces numerically identical results for identical inputs.
    """

    tag: str = "on_orbit"

    def __init__(
        self,
        duration_days: float,
        adcs_type: str,
        comms_link_type: str,
        power_architecture: str,
        payload_avg_power_W: float = 15.0,  # noqa: N803  # W = Watts
    ) -> None:
        self.duration_days = duration_days
        self.adcs_type = adcs_type
        self.comms_link_type = comms_link_type.lower()
        self.power_architecture = power_architecture
        self.payload_avg_power_W = payload_avg_power_W

    @property
    def recovers_samples(self) -> bool:
        return False

    def evaluate(
        self,
        vehicle: "Vehicle",
        state: MissionState,
        analyses: "AnalysisSet",
        registry: Any,
        *,
        params_override: dict[str, Any] | None = None,
    ) -> tuple[Data, MissionState]:
        """Run orbital convergence loop and return subsystem masses + updated state.

        Replicates _solve_orbital_loop from process/mda_kernel.py lines 338-473.
        Input adapters map v4 Vehicle/MissionState to the scalar variables used
        by the legacy loop body. Output adapters pack the result dict into Data.
        """
        # --- Input adapters ---
        adcs_type = self.adcs_type
        comms_link_type = self.comms_link_type
        power_arch = self.power_architecture
        diameter_m = vehicle.geometry.diameter_m
        alt_km = state.orbit.alt_km

        # Phase 19b — robustness sweep overrides (Hosted_IOD mission_duration_days, FF_Bus average_power_W)
        if params_override is not None:
            mission_duration_days = float(
                params_override.get("mission_duration_days", self.duration_days)
            )
            payload_avg_power_W = float(  # noqa: N806
                params_override.get("average_power_W", self.payload_avg_power_W)
            )
        else:
            mission_duration_days = self.duration_days
            payload_avg_power_W = self.payload_avg_power_W  # noqa: N806

        # Load catalogues (mirrors run.py lines 86-94 and mda_kernel _solve_orbital_loop)
        catalogues = _load_subsystem_catalogues()
        adcs_catalogue = catalogues["adcs"]
        comms_catalogue = catalogues["comms"]
        power_modes_catalogue = catalogues["power"]

        # dry_mass_initial_kg for heater_power seed — use state.mass_kg as the
        # best available estimate of dry mass at this point in the mission.
        dry_mass_initial_kg = state.mass_kg

        # --- Convergence loop body (verbatim from mda_kernel lines 377-472) ---
        adcs_mass_kg = 0.0
        comms_mass_kg = 0.0
        battery_mass_kg = 0.0
        solar_mass_kg = 0.0
        thermal_ctrl_mass_kg = 0.0
        power_margin_fraction = 0.0
        orbital_converged = False

        orb = orbital_period(alt_km)
        eclipse_fraction = orb.eclipse_fraction
        period_s = orb.period_s
        frontal_area_m2 = math.pi * math.pow(diameter_m / 2.0, 2)

        for _iter in range(MAX_ITERATIONS):
            prev = np.array([adcs_mass_kg, comms_mass_kg, battery_mass_kg, thermal_ctrl_mass_kg])

            # 1. ADCS + comms — catalogue lookups
            adcs = select_adcs(adcs_type, adcs_catalogue)
            comms = select_comms(comms_link_type, comms_catalogue)
            adcs_mass_kg = adcs.mass_kg
            comms_mass_kg = comms.mass_kg

            # 2. Power budget
            subsystem_powers: dict[str, float] = {
                "avionics": _AVIONICS_POWER_W,
                "adcs": adcs.avg_power_W,
                "comms": comms.avg_power_W,
                "thermal": 0.0,
                "payload": payload_avg_power_W,
            }
            power = compute_power_modes(power_modes_catalogue, subsystem_powers)
            avg_power_W = power.average_W  # noqa: N806

            # 3. Battery + solar sizing branch on power_architecture (D-05, D-06)
            if power_arch == "primary_battery":
                total_energy_Wh = avg_power_W * mission_duration_days * 24.0  # noqa: N806
                bat = size_battery(
                    total_energy_Wh,
                    specific_energy_Wh_kg=_PRIMARY_CELL_DENSITY_WH_KG,
                )
                battery_mass_kg = bat.mass_kg
                solar_mass_kg = 0.0
                power_margin_fraction = bat.power_margin_fraction
                # Track for result writes below
                _bat_result = bat
                _eclipse_energy_Wh: float | None = None
                _solar_peak_W: float = 0.0
            elif power_arch == "solar_battery":
                eclipse_energy_Wh = avg_power_W * (period_s / 3600.0) * eclipse_fraction  # noqa: N806
                bat = size_battery(eclipse_energy_Wh, dod_fraction=0.30)
                battery_mass_kg = bat.mass_kg
                sol = size_solar_array(avg_power_W, eclipse_fraction)
                solar_mass_kg = sol.mass_kg
                power_margin_fraction = bat.power_margin_fraction
                # Track for result writes below
                _bat_result = bat
                _eclipse_energy_Wh = eclipse_energy_Wh
                _solar_peak_W = float(sol.peak_power_W)
            elif power_arch == "host_provided":
                # Power supplied by host spacecraft — payload carries no energy storage
                battery_mass_kg = 0.0
                solar_mass_kg = 0.0
                power_margin_fraction = 0.20  # conventional 20% interface margin
                _bat_result = None
                _eclipse_energy_Wh = None
                _solar_peak_W = 0.0
            else:
                raise ValueError(
                    f"Unknown power_architecture '{power_arch}'. "
                    f"Expected 'primary_battery', 'solar_battery', or 'host_provided'."
                )

            # 4. Thermal balance + heater + control mass
            therm = orbital_thermal_balance(
                area_m2=frontal_area_m2,
                absorptivity=_THERMAL_ABSORPTIVITY,
                emissivity=_THERMAL_EMISSIVITY,
                eclipse_fraction=eclipse_fraction,
            )
            heater_W = heater_power(  # noqa: N806
                T_min_K=_THERMAL_T_MIN_K,
                T_eq_K=therm.equilibrium_T_K,
                mass_kg=float(dry_mass_initial_kg),
            )
            thermal_ctrl_mass_kg = thermal_control_mass(heater_W, radiator_area_m2=0.0)

            # 5. Convergence check
            curr = np.array([adcs_mass_kg, comms_mass_kg, battery_mass_kg, thermal_ctrl_mass_kg])
            delta = float(np.linalg.norm(curr - prev))
            if delta < CONVERGENCE_TOL:
                orbital_converged = True
                break

        # 6. Harness + total subsystem mass roll-up (D-09)
        harness_mass_kg = _HARNESS_FRACTION * (
            adcs_mass_kg + comms_mass_kg + battery_mass_kg + solar_mass_kg + thermal_ctrl_mass_kg
        )
        subsystem_mass_kg = (
            adcs_mass_kg + comms_mass_kg + battery_mass_kg + solar_mass_kg
            + thermal_ctrl_mass_kg + harness_mass_kg
        )

        if not orbital_converged:
            raise ConvergenceError(
                f"OnOrbit orbital loop did not converge in {MAX_ITERATIONS} iterations",
                residual_vector=[adcs_mass_kg, comms_mass_kg, battery_mass_kg, thermal_ctrl_mass_kg],
            )

        # --- Output adapters: pack orbital_results dict into Data ---
        result = Data()
        result["orbital_converged"] = True
        result["subsystem_mass_kg"] = subsystem_mass_kg
        result["adcs_mass_kg"] = adcs_mass_kg
        result["comms_mass_kg"] = comms_mass_kg
        result["battery_mass_kg"] = battery_mass_kg
        result["solar_mass_kg"] = solar_mass_kg
        result["thermal_ctrl_mass_kg"] = thermal_ctrl_mass_kg
        result["harness_mass_kg"] = harness_mass_kg
        result["power_margin_fraction"] = power_margin_fraction
        result["duration_days"] = mission_duration_days
        # Budget intermediates consumed by process/run.py Step 10.4b and export.py.
        # Written here so Step 10.4b reads the segment result rather than re-deriving.
        result["avg_power_W"] = avg_power_W
        result["eclipse_energy_Wh"] = _eclipse_energy_Wh          # None for primary_battery
        result["battery_capacity_Wh"] = float(_bat_result.capacity_Wh) if _bat_result is not None else 0.0
        result["solar_array_power_W"] = _solar_peak_W * _SOLAR_EOL_FACTOR  # EoL-adjusted; 0.0 for primary_battery / host_provided
        result["solar_eol_factor"] = _SOLAR_EOL_FACTOR if _solar_peak_W > 0.0 else None

        # Updated state: orbital subsystems added to dry mass; time advanced.
        new_state = dataclasses.replace(
            state,
            mass_kg=state.mass_kg + subsystem_mass_kg,
            time_elapsed_days=state.time_elapsed_days + self.duration_days,
        )

        return result, new_state
