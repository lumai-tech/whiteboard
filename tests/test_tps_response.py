from __future__ import annotations

import pytest

from analyses.structures import tps_response


def test_reradiating_half_cell_surface_node_conserves_energy_without_reradiation() -> None:
    thickness_m = 0.02
    n_nodes = tps_response._N_NODES
    dx_m = thickness_m / (n_nodes - 1)
    sensor_depths_m = tuple(float(i * dx_m) for i in range(n_nodes))
    time_s = tuple(float(i) for i in range(101))
    heating_w_m2 = tuple(1000.0 for _ in time_s)
    rho_kg_m3 = 300.0
    cp_j_kgk = 1200.0
    initial_k = 280.0

    result = tps_response.compute_tps_in_depth_response(
        heating_rates_W_m2=heating_w_m2,
        time_s=time_s,
        thickness_m=thickness_m,
        sensor_depths_m=sensor_depths_m,
        k_W_mK=0.2,
        rho_kg_m3=rho_kg_m3,
        cp_J_kgK=cp_j_kgk,
        T_initial_K=initial_k,
        surface_boundary="radiative_equilibrium",
        surface_emissivity=0.0,
        surface_flux_half_cell_factor=2.0,
    )

    final_temperature_k = [row[-1] for row in result.temperature_profiles_K]
    weights_m = [dx_m for _ in range(n_nodes)]
    weights_m[0] = 0.5 * dx_m
    weights_m[-1] = 0.5 * dx_m
    stored_energy_j_m2 = sum(
        rho_kg_m3 * cp_j_kgk * weight_m * (temperature_k - initial_k)
        for weight_m, temperature_k in zip(weights_m, final_temperature_k, strict=True)
    )
    applied_energy_j_m2 = heating_w_m2[0] * (time_s[-1] - time_s[0])

    assert stored_energy_j_m2 == pytest.approx(applied_energy_j_m2, rel=0.01)
    assert result.surface_balance_converged is True


def test_reradiating_surface_temperature_stays_near_blackbody_balance() -> None:
    time_s = tuple(float(i) for i in range(181))
    heating_w_m2 = tuple(1.0e6 for _ in time_s)
    result = tps_response.compute_tps_in_depth_response(
        heating_rates_W_m2=heating_w_m2,
        time_s=time_s,
        thickness_m=0.015,
        sensor_depths_m=(0.0, 0.00375, 0.0075, 0.01125, 0.015),
        k_W_mK=0.06,
        rho_kg_m3=270.0,
        cp_J_kgK=1200.0,
        T_initial_K=280.0,
        surface_boundary="radiative_equilibrium",
        surface_emissivity=0.88,
    )

    blackbody_equilibrium_k = (
        heating_w_m2[0] / (0.88 * tps_response._STEFAN_BOLTZMANN_W_M2_K4)
    ) ** 0.25

    assert result.surface_balance_converged is True
    assert result.peak_surface_temp_K == pytest.approx(blackbody_equilibrium_k, rel=0.05)
    assert result.max_surface_balance_residual_K < 1.0
