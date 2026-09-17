"""Pure U3 uncontrolled-entry exposure calculation.

This module deliberately accepts already source-controlled opportunity and
population samples.  It does not create an impact distribution, load a
population map, or substitute recovery-zone data; those activities require the
authority-approved inputs documented in the uncontrolled-disposition roadmap.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isclose, isfinite


_PROBABILITY_SUM_TOLERANCE = 1.0e-9


@dataclass(frozen=True)
class UncontrolledExposureSample:
    """One population sample weighted by its re-entry opportunity probability."""

    latitude_deg: float
    longitude_deg: float
    opportunity_probability: float
    population_density_per_km2: float
    opportunity_time_utc: str


@dataclass(frozen=True)
class UncontrolledExposureInputs:
    """Complete, source-controlled U3 input package for one terminal body/path."""

    body_id: str
    terminal_node_id: str
    samples: tuple[UncontrolledExposureSample, ...]
    casualty_area_m2: float
    debris_survival_probability: float
    opportunity_distribution_reference: str
    population_dataset_reference: str
    debris_model_reference: str
    safety_authority: str
    acceptance_threshold: float
    uncertainty_convention: str


@dataclass(frozen=True)
class UncontrolledExposureResult:
    """Location-weighted expected casualty evidence for an approved U3 package."""

    expected_casualty_ec: float
    threshold: float
    closed: bool
    sample_count: int
    probability_sum: float


def _require_nonempty(label: str, value: str) -> None:
    if not value.strip():
        raise ValueError(f"{label} is required for uncontrolled exposure evaluation")


def _require_finite_nonnegative(label: str, value: float) -> None:
    if not isfinite(value) or value < 0.0:
        raise ValueError(f"{label} must be finite and non-negative")


def evaluate_uncontrolled_exposure(
    inputs: UncontrolledExposureInputs,
) -> UncontrolledExposureResult:
    """Evaluate ``Ec = P_survival × A_casualty × Σ(p_i × rho_i)``.

    Population density is converted from people/km² to people/m².  The caller
    must provide a normalised longitude/time opportunity distribution sampled
    against an authority-approved population-exposure dataset.  Invalid or
    incomplete packages raise ``ValueError`` instead of yielding a partial or
    falsely localised result.
    """

    for label, value in (
        ("body_id", inputs.body_id),
        ("terminal_node_id", inputs.terminal_node_id),
        ("opportunity_distribution_reference", inputs.opportunity_distribution_reference),
        ("population_dataset_reference", inputs.population_dataset_reference),
        ("debris_model_reference", inputs.debris_model_reference),
        ("safety_authority", inputs.safety_authority),
        ("uncertainty_convention", inputs.uncertainty_convention),
    ):
        _require_nonempty(label, value)

    if not inputs.samples:
        raise ValueError("at least one uncontrolled exposure sample is required")
    if not isfinite(inputs.casualty_area_m2) or inputs.casualty_area_m2 <= 0.0:
        raise ValueError("casualty_area_m2 must be finite and positive")
    _require_finite_nonnegative(
        "debris_survival_probability", inputs.debris_survival_probability
    )
    if inputs.debris_survival_probability > 1.0:
        raise ValueError("debris_survival_probability must not exceed 1")
    if not isfinite(inputs.acceptance_threshold) or inputs.acceptance_threshold <= 0.0:
        raise ValueError("acceptance_threshold must be finite and positive")

    probability_sum = 0.0
    weighted_population_density_per_m2 = 0.0
    for sample in inputs.samples:
        if not isfinite(sample.latitude_deg) or not -90.0 <= sample.latitude_deg <= 90.0:
            raise ValueError("sample latitude_deg must be finite and within [-90, 90]")
        if not isfinite(sample.longitude_deg) or not -180.0 <= sample.longitude_deg <= 180.0:
            raise ValueError("sample longitude_deg must be finite and within [-180, 180]")
        _require_finite_nonnegative("sample opportunity_probability", sample.opportunity_probability)
        _require_finite_nonnegative(
            "sample population_density_per_km2", sample.population_density_per_km2
        )
        _require_nonempty("sample opportunity_time_utc", sample.opportunity_time_utc)
        probability_sum += sample.opportunity_probability
        weighted_population_density_per_m2 += (
            sample.opportunity_probability * sample.population_density_per_km2 * 1.0e-6
        )

    if not isclose(
        probability_sum,
        1.0,
        rel_tol=0.0,
        abs_tol=_PROBABILITY_SUM_TOLERANCE,
    ):
        raise ValueError(
            "uncontrolled exposure opportunity probabilities must sum to 1; "
            f"received {probability_sum:.12g}"
        )

    expected_casualty_ec = (
        inputs.debris_survival_probability
        * inputs.casualty_area_m2
        * weighted_population_density_per_m2
    )
    return UncontrolledExposureResult(
        expected_casualty_ec=expected_casualty_ec,
        threshold=inputs.acceptance_threshold,
        closed=expected_casualty_ec < inputs.acceptance_threshold,
        sample_count=len(inputs.samples),
        probability_sum=probability_sum,
    )
