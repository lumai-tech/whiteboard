"""Parquet schema for outputs/solution_space.parquet (MDA-15).

SOLUTION_SPACE_SCHEMA is the authoritative list of column names.
process/solution_space.py asserts all columns are present after writing.
process/run.py can import this for manifest logging.

Phase 7 v2.0 (MDA-03): 7 new orbital subsystem columns appended;
battery_mass_kg / solar_mass_kg / converged semantics extended.
See knowledge/types.DesignPoint for column types.
"""
from __future__ import annotations

# All column names that must appear in outputs/solution_space.parquet.
# Derived from DesignPoint dataclass fields plus sweep-input echo columns.
SOLUTION_SPACE_SCHEMA: list[str] = [
    # Identity
    "scenario",
    "schema_version",
    # Sweep input echo (added by solution_space.py; reflect all 4 shared sweep axes + scenario-specific)
    "orbit_alt_km",
    "struct_mass_frac",
    "diameter_sweep_factor",
    "entry_vel_offset_kms",
    "entry_mass_kg",
    "diameter_m",
    # Sweep metadata (v5.2 — hosted_sweep support)
    "sweep_type",   # "l2_optimization" | "robustness" | "hosted_sweep"
    "axis_name",    # robustness single-axis name; None for l2_optimization and hosted_sweep
    "mission_duration_days",  # hosted_sweep 2nd axis value; None for other sweep types
    # Convergence metadata
    "feasible",
    "converged",
    "convergence_iterations",
    "final_delta",
    "constraint_violated",
    # Trajectory outputs
    "peak_decel_g",
    "peak_heating_rate_W_m2",
    "heat_load_J",
    "shear_proxy_Pa",
    # TPS outputs
    "tps_thickness_m",
    "tps_mass_kg",
    # Mass outputs
    "total_mass_kg",
    "ballistic_coeff_kg_m2",
    "recovery_mass_kg",
    # Phase 7 v2.0 — Orbital subsystem masses (MDA-03; populated by mda_kernel._solve_orbital_loop)
    "adcs_mass_kg",
    "comms_mass_kg",
    "battery_mass_kg",          # semantics updated v2.0: orbital-loop output (was v1 fixed scenario value)
    "solar_mass_kg",            # semantics updated v2.0: orbital-loop output (was v1 fixed scenario value)
    "thermal_ctrl_mass_kg",
    "harness_mass_kg",
    "power_margin_fraction",
    "subsystem_mass_kg",
    "orbital_converged",
    # Cost outputs (nullable — populated after cost.py integration in 02-05)
    "cost_parametric_GBP",
    "cost_wbs_GBP",
    # Trade engine (nullable — None before trade engine runs)
    "is_nominal",
    "maut_score",
    # v5.1 — Hosted_IOD HARLEM TPS + survival unit (ANALYSIS-SPEC §5)
    # Default 0.0 / True for non-Hosted_IOD architectures.
    "survival_unit_mass_kg",
    "bondline_penetration_ratio",
    "science_window_days",
    "science_gate_closed",   # True when science_window_days >= biology_minimum_days (REQ-MS-01 lower bound)
    "bondline_feasible",
    # v5.1 — mass closure: (entry_mass_kg − total_mass_kg) / entry_mass_kg.
    # 0.0 sentinel when total_mass_kg is unavailable (non-converged rows).
    "mass_margin_fraction",
]

# Columns that are allowed to be null/NaN in Parquet (infeasible rows or pre-trade-engine)
NULLABLE_COLUMNS: list[str] = [
    "cost_parametric_GBP",
    "cost_wbs_GBP",
    "maut_score",
    "constraint_violated",
    "axis_name",
    "mission_duration_days",
]
