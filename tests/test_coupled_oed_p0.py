"""OED P0 characterization tests for the pre-coupled evidence boundary.

These tests deliberately preserve the limitations of the current F0/low-fidelity
chain.  P1+ may replace them only alongside an explicit contract and consumer
migration; no test here is evidence that the limitations are acceptable for a
controlled recovery claim.
"""
from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest

from analyses.astrodynamics.deorbit import compute_deorbit_budget
from analyses.types import DeorbitResult

_FIXTURE_DIRECTORY = Path("tests/fixtures/mission_scenarios")


def _result_from_fixture(fixture_name: str, result_id: str) -> dict[str, Any]:
    payload = json.loads((_FIXTURE_DIRECTORY / fixture_name).read_text())
    for result in payload["results"]:
        if result.get("id") == result_id:
            return result
    raise AssertionError(f"{result_id} is absent from {fixture_name}")


def test_p0_eip_handoff_is_scalar_not_a_typed_state_contract() -> None:
    """P0 freezes the current handoff before P1 introduces a frame-safe seam."""
    field_names = {field.name for field in fields(DeorbitResult)}

    assert {"eip_velocity_ms", "entry_fpa_deg"} <= field_names
    assert not {
        "eip_position",
        "eip_state",
        "eip_epoch",
        "eip_frame",
        "eip_covariance",
    } & field_names


def test_p0_targeting_reserve_is_a_heuristic_not_execution_uncertainty() -> None:
    """The current 5%/10 m/s reserve and 15% margin are planning heuristics."""
    result = compute_deorbit_budget(
        orbit_alt_km=525.0,
        inclination_change_deg=0.0,
        eip_alt_km=120.0,
        eip_fpa_deg=-1.8,
        mass_kg=120.0,
        isp_s=None,
    )
    subtotal_without_targeting = result.delta_v_altitude_ms + result.delta_v_plane_ms
    expected_targeting = max(0.05 * subtotal_without_targeting, 10.0)
    expected_margin = 0.15 * (
        subtotal_without_targeting + expected_targeting
    )

    assert result.delta_v_targeting_ms == pytest.approx(expected_targeting)
    assert result.delta_v_margin_ms == pytest.approx(expected_margin)


def test_p0_hosted_baseline_preserves_status_propagation_gap() -> None:
    """A deorbit warning does not presently block downstream corridor/dispersion."""
    fixture = "platform_result_hosted_cubelab_iod.json"
    deorbit = _result_from_fixture(fixture, "mission.deorbit_disposal")
    corridor = _result_from_fixture(fixture, "mission.entry_corridor")
    dispersion = _result_from_fixture(fixture, "safety.reentry_dispersion")

    assert deorbit["status"] == "warning"
    assert corridor["status"] == "valid"
    assert dispersion["status"] == "valid"
    assert deorbit["values"]["reentry_control_regime"] == "host_constrained_natural_decay"


def test_p0_dispersion_is_assumed_cross_track_and_conditional_on_impacts() -> None:
    """Current landing ellipse is not guidance-qualified correlated dispersion."""
    dispersion = _result_from_fixture(
        "platform_result_hosted_cubelab_iod.json", "safety.reentry_dispersion"
    )
    values = dispersion["values"]

    assert values["trajectory_propagation_model"] == "ballistic_zero_lift_3dof"
    assert values["crosstrack_source"] == "assumed_gaussian_regime_table"
    assert "skip-out/duration-limit/non-impact" in values["tail_handling_policy"]
    assert "conditional on retained impact samples" in values["tail_handling_policy"]
    assert values["sample_count"] == values["retained_sample_count"]
    assert values["attempted_sample_count"] == (
        values["retained_sample_count"] + values["excluded_sample_count"]
    )
    assert values["skip_out_excluded_count"] == 0
    assert values["duration_limit_exceeded_count"] > 0


def test_p0_baselines_distinguish_current_terminal_topologies() -> None:
    """Existing scenarios are references, not the new controlled Hosted case."""
    hosted = _result_from_fixture(
        "platform_result_hosted_cubelab_iod.json",
        "mission.terminal_disposition.primary.p_disposal",
    )
    bus = _result_from_fixture(
        "platform_result_bus_capsule_pioneer.json",
        "mission.terminal_disposition.bus.p_bus_disposal",
    )
    capsule = _result_from_fixture(
        "platform_result_bus_capsule_pioneer.json",
        "mission.terminal_disposition.capsule.p_capsule_recovery",
    )
    integrated = _result_from_fixture(
        "platform_result_integrated_return_replaceable_tps.json",
        "mission.terminal_disposition.vehicle.p_recovery",
    )

    assert hosted["values"]["disposition_kind"] == "passive_decay"
    assert bus["values"]["disposition_kind"] == "passive_decay"
    assert capsule["values"]["disposition_kind"] == "controlled_recovery"
    assert integrated["values"]["disposition_kind"] == "controlled_recovery"
