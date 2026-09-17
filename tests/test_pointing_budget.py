"""Unit tests for analyses/adcs/pointing_budget.py (Phase 24 / BUDGET-04)."""
from __future__ import annotations

import pytest

from analyses.adcs.pointing_budget import AVAILABLE_METHODS, compute_pointing_budget
from analyses.types import PointingBudgetResult

# Default inputs sized for a Free_Flyer_Inhouse-class vehicle (6 kg, 0.95 m x 0.75 m).
# Reaction-wheel torque values match data/catalogue/adcs/reaction_wheels.yaml entries
# (Sinclair RW-0.01 = 0.5 mN.m, Blue Canyon RWP015 = 0.6, MicroSpace SPW-900 = 0.4).
_DEFAULT_INPUTS: dict[str, float | str] = {
    "mass_kg": 6.0,
    "length_m": 0.95,
    "diameter_m": 0.75,
    "max_torque_mNm": 0.5,
    "pointing_requirement_deg": 1.0,
    "architecture": "free_flyer_inhouse",
}


def _call(**overrides: float | str) -> PointingBudgetResult | None:
    """Helper: build kwargs from _DEFAULT_INPUTS with overrides and call the function."""
    kwargs: dict[str, float | str] = {**_DEFAULT_INPUTS, **overrides}
    return compute_pointing_budget(
        mass_kg=float(kwargs["mass_kg"]),
        length_m=float(kwargs["length_m"]),
        diameter_m=float(kwargs["diameter_m"]),
        max_torque_mNm=float(kwargs["max_torque_mNm"]),
        pointing_requirement_deg=float(kwargs["pointing_requirement_deg"]),
        architecture=str(kwargs["architecture"]),
    )


class TestComputePointingBudget:
    def test_returns_none_for_stage_ride(self) -> None:
        """D-20: Stage_Ride is spin-stabilised — no reaction-wheel pointing accuracy."""
        r = _call(architecture="stage_ride")
        assert r is None

    def test_returns_result_for_free_flyer_inhouse(self) -> None:
        r = _call(architecture="free_flyer_inhouse")
        assert isinstance(r, PointingBudgetResult)

    def test_returns_result_for_hosted_iod(self) -> None:
        """Hosted_IOD has ADCS — only Stage_Ride is excluded per D-20."""
        r = _call(architecture="hosted_cubelab_iod")
        assert isinstance(r, PointingBudgetResult)

    def test_returns_result_for_free_flyer_tug(self) -> None:
        r = _call(architecture="free_flyer_tug")
        assert isinstance(r, PointingBudgetResult)

    def test_pointing_accuracy_from_torque_moi(self) -> None:
        """Sanity-bound the pointing accuracy from the gravity-gradient + wheel model.

        Inputs match _DEFAULT_INPUTS (6 kg, 0.95 m, 0.75 m, 0.5 mN.m wheel, 550 km LEO).
        Hand-calculation puts the result on the order of 0.01-0.1 deg; bound at (0, 5] deg.
        """
        r = _call()
        assert r is not None
        assert 0.0 < r.pointing_accuracy_deg <= 5.0

    def test_larger_torque_yields_smaller_pointing_error(self) -> None:
        """Monotonicity: a more capable reaction wheel should resist gravity gradient better."""
        r_small = _call(max_torque_mNm=0.4)
        r_large = _call(max_torque_mNm=0.6)
        assert r_small is not None
        assert r_large is not None
        assert r_large.pointing_accuracy_deg < r_small.pointing_accuracy_deg

    def test_within_limits_true_when_accuracy_below_req(self) -> None:
        """Strong wheel + slack requirement => closes."""
        r = _call(max_torque_mNm=0.6, pointing_requirement_deg=2.0)
        assert r is not None
        assert r.within_limits is True
        assert r.margin_deg is not None
        assert r.margin_deg > 0.0

    def test_within_limits_false_when_accuracy_above_req(self) -> None:
        """Tight requirement (0.001 deg) should not close with first-order model."""
        r = _call(pointing_requirement_deg=0.001)
        assert r is not None
        assert r.within_limits is False
        assert r.margin_deg is not None
        assert r.margin_deg < 0.0

    def test_margin_is_requirement_minus_accuracy(self) -> None:
        r = _call(max_torque_mNm=0.6, pointing_requirement_deg=2.0)
        assert r is not None
        assert r.margin_deg == pytest.approx(
            r.pointing_requirement_deg - r.pointing_accuracy_deg, abs=1e-9
        )

    def test_method_string_for_non_stage_ride(self) -> None:
        r = _call()
        assert r is not None
        assert r.method == "gravity_gradient + reaction_wheel"

    def test_requirement_is_echoed_into_result(self) -> None:
        r = _call(pointing_requirement_deg=2.5)
        assert r is not None
        assert r.pointing_requirement_deg == pytest.approx(2.5, abs=1e-9)

    def test_raises_on_negative_mass(self) -> None:
        with pytest.raises(ValueError, match="mass_kg"):
            _call(mass_kg=-1.0)

    def test_raises_on_zero_mass(self) -> None:
        with pytest.raises(ValueError, match="mass_kg"):
            _call(mass_kg=0.0)

    def test_raises_on_zero_torque(self) -> None:
        with pytest.raises(ValueError, match="max_torque_mNm"):
            _call(max_torque_mNm=0.0)

    def test_raises_on_negative_torque(self) -> None:
        with pytest.raises(ValueError, match="max_torque_mNm"):
            _call(max_torque_mNm=-0.1)

    def test_raises_on_invalid_requirement(self) -> None:
        with pytest.raises(ValueError, match="pointing_requirement_deg"):
            _call(pointing_requirement_deg=-1.0)

    def test_raises_on_zero_requirement(self) -> None:
        with pytest.raises(ValueError, match="pointing_requirement_deg"):
            _call(pointing_requirement_deg=0.0)

    def test_raises_on_zero_length(self) -> None:
        with pytest.raises(ValueError, match="length_m|diameter_m"):
            _call(length_m=0.0)

    def test_raises_on_zero_diameter(self) -> None:
        with pytest.raises(ValueError, match="length_m|diameter_m"):
            _call(diameter_m=0.0)

    def test_stage_ride_does_not_raise_on_invalid_inputs(self) -> None:
        """D-20: Stage_Ride returns None immediately without input validation."""
        # Mass is invalid but architecture is stage_ride -> early None return.
        r = _call(architecture="stage_ride", mass_kg=-1.0)
        assert r is None


class TestAvailableMethods:
    def test_registry_contains_compute_pointing_budget(self) -> None:
        assert "compute_pointing_budget" in AVAILABLE_METHODS
        assert callable(AVAILABLE_METHODS["compute_pointing_budget"])
