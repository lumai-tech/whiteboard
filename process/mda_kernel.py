"""MDA kernel — dual-loop multidisciplinary design analysis.

Architecture
------------
Two nested convergence loops run for every design point:

  1. Orbital loop  (_solve_orbital_loop)
     Converges on [adcs_mass, comms_mass, battery_mass, thermal_ctrl_mass].
     Power subsystems are interdependent (thermal depends on area, battery
     depends on average power), so iteration is required even though each
     catalogue lookup is non-iterative on its own.

  2. Entry loop  (_solve_entry_loop)
     Converges on [total_mass_kg, tps_mass_kg, β (ballistic coefficient)].
     β drives the trajectory; the trajectory drives heating; heating drives
     TPS mass; TPS mass changes total mass; total mass changes β — circular.

The orbital loop runs FIRST and its output (subsystem_mass_kg) feeds into
the entry loop as a fixed addend in the mass-closure equation.  This
one-way coupling is valid because orbital subsystem mass does not depend
on TPS thickness or entry trajectory.

Status (Arc B3, D-002 closed)
-----------------------------
This module has **no public entry point**. `run_mda()` was retired in Phase 8 —
it raised on call — and Arc B3 deleted the stub. The canonical runtime path is the
segment walker: `process.mda.MDA(analyses).run(vehicle, mission, registry)`.

What the module is *for* now is parity: `missions/segments/{on_orbit,entry}.py`
replicate `_solve_orbital_loop`, `_solve_entry_loop` and `_resolve_entry_method`
verbatim, and those segment tests import these functions as the reference oracle
they are checked against (`tests/test_segment_on_orbit.py`,
`tests/test_segment_entry.py`, `tests/test_trajectory.py`). That is why the module
is retained rather than deleted, and why the segment modules carry a "do NOT import
from process/mda_kernel" note: the duplication is deliberate, and this copy is the
frozen side of it.

Treat the loop bodies as frozen. Changing them changes what the walkers are
verified against, which is a behaviour change to the parity claim, not a refactor.
"""
from __future__ import annotations

import importlib
import logging
import math
from collections.abc import Callable
from typing import Any

import numpy as np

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
from analyses.types import ConvergenceError, DesignPoint
from schema.mission_model import MissionConcept

SCHEMA_VERSION = "2.0.0"
MAX_ITERATIONS = 50
CONVERGENCE_TOL = 0.001  # vector norm across [total_mass_kg, tps_mass_kg, beta]; D-06

# Phase 7 module-level constants (D-09).
_HARNESS_FRACTION = 0.10              # 10% of orbital subsystem masses (SMAD first-order for small platforms)
_AVIONICS_POWER_W = 5.0                # Fixed avionics power draw (no catalogue entry; D-09)
_THERMAL_ABSORPTIVITY = 0.3            # Representative coating (black anodised Al)
_THERMAL_EMISSIVITY = 0.85             # Representative coating
_THERMAL_T_MIN_K = 273.0               # 0 °C minimum operating temperature
# NOTE: _PRIMARY_CELL_DENSITY_WH_KG is imported from knowledge.power_budget (canonical) — do NOT redeclare here.


def _get_method(module_path: str, method_name: str) -> Callable[..., Any]:
    """Dispatch: load callable by name from a knowledge module's AVAILABLE_METHODS.

    D-09: no hardcoded method dispatch in process/; always resolved at runtime.
    """
    module = importlib.import_module(module_path)
    available: dict[str, Callable[..., Any]] = getattr(module, "AVAILABLE_METHODS", {})
    if method_name not in available:
        raise ValueError(
            f"Method '{method_name}' not found in {module_path}.AVAILABLE_METHODS. "
            f"Available: {sorted(available.keys())}"
        )
    return available[method_name]


def _resolve_entry_method(methods: dict[str, Any]) -> str:
    """Resolve entry_integrator with v3.0 auto-upgrade (D-03). Pure; no mutation.

    Returns 'numeric_3dof' for legacy 'smith_ballistic' (with a warning); otherwise
    returns the existing value unchanged.
    """
    m: str = methods["trajectory"]["entry_integrator"]
    if m == "smith_ballistic":
        logging.warning(
            "entry_integrator='smith_ballistic' upgraded to numeric_3dof for v3.0. "
            "Update MISSION.yaml to silence this warning."
        )
        return "numeric_3dof"
    return m


def _solve_entry_loop(
    scenario_config: dict[str, Any],
    params: dict[str, Any],
    methods: dict[str, Any],
    orbital_results: dict[str, float],
) -> DesignPoint:
    """Entry-phase MDA convergence loop.

    Each iteration steps through the β→trajectory→heating→TPS→mass closure
    cycle until the state vector [total_mass_kg, tps_mass_kg, β] converges
    (L2 norm < CONVERGENCE_TOL) or MAX_ITERATIONS is exceeded.

    orbital_results supplies subsystem_mass_kg as the fixed orbital-mass term
    in the closure equation — it does not change during entry-loop iteration.
    All orbital subsystem masses are stamped onto every DesignPoint return
    path so the caller has a complete picture of the design.
    """
    # --- unpack geometry ---
    diameter_m: float = float(scenario_config["diameter_m"])
    cd: float = float(scenario_config["cd"])
    nose_radius_ratio: float = float(scenario_config.get("nose_radius_ratio", 0.16))
    nose_radius_m = nose_radius_ratio * diameter_m
    frontal_area_m2 = math.pi * (diameter_m / 2.0) ** 2
    backshell_frac: float = float(scenario_config.get("backshell_tps_frac", 0.08))

    # --- unpack params ---
    trajectory_class: dict[str, Any] = params["trajectory_class"]
    material: dict[str, Any] = params["material"]
    constraints: dict[str, Any] = params["constraints"]
    atm: dict[str, Any] = params["atmosphere"]
    rho0: float = float(atm["rho0_kg_m3"])
    hd_km: float = float(atm["hd_km"])

    entry_velocity_kms: float = float(trajectory_class["entry_velocity_kms"])
    efpa_deg: float = float(trajectory_class["nominal_efpa_deg"])
    cal_factor: float = float(trajectory_class["HBI_CalFactor"])
    net_load_equiv_s: float = float(trajectory_class["Net_Load_Equivalent_s"])
    pulse_s: float = float(trajectory_class["HBI_Effective_Pulse_s"])
    T_backface_limit_K: float = float(constraints.get("tps_backface_limit_T_K", 450.0))  # noqa: N806  # K = Kelvin
    recession_margin: float = float(constraints.get("tps_recession_margin", 1.2))
    T_env_K: float = float(atm.get("T_env_K", 300.0))  # noqa: N806  # K = Kelvin temperature unit
    entry_mass_kg: float = float(scenario_config.get("entry_mass_kg") or params["dry_mass_initial_kg"])

    payload_mass_kg: float = float(params["payload_mass_kg"])
    avionics_mass_kg: float = float(params.get("avionics_mass_kg") or 0.0)
    subsystem_mass_kg: float = float(orbital_results["subsystem_mass_kg"])
    struct_mass_frac: float = float(params.get("struct_mass_frac", 0.18))
    growth_margin: float = float(params.get("mass_growth_frac", 0.15))
    terminal_v_ms: float = float(constraints.get("terminal_velocity_m_s", 8.0))
    closure_tol: float = float(constraints.get("mass_closure_tolerance_frac", 0.02))

    # --- dispatch methods ---
    # Phase 12 / D-03: numeric_3dof and smith_ballistic_fast have different signatures;
    # dispatch path selected here, call site below branches on _use_3dof.
    _integrator_name: str = _resolve_entry_method(methods)
    _use_3dof: bool = (_integrator_name == "numeric_3dof")
    if _use_3dof:
        from analyses.astrodynamics.trajectory import integrate_3dof as _integrate_3dof_fn  # noqa: PLC0415
        smith_fn = None  # unused when _use_3dof
    else:
        smith_fn = _get_method("analyses.astrodynamics.trajectory", _integrator_name)
    sutton_fn = _get_method("analyses.structures.thermal", methods["thermal"]["heating_relation"])
    tps_fn = _get_method("analyses.structures.thermal", methods["thermal"]["tps_sizing_method"])
    recovery_fn = _get_method("analyses.structures.mass", methods["mass"]["recovery_method"])
    closure_fn = _get_method("analyses.structures.mass", methods["mass"]["closure_method"])

    # --- initial seed ---
    mass_kg: float = float(params["dry_mass_initial_kg"])
    tps_mass_kg: float = 0.0
    beta: float = mass_kg / (cd * frontal_area_m2)

    final_delta = float("inf")
    converged = False

    for iteration in range(MAX_ITERATIONS):
        prev = np.array([mass_kg, tps_mass_kg, beta])

        # Step 1: ballistic coefficient
        beta = mass_kg / (cd * frontal_area_m2)

        # Step 2: trajectory
        guardrails: dict[str, Any] = {
            "payload_decel_limit_g": constraints.get("payload_decel_limit_g", 12.0),
        }
        if _use_3dof:
            import dataclasses as _dc  # noqa: PLC0415
            traj = _integrate_3dof_fn(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                fpa_deg=efpa_deg,
                velocity_ms=entry_velocity_kms * 1000.0,  # km/s → m/s
                rn_m=nose_radius_m,
            )
            # integrate_3dof does not know about mission constraints — enforce decel limit here
            # to match smith_ballistic_fast behaviour (which checks guardrails internally).
            _decel_limit_g = float(guardrails.get("payload_decel_limit_g", 12.0))
            if traj.feasible and traj.peak_decel_g > _decel_limit_g:
                traj = _dc.replace(traj, feasible=False, constraint_violated="decel_limit")
        else:
            traj = smith_fn(mass_kg, nose_radius_m, cd, entry_velocity_kms, efpa_deg, rho0, hd_km, guardrails)

        if not traj.feasible:
            return DesignPoint(
                scenario=str(params["scenario_name"]),
                schema_version=SCHEMA_VERSION,
                feasible=False,
                converged=False,
                convergence_iterations=iteration,
                final_delta=float("inf"),
                constraint_violated=traj.constraint_violated,
                peak_decel_g=traj.peak_decel_g,
                peak_heating_rate_W_m2=0.0,
                heat_load_J=traj.heat_load_proxy_J,
                shear_proxy_Pa=traj.shear_proxy_Pa,
                tps_thickness_m=0.0,
                tps_mass_kg=0.0,
                total_mass_kg=mass_kg,
                ballistic_coeff_kg_m2=beta,
                recovery_mass_kg=0.0,
                battery_mass_kg=float(orbital_results["battery_mass_kg"]),
                solar_mass_kg=float(orbital_results["solar_mass_kg"]),
                adcs_mass_kg=float(orbital_results["adcs_mass_kg"]),
                comms_mass_kg=float(orbital_results["comms_mass_kg"]),
                thermal_ctrl_mass_kg=float(orbital_results["thermal_ctrl_mass_kg"]),
                harness_mass_kg=float(orbital_results["harness_mass_kg"]),
                power_margin_fraction=float(orbital_results["power_margin_fraction"]),
                subsystem_mass_kg=float(orbital_results["subsystem_mass_kg"]),
                orbital_converged=bool(orbital_results["orbital_converged"]),
            )

        # Step 3: heating rate (W/cm²) → store W/m² in DesignPoint
        q_W_cm2: float = float(sutton_fn(traj.rho_stag_peak_kg_m3, nose_radius_m, traj.peak_heating_vel_ms))  # noqa: N806  # W/cm²
        q_W_m2 = q_W_cm2 * 1e4  # noqa: N806  # W/m² = heating rate per square metre

        # Step 4: TPS sizing
        tps = tps_fn(
            traj, material, cal_factor, net_load_equiv_s, pulse_s,
            nose_radius_m, frontal_area_m2, backshell_frac,
            T_backface_limit_K, T_env_K, recession_margin,
        )

        if not tps.feasible:
            return DesignPoint(
                scenario=str(params["scenario_name"]),
                schema_version=SCHEMA_VERSION,
                feasible=False,
                converged=False,
                convergence_iterations=iteration,
                final_delta=float("inf"),
                constraint_violated=tps.constraint_violated,
                peak_decel_g=traj.peak_decel_g,
                peak_heating_rate_W_m2=q_W_m2,
                heat_load_J=traj.heat_load_proxy_J,
                shear_proxy_Pa=traj.shear_proxy_Pa,
                tps_thickness_m=tps.tps_thickness_m,
                tps_mass_kg=tps.total_tps_mass_kg,
                total_mass_kg=mass_kg,
                ballistic_coeff_kg_m2=beta,
                recovery_mass_kg=0.0,
                battery_mass_kg=float(orbital_results["battery_mass_kg"]),
                solar_mass_kg=float(orbital_results["solar_mass_kg"]),
                adcs_mass_kg=float(orbital_results["adcs_mass_kg"]),
                comms_mass_kg=float(orbital_results["comms_mass_kg"]),
                thermal_ctrl_mass_kg=float(orbital_results["thermal_ctrl_mass_kg"]),
                harness_mass_kg=float(orbital_results["harness_mass_kg"]),
                power_margin_fraction=float(orbital_results["power_margin_fraction"]),
                subsystem_mass_kg=float(orbital_results["subsystem_mass_kg"]),
                orbital_converged=bool(orbital_results["orbital_converged"]),
            )
        tps_mass_kg = tps.total_tps_mass_kg

        # Step 5+6: mass closure.
        # fixed_mass is everything whose mass is known before closure_fn runs:
        # payload + avionics (fixed requirements) + orbital subsystems (converged above)
        # + TPS (just sized in Step 4).  Structure and recovery are outputs of closure_fn.
        fixed_mass = payload_mass_kg + avionics_mass_kg + subsystem_mass_kg + tps_mass_kg
        mass_result = closure_fn(
            fixed_mass,
            tps_mass_kg,
            cd,
            frontal_area_m2,
            growth_margin,
            terminal_v_ms,
            30,
            closure_tol,
            struct_mass_frac,
            entry_mass_kg,
        )
        mass_kg = mass_result.closed_dry_mass_kg
        beta = mass_result.ballistic_coeff_kg_m2

        # Step 7: convergence check
        curr = np.array([mass_kg, tps_mass_kg, beta])
        delta = float(np.linalg.norm(curr - prev))
        final_delta = delta
        if delta < CONVERGENCE_TOL:
            converged = True
            break

    if not converged:
        raise ConvergenceError(
            f"MDA did not converge in {MAX_ITERATIONS} iterations "
            f"(final delta={final_delta:.6f})",
            residual_vector=[mass_kg, tps_mass_kg, beta],
        )

    # Post-convergence recovery sizing with converged mass (MDA-06)
    rec_final = recovery_fn(mass_kg, terminal_v_ms)  # noqa: F841 — used below

    return DesignPoint(
        scenario=str(params["scenario_name"]),
        schema_version=SCHEMA_VERSION,
        feasible=True,
        # DesignPoint.converged means "both loops converged".  Entry convergence is
        # implicit (we only reach this path if the loop above exited via break).
        # Orbital convergence is forwarded from orbital_results (D-08).
        converged=bool(orbital_results["orbital_converged"]),
        convergence_iterations=iteration + 1,
        final_delta=final_delta,
        constraint_violated=None,
        peak_decel_g=traj.peak_decel_g,
        peak_heating_rate_W_m2=q_W_m2,
        heat_load_J=traj.heat_load_proxy_J,
        shear_proxy_Pa=traj.shear_proxy_Pa,
        tps_thickness_m=tps.tps_thickness_m,
        tps_mass_kg=tps_mass_kg,
        total_mass_kg=mass_kg,
        ballistic_coeff_kg_m2=beta,
        recovery_mass_kg=rec_final.recovery_mass_kg,
        battery_mass_kg=float(orbital_results["battery_mass_kg"]),
        solar_mass_kg=float(orbital_results["solar_mass_kg"]),
        adcs_mass_kg=float(orbital_results["adcs_mass_kg"]),
        comms_mass_kg=float(orbital_results["comms_mass_kg"]),
        thermal_ctrl_mass_kg=float(orbital_results["thermal_ctrl_mass_kg"]),
        harness_mass_kg=float(orbital_results["harness_mass_kg"]),
        power_margin_fraction=float(orbital_results["power_margin_fraction"]),
        subsystem_mass_kg=float(orbital_results["subsystem_mass_kg"]),
        orbital_converged=bool(orbital_results["orbital_converged"]),
    )


def _solve_orbital_loop(
    mission: MissionConcept,
    params: dict[str, Any],
    catalogues: dict[str, list[dict[str, Any]]],
) -> dict[str, float]:
    """Orbital subsystem convergence loop (MDA-01, MDA-02).

    Iterates [adcs_mass, comms_mass, battery_mass, thermal_ctrl_mass] to
    np.linalg.norm < CONVERGENCE_TOL within MAX_ITERATIONS.

    Iteration is needed even though each catalogue lookup is non-iterative on
    its own: thermal heater power depends on the total dry mass (which includes
    all subsystem masses), and average power depends on ADCS/comms selections
    that aren't known until the loop runs.  In practice the loop converges in
    1–2 iterations because the coupling is weak.

    Returns a flat dict consumed by _solve_entry_loop; subsystem_mass_kg is
    used as the fixed orbital-mass term in the entry mass-closure equation.
    """
    # Validate the mission has a subsystems block (Phase 6)
    if mission.subsystems is None:
        raise ValueError(
            f"Mission '{mission.name}' has no subsystems block; cannot run orbital loop."
        )
    adcs_type = mission.subsystems.adcs_type
    comms_link_type = mission.subsystems.comms_link_type.lower()
    power_arch = mission.subsystems.power_architecture
    mission_duration_days = float(mission.mission_duration_days)

    # Geometry from params (already a scalar, set by solution_space._build_params)
    diameter_m = float(params["diameter_m"])
    alt_km = float(params["orbit_alt_km"])
    payload_avg_power_W = float(params["payload_avg_power_W"])  # noqa: N806

    # Catalogue references (must be plain list[dict] per RESEARCH Pitfall 5)
    adcs_catalogue = catalogues["adcs"]
    comms_catalogue = catalogues["comms"]
    power_modes_catalogue = catalogues["power"]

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

        # 2. Power budget — power_modes.yaml flows straight in (duty_cycle_frac fix in Task 1)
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
        elif power_arch == "solar_battery":
            eclipse_energy_Wh = avg_power_W * (period_s / 3600.0) * eclipse_fraction  # noqa: N806
            bat = size_battery(eclipse_energy_Wh, dod_fraction=0.30)  # D-06: 30% DoD for cycle life
            battery_mass_kg = bat.mass_kg
            sol = size_solar_array(avg_power_W, eclipse_fraction)
            solar_mass_kg = sol.mass_kg
            power_margin_fraction = bat.power_margin_fraction
        elif power_arch == "host_provided":
            battery_mass_kg = 0.0
            solar_mass_kg = 0.0
            power_margin_fraction = 0.20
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
            mass_kg=float(params["dry_mass_initial_kg"]),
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

    return {
        "adcs_mass_kg": adcs_mass_kg,
        "comms_mass_kg": comms_mass_kg,
        "battery_mass_kg": battery_mass_kg,
        "solar_mass_kg": solar_mass_kg,
        "thermal_ctrl_mass_kg": thermal_ctrl_mass_kg,
        "harness_mass_kg": harness_mass_kg,
        "subsystem_mass_kg": subsystem_mass_kg,
        "power_margin_fraction": power_margin_fraction,
        "orbital_converged": 1.0 if orbital_converged else 0.0,
    }
