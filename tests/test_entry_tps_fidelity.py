from __future__ import annotations

import pytest

from analyses.structures.entry_tps_fidelity import (
    TPS_METHOD_CMA_CHARRING,
    TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    TPS_METHOD_DEC_BRAUN_DECOMPOSING,
    TPS_METHOD_ENGINEERING_CORRELATION,
    TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
    compute_thresholded_recession_depth,
    estimate_tps_sizing,
    resolve_tps_method,
    simulate_decomposing_tps_response,
    simulate_tps_response,
    size_decomposing_plus_recession_to_bondline_limit,
    size_decomposing_thickness_to_bondline_limit,
    size_insulation_plus_recession_to_bondline_limit,
    size_insulation_thickness_to_bondline_limit,
    tps_method_metadata,
)
from analyses.structures.tps_decomposition import parse_decomposing_material_model


def _sample_decomposing_material_model():
    return parse_decomposing_material_model(
        {
            "material_kinetics": {
                "virgin_density_kg_m3": 270.0,
                "char_density_kg_m3": 180.0,
                "recession_threshold_k": 2000.0,
                "component_mass_fractions": {"resin": 0.42, "fiber": 0.58},
                "arrhenius": {
                    "resin": {
                        "pre_exponential_1_s": 1.2e6,
                        "activation_energy_j_mol": 98_000.0,
                    },
                    "fiber": {
                        "pre_exponential_1_s": 8.5e5,
                        "activation_energy_j_mol": 121_000.0,
                    },
                },
                "state_property_curves": {
                    "temperature_k": [300.0, 600.0, 900.0, 1200.0, 1500.0],
                    "k_virgin_w_mk": [0.28, 0.30, 0.33, 0.36, 0.40],
                    "k_char_w_mk": [0.16, 0.18, 0.20, 0.22, 0.24],
                    "cp_virgin_j_kgk": [1200.0, 1275.0, 1350.0, 1425.0, 1500.0],
                    "cp_char_j_kgk": [880.0, 930.0, 980.0, 1030.0, 1080.0],
                },
            },
            "boundary_conditions": {"emissivity": 0.88, "absorptivity": 0.92},
            "limits": {"bondline_allowable_temperature_k": 310.0},
        }
    )


def _synthetic_entry_pulse_profile(
    *,
    peak_heating_w_m2: float,
    rise_steps: int,
    hold_steps: int,
    fall_steps: int,
    tail_steps: int,
    tail_heating_w_m2: float = 1.0e5,
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    heating: list[float] = []
    time_s: list[float] = []
    for idx in range(max(rise_steps, 0)):
        time_s.append(float(len(time_s)))
        heating.append(peak_heating_w_m2 * (idx + 1) / max(rise_steps, 1))
    for _ in range(max(hold_steps, 0)):
        time_s.append(float(len(time_s)))
        heating.append(peak_heating_w_m2)
    for idx in range(max(fall_steps, 0)):
        time_s.append(float(len(time_s)))
        heating.append(peak_heating_w_m2 * (fall_steps - idx - 1) / max(fall_steps, 1))
    for _ in range(max(tail_steps, 0)):
        time_s.append(float(len(time_s)))
        heating.append(tail_heating_w_m2)
    return tuple(heating), tuple(time_s)


def test_dec_braun_alias_resolves_to_conduction_constant_property_with_warning() -> None:
    resolved = resolve_tps_method("dec_braun_approximate")
    assert resolved.effective_method == TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY
    assert resolved.warnings


def test_conduction_constant_property_is_resolved_without_fallback() -> None:
    resolved = resolve_tps_method("conduction_constant_property")
    assert resolved.effective_method == TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY


def test_dec_braun_decomposing_is_resolved_without_fallback() -> None:
    resolved = resolve_tps_method("dec_braun_decomposing")
    assert resolved.effective_method == TPS_METHOD_DEC_BRAUN_DECOMPOSING
    assert not resolved.warnings


def test_cma_charring_resolves_as_external_blockable_method() -> None:
    resolved = resolve_tps_method("cma_charring")
    assert resolved.effective_method == TPS_METHOD_CMA_CHARRING
    assert resolved.warnings


def test_engineering_correlation_estimate_has_no_char_state() -> None:
    estimate = estimate_tps_sizing(
        method=TPS_METHOD_ENGINEERING_CORRELATION,
        total_heat_load_j_m2=1.2e6,
        peak_heat_flux_w_m2=1.5e6,
        entry_duration_s=180.0,
        reference_diameter_m=0.24,
        density_kg_m3=300.0,
        h_abl_j_kg=6.5e6,
        k_w_mk=0.2,
        cp_j_kgk=1200.0,
        min_gauge_m=0.002,
        bondline_m=0.001,
        uq_factor=1.0,
    )
    assert estimate.method == TPS_METHOD_ENGINEERING_CORRELATION
    assert estimate.char_depth_m is None


def test_penetration_heuristic_estimate_has_no_char_state() -> None:
    estimate = estimate_tps_sizing(
        method=TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
        total_heat_load_j_m2=1.2e6,
        peak_heat_flux_w_m2=1.5e6,
        entry_duration_s=180.0,
        reference_diameter_m=0.24,
        density_kg_m3=300.0,
        h_abl_j_kg=6.5e6,
        k_w_mk=0.2,
        cp_j_kgk=1200.0,
        min_gauge_m=0.002,
        bondline_m=0.001,
        uq_factor=1.0,
    )
    assert estimate.method == TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC
    assert estimate.char_depth_m is None


def test_engineering_metadata_does_not_claim_in_depth_material_response() -> None:
    meta = tps_method_metadata(TPS_METHOD_ENGINEERING_CORRELATION)
    assert "L0" == meta.fidelity_rung
    assert any("No transient wall/backface temperature history." in item for item in meta.limitations)


def test_dec_braun_decomposing_metadata_is_l2() -> None:
    meta = tps_method_metadata(TPS_METHOD_DEC_BRAUN_DECOMPOSING)
    assert meta.fidelity_rung == "L2"
    assert any("decomposition/char state" in claim.lower() for claim in meta.physics_claims)


def test_cma_charring_metadata_is_l3_external() -> None:
    meta = tps_method_metadata(TPS_METHOD_CMA_CHARRING)
    assert meta.fidelity_rung == "L3"
    assert any("external" in limitation.lower() for limitation in meta.limitations)


def test_reradiating_boundary_reduces_peak_surface_temperature() -> None:
    heating = tuple(1.6e6 for _ in range(120))
    time_s = tuple(float(i) for i in range(120))
    common = {
        "heating_rate_w_m2": heating,
        "time_s": time_s,
        "thickness_m": 0.0075,
        "density_kg_m3": 300.0,
        "k_w_mk": 0.2,
        "cp_j_kgk": 1200.0,
    }
    applied = simulate_tps_response(boundary_mode="applied_flux", **common)
    reradiating = simulate_tps_response(boundary_mode="radiative_equilibrium", **common)
    assert reradiating.peak_surface_temperature_k < applied.peak_surface_temperature_k
    assert reradiating.surface_balance_converged is True


def test_conduction_sizing_tight_target_requires_more_thickness() -> None:
    heating = tuple(1.5e6 for _ in range(150))
    time_s = tuple(float(i) for i in range(150))
    loose_t, _loose_resp, loose_conv = size_insulation_thickness_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        density_kg_m3=300.0,
        k_w_mk=0.2,
        cp_j_kgk=1200.0,
        target_peak_backface_k=340.0,
        initial_thickness_m=0.006,
        min_thickness_m=0.002,
        max_thickness_m=0.03,
    )
    tight_t, _tight_resp, tight_conv = size_insulation_thickness_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        density_kg_m3=300.0,
        k_w_mk=0.2,
        cp_j_kgk=1200.0,
        target_peak_backface_k=310.0,
        initial_thickness_m=0.006,
        min_thickness_m=0.002,
        max_thickness_m=0.03,
    )
    assert tight_t >= loose_t
    assert loose_conv.status in {
        "converged",
        "target_already_met_at_min_thickness",
        "max_iterations_reached",
        "unbracketed_at_max_thickness",
    }
    assert tight_conv.status in {
        "converged",
        "target_already_met_at_min_thickness",
        "max_iterations_reached",
        "unbracketed_at_max_thickness",
    }


def test_conduction_sizing_reports_unbracketed_when_target_unreachable() -> None:
    heating = tuple(2.0e6 for _ in range(180))
    time_s = tuple(float(i) for i in range(180))
    _thickness_m, _response, convergence = size_insulation_thickness_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        density_kg_m3=300.0,
        k_w_mk=0.2,
        cp_j_kgk=1200.0,
        target_peak_backface_k=260.0,
        initial_thickness_m=0.004,
        min_thickness_m=0.002,
        max_thickness_m=0.006,
        max_iterations=6,
    )
    assert convergence.converged is False
    assert convergence.status == "unbracketed_at_max_thickness"


def test_thresholded_recession_ignores_subthreshold_segments() -> None:
    heating = (1.0e6, 1.0e6, 1.0e6, 1.0e6, 1.0e6)
    time_s = (0.0, 1.0, 2.0, 3.0, 4.0)
    wall_t = (1800.0, 1950.0, 2050.0, 2100.0, 1900.0)
    summary = compute_thresholded_recession_depth(
        heating_rate_w_m2=heating,
        time_s=time_s,
        surface_temperature_k=wall_t,
        density_kg_m3=300.0,
        h_abl_j_kg=6.0e6,
        recession_threshold_k=2000.0,
    )
    full_depth = (1.0e6 * 4.0) / (300.0 * 6.0e6)
    assert summary.active_time_s < 4.0
    assert summary.recession_depth_m < full_depth
    assert summary.recession_depth_m > 0.0


def test_conduction_recession_coupled_sizing_adds_recession_allowance() -> None:
    heating = tuple(2.2e6 for _ in range(160))
    time_s = tuple(float(i) for i in range(160))
    result = size_insulation_plus_recession_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        density_kg_m3=300.0,
        k_w_mk=0.2,
        cp_j_kgk=1200.0,
        target_peak_backface_k=523.15,
        initial_thickness_m=0.006,
        min_thickness_m=0.002,
        max_thickness_m=0.04,
        h_abl_j_kg=6.0e6,
        recession_threshold_k=900.0,
    )

    assert result.recession.recession_depth_m > 0.0
    assert result.total_thickness_m > result.effective_insulation_thickness_m
    assert result.total_thickness_m == (
        result.effective_insulation_thickness_m + result.recession.recession_depth_m
    )
    assert result.coupling_mode == "single_pass_surviving_insulation_sized_then_recession_added"
    assert result.response.peak_backface_temperature_k <= (
        result.convergence.target_peak_backface_k + 0.5
    )
    assert result.convergence.thickness_m == result.effective_insulation_thickness_m
    assert result.response.surface_balance_converged is True


def test_decomposing_response_emits_char_state_outputs() -> None:
    heating = tuple(1.6e6 for _ in range(180))
    time_s = tuple(float(i) for i in range(180))
    material = _sample_decomposing_material_model()
    response = simulate_decomposing_tps_response(
        heating_rate_w_m2=heating,
        time_s=time_s,
        thickness_m=0.009,
        material=material,
    )
    assert response.char_depth_m is not None
    assert response.char_depth_m >= 0.0
    assert response.char_fraction_profiles
    assert response.final_node_char_fraction
    assert max(response.char_fraction_profiles[0]) > 0.0


def test_decomposing_recession_coupled_sizing_adds_recession_allowance() -> None:
    heating = tuple(2.0e6 for _ in range(140))
    time_s = tuple(float(i) for i in range(140))
    material = _sample_decomposing_material_model()
    result = size_decomposing_plus_recession_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        material=material,
        target_peak_backface_k=523.15,
        initial_thickness_m=0.007,
        min_thickness_m=0.002,
        max_thickness_m=0.04,
        h_abl_j_kg=6.0e6,
    )

    assert result.recession.recession_depth_m >= 0.0
    assert result.total_thickness_m == (
        result.effective_insulation_thickness_m + result.recession.recession_depth_m
    )
    assert result.coupling_mode == "single_pass_surviving_insulation_sized_then_recession_added"
    assert result.response.peak_backface_temperature_k <= (
        result.convergence.target_peak_backface_k + 0.5
    )
    assert result.response.char_depth_m is not None
    assert result.response.surface_balance_converged is True


def test_decomposing_sizing_tight_target_requires_more_thickness() -> None:
    heating = tuple(1.4e6 for _ in range(150))
    time_s = tuple(float(i) for i in range(150))
    material = _sample_decomposing_material_model()
    loose_t, _loose_resp, _loose_conv = size_decomposing_thickness_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        material=material,
        target_peak_backface_k=340.0,
        initial_thickness_m=0.007,
        min_thickness_m=0.002,
        max_thickness_m=0.03,
    )
    tight_t, _tight_resp, _tight_conv = size_decomposing_thickness_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        material=material,
        target_peak_backface_k=310.0,
        initial_thickness_m=0.007,
        min_thickness_m=0.002,
        max_thickness_m=0.03,
    )
    assert tight_t >= loose_t


def test_pathfinder_flux_surrogate_regression_checks_wall_temperature_and_sizing_drift() -> None:
    """Synthetic Pathfinder-scale guard, not validation of the published trajectory case."""
    heating, time_s = _synthetic_entry_pulse_profile(
        peak_heating_w_m2=1.10e6,
        rise_steps=4,
        hold_steps=6,
        fall_steps=4,
        tail_steps=20,
    )
    result = size_insulation_plus_recession_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        density_kg_m3=270.0,
        k_w_mk=0.06,
        cp_j_kgk=1200.0,
        target_peak_backface_k=523.15,
        initial_thickness_m=0.015,
        min_thickness_m=0.002,
        max_thickness_m=0.04,
        h_abl_j_kg=2.8e6,
        recession_threshold_k=2000.0,
        surface_emissivity=0.88,
    )
    published_pathfinder_thickness_m = 0.0157
    published_pathfinder_peak_wall_k = 1865.0 + 273.15

    assert result.response.surface_balance_converged is True
    assert result.total_thickness_m == pytest.approx(published_pathfinder_thickness_m, rel=0.15)
    assert result.response.peak_surface_temperature_k == pytest.approx(
        published_pathfinder_peak_wall_k,
        rel=0.08,
    )


def test_stardust_synthetic_surrogate_regression_checks_thickness_and_recession() -> None:
    """Synthetic Stardust-scale guard; inputs are not the published Stardust heat-flux history."""
    heating, time_s = _synthetic_entry_pulse_profile(
        peak_heating_w_m2=1.00e6,
        rise_steps=8,
        hold_steps=11,
        fall_steps=8,
        tail_steps=60,
    )
    result = size_insulation_plus_recession_to_bondline_limit(
        heating_rate_w_m2=heating,
        time_s=time_s,
        density_kg_m3=270.0,
        k_w_mk=1.10,
        cp_j_kgk=1200.0,
        target_peak_backface_k=523.15,
        initial_thickness_m=0.04,
        min_thickness_m=0.002,
        max_thickness_m=0.12,
        h_abl_j_kg=2.8e6,
        recession_threshold_k=2000.0,
        surface_emissivity=0.88,
    )
    published_stardust_thickness_m = 0.0478
    published_stardust_recession_m = 0.00726

    assert result.response.surface_balance_converged is True
    assert result.total_thickness_m == pytest.approx(published_stardust_thickness_m, rel=0.15)
    assert result.recession.recession_depth_m == pytest.approx(
        published_stardust_recession_m,
        rel=0.15,
    )
