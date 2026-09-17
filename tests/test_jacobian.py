"""Tests for process/jacobian.py — central finite difference Jacobian (EXPORT-05)."""
from __future__ import annotations

import pytest

from process.jacobian import (
    PERTURBATION_STEPS,
    ArchitectureJacobian,
    AxisSensitivity,
    _ELIGIBLE_AXES,
    _central_diff,
    _jacobian_hash_content,
    compute_jacobian,
)


# ── Constants ─────────────────────────────────────────────────────────────────

def test_perturbation_steps_constants():
    assert PERTURBATION_STEPS["orbit_alt_km"] == 5.0
    assert PERTURBATION_STEPS["science_duration_days"] == 5.0
    assert PERTURBATION_STEPS["payload_mass_kg"] == 0.5


# ── _central_diff ─────────────────────────────────────────────────────────────

def test_central_diff_formula():
    assert _central_diff(102.0, 100.0, 1.0) == 1.0
    assert _central_diff(110.0, 100.0, 5.0) == 1.0


def test_central_diff_negative():
    assert _central_diff(100.0, 102.0, 1.0) == -1.0


# ── _ELIGIBLE_AXES ────────────────────────────────────────────────────────────

def test_eligible_axes_stage_ride_payload_only():
    assert _ELIGIBLE_AXES["stage_ride"] == {"payload_mass_kg"}


def test_eligible_axes_hosted_cubelab_iod():
    assert _ELIGIBLE_AXES["hosted_cubelab_iod"] == {"science_duration_days", "payload_mass_kg"}


def test_eligible_axes_free_flyer_tug_all_three():
    assert _ELIGIBLE_AXES["free_flyer_tug"] == {"orbit_alt_km", "science_duration_days", "payload_mass_kg"}


# ── _jacobian_hash_content ────────────────────────────────────────────────────

def test_jacobian_hash_excludes_generated_at():
    cache = {
        "schema_version": "1.0",
        "generated_at": "2026-01-01T00:00:00",
        "perturbation_steps": {},
        "architectures": {},
    }
    h = _jacobian_hash_content(cache)
    assert "generated_at" not in h
    assert "schema_version" in h
    assert "perturbation_steps" in h
    assert "architectures" in h


# ── Frozen dataclasses ────────────────────────────────────────────────────────

def test_axis_sensitivity_is_frozen():
    ax = AxisSensitivity(
        axis="payload_mass_kg", step=0.5, d_total_mass_kg=1.2, d_tps_mass_kg=None
    )
    with pytest.raises(Exception):
        ax.d_total_mass_kg = 0.0  # type: ignore[misc]


def test_architecture_jacobian_is_frozen():
    aj = ArchitectureJacobian(architecture_tag="free_flyer_tug", axes=())
    with pytest.raises(Exception):
        aj.architecture_tag = "other"  # type: ignore[misc]


# ── compute_jacobian with mock MDA ────────────────────────────────────────────

class _FakeMR:
    def __init__(self, total_mass: float) -> None:
        self.segments = {"entry": {"total_mass_kg": total_mass}}


class _FakePayload:
    mass_kg: float = 5.0

    def __init__(self, mass_kg: float = 5.0) -> None:
        self.mass_kg = mass_kg


class _FakeVehicle:
    """Minimal vehicle stub with mutable payload.mass_kg."""

    def __init__(self, mass_kg: float = 5.0) -> None:
        self.payload = _FakePayload(mass_kg)

    def __deepcopy__(self, memo: dict) -> "_FakeVehicle":  # noqa: ARG002
        return _FakeVehicle(self.payload.mass_kg)


class _FakeMDA:
    """Returns total_mass_kg = 100 + payload.mass_kg × 2 (slope = 2 exactly)."""

    def run(self, vehicle, mission, registry=None):
        mass = vehicle.payload.mass_kg if vehicle is not None else 5.0
        return _FakeMR(total_mass=100.0 + mass * 2.0)


class _FakeScenario:
    def __init__(self):
        class _Arch:
            value = "stage_ride"
        self.architecture = _Arch()


def test_compute_jacobian_with_mock_mda(monkeypatch):
    import process.jacobian as jac

    fake_mda_instance = _FakeMDA()

    class _FakeMDAClass:
        def __init__(self, analyses):
            pass

        def run(self, vehicle, mission, registry=None):
            return fake_mda_instance.run(vehicle, mission, registry=registry)

    monkeypatch.setattr(jac, "_MDA_CLASS", _FakeMDAClass)

    v = _FakeVehicle()
    result = compute_jacobian(
        scenarios_to_run=[_FakeScenario()],
        build_vehicle_fn=lambda s: _FakeVehicle(),
        build_mission_fn=lambda s: None,
        analyses=None,
        registry=None,
    )

    assert "stage_ride" in result["architectures"]
    sens = result["architectures"]["stage_ride"]["payload_mass_kg"]
    assert abs(sens["total_mass_kg"] - 2.0) < 1e-4
    # Verify 6dp rounding
    assert isinstance(sens["total_mass_kg"], float)
    assert len(str(sens["total_mass_kg"]).split(".")[-1]) <= 6
