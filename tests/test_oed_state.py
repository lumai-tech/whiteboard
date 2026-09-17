"""P1 contract tests for the pure orbit-to-entry state handoff seam."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from analyses.astrodynamics.oed_state import validate_eip_handoff
from process.platform.native_execution import TerminalAnalysisInputs
from schema.oed import CartesianCovariance, CartesianState, ControlledRecoveryPackage

_FIXTURES = Path("tests/fixtures/oed")


def _fixture(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((_FIXTURES / name).read_text()))


@pytest.mark.parametrize(
    "fixture_name", ["cubesat_controlled_recovery.json", "capsule_controlled_recovery.json"]
)
def test_p1_synthetic_return_fixtures_share_the_same_handoff_contract(
    fixture_name: str,
) -> None:
    payload = _fixture(fixture_name)
    handoff = validate_eip_handoff(
        CartesianState.model_validate(payload["nominal_state"]),
        CartesianCovariance.model_validate(payload["covariance"]),
    )

    assert handoff.nominal_state.epoch_utc == handoff.covariance.epoch_utc
    assert handoff.nominal_state.reference_frame == "J2000"
    assert handoff.covariance.component_order == ("x", "y", "z", "vx", "vy", "vz")


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("epoch_utc", "2030-01-01T00:00:01Z", "same epoch_utc"),
        ("reference_frame", "ITRF", "same reference_frame"),
    ],
)
def test_p1_handoff_rejects_epoch_or_frame_mismatch(
    field: str, value: str, message: str
) -> None:
    payload = _fixture("cubesat_controlled_recovery.json")
    state = CartesianState.model_validate(payload["nominal_state"])
    covariance_payload = dict(payload["covariance"])
    covariance_payload[field] = value
    covariance = CartesianCovariance.model_validate(covariance_payload)

    with pytest.raises(ValidationError, match=message):
        validate_eip_handoff(state, covariance)


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("nominal_state", "position_m"), [float("nan"), 0.0, 0.0], "finite"),
        (("covariance", "matrix", 0, 0), 0.0, "diagonal"),
        (("covariance", "matrix", 0, 1), 0.25, "symmetric"),
    ],
)
def test_p1_contract_rejects_invalid_numeric_input(
    path: tuple[object, ...], value: object, message: str
) -> None:
    payload = _fixture("cubesat_controlled_recovery.json")
    target: Any = payload
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value

    with pytest.raises(ValidationError, match=message):
        CartesianState.model_validate(payload["nominal_state"])
        CartesianCovariance.model_validate(payload["covariance"])


def test_p1_recovery_package_is_immutable_and_cannot_cross_body_boundaries() -> None:
    payload = _fixture("cubesat_controlled_recovery.json")
    package = ControlledRecoveryPackage.model_validate(payload["recovery_package"])
    inputs = TerminalAnalysisInputs(
        mission=object(),
        concept=object(),
        controlled_recovery_packages={package.body_id: package},
    )

    assert inputs.controlled_recovery_package_for("reentry_cubesat") is package
    assert inputs.controlled_recovery_package_for("vehicle") is None
    with pytest.raises(TypeError):
        cast(dict[str, ControlledRecoveryPackage], inputs.controlled_recovery_packages)[
            "vehicle"
        ] = package
    with pytest.raises(ValidationError):
        package.maturity = "authority_backed"  # type: ignore[misc]
    with pytest.raises(ValueError, match="keys must match"):
        TerminalAnalysisInputs(
            mission=object(),
            concept=object(),
            controlled_recovery_packages={"wrong_body": package},
        )


def test_p1_pure_handoff_module_has_no_io_or_orchestration_imports() -> None:
    source = Path("analyses/astrodynamics/oed_state.py").read_text()

    assert "process." not in source
    assert "open(" not in source
    assert "Path(" not in source
