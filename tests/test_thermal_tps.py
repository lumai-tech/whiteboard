"""Phase 25 / D-03 — HARLEM L1 ablation sizing tests.

RED phase of TDD: every test must fail with ModuleNotFoundError because
``analyses/structures/thermal_tps.py`` does not yet exist. The GREEN phase
implements the module and turns these tests green.

Locked constants (CONTEXT.md D-03):
  HARLEM_DENSITY_KG_M3 = 270.0
  HARLEM_H_ABL_MJ_KG   = 417.0
  T_RES_MIN_M          = 0.002
  TPS_MARGIN_FACTOR    = 1.25
  A_NOSE_M2            = 0.01
"""
from __future__ import annotations

import ast
import dataclasses
import math
from pathlib import Path

import pytest


# Project-relative path used by the AST-purity test. Resolved from this file's
# location so the test does not depend on the pytest working directory.
_MODULE_PATH = (
    Path(__file__).resolve().parent.parent
    / "analyses"
    / "structures"
    / "thermal_tps.py"
)


# Representative low-flux (LEO Hosted_IOD) inputs reused across tests 2-5.
# t_rec = 1.0e6 / (270.0 * 4.17e8) ≈ 8.880e-6 m
# t_TPS = (t_rec + 0.002) * 1.25     ≈ 2.511e-3 m
# m_TPS = t_TPS * 0.01 * 270.0       ≈ 6.78e-3 kg
_Q_PEAK_LEO_W_M2 = 1.0e6
_Q_TOTAL_LEO_J_M2 = 1.0e6
_A_NOSE_M2 = 0.01


def test_constants_match_d03_locked_values() -> None:
    """Module exports the locked D-03 constants verbatim."""
    from analyses.structures import thermal_tps as m

    assert m.HARLEM_DENSITY_KG_M3 == 270.0
    assert m.HARLEM_H_ABL_MJ_KG == 417.0
    assert m.HARLEM_H_ABL_J_KG == 4.17e8
    assert m.T_RES_MIN_M == 0.002
    assert m.TPS_MARGIN_FACTOR == 1.25
    assert m.A_NOSE_M2 == 0.01


def test_recession_depth_formula_low_flux() -> None:
    """t_rec = Q_total / (rho * H_abl_J_kg); ~8.88 um for 1 MJ/m^2 (LEO-like)."""
    from analyses.structures.thermal_tps import compute_harlem_sizing

    result = compute_harlem_sizing(
        q_peak_W_m2=_Q_PEAK_LEO_W_M2,
        Q_total_J_m2=_Q_TOTAL_LEO_J_M2,
        A_nose_m2=_A_NOSE_M2,
    )
    expected_t_rec_m = 1.0e6 / (270.0 * 4.17e8)  # ≈ 8.880e-6 m
    assert abs(result.t_rec_m - expected_t_rec_m) < 1e-9
    assert abs(result.t_rec_m - 8.88e-6) < 1e-7


def test_design_thickness_residual_plus_margin() -> None:
    """t_TPS = (t_rec + T_RES_MIN_M) * TPS_MARGIN_FACTOR — margin-dominated at LEO."""
    from analyses.structures.thermal_tps import compute_harlem_sizing

    result = compute_harlem_sizing(
        q_peak_W_m2=_Q_PEAK_LEO_W_M2,
        Q_total_J_m2=_Q_TOTAL_LEO_J_M2,
        A_nose_m2=_A_NOSE_M2,
    )
    t_rec = 1.0e6 / (270.0 * 4.17e8)
    expected_t_tps_m = (t_rec + 0.002) * 1.25  # ≈ 2.511e-3 m
    assert abs(result.t_TPS_m - expected_t_tps_m) < 1e-9
    assert abs(result.t_TPS_m - 2.511e-3) < 1e-5


def test_tps_mass_from_thickness_area_density() -> None:
    """m_TPS = t_TPS * A_nose * rho — about 6.8 g at 10x10 cm nose, ~2.5 mm TPS."""
    from analyses.structures.thermal_tps import compute_harlem_sizing

    result = compute_harlem_sizing(
        q_peak_W_m2=_Q_PEAK_LEO_W_M2,
        Q_total_J_m2=_Q_TOTAL_LEO_J_M2,
        A_nose_m2=_A_NOSE_M2,
    )
    expected_m_tps_kg = result.t_TPS_m * _A_NOSE_M2 * 270.0
    assert abs(result.m_TPS_kg - expected_m_tps_kg) < 1e-12
    assert abs(result.m_TPS_kg - 6.78e-3) < 1e-4


def test_bondline_gate_review_at_default_exposure_low_recession() -> None:
    """Default exposure 150 s gives delta_pen ≈ 9.49 mm > t_TPS ≈ 2.5 mm → REVIEW."""
    from analyses.structures.thermal_tps import compute_harlem_sizing

    result = compute_harlem_sizing(
        q_peak_W_m2=_Q_PEAK_LEO_W_M2,
        Q_total_J_m2=_Q_TOTAL_LEO_J_M2,
        A_nose_m2=_A_NOSE_M2,
    )
    # Penetration depth at 150 s ≈ sqrt(4 * 1.5e-7 * 150) ≈ 9.487e-3 m
    delta_pen_m = math.sqrt(4.0 * 1.5e-7 * 150.0)
    assert delta_pen_m > result.t_TPS_m
    assert result.bondline_safe is False


def test_bondline_gate_safe_with_thick_tps_short_exposure() -> None:
    """High heat load + short exposure → thick TPS that beats penetration depth."""
    from analyses.structures.thermal_tps import compute_harlem_sizing

    # Q_total = 5e7 J/m^2  → t_rec ≈ 4.44e-4 m → t_TPS ≈ 3.055e-3 m
    # t_exposure = 10 s    → delta_pen = sqrt(4 * 1.5e-7 * 10) ≈ 2.449e-3 m
    result = compute_harlem_sizing(
        q_peak_W_m2=5.0e6,
        Q_total_J_m2=5.0e7,
        A_nose_m2=_A_NOSE_M2,
        t_exposure_s=10.0,
    )
    delta_pen_m = math.sqrt(4.0 * 1.5e-7 * 10.0)
    assert result.t_TPS_m > delta_pen_m
    assert result.bondline_safe is True


def test_harlem_sizing_result_is_frozen_dataclass() -> None:
    """HarlemSizingResult must be a @dataclass(frozen=True) with 5 fields."""
    from analyses.structures.thermal_tps import (
        HarlemSizingResult,
        compute_harlem_sizing,
    )

    result = compute_harlem_sizing(
        q_peak_W_m2=_Q_PEAK_LEO_W_M2,
        Q_total_J_m2=_Q_TOTAL_LEO_J_M2,
        A_nose_m2=_A_NOSE_M2,
    )
    assert dataclasses.is_dataclass(result)
    assert isinstance(result, HarlemSizingResult)

    field_names = {f.name for f in dataclasses.fields(result)}
    assert field_names == {"t_rec_m", "t_TPS_m", "m_TPS_kg", "bondline_safe", "bondline_penetration_ratio"}

    with pytest.raises(dataclasses.FrozenInstanceError):
        result.t_rec_m = 999.0  # type: ignore[misc]


def test_module_has_no_forbidden_imports() -> None:
    """AST-parse the module and reject Dash/pandas/app/process/supply/analyses-sibling imports."""
    assert _MODULE_PATH.exists(), (
        f"thermal_tps.py not found at {_MODULE_PATH} — implement GREEN phase"
    )
    tree = ast.parse(_MODULE_PATH.read_text())

    forbidden_top_modules = {"dash", "pandas", "app", "process", "supply"}
    forbidden_analyses_siblings_prefixes = (
        "analyses.astrodynamics",
        "analyses.adcs",
        "analyses.comms",
        "analyses.power",
        "analyses.recovery",
        "analyses.cost",
        "analyses.entry_corridor",
        "analyses.architectures",
    )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert root not in forbidden_top_modules, (
                    f"Forbidden import: {alias.name}"
                )
                assert not alias.name.startswith(
                    forbidden_analyses_siblings_prefixes
                ), f"Forbidden analyses sibling import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            root = module.split(".")[0]
            assert root not in forbidden_top_modules, (
                f"Forbidden 'from' import: {module}"
            )
            assert not module.startswith(
                forbidden_analyses_siblings_prefixes
            ), f"Forbidden analyses sibling 'from' import: {module}"
