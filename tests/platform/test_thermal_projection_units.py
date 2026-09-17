from __future__ import annotations

import pytest

from process.platform.api._payload import (
    _build_payload_sun_pointing_whatif,
    _build_payload_thermal_case_rows,
)
from process.platform.api._system import _build_thermal_closure_evidence
from process.platform.api._thermal_interface import (
    _free_surface_flux_sensitivity_from_raw,
)


@pytest.mark.parametrize("margin_k", [-28.372, 0.0, 4.5, None])
def test_payload_thermal_case_preserves_kelvin_differences_and_converts_absolute_temperature(
    margin_k: float | None,
) -> None:
    rows = _build_payload_thermal_case_rows(
        {
            "thermal_cases": [
                {
                    "case_id": "H1",
                    "name": "Hot operational",
                    "powered": True,
                    "tier_applied": "science_quality",
                    "host_env_mean_K": 312.15,
                    "host_env_amplitude_K": 8.0,
                    "sample_max_K": 312.15,
                    "margin_K": margin_k,
                    "hot_margin_K": margin_k,
                    "cold_margin_K": margin_k,
                }
            ]
        }
    )

    row = rows[0]
    assert row.host_env_c == pytest.approx(39.0)
    assert row.host_env_amplitude_k == pytest.approx(8.0)
    assert row.sample_max_c == pytest.approx(39.0)
    assert row.margin_k == margin_k
    assert row.hot_margin_k == margin_k
    assert row.cold_margin_k == margin_k
    assert "hot_margin_c" not in row.model_dump()


def test_system_thermal_closure_and_conductance_sensitivity_preserve_kelvin_margins() -> None:
    closure = _build_thermal_closure_evidence(
        selected_architecture="hosted_cubelab_iod",
        selected_concept="Hosted_IOD",
        selected_requirement_envelope=None,
        thermal_values={
            "provider_kinds": ["host_regulated"],
            "science_margin_hot_K": -28.372,
            "science_margin_cold_K": 1.2,
            "conductance_sensitivity": {
                "rows": [
                    {
                        "variant": "nominal",
                        "hot_margin_K": -28.372,
                        "cold_margin_K": 1.2,
                        "binds": "hot",
                    }
                ]
            },
        },
        thermal_fidelity_method="asserted_profile",
        thermal_fidelity_rung="rung 0",
        thermal_physics_claims=[],
        thermal_limitations=[],
    )

    assert closure is not None
    assert closure.hot_margin_k == pytest.approx(-28.372)
    assert closure.cold_margin_k == pytest.approx(1.2)
    assert closure.summary_margin_k == pytest.approx(-28.372)
    assert closure.conductance_sensitivity[0].hot_margin_k == pytest.approx(-28.372)
    assert closure.conductance_sensitivity[0].cold_margin_k == pytest.approx(1.2)


def test_radiator_sensitivity_preserves_margins_but_converts_absolute_host_temperature() -> None:
    sensitivity = _free_surface_flux_sensitivity_from_raw(
        {
            "rows": [
                {
                    "attitude": "nadir",
                    "radiator_area_m2": 0.08,
                    "host_mean_K": 312.15,
                    "hot_margin_K": -28.372,
                    "cold_margin_K": 1.2,
                }
            ]
        }
    )

    assert sensitivity is not None
    row = sensitivity.rows[0]
    assert row.host_mean_c == pytest.approx(39.0)
    assert row.hot_margin_k == pytest.approx(-28.372)
    assert row.cold_margin_k == pytest.approx(1.2)


def test_sun_pointing_whatif_preserves_margin_differences() -> None:
    whatif = _build_payload_sun_pointing_whatif(
        {
            "sun_pointing_whatif": {
                "host_boundary_delta_K": 8.0,
                "case_summaries": [
                    {
                        "case_id": "C1",
                        "nadir_cold_margin_K": -2.0,
                        "sun_pointing_cold_margin_K": 3.0,
                        "delta_cold_margin_K": 5.0,
                    }
                ],
                "nadir": {"case_id": "C1", "cold_margin_K": -2.0},
                "sun_pointing": {"case_id": "C1", "cold_margin_K": 3.0},
                "delta": {"case_id": "C1", "cold_margin_K": 5.0},
            }
        }
    )

    assert whatif.host_boundary_delta_c == pytest.approx(8.0)
    assert whatif.case_summaries[0].nadir_cold_margin_k == pytest.approx(-2.0)
    assert whatif.case_summaries[0].sun_pointing_cold_margin_k == pytest.approx(3.0)
    assert whatif.case_summaries[0].delta_cold_margin_k == pytest.approx(5.0)
    assert whatif.nadir is not None
    assert whatif.nadir.cold_margin_k == pytest.approx(-2.0)
