from __future__ import annotations

import pytest

from analyses.astrodynamics.uncontrolled_exposure import (
    UncontrolledExposureInputs,
    UncontrolledExposureSample,
    evaluate_uncontrolled_exposure,
)


def _inputs(**overrides: object) -> UncontrolledExposureInputs:
    values: dict[str, object] = {
        "body_id": "hosted_payload",
        "terminal_node_id": "p_entry",
        "samples": (
            UncontrolledExposureSample(
                latitude_deg=20.0,
                longitude_deg=-10.0,
                opportunity_probability=0.25,
                population_density_per_km2=2.0,
                opportunity_time_utc="2030-01-01T00:00:00Z",
            ),
            UncontrolledExposureSample(
                latitude_deg=20.5,
                longitude_deg=-9.5,
                opportunity_probability=0.75,
                population_density_per_km2=8.0,
                opportunity_time_utc="2030-01-01T00:10:00Z",
            ),
        ),
        "casualty_area_m2": 10.0,
        "debris_survival_probability": 0.5,
        "opportunity_distribution_reference": "provider/opportunities/v1",
        "population_dataset_reference": "provider/population/v1",
        "debris_model_reference": "provider/debris/v1",
        "safety_authority": "authority-safety-case",
        "acceptance_threshold": 1.0e-4,
        "uncertainty_convention": "mean Ec over normalised opportunities",
    }
    values.update(overrides)
    return UncontrolledExposureInputs(**values)  # type: ignore[arg-type]


def test_evaluate_uncontrolled_exposure_weights_population_by_opportunity() -> None:
    result = evaluate_uncontrolled_exposure(_inputs())

    # (0.25 * 2 + 0.75 * 8) people/km² -> 6.5e-6 people/m²;
    # then survival probability 0.5 * 10 m² casualty area.
    assert result.expected_casualty_ec == pytest.approx(3.25e-5)
    assert result.threshold == 1.0e-4
    assert result.closed is True
    assert result.sample_count == 2
    assert result.probability_sum == pytest.approx(1.0)


def test_evaluate_uncontrolled_exposure_rejects_non_normalised_distribution() -> None:
    sample = UncontrolledExposureSample(
        latitude_deg=20.0,
        longitude_deg=-10.0,
        opportunity_probability=0.8,
        population_density_per_km2=2.0,
        opportunity_time_utc="2030-01-01T00:00:00Z",
    )

    with pytest.raises(ValueError, match="probabilities must sum to 1"):
        evaluate_uncontrolled_exposure(_inputs(samples=(sample,)))


def test_evaluate_uncontrolled_exposure_requires_source_controlled_references() -> None:
    with pytest.raises(ValueError, match="population_dataset_reference is required"):
        evaluate_uncontrolled_exposure(_inputs(population_dataset_reference="  "))


def test_evaluate_uncontrolled_exposure_rejects_invalid_coordinates() -> None:
    sample = UncontrolledExposureSample(
        latitude_deg=91.0,
        longitude_deg=-10.0,
        opportunity_probability=1.0,
        population_density_per_km2=2.0,
        opportunity_time_utc="2030-01-01T00:00:00Z",
    )

    with pytest.raises(ValueError, match="latitude_deg"):
        evaluate_uncontrolled_exposure(_inputs(samples=(sample,)))
