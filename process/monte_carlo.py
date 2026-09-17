"""Monte Carlo performance engine (MC-01 through MC-04 / Phase 13).

Pool.map workers call knowledge.trajectory.integrate_3dof with pre-drawn dispersed
inputs. Output: outputs/monte_carlo.parquet (15 columns, 500 rows by default).

Pattern replicates process/solution_space.py:
  - Worker function _run_mc_shot is module-level (multiprocessing pickle)
  - Pool created inside run_monte_carlo() body (never module level — spawn deadlock)
  - All draws pre-generated in parent rng before Pool.map (MC-02 invariant)
  - Pool.map (NOT imap_unordered) preserves shot_id order (verify-repro contract)
"""
from __future__ import annotations

import dataclasses
import multiprocessing
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from analyses.astrodynamics.trajectory import integrate_3dof
from analyses.types import UncertaintyModel

# ── Constants ───────────────────────────────────────────────────────────────
_RE_M: float = 6_371_000.0  # Earth radius (m); matches knowledge/trajectory.py _RE_M
_DRS_TRIGGER_ALT_KM: float = 6.0  # PRD §6.1 nominal DRS deploy altitude
_CROSSTRACK_SIGMA_M: float = 300.0  # synthetic crosstrack σ (D-04)

# ── Output schema (PRD §7.4 + MC-01 — exact column order) ─────────────────
MC_COLUMN_ORDER: tuple[str, ...] = (
    "shot_id",
    "eip_fpa_deg",
    "eip_velocity_ms",
    "eip_alt_km",
    "mass_kg",
    "cd",
    "density_scale",
    "peak_decel_g",
    "peak_heating_rate_W_m2",
    "heat_load_J",
    "terminal_velocity_ms",
    "touchdown_lat_offset_m",
    "touchdown_lon_offset_m",
    "drs_deploy_alt_km",
    "feasible",
)

MC_SCHEMA: pa.Schema = pa.schema([
    pa.field("shot_id",                 pa.int64()),
    pa.field("eip_fpa_deg",             pa.float64()),
    pa.field("eip_velocity_ms",         pa.float64()),
    pa.field("eip_alt_km",              pa.float64()),
    pa.field("mass_kg",                 pa.float64()),
    pa.field("cd",                      pa.float64()),
    pa.field("density_scale",           pa.float64()),
    pa.field("peak_decel_g",            pa.float64()),
    pa.field("peak_heating_rate_W_m2",  pa.float64()),
    pa.field("heat_load_J",             pa.float64()),   # unit is J/m² (heat flux ∫ W/m² dt); column kept as heat_load_J for parquet back-compat
    pa.field("terminal_velocity_ms",    pa.float64()),
    pa.field("touchdown_lat_offset_m",  pa.float64()),
    pa.field("touchdown_lon_offset_m",  pa.float64()),
    pa.field("drs_deploy_alt_km",       pa.float64()),
    pa.field("feasible",                pa.bool_()),
])


@dataclasses.dataclass(frozen=True)
class MCNominalInputs:
    """Minimal nominal-design payload for MC workers (Plan 13-02 RESEARCH Q3).

    DesignPoint has 20+ required fields; MC workers only need the 6 below.
    """
    mass_kg: float
    diameter_m: float
    cd: float
    fpa_deg: float
    velocity_ms: float
    altitude_km: float
    rn_m: float = 0.15  # default rn matches integrate_3dof default


# ── Helper: integrate one trajectory and extract MC metrics ────────────────
def _trajectory_metrics(
    mass_kg: float,
    diameter_m: float,
    cd: float,
    fpa_deg: float,
    velocity_ms: float,
    altitude_km: float,
    density_scale: float,
    rn_m: float,
) -> dict[str, Any]:
    """Run integrate_3dof and extract the 7 derived MC metrics.

    Returns a dict with keys: peak_decel_g, peak_heating_rate_W_m2,
    heat_load_J, terminal_velocity_ms, downrange_m, drs_deploy_alt_km,
    feasible.
    """
    tr = integrate_3dof(
        mass_kg=mass_kg,
        diameter_m=diameter_m,
        cd=cd,
        fpa_deg=fpa_deg,
        velocity_ms=velocity_ms,
        altitude_km=altitude_km,
        rn_m=rn_m,
        density_scale=density_scale,
    )
    # Pitfall 6: solver-failed shots have time_series=None and no usable physics.
    if tr.time_series is None or len(tr.time_series.time_s) < 2:
        return {
            "peak_decel_g": 0.0,
            "peak_heating_rate_W_m2": 0.0,
            "heat_load_J": 0.0,
            "terminal_velocity_ms": float("nan"),
            "downrange_m": float("nan"),
            "drs_deploy_alt_km": float("nan"),
            "feasible": False,
        }

    t_arr = np.array(tr.time_series.time_s, dtype=float)
    h_arr_km = np.array(tr.time_series.alt_km, dtype=float)
    v_arr = np.array(tr.time_series.vel_ms, dtype=float)
    gamma_arr = np.deg2rad(np.array(tr.time_series.fpa_deg, dtype=float))
    q_arr = np.array(tr.time_series.heating_rate_W_m2, dtype=float)

    # Downrange via D-04 trapezoid
    h_arr_m = h_arr_km * 1e3
    dx_dt = v_arr * np.cos(gamma_arr) * (_RE_M / (_RE_M + h_arr_m))
    downrange_m = float(np.trapz(dx_dt, t_arr))

    # DRS deploy altitude: first index where altitude ≤ 6.0 km
    drs_indices = np.where(h_arr_km <= _DRS_TRIGGER_ALT_KM)[0]
    if len(drs_indices) > 0:
        drs_deploy_alt_km = float(h_arr_km[drs_indices[0]])
    else:
        # skip-out / steep — never reached DRS altitude; record final altitude
        drs_deploy_alt_km = float(h_arr_km[-1])

    return {
        "peak_decel_g": float(tr.peak_decel_g),
        "peak_heating_rate_W_m2": float(np.max(q_arr)) if q_arr.size else 0.0,
        "heat_load_J": float(np.trapz(q_arr, t_arr)) if t_arr.size > 1 else 0.0,  # J/m²: ∫ heating_rate_W_m2 dt
        "terminal_velocity_ms": float(v_arr[-1]),
        "downrange_m": downrange_m,
        "drs_deploy_alt_km": drs_deploy_alt_km,
        "feasible": bool(tr.feasible),
    }


# ── Module-level worker (REQUIRED for multiprocessing pickle) ──────────────
def _run_mc_shot(
    args: tuple[int, float, float, float, float, float, float, float, float],
) -> dict[str, Any]:
    """Single MC shot. Module-level for spawn pickle.

    args = (shot_id, eip_fpa_deg, eip_velocity_ms, eip_alt_km,
            mass_kg, cd, density_scale, diameter_m, rn_m)
    """
    (
        shot_id, eip_fpa_deg, eip_velocity_ms, eip_alt_km,
        mass_kg, cd, density_scale, diameter_m, rn_m,
    ) = args
    metrics = _trajectory_metrics(
        mass_kg=mass_kg,
        diameter_m=diameter_m,
        cd=cd,
        fpa_deg=eip_fpa_deg,
        velocity_ms=eip_velocity_ms,
        altitude_km=eip_alt_km,
        density_scale=density_scale,
        rn_m=rn_m,
    )
    return {
        "shot_id": int(shot_id),
        "eip_fpa_deg": float(eip_fpa_deg),
        "eip_velocity_ms": float(eip_velocity_ms),
        "eip_alt_km": float(eip_alt_km),
        "mass_kg": float(mass_kg),
        "cd": float(cd),
        "density_scale": float(density_scale),
        **metrics,  # peak_decel_g, peak_heating_rate_W_m2, heat_load_J,
                   # terminal_velocity_ms, downrange_m, drs_deploy_alt_km, feasible
    }


# ── Public API ─────────────────────────────────────────────────────────────
def run_monte_carlo(
    nominal: MCNominalInputs,
    uncertainty: UncertaintyModel,
    n_shots: int = 500,
    seed: int = 42,
    workers: int | None = None,
    output_path: str | None = "outputs/monte_carlo.parquet",
) -> pd.DataFrame:
    """Run n_shots dispersed trajectories in parallel; write monte_carlo.parquet.

    Per MC-02: all draws are pre-generated in the parent process before Pool.map.
    Per D-04: synthetic crosstrack uses a SEPARATE rng seeded at seed+1.
    Per MC-03: PyArrow direct write with compression="snappy", version="2.6".
    Per Pitfall 7: nominal_downrange computed BEFORE Pool.map for offset reference.
    """
    # Pitfall 2: spawn must already be set in run.py main() — check (do not call set).
    if multiprocessing.get_start_method() != "spawn":
        raise RuntimeError(
            f"run_monte_carlo requires spawn start method; got {multiprocessing.get_start_method()}"
        )

    # ── Step 1: Compute nominal downrange (reference for offsets) ─────────
    nominal_metrics = _trajectory_metrics(
        mass_kg=nominal.mass_kg,
        diameter_m=nominal.diameter_m,
        cd=nominal.cd,
        fpa_deg=nominal.fpa_deg,
        velocity_ms=nominal.velocity_ms,
        altitude_km=nominal.altitude_km,
        density_scale=1.0,
        rn_m=nominal.rn_m,
    )
    nominal_downrange_m = nominal_metrics["downrange_m"]
    if not np.isfinite(nominal_downrange_m):
        nominal_downrange_m = 0.0  # fall back so offsets are NaN-safe

    # ── Step 2: Pre-draw all n_shots × 6 dispersion samples in parent process ─
    rng = np.random.default_rng(seed)
    fpa_draws = rng.normal(nominal.fpa_deg, uncertainty.eip_fpa_sigma_deg, n_shots)
    vel_draws = rng.normal(nominal.velocity_ms, uncertainty.eip_velocity_sigma_ms, n_shots)
    alt_draws = rng.normal(nominal.altitude_km, uncertainty.eip_altitude_sigma_km, n_shots)
    mass_draws = rng.normal(nominal.mass_kg, nominal.mass_kg * uncertainty.mass_sigma_pct / 100.0, n_shots)
    cd_draws = rng.normal(nominal.cd, nominal.cd * uncertainty.cd_sigma_pct / 100.0, n_shots)
    density_scale_draws = rng.normal(1.0, uncertainty.density_sigma_pct / 100.0, n_shots)
    density_scale_draws = np.maximum(density_scale_draws, 0.01)  # physical floor: density scale must be positive

    # Separate rng stream for synthetic crosstrack (D-04)
    crosstrack_rng = np.random.default_rng(seed + 1)
    crosstrack_offsets = crosstrack_rng.normal(0.0, _CROSSTRACK_SIGMA_M, n_shots)

    # ── Step 3: Build args_list and run Pool.map ──────────────────────────
    args_list = [
        (
            i,
            float(fpa_draws[i]),
            float(vel_draws[i]),
            float(alt_draws[i]),
            float(mass_draws[i]),
            float(cd_draws[i]),
            float(density_scale_draws[i]),
            float(nominal.diameter_m),
            float(nominal.rn_m),
        )
        for i in range(n_shots)
    ]
    workers_n = workers if workers is not None else max(1, (os.cpu_count() or 2) - 1)
    with multiprocessing.Pool(workers_n) as pool:
        results = pool.map(_run_mc_shot, args_list)

    # ── Step 4: Compute touchdown offsets in parent (deterministic) ───────
    for i, row in enumerate(results):
        dr_m = row.pop("downrange_m")
        if np.isfinite(dr_m):
            row["touchdown_lat_offset_m"] = float(dr_m - nominal_downrange_m)
        else:
            row["touchdown_lat_offset_m"] = float("nan")
        row["touchdown_lon_offset_m"] = float(crosstrack_offsets[i])

    # ── Step 5: Build DataFrame, enforce column order ─────────────────────
    df = pd.DataFrame(results)
    missing = [c for c in MC_COLUMN_ORDER if c not in df.columns]
    if missing:
        raise ValueError(f"MC output missing required columns: {missing}")
    df = df[list(MC_COLUMN_ORDER)]

    # ── Step 6: PyArrow direct write (MC-03) ──────────────────────────────
    if output_path:
        resolved = Path(output_path).resolve()
        # Guard against path traversal: reject paths that include ".." components
        # before resolution (e.g. "outputs/../../etc/cron.d/pwned").
        if ".." in Path(output_path).parts:
            raise ValueError(
                f"output_path must not contain '..' components; got {output_path}"
            )
        os.makedirs(resolved.parent, exist_ok=True)
        table = pa.Table.from_pandas(df, schema=MC_SCHEMA, preserve_index=False)
        pq.write_table(  # type: ignore[no-untyped-call]
            table,
            str(resolved),
            compression="snappy",
            version="2.6",
        )

    feasible_count = int(df["feasible"].sum())
    print(f"Monte Carlo written: {output_path} ({len(df)} shots, {feasible_count} feasible)")
    return df
