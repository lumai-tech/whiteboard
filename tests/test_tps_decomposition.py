from __future__ import annotations

from analyses.structures.tps_decomposition import (
    compute_decomposing_tps_response,
    parse_decomposing_material_model,
)


def _payload() -> dict:
    return {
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


def test_parse_decomposing_material_model_success() -> None:
    model = parse_decomposing_material_model(_payload())
    assert model.virgin_density_kg_m3 == 270.0
    assert model.char_density_kg_m3 == 180.0
    assert model.bondline_allowable_temperature_k == 310.0
    assert len(model.temperature_curve_k) == 5


def test_compute_decomposing_response_char_depth_tracks_heating_level() -> None:
    model = parse_decomposing_material_model(_payload())
    time_s = tuple(float(i) for i in range(120))
    low_heating = tuple(0.8e6 for _ in range(120))
    high_heating = tuple(1.8e6 for _ in range(120))

    low = compute_decomposing_tps_response(
        heating_rates_w_m2=low_heating,
        time_s=time_s,
        thickness_m=0.009,
        sensor_depths_m=(0.0, 0.003, 0.006, 0.009),
        material=model,
    )
    high = compute_decomposing_tps_response(
        heating_rates_w_m2=high_heating,
        time_s=time_s,
        thickness_m=0.009,
        sensor_depths_m=(0.0, 0.003, 0.006, 0.009),
        material=model,
    )

    assert high.char_depth_m >= low.char_depth_m
    assert high.thermal.peak_surface_temp_K >= low.thermal.peak_surface_temp_K
