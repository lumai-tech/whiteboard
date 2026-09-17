"""Tests for knowledge/propulsion.py (PROP-01)."""
from __future__ import annotations

import math


def test_evaluate_returns_all_catalogue_entries_when_candidates_none() -> None:
    from analyses.propulsion.propulsion import _CATALOGUE, evaluate_deorbit_options

    results = evaluate_deorbit_options(
        delta_v_ms=152.5,
        entry_mass_kg=120.0,
        prop_mass_budget_kg=14.4,
        burn_epoch_t=-2730.0,
        visibility_results=None,
    )
    assert len(results) == len(_CATALOGUE)


def test_cold_gas_not_feasible_for_120kg_vehicle() -> None:
    from analyses.propulsion.propulsion import evaluate_deorbit_options

    results = evaluate_deorbit_options(
        delta_v_ms=152.5,
        entry_mass_kg=120.0,
        prop_mass_budget_kg=14.4,
        burn_epoch_t=-2730.0,
        visibility_results=None,
    )
    cold_gas = next(r for r in results if "Cold Gas" in r.name)
    # Tsiolkovsky at Isp=65s requires far more than 14.4 kg for 152.5 m/s
    assert not cold_gas.feasible


def test_high_isp_options_feasible() -> None:
    from analyses.propulsion.propulsion import evaluate_deorbit_options

    results = evaluate_deorbit_options(
        delta_v_ms=152.5,
        entry_mass_kg=120.0,
        prop_mass_budget_kg=14.4,
        burn_epoch_t=-2730.0,
        visibility_results=None,
    )
    result_by_name = {r.name: r for r in results}
    assert result_by_name["Bipropellant (MMH/NTO)"].feasible
    assert result_by_name["Hall-Effect EP"].feasible


def test_isp_trade_curve_returns_n_points_monotone_decreasing() -> None:
    from analyses.propulsion.propulsion import isp_trade_curve

    curve = isp_trade_curve(delta_v_ms=152.5, entry_mass_kg=120.0, n=100)
    assert len(curve) == 100
    prop_masses = [p[1] for p in curve]
    for i in range(1, len(prop_masses)):
        assert prop_masses[i] < prop_masses[i - 1], (
            f"propellant mass not monotonically decreasing at index {i}: "
            f"{prop_masses[i-1]:.4f} -> {prop_masses[i]:.4f}"
        )


def test_visibility_none_gives_contact_window_true_for_all() -> None:
    from analyses.propulsion.propulsion import evaluate_deorbit_options

    results = evaluate_deorbit_options(
        delta_v_ms=152.5,
        entry_mass_kg=120.0,
        prop_mass_budget_kg=14.4,
        burn_epoch_t=-2730.0,
        visibility_results=None,
    )
    assert all(r.contact_window_covers_burn for r in results)


def test_hall_ep_not_single_pass_short_window() -> None:
    """Hall EP burn (~458 000 s) never fits a 10-min contact window."""
    from analyses.propulsion.propulsion import evaluate_deorbit_options

    results = evaluate_deorbit_options(
        delta_v_ms=152.5, entry_mass_kg=120.0, prop_mass_budget_kg=14.4,
        burn_epoch_t=-2730.0,
        visibility_results={"ESOC": {"windows": [{"start_s": -330.0, "end_s": 150.0, "phase": "deorbit"}]}},
    )
    ep = next(r for r in results if "Hall" in r.name)
    assert not ep.fits_single_pass


def test_biprop_single_pass_with_long_window() -> None:
    """Biprop (~832 s burn) fits inside a 900 s contact window."""
    from analyses.propulsion.propulsion import evaluate_deorbit_options

    long_window = {"KSAT": {"windows": [{"start_s": -100.0, "end_s": 800.0, "phase": "deorbit"}]}}
    results = evaluate_deorbit_options(
        delta_v_ms=152.5, entry_mass_kg=120.0, prop_mass_budget_kg=14.4,
        burn_epoch_t=-2730.0, visibility_results=long_window,
    )
    biprop = next(r for r in results if "Biprop" in r.name)
    assert biprop.fits_single_pass


def test_burn_duration_positive_finite_for_all_catalogue() -> None:
    from analyses.propulsion.propulsion import evaluate_deorbit_options

    results = evaluate_deorbit_options(
        delta_v_ms=152.5,
        entry_mass_kg=120.0,
        prop_mass_budget_kg=14.4,
        burn_epoch_t=-2730.0,
        visibility_results=None,
    )
    for r in results:
        assert r.burn_duration_s > 0.0, f"{r.name}: burn_duration_s={r.burn_duration_s}"
        assert math.isfinite(r.burn_duration_s), f"{r.name}: non-finite burn duration"
