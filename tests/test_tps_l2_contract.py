from __future__ import annotations

from analyses.structures.tps_l2_contract import (
    missing_l2_material_field_paths,
    required_l2_material_field_paths,
)


def test_missing_fields_returns_all_requirements_for_missing_payload() -> None:
    required = set(required_l2_material_field_paths())
    missing = set(missing_l2_material_field_paths(None))
    assert missing == required


def test_missing_fields_detects_partial_material_record() -> None:
    partial = {
        "material_kinetics": {
            "virgin_density_kg_m3": 270.0,
            "component_mass_fractions": {"resin": 0.42, "fiber": 0.58},
            "arrhenius": {
                "resin": {
                    "pre_exponential_1_s": 1.2e6,
                    "activation_energy_j_mol": 98_000.0,
                }
            },
        },
        "boundary_conditions": {"emissivity": 0.88},
    }
    missing = set(missing_l2_material_field_paths(partial))
    assert "material_kinetics.char_density_kg_m3" in missing
    assert "material_kinetics.arrhenius.fiber.pre_exponential_1_s" in missing
    assert "boundary_conditions.absorptivity" in missing


def test_missing_fields_empty_for_complete_material_record() -> None:
    complete = {
        "material_kinetics": {
            "virgin_density_kg_m3": 270.0,
            "char_density_kg_m3": 180.0,
            "component_mass_fractions": {"resin": 0.42, "fiber": 0.58},
            "arrhenius": {
                "resin": {
                    "pre_exponential_1_s": 1.2e6,
                    "activation_energy_j_mol": 98_000.0,
                },
                "fiber": {
                    "pre_exponential_1_s": 8.5e5,
                    "activation_energy_j_mol": 120_000.0,
                },
            },
            "state_property_curves": {
                "temperature_k": [300.0, 600.0, 900.0],
                "k_virgin_w_mk": [0.28, 0.30, 0.33],
                "k_char_w_mk": [0.16, 0.18, 0.22],
                "cp_virgin_j_kgk": [1200.0, 1300.0, 1450.0],
                "cp_char_j_kgk": [900.0, 980.0, 1100.0],
            },
        },
        "boundary_conditions": {"emissivity": 0.88, "absorptivity": 0.92},
        "limits": {"bondline_allowable_temperature_k": 310.0},
    }
    assert missing_l2_material_field_paths(complete) == ()
