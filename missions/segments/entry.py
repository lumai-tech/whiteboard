"""Entry segment — entry-phase convergence loop (Phase 18 / ARCH-01).

Wraps the SAME knowledge/ functions used by process/mda_kernel._solve_entry_loop.
The convergence loop body is replicated verbatim from mda_kernel lines 96-335 with
only the input/output adapters changed to accept v4 Vehicle/MissionState/AnalysisSet.

CRITICAL: Do NOT import from process/mda_kernel. All physics calls go directly to
knowledge/ modules via AVAILABLE_METHODS dispatch — this is the invariant that
lets Plan 05's SHA-256 gate pass.

Phase 18 adapter note:
  Entry.evaluate() accepts two optional keyword-only override arguments used in
  the numerical parity tests (and by StageDisposalRide):
    orbital_results   — pre-computed orbital subsystem dict (if omitted, zero-subsystem fallback)
    params_override   — full params dict (if omitted, built from vehicle/state/MISSION.yaml)
    methods_override  — full methods dict (if omitted, loaded from MISSION.yaml)
  Phase 19+ will pass these through AnalysisSet; Phase 18 loads from YAML directly.
"""
from __future__ import annotations

import dataclasses
import importlib
import logging
import math
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import yaml

from core.data import Data
from core.state import MissionState
from analyses.types import ConvergenceError
from missions.segments.base import MissionSegment

if TYPE_CHECKING:
    from analyses.base import AnalysisSet
    from core.vehicle import Vehicle

# Convergence constants — copied verbatim from process/mda_kernel.py lines 52-62.
MAX_ITERATIONS = 50
CONVERGENCE_TOL = 0.001
_HARNESS_FRACTION = 0.10
_AVIONICS_POWER_W = 5.0
_THERMAL_ABSORPTIVITY = 0.3
_THERMAL_EMISSIVITY = 0.85
_THERMAL_T_MIN_K = 273.0

SCHEMA_VERSION = "2.0.0"


def _get_method(module_path: str, method_name: str) -> Callable[..., Any]:
    """Dispatch: load callable by name from a knowledge module's AVAILABLE_METHODS.

    Replicated from process/mda_kernel._get_method (lines 65-77). Must stay
    functionally identical to preserve Plan 05 SHA-256 parity.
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
    """Resolve entry_integrator with v3.0 auto-upgrade.

    Replicated from process/mda_kernel._resolve_entry_method (lines 80-93).
    """
    m: str = methods["trajectory"]["entry_integrator"]
    if m == "smith_ballistic":
        logging.warning(
            "entry_integrator='smith_ballistic' upgraded to numeric_3dof for v3.0. "
            "Update MISSION.yaml to silence this warning."
        )
        return "numeric_3dof"
    return m


def _load_trajectory_class(name: str) -> dict[str, Any]:
    """Load a single trajectory class by name from data/trajectory_classes.yaml."""
    all_classes = {
        tc["name"]: tc
        for tc in yaml.safe_load(
            Path("data/trajectory_classes.yaml").read_text()
        )["trajectory_classes"]
    }
    if name not in all_classes:
        raise ValueError(
            f"trajectory_class='{name}' not found in data/trajectory_classes.yaml. "
            f"Available: {sorted(all_classes.keys())}"
        )
    return dict(all_classes[name])


def _load_tps_material(name: str) -> dict[str, Any]:
    """Load a single TPS material by name from data/tps_candidates.yaml."""
    all_mats = {
        tc["name"]: tc
        for tc in yaml.safe_load(
            Path("data/tps_candidates.yaml").read_text()
        )["tps_candidates"]
    }
    if name not in all_mats:
        raise ValueError(
            f"tps_material='{name}' not found in data/tps_candidates.yaml. "
            f"Available: {sorted(all_mats.keys())}"
        )
    return dict(all_mats[name])


def _load_methods_for_entry() -> dict[str, Any]:
    """Load methods dispatch dict from MISSION.yaml's methods: block.

    Phase 18 self-contained loader — Phase 19+ will pass methods through AnalysisSet.
    """
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    m = raw.get("methods", {})
    return {
        "trajectory": m.get("trajectory", {"entry_integrator": "numeric_3dof"}),
        "thermal": m.get("thermal", {
            "heating_relation": "sutton_graves",
            "tps_sizing_method": "ablative_charring",
        }),
        "mass": m.get("mass", {
            "structural_method": "mass_fraction",
            "recovery_method": "parachute",
            "closure_method": "mass_closure",
        }),
    }


def _run_entry_loop(
    diameter_m: float,
    cd: float,
    nose_radius_ratio: float,
    backshell_frac: float,
    entry_mass_kg: float,
    dry_mass_initial_kg: float,
    payload_mass_kg: float,
    avionics_mass_kg: float,
    subsystem_mass_kg: float,
    struct_mass_frac: float,
    growth_margin: float,
    terminal_v_ms: float,
    closure_tol: float,
    trajectory_class: dict[str, Any],
    material: dict[str, Any],
    constraints: dict[str, Any],
    atm: dict[str, Any],
    methods: dict[str, Any],
    orbital_results: dict[str, float],
    scenario_name: str,
    efpa_deg_override: float | None = None,
    entry_velocity_ms_override: float | None = None,
) -> Data:
    """Entry-phase MDA convergence loop — mirrors _solve_entry_loop body exactly.

    All overrides (efpa_deg_override, entry_velocity_ms_override) replace the
    trajectory_class defaults when provided (used by StageDisposalRide to inject
    EIP derived from the launch vehicle catalogue — ARCH-03).

    Returns a Data container with all entry-loop output keys.
    """
    # --- Geometry ---
    nose_radius_m = nose_radius_ratio * diameter_m
    frontal_area_m2 = math.pi * (diameter_m / 2.0) ** 2

    # --- Unpack params from trajectory_class ---
    rho0: float = float(atm["rho0_kg_m3"])
    hd_km: float = float(atm["hd_km"])

    entry_velocity_kms: float = (
        entry_velocity_ms_override / 1000.0
        if entry_velocity_ms_override is not None
        else float(trajectory_class["entry_velocity_kms"])
    )
    efpa_deg: float = (
        efpa_deg_override
        if efpa_deg_override is not None
        else float(trajectory_class["nominal_efpa_deg"])
    )
    cal_factor: float = float(trajectory_class["HBI_CalFactor"])
    net_load_equiv_s: float = float(trajectory_class["Net_Load_Equivalent_s"])
    pulse_s: float = float(trajectory_class["HBI_Effective_Pulse_s"])

    T_backface_limit_K: float = float(constraints.get("tps_backface_limit_T_K", 450.0))  # noqa: N806
    recession_margin: float = float(constraints.get("tps_recession_margin", 1.2))
    T_env_K: float = float(atm.get("T_env_K", 300.0))  # noqa: N806

    # --- Dispatch methods (verbatim from mda_kernel lines 147-160) ---
    _integrator_name: str = _resolve_entry_method(methods)
    _use_3dof: bool = (_integrator_name == "numeric_3dof")
    _integrate_3dof_fn: Callable[..., Any] | None = None
    if _use_3dof:
        from analyses.astrodynamics.trajectory import integrate_3dof as _integrate_3dof_fn  # noqa: PLC0415
        smith_fn: Callable[..., Any] | None = None
    else:
        smith_fn = _get_method("analyses.astrodynamics.trajectory", _integrator_name)
    sutton_fn = _get_method("analyses.structures.thermal", methods["thermal"]["heating_relation"])
    tps_fn = _get_method("analyses.structures.thermal", methods["thermal"]["tps_sizing_method"])
    recovery_fn = _get_method("analyses.structures.mass", methods["mass"]["recovery_method"])
    closure_fn = _get_method("analyses.structures.mass", methods["mass"]["closure_method"])

    # --- Initial seed (verbatim from mda_kernel lines 163-167) ---
    mass_kg: float = float(dry_mass_initial_kg)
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
            assert _integrate_3dof_fn is not None
            traj = _integrate_3dof_fn(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                fpa_deg=efpa_deg,
                velocity_ms=entry_velocity_kms * 1000.0,
                rn_m=nose_radius_m,
            )
            _decel_limit_g = float(guardrails.get("payload_decel_limit_g", 12.0))
            if traj.feasible and traj.peak_decel_g > _decel_limit_g:
                traj = _dc.replace(traj, feasible=False, constraint_violated="decel_limit")
        else:
            traj = smith_fn(mass_kg, nose_radius_m, cd, entry_velocity_kms, efpa_deg, rho0, hd_km, guardrails)  # type: ignore[misc]

        if not traj.feasible:
            result = Data()
            result["feasible"] = False
            result["converged"] = False
            result["convergence_iterations"] = iteration
            result["final_delta"] = float("inf")
            result["constraint_violated"] = traj.constraint_violated
            result["peak_decel_g"] = traj.peak_decel_g
            result["peak_heating_rate_W_m2"] = 0.0
            result["heat_load_J"] = traj.heat_load_proxy_J
            result["shear_proxy_Pa"] = traj.shear_proxy_Pa
            result["tps_thickness_m"] = 0.0
            result["tps_mass_kg"] = 0.0
            result["total_mass_kg"] = mass_kg
            result["ballistic_coeff_kg_m2"] = beta
            result["recovery_mass_kg"] = 0.0
            result["battery_mass_kg"] = float(orbital_results["battery_mass_kg"])
            result["solar_mass_kg"] = float(orbital_results["solar_mass_kg"])
            result["adcs_mass_kg"] = float(orbital_results["adcs_mass_kg"])
            result["comms_mass_kg"] = float(orbital_results["comms_mass_kg"])
            result["thermal_ctrl_mass_kg"] = float(orbital_results["thermal_ctrl_mass_kg"])
            result["harness_mass_kg"] = float(orbital_results["harness_mass_kg"])
            result["power_margin_fraction"] = float(orbital_results["power_margin_fraction"])
            result["subsystem_mass_kg"] = float(orbital_results["subsystem_mass_kg"])
            result["orbital_converged"] = bool(orbital_results["orbital_converged"])
            return result

        # Step 3: heating rate
        q_W_cm2: float = float(sutton_fn(traj.rho_stag_peak_kg_m3, nose_radius_m, traj.peak_heating_vel_ms))  # noqa: N806
        q_W_m2 = q_W_cm2 * 1e4  # noqa: N806

        # Step 4: TPS sizing
        tps = tps_fn(
            traj, material, cal_factor, net_load_equiv_s, pulse_s,
            nose_radius_m, frontal_area_m2, backshell_frac,
            T_backface_limit_K, T_env_K, recession_margin,
        )

        if not tps.feasible:
            result = Data()
            result["feasible"] = False
            result["converged"] = False
            result["convergence_iterations"] = iteration
            result["final_delta"] = float("inf")
            result["constraint_violated"] = tps.constraint_violated
            result["peak_decel_g"] = traj.peak_decel_g
            result["peak_heating_rate_W_m2"] = q_W_m2
            result["heat_load_J"] = traj.heat_load_proxy_J
            result["shear_proxy_Pa"] = traj.shear_proxy_Pa
            result["tps_thickness_m"] = tps.tps_thickness_m
            result["tps_mass_kg"] = tps.total_tps_mass_kg
            result["total_mass_kg"] = mass_kg
            result["ballistic_coeff_kg_m2"] = beta
            result["recovery_mass_kg"] = 0.0
            result["battery_mass_kg"] = float(orbital_results["battery_mass_kg"])
            result["solar_mass_kg"] = float(orbital_results["solar_mass_kg"])
            result["adcs_mass_kg"] = float(orbital_results["adcs_mass_kg"])
            result["comms_mass_kg"] = float(orbital_results["comms_mass_kg"])
            result["thermal_ctrl_mass_kg"] = float(orbital_results["thermal_ctrl_mass_kg"])
            result["harness_mass_kg"] = float(orbital_results["harness_mass_kg"])
            result["power_margin_fraction"] = float(orbital_results["power_margin_fraction"])
            result["subsystem_mass_kg"] = float(orbital_results["subsystem_mass_kg"])
            result["orbital_converged"] = bool(orbital_results["orbital_converged"])
            return result

        tps_mass_kg = tps.total_tps_mass_kg

        # Step 5+6: mass closure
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
            f"Entry did not converge in {MAX_ITERATIONS} iterations "
            f"(final delta={final_delta:.6f})",
            residual_vector=[mass_kg, tps_mass_kg, beta],
        )

    # Post-convergence recovery sizing
    rec_final = recovery_fn(mass_kg, terminal_v_ms)

    result = Data()
    result["feasible"] = True
    result["converged"] = bool(orbital_results.get("orbital_converged", True))
    result["convergence_iterations"] = iteration + 1
    result["final_delta"] = final_delta
    result["constraint_violated"] = None
    result["peak_decel_g"] = traj.peak_decel_g
    result["peak_heating_rate_W_m2"] = q_W_m2
    result["heat_load_J"] = traj.heat_load_proxy_J
    result["shear_proxy_Pa"] = traj.shear_proxy_Pa
    result["tps_thickness_m"] = tps.tps_thickness_m
    result["tps_mass_kg"] = tps_mass_kg
    result["total_mass_kg"] = mass_kg
    result["ballistic_coeff_kg_m2"] = beta
    result["recovery_mass_kg"] = rec_final.recovery_mass_kg
    result["battery_mass_kg"] = float(orbital_results["battery_mass_kg"])
    result["solar_mass_kg"] = float(orbital_results["solar_mass_kg"])
    result["adcs_mass_kg"] = float(orbital_results["adcs_mass_kg"])
    result["comms_mass_kg"] = float(orbital_results["comms_mass_kg"])
    result["thermal_ctrl_mass_kg"] = float(orbital_results["thermal_ctrl_mass_kg"])
    result["harness_mass_kg"] = float(orbital_results["harness_mass_kg"])
    result["power_margin_fraction"] = float(orbital_results["power_margin_fraction"])
    result["subsystem_mass_kg"] = float(orbital_results["subsystem_mass_kg"])
    result["orbital_converged"] = bool(orbital_results["orbital_converged"])
    return result


# Default zero orbital_results for when no OnOrbit segment has been run yet
_ZERO_ORBITAL_RESULTS: dict[str, float] = {
    "subsystem_mass_kg": 0.0,
    "battery_mass_kg": 0.0,
    "solar_mass_kg": 0.0,
    "adcs_mass_kg": 0.0,
    "comms_mass_kg": 0.0,
    "thermal_ctrl_mass_kg": 0.0,
    "harness_mass_kg": 0.0,
    "power_margin_fraction": 0.0,
    "orbital_converged": 0.0,
}


class Entry(MissionSegment):
    """Entry phase — β→trajectory→heating→TPS→mass convergence loop (MDA-01).

    Wraps process/mda_kernel._solve_entry_loop using the same knowledge/ functions.
    Produces numerically identical results for identical inputs.
    """

    tag: str = "entry"

    def __init__(
        self,
        trajectory_class: str,
        tps_material: str,
        target_fpa_deg: float | None = None,
        target_alt_km: float = 120.0,
        target_velocity_ms: float | None = None,  # noqa: N803  # ms = m/s velocity
        dry_mass_initial_kg: float | None = None,
        entry_mass_kg: float | None = None,
        avionics_mass_kg: float | None = None,
    ) -> None:
        # Phase 18: target_fpa_deg / target_velocity_ms, when provided, override the
        # trajectory_class's nominal_efpa_deg / entry_velocity_kms. StageDisposalRide
        # uses this override to inject EIP derived from the launch vehicle catalogue.
        #
        # dry_mass_initial_kg / entry_mass_kg / avionics_mass_kg: when provided,
        # override the state-derived defaults so that numerical parity with the legacy
        # mda_kernel is preserved. The legacy kernel reads these from MissionConcept
        # (MISSION.yaml fields); the v4 segment receives them from the architecture factory.
        self.trajectory_class = trajectory_class
        self.tps_material = tps_material
        self.target_fpa_deg = target_fpa_deg
        self.target_alt_km = target_alt_km
        self.target_velocity_ms = target_velocity_ms
        self.dry_mass_initial_kg = dry_mass_initial_kg
        self.entry_mass_kg = entry_mass_kg
        self.avionics_mass_kg = avionics_mass_kg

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
        orbital_results: dict[str, float] | None = None,
        params_override: dict[str, Any] | None = None,
        methods_override: dict[str, Any] | None = None,
    ) -> tuple[Data, MissionState]:
        """Run entry convergence loop and return entry results + updated state.

        Keyword-only overrides (Phase 18 seam):
          orbital_results   — subsystem masses from OnOrbit segment (or zeros)
          params_override   — full params dict as run.py builds it (numerical parity tests)
          methods_override  — full methods dict as run.py builds it (numerical parity tests)

        Phase 19+: these overrides will be removed; analyses.orbital and analyses.trajectory
        will provide the equivalent data.
        """
        # --- Orbital results: use provided, or read from state.segment_results, or zeros ---
        # Phase 18 parity fix: when orbital_results is not injected explicitly (normal MDA.run()
        # path), try to read them from state.segment_results["on_orbit"] — MDA.run() stores
        # each segment's output there so downstream segments get the real orbital masses.
        if orbital_results is not None:
            orb: dict[str, float] = orbital_results
        else:
            on_orbit_seg_data = state.segment_results.get("on_orbit")
            if on_orbit_seg_data is not None:
                # Convert Data (which supports .get()) to plain dict for the loop
                orb = {
                    "subsystem_mass_kg": float(on_orbit_seg_data.get("subsystem_mass_kg", 0.0)),
                    "battery_mass_kg": float(on_orbit_seg_data.get("battery_mass_kg", 0.0)),
                    "solar_mass_kg": float(on_orbit_seg_data.get("solar_mass_kg", 0.0)),
                    "adcs_mass_kg": float(on_orbit_seg_data.get("adcs_mass_kg", 0.0)),
                    "comms_mass_kg": float(on_orbit_seg_data.get("comms_mass_kg", 0.0)),
                    "thermal_ctrl_mass_kg": float(on_orbit_seg_data.get("thermal_ctrl_mass_kg", 0.0)),
                    "harness_mass_kg": float(on_orbit_seg_data.get("harness_mass_kg", 0.0)),
                    "power_margin_fraction": float(on_orbit_seg_data.get("power_margin_fraction", 1.0)),
                    "orbital_converged": float(on_orbit_seg_data.get("orbital_converged", 1.0)),
                }
            else:
                orb = dict(_ZERO_ORBITAL_RESULTS)
        subsystem_mass_kg = float(orb.get("subsystem_mass_kg", 0.0))

        # --- Load trajectory_class and tps_material ---
        # ARCH-04 parity: when params_override provides pre-built trajectory_class /
        # material dicts (e.g. from _run_single_v4 with velocity offset applied),
        # use them directly instead of reloading from YAML.  This is the only way
        # the sweep velocity offset reaches the physics without changing the segment
        # constructor interface.
        if params_override is not None and "trajectory_class" in params_override:
            tc = dict(params_override["trajectory_class"])
        else:
            tc = _load_trajectory_class(self.trajectory_class)

        if params_override is not None and "material" in params_override:
            mat = dict(params_override["material"])
        else:
            mat = _load_tps_material(self.tps_material)

        # --- Methods dispatch ---
        methods = methods_override if methods_override is not None else _load_methods_for_entry()

        # --- Build scalar physics inputs from vehicle/state or params_override ---
        if params_override is not None:
            diameter_m = float(params_override["diameter_m"])
            # cd, nose_radius_ratio, backshell_tps_frac come from scenario_config in legacy
            # (run_mda builds these from MissionConcept). When params_override includes them
            # explicitly (numerical parity tests), use them directly; otherwise fall back to
            # vehicle geometry.
            cd = float(params_override.get("cd") or vehicle.geometry.Cd)
            nose_radius_ratio = float(
                params_override["nose_radius_ratio"]
                if "nose_radius_ratio" in params_override
                else getattr(vehicle.geometry, "nose_radius_ratio", 0.16) or 0.16
            )
            backshell_frac = float(
                params_override["backshell_tps_frac"]
                if "backshell_tps_frac" in params_override
                else getattr(vehicle.geometry, "backshell_tps_frac", 0.08) or 0.08
            )
            entry_mass_kg = float(
                params_override.get("entry_mass_kg") or state.mass_kg
            )
            dry_mass_initial_kg = float(params_override["dry_mass_initial_kg"])
            payload_mass_kg = float(params_override["payload_mass_kg"])
            avionics_mass_kg = float(params_override.get("avionics_mass_kg") or 0.0)
            struct_mass_frac = float(params_override.get("struct_mass_frac", 0.18))
            growth_margin = float(params_override.get("mass_growth_frac", 0.15))
            constraints = dict(params_override.get("constraints") or {})
            atm = dict(params_override.get("atmosphere") or {"rho0_kg_m3": 1.226, "hd_km": 7.256, "T_env_K": 300.0})
        else:
            # Build from v4 vehicle/state directly.
            # Phase 18 parity fix: when dry_mass_initial_kg / entry_mass_kg were provided
            # at construction time (via the architecture factory), use those values — they
            # mirror what the legacy mda_kernel reads from MissionConcept (MISSION.yaml
            # dry_mass_initial_kg / entry_mass_kg fields). Without this override the segment
            # uses state.mass_kg = payload_mass_kg + accumulated subsystem masses, which
            # differs from the legacy seed and breaks the SHA-256 gate.
            diameter_m = vehicle.geometry.diameter_m
            cd = vehicle.geometry.Cd
            nose_radius_ratio = float(getattr(vehicle.geometry, "nose_radius_ratio", 0.16) or 0.16)
            backshell_frac = float(getattr(vehicle.geometry, "backshell_tps_frac", 0.08) or 0.08)
            entry_mass_kg = (
                self.entry_mass_kg if self.entry_mass_kg is not None else state.mass_kg
            )
            dry_mass_initial_kg = (
                self.dry_mass_initial_kg if self.dry_mass_initial_kg is not None else state.mass_kg
            )
            payload_mass_kg = vehicle.payload.mass_kg
            avionics_mass_kg = (
                self.avionics_mass_kg if self.avionics_mass_kg is not None else 0.0
            )
            struct_mass_frac = 0.18
            growth_margin = 0.15
            constraints = {}
            atm = {"rho0_kg_m3": 1.226, "hd_km": 7.256, "T_env_K": 300.0}

        terminal_v_ms = float(constraints.get("terminal_velocity_m_s", 8.0))
        closure_tol = float(constraints.get("mass_closure_tolerance_frac", 0.02))

        # --- Run loop ---
        result = _run_entry_loop(
            diameter_m=diameter_m,
            cd=cd,
            nose_radius_ratio=nose_radius_ratio,
            backshell_frac=backshell_frac,
            entry_mass_kg=entry_mass_kg,
            dry_mass_initial_kg=dry_mass_initial_kg,
            payload_mass_kg=payload_mass_kg,
            avionics_mass_kg=avionics_mass_kg,
            subsystem_mass_kg=subsystem_mass_kg,
            struct_mass_frac=struct_mass_frac,
            growth_margin=growth_margin,
            terminal_v_ms=terminal_v_ms,
            closure_tol=closure_tol,
            trajectory_class=tc,
            material=mat,
            constraints=constraints,
            atm=atm,
            methods=methods,
            orbital_results=orb,
            scenario_name=vehicle.tag,
            efpa_deg_override=self.target_fpa_deg,
            entry_velocity_ms_override=self.target_velocity_ms,
        )

        # --- Updated state ---
        total_mass = result.get("total_mass_kg", state.mass_kg)
        new_state = dataclasses.replace(state, mass_kg=float(total_mass))
        # Entry happens in seconds; do not increment time_elapsed_days.

        return result, new_state
