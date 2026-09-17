"""Trade engine — MAUT ranking and trade_study.json output (MDA-10, MDA-11).

Takes the solution space as a value, computes MAUT scores for all feasible design
points, and writes outputs/trade_study.json.

It neither reads nor writes `outputs/solution_space.parquet` (TD-055). It receives
the enriched frame and returns it scored; `solution_space_publication` performs the
single write. Reading the parquet here would have made this step's inputs depend on
which earlier step had happened to write the file.

Usage (called from process/run.py after the hosted-TPS enrichment completes):
    from process.trade_engine import run_trade_engine
    result = run_trade_engine(mission, solution_space=df_sweep)

CRITICAL:
- AHPConsistencyError is NOT caught here. It propagates to the caller in run.py.
  If CR > 0.10 and allow_inconsistent_ahp is False in MISSION.yaml, the caller
  decides how to handle (abort or warn).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from analyses.trades.trades import ahp_weights, maut_score, sensitivity, utility
from analyses.types import AHPConsistencyError  # noqa: F401 — imported for propagation; NOT caught here


@dataclass(frozen=True)
class TradeEngineResult:
    """What the trade engine produces: the study payload and the scored frame.

    Two outputs rather than one because the step genuinely has two consumers — the
    published `trade_study.json` and the solution space that later steps extend.
    Returning the frame is what lets the parquet keep a single writer.
    """

    study: dict[str, Any]
    solution_space: pd.DataFrame

# ---------------------------------------------------------------------------
# MOE derivation helpers
# ---------------------------------------------------------------------------

def _derive_moe_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Derive the three MOE columns from raw Parquet columns.

    MOE columns derived:
      - mass_efficiency   = 1.0 / total_mass_kg  (higher = lighter = better)
      - thermal_margin    = 1.0 - (peak_heating_rate_W_m2 / 4e6), clamped [0, 1]
      - cost_efficiency   = 1.0 / cost_parametric_GBP when column present and non-null;
                            fallback: 1.0 / (total_mass_kg * 1000.0)

    Parameters
    ----------
    df:
        Feasible rows from solution_space.parquet (copy).

    Returns
    -------
    df with three new columns added in-place (df is already a .copy()).
    """
    # mass_efficiency: inverse mass proxy (higher total_mass → lower utility)
    df["mass_efficiency"] = 1.0 / df["total_mass_kg"]

    # thermal_margin: fractional margin below peak heat flux limit (4 MW/m²)
    peak_heat_flux_limit: float = 4e6  # W/m²  — from constraints.peak_heat_flux_limit_W_m2
    df["thermal_margin"] = (1.0 - df["peak_heating_rate_W_m2"] / peak_heat_flux_limit).clip(0.0, 1.0)

    # cost_efficiency: inverse cost; fall back to inverse mass-proxy if no cost column
    if "cost_parametric_GBP" in df.columns and df["cost_parametric_GBP"].notna().any():
        # Use parametric cost where available; fall back per-row where null
        cost_series = df["cost_parametric_GBP"].fillna(df["total_mass_kg"] * 1000.0)
        df["cost_efficiency"] = 1.0 / cost_series.replace(0, float("nan")).fillna(df["total_mass_kg"] * 1000.0)
    else:
        df["cost_efficiency"] = 1.0 / (df["total_mass_kg"] * 1000.0)

    return df


# ---------------------------------------------------------------------------
# MOE config builder
# ---------------------------------------------------------------------------

def _build_moe_configs(moes: list[Any], df: pd.DataFrame) -> list[dict[str, Any]]:
    """Build MOE config dicts with data-driven min/max from the feasible slice.

    Parameters
    ----------
    moes:
        List of MOE objects (each has .name and .weight attributes).
    df:
        Feasible rows DataFrame with derived MOE columns already added.

    Returns
    -------
    List of dicts: [{"name": str, "min": float, "max": float, "shape": "concave", "weight": float}]

    Raises
    ------
    ValueError:
        If a MOE column is not present in df.
    """
    configs: list[dict[str, Any]] = []
    for moe in moes:
        if moe.name not in df.columns:
            raise ValueError(
                f"MOE column '{moe.name}' not found in solution space Parquet. "
                f"Available columns: {list(df.columns)}"
            )
        col_min = float(df[moe.name].min())
        col_max = float(df[moe.name].max())
        # Guard against zero-span (all rows identical for this MOE)
        if col_max == col_min:
            col_max = col_min + 1e-9
        configs.append({
            "name": moe.name,
            "min": col_min,
            "max": col_max,
            "shape": "concave",
            "weight": float(moe.weight),
        })
    return configs


# ---------------------------------------------------------------------------
# Main trade engine function
# ---------------------------------------------------------------------------

def run_trade_engine(
    mission: Any,
    solution_space: pd.DataFrame,
    output_path: str = "outputs/trade_study.json",
) -> TradeEngineResult:
    """Run the trade engine: MAUT ranking + AHP weights + sensitivity.

    Derives MOE columns from the passed solution space, computes MAUT scores for
    all feasible design points, and writes trade_study.json.

    Takes the solution space as a **value** rather than reading
    `solution_space.parquet`, and returns the scored frame rather than writing
    `maut_score` back to that file (TD-055). The parquet is published once, by
    `process.steps.solution_space_publication`, after this step.

    Parameters
    ----------
    mission:
        Parsed MissionModel from process.validate.validate_mission().
    solution_space:
        The sweep frame, post hosted-TPS enrichment. Not mutated.
    output_path:
        Path to write trade_study.json.

    Returns
    -------
    TradeEngineResult carrying the study payload and the scored frame.

    Raises
    ------
    SystemExit:
        If trade_study.selection_rule is null/unset in MISSION.yaml.
    AHPConsistencyError:
        If AHP CR > 0.10 and allow_inconsistent_ahp is False.
        NOT caught here — propagates to caller in run.py.
    ValueError:
        If an MOE column is missing from the solution space.
    """
    # ------------------------------------------------------------------
    # 1. Abort guard: selection_rule must be set
    # ------------------------------------------------------------------
    if not mission.trade_study or not mission.trade_study.selection_rule:
        raise SystemExit(
            "Trade engine: trade_study.selection_rule is null/unset in MISSION.yaml. "
            "Set selection_rule before running trade engine."
        )

    # ------------------------------------------------------------------
    # 2. Copy the passed frame — this step does not mutate its caller's value
    # ------------------------------------------------------------------
    df = solution_space.copy()
    print(f"Loaded {len(df)} design points from the sweep chain")

    # ------------------------------------------------------------------
    # 3. Filter feasible rows
    # ------------------------------------------------------------------
    df_feasible = df[df["feasible"] == True].copy()  # noqa: E712
    print(f"  Feasible: {len(df_feasible)} / {len(df)} design points")

    if len(df_feasible) == 0:
        raise SystemExit(
            "Trade engine: no feasible design points found in solution space. "
            "Check constraints or sweep configuration."
        )

    # ------------------------------------------------------------------
    # 5. Derive MOE columns on feasible slice
    # ------------------------------------------------------------------
    df_feasible = _derive_moe_columns(df_feasible)

    # ------------------------------------------------------------------
    # 6. Build MOE configs (data-driven min/max)
    # ------------------------------------------------------------------
    moe_configs = _build_moe_configs(mission.trade_study.moes, df_feasible)
    weights = [m.weight for m in mission.trade_study.moes]

    # ------------------------------------------------------------------
    # 7. AHP weights — build pairwise matrix from weight ratios
    #    AHPConsistencyError is NOT caught here; propagates to caller.
    # ------------------------------------------------------------------
    n_moes = len(weights)
    pairwise_matrix: list[list[float]] = [
        [weights[i] / weights[j] for j in range(n_moes)]
        for i in range(n_moes)
    ]
    ahp_w, ahp_cr = ahp_weights(
        pairwise_matrix,
        allow_inconsistent=mission.trade_study.allow_inconsistent_ahp,
    )

    # ------------------------------------------------------------------
    # 8. Compute MAUT scores for each feasible row
    # ------------------------------------------------------------------
    maut_scores: list[float] = []
    per_moe_utility: dict[str, list[float]] = {cfg["name"]: [] for cfg in moe_configs}

    for _, row in df_feasible.iterrows():
        design_point_values = {cfg["name"]: float(row[cfg["name"]]) for cfg in moe_configs}
        score = maut_score(design_point_values, moe_configs, weights)
        maut_scores.append(score)
        for cfg in moe_configs:
            u = utility(float(row[cfg["name"]]), cfg)
            per_moe_utility[cfg["name"]].append(u)

    df_feasible["maut_score"] = maut_scores
    for moe_name, util_values in per_moe_utility.items():
        df_feasible[f"utility_{moe_name}"] = util_values

    # ------------------------------------------------------------------
    # 9. Record maut_score on the frame so downstream steps and the published
    #    parquet carry it. is_nominal was already set correctly by run_sweep().
    #    Infeasible rows keep maut_score = None.
    # ------------------------------------------------------------------
    df.loc[df_feasible.index, "maut_score"] = df_feasible["maut_score"]

    # ------------------------------------------------------------------
    # 11. Rank by maut_score descending; top 10 → ranked list
    # ------------------------------------------------------------------
    df_top10 = df_feasible.nlargest(10, "maut_score")

    # ------------------------------------------------------------------
    # 12. Sensitivity: Spearman rank correlation for total_mass_kg
    # ------------------------------------------------------------------
    input_cols = ["orbit_alt_km", "entry_mass_kg", "diameter_m", "struct_mass_frac"]
    sens = sensitivity(df_feasible, "total_mass_kg", input_cols)

    # ------------------------------------------------------------------
    # 13. Build output dict
    # ------------------------------------------------------------------
    ranked_points: list[dict[str, Any]] = []
    for i, (_, row) in enumerate(df_top10.iterrows()):
        utility_scores = {
            cfg["name"]: float(row[f"utility_{cfg['name']}"])
            for cfg in moe_configs
        }
        ranked_points.append({
            "rank": i + 1,
            "scenario": str(row["scenario"]),
            "is_nominal": bool(row.get("is_nominal", False)),
            "maut_score": float(row["maut_score"]),
            "total_mass_kg": float(row["total_mass_kg"]),
            "utility_scores": utility_scores,
            "orbit_alt_km": float(row["orbit_alt_km"]),
            "entry_mass_kg": float(row["entry_mass_kg"]),
            "diameter_m": float(row["diameter_m"]),
            "feasible": True,
            "constraint_violated": None,
        })

    output: dict[str, Any] = {
        "selection_rule": mission.trade_study.selection_rule,
        "ahp_cr": float(ahp_cr),
        "ahp_consistency_pass": bool(ahp_cr <= 0.10),
        "ahp_weights": [float(w) for w in ahp_w],
        "sensitivity": {k: float(v) for k, v in sens.items()},
        "ranked_points": ranked_points,
        "methods_echo": {
            "trajectory": {"entry_integrator": mission.methods.trajectory.entry_integrator},
            "thermal": {"heating_relation": mission.methods.thermal.heating_relation},
        },
    }

    # ------------------------------------------------------------------
    # 14. Write JSON
    # ------------------------------------------------------------------
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(output, indent=2, sort_keys=True))
    print(
        f"Trade study written: {output_path} "
        f"({len(output['ranked_points'])} ranked points, AHP CR={ahp_cr:.4f})"
    )

    return TradeEngineResult(study=output, solution_space=df)
