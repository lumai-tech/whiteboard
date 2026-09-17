from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from analyses.types import AHPConsistencyError


def utility(value: float, moe_config: dict[str, Any]) -> float:
    """Piecewise linear utility mapping to [0,1].

    Shape options: linear, concave (default, risk-averse), convex. PHYS-22.

    Parameters
    ----------
    value:
        Raw MOE value to map.
    moe_config:
        Dict with keys:
          - min (float): lower bound of the MOE range
          - max (float): upper bound of the MOE range
          - shape (str): "linear" | "concave" | "convex" (default "concave")
    """
    lo: float = float(moe_config["min"])
    hi: float = float(moe_config["max"])
    shape: str = moe_config.get("shape", "concave")

    # Clamp value to [min, max]
    clamped = max(lo, min(hi, float(value)))

    # Normalise to [0, 1]
    span = max(hi - lo, 1e-9)
    x = (clamped - lo) / span

    if shape == "linear":
        return x
    elif shape == "concave":
        # Concave (risk-averse): curves above the diagonal — higher utility gain early
        return 1.0 - (1.0 - x) ** 2
    elif shape == "convex":
        # Convex (risk-seeking): curves below the diagonal — utility gains only near top
        return x ** 2
    else:
        raise ValueError(
            f"Unknown utility shape: {shape!r}. Must be 'linear', 'concave', or 'convex'."
        )


def maut_score(
    design_point: dict[str, Any],
    moes: list[dict[str, Any]],
    weights: list[float],
) -> float:
    """Weighted sum of utility scores. PHYS-23.

    Parameters
    ----------
    design_point:
        Dict mapping MOE name -> raw value.
    moes:
        List of MOE config dicts. Each must have keys: name, min, max.
        'shape' defaults to 'concave' if absent.
    weights:
        List of weights parallel to moes; should sum to 1.0 for a [0,1] result.
    """
    if len(moes) != len(weights):
        raise ValueError(
            f"moes length ({len(moes)}) must equal weights length ({len(weights)})"
        )
    score = 0.0
    for w, moe in zip(weights, moes):
        cfg = dict(moe)
        cfg.setdefault("shape", "concave")
        score += w * utility(design_point[moe["name"]], cfg)
    return score


def ahp_weights(
    pairwise_matrix: list[list[float]],
    allow_inconsistent: bool = False,
) -> tuple[list[float], float]:
    """AHP principal eigenvector weights + consistency ratio.

    Raises AHPConsistencyError if CR > 0.10 and allow_inconsistent=False. PHYS-24.

    Parameters
    ----------
    pairwise_matrix:
        n×n Saaty pairwise comparison matrix (n >= 2).
    allow_inconsistent:
        If False (default), raises AHPConsistencyError when CR > 0.10.

    Returns
    -------
    tuple[list[float], float]
        (weights, CR) where weights sum to 1.0.
    """
    n = len(pairwise_matrix)
    if n < 2:
        raise ValueError(f"pairwise_matrix must be at least 2×2; got {n}×{n}")
    for i, row in enumerate(pairwise_matrix):
        if len(row) != n:
            raise ValueError(
                f"pairwise_matrix is not square: row {i} has {len(row)} elements, expected {n}"
            )

    # Saaty random index table
    _RI: dict[int, float] = {  # noqa: N806  # RI = Random Index (standard Saaty AHP notation)
        1: 0.0, 2: 0.0, 3: 0.58, 4: 0.90, 5: 1.12,
        6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45, 10: 1.49,
    }

    A = np.array(pairwise_matrix, dtype=float)  # noqa: N806  # A = pairwise comparison matrix (standard AHP notation)
    eigenvalues, eigenvectors = np.linalg.eig(A)

    # Principal eigenvector (largest real eigenvalue)
    idx = int(np.argmax(np.real(eigenvalues)))
    w = np.real(eigenvectors[:, idx])
    w = w / w.sum()
    lambda_max = float(np.real(eigenvalues[idx]))

    # Consistency index and ratio
    CI = (lambda_max - n) / (n - 1)  # noqa: N806  # CI = Consistency Index (standard AHP notation)
    ri = _RI.get(n, 0.0)
    CR = CI / ri if ri > 0.0 else 0.0  # noqa: N806  # CR = Consistency Ratio (standard AHP notation)

    if CR > 0.10 and not allow_inconsistent:
        raise AHPConsistencyError(
            f"AHP consistency ratio CR={CR:.4f} exceeds 0.10. "
            "Set allow_inconsistent_ahp: true in MISSION.yaml to override.",
            cr=CR,
        )

    return list(w), CR


def sensitivity(
    design_points: Any,
    output_col: str,
    input_cols: list[str],
) -> dict[str, float]:
    """Spearman rank correlation of each input vs output. Returns dict[input_col -> rho]. PHYS-25.

    Parameters
    ----------
    design_points:
        Pandas DataFrame (or any object castable to DataFrame) containing
        both input and output columns.
    output_col:
        Column name of the output variable to correlate against.
    input_cols:
        List of input column names to compute correlations for.

    Returns
    -------
    dict[str, float]
        Mapping from input column name to Spearman rho. Columns absent from
        design_points are silently excluded. Returns empty dict if fewer than
        3 non-NaN rows remain after dropping NaN values.
    """
    import pandas as pd
    from scipy.stats import spearmanr

    df = pd.DataFrame(design_points)

    result: dict[str, float] = {}
    for col in input_cols:
        if col not in df.columns:
            continue
        pair = df[[col, output_col]].dropna()
        if len(pair) < 3:
            continue
        corr, _ = spearmanr(pair[col].to_numpy(), pair[output_col].to_numpy())
        result[col] = float(corr)
    return result


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "utility": utility,
    "maut_score": maut_score,
    "ahp_weights": ahp_weights,
    "sensitivity": sensitivity,
}
