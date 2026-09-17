"""T4 selected-launch insertion-envelope behaviour and reconciliation tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from process.platform.entry_descent_context import resolve_entry_descent_context
from process.platform.entry_descent_insertion_envelope import compile_insertion_envelope
from process.platform.entry_descent_recovery_requirements import compile_recovery_requirements
from schema.entry_descent import EntryDescentRunSelection

_ROOT = Path(__file__).resolve().parents[2]


def _context(*, launch_product_id: str, recovery_package_id: str, root: Path = _ROOT):
    return resolve_entry_descent_context(
        EntryDescentRunSelection(
            scenario_key="hosted_reentry",
            body_id="reentry_cubesat",
            launch_product_id=launch_product_id,
            recovery_package_id=recovery_package_id,
        ),
        root=root,
    )


def _compile(*, launch_product_id: str, recovery_package_id: str, root: Path = _ROOT):
    context = _context(launch_product_id=launch_product_id, recovery_package_id=recovery_package_id, root=root)
    return context, compile_insertion_envelope(context, compile_recovery_requirements(context))


def test_selected_launch_and_recovery_produce_a_reconciled_joint_q1_envelope() -> None:
    context, compiled = _compile(
        launch_product_id="falcon9_transporter", recovery_package_id="synthetic:koonibba_region_demo_v0"
    )

    result = compiled.result
    assert result.identity == context.context.identity
    assert result.state == "preliminary"
    assert result.launch_delivery.bound_basis == "catalogue_quoted"
    assert result.launch_delivery.altitude_m is not None
    assert result.launch_delivery.altitude_m.lower == 500_000.0
    assert result.launch_delivery.altitude_m.upper == 600_000.0
    assert compiled.corridor is not None
    atlas = result.decision_evidence.access_atlas if result.decision_evidence is not None else None
    assert atlas is not None
    assert len(compiled.cells) == len(atlas.cells) * 5  # nominal state + four coupled corners per RAAN/epoch
    assert len({cell.lineage_id for cell in compiled.cells}) == len(compiled.cells)
    assert result.attempted_case_count == len(compiled.cells)
    accepted_cells = [
        cell
        for cell in compiled.cells
        if cell.access.reachable_opportunity_count > 0
        and result.launch_delivery.altitude_m.lower
        <= cell.insertion_orbit.semi_major_axis_m - 6_378_137.0
        <= result.launch_delivery.altitude_m.upper
        and result.launch_delivery.inclination_deg is not None
        and result.launch_delivery.inclination_deg.lower
        <= cell.insertion_orbit.inclination_deg
        <= result.launch_delivery.inclination_deg.upper
    ]
    assert result.accepted_case_count == len(accepted_cells)
    assert all(
        cell.access.reachable_opportunity_count + cell.access.rejected_opportunity_count
        == len(cell.access.opportunities)
        for cell in compiled.cells
    )
    committed = tuple(
        opportunity
        for cell in compiled.cells
        for opportunity in cell.access.opportunities
        if opportunity.status == "reachable"
    )
    assert committed
    assert all(
        opportunity.entry_committed
        and opportunity.geometrically_reachable
        and opportunity.osculating_perigee_altitude_m is not None
        and opportunity.osculating_perigee_altitude_m <= 80_000.0
        and opportunity.applied_retrograde_delta_v_m_s is not None
        for opportunity in committed
    )
    assert all(len(cell.access.opportunities) == 1009 for cell in compiled.cells)
    assert result.accepted_orbit is not None
    assert all(
        result.launch_delivery.altitude_m.lower <= bound.lower <= bound.upper <= result.launch_delivery.altitude_m.upper
        for bound in result.accepted_orbit.altitude_m
    )
    assert all(
        result.launch_delivery.inclination_deg is not None
        and result.launch_delivery.inclination_deg.lower
        <= bound.lower
        <= bound.upper
        <= result.launch_delivery.inclination_deg.upper
        for bound in result.accepted_orbit.inclination_deg
    )
    assert result.accepted_orbit.joint_region_digest
    assert result.near_circular_phase is not None
    assert result.near_circular_phase.representation == "eccentricity_vector_and_mean_argument_of_latitude"
    assert result.near_circular_phase.singularity_threshold_e == 0.01
    assert result.decision_evidence is not None
    assert {item.distribution_id for item in result.decision_evidence.deployment_uncertainties} == {
        "altitude",
        "inclination",
        "eccentricity",
        "epoch",
        "attitude_tumble",
        "separation_delta_v",
    }
    assert {item.distribution_id for item in result.decision_evidence.mass_uncertainties} == {
        "wet_mass",
        "available_propellant",
    }
    assert len(result.decision_evidence.duration_opportunities) == 3
    atlas = result.decision_evidence.access_atlas
    assert atlas.state == "available"
    assert atlas.cells
    assert all(
        cell.retained_sample_count <= cell.attempted_sample_count
        and sum(cell.terminal_counts.values()) == cell.attempted_sample_count
        and len(cell.duration_opportunities) == 3
        and ((cell.required_ideal_delta_v_m_s is not None) == (cell.retained_sample_count > 0))
        for cell in atlas.cells
    )
    assert any(cell.terminal_counts.get("accepted", 0) > 0 for cell in atlas.cells)
    assert sum(cell.attempted_sample_count for cell in atlas.cells) == result.attempted_case_count
    assert sum(cell.retained_sample_count for cell in atlas.cells) == result.accepted_case_count
    assert {cell.atlas_cell_id for cell in compiled.cells} == {cell.cell_id for cell in atlas.cells}
    assert result.acceptance_rule.no_plane_change is True
    assert result.acceptance_rule.target_perigee_altitude_m == 40_000.0
    assert result.acceptance_rule.maximum_committed_perigee_altitude_m == 80_000.0
    assert result.acceptance_rule.permitted_interface_corridor_record_id.endswith(":level-5")


def test_q1_captures_tolerance_phase_and_uses_no_candidate_thruster_input(monkeypatch) -> None:
    captured_requests = []
    from process.platform import entry_descent_insertion_envelope as q1

    real_screen = q1.screen_impulsive_orbital_access

    def capture(request):
        captured_requests.append(request)
        return real_screen(request)

    monkeypatch.setattr(q1, "screen_impulsive_orbital_access", capture)
    _, compiled = _compile(
        launch_product_id="falcon9_transporter", recovery_package_id="synthetic:koonibba_region_demo_v0"
    )

    assert {cell.tolerance_case_id for cell in compiled.cells} == {
        "nominal",
        "corner-01",
        "corner-02",
        "corner-03",
        "corner-04",
    }
    assert {0.0, 30.0, 330.0}.issubset({round(request.insertion_orbit.raan_deg, 6) for request in captured_requests})
    assert len(captured_requests) == len(compiled.cells)
    assert {0.001, 0.003}.issubset({round(cell.insertion_orbit.eccentricity, 6) for cell in compiled.cells})
    assert all("burn_execution" not in request.model_dump(mode="json") for request in captured_requests)
    assert all(request.candidate_spacing_s == 600.0 for request in captured_requests)
    assert all(request.retrograde_delta_v_m_s is None for request in captured_requests)
    assert all(request.target_perigee_altitude_m == 40_000.0 for request in captured_requests)


def test_no_solution_retains_every_screened_case_and_does_not_publish_an_envelope() -> None:
    _, compiled = _compile(
        launch_product_id="falcon9_bandwagon", recovery_package_id="synthetic:koonibba_region_demo_v0"
    )

    assert compiled.result.state == "no_solution"
    assert compiled.result.accepted_orbit is None
    assert compiled.result.blocked_reason
    assert compiled.result.attempted_case_count == len(compiled.cells)
    assert len(compiled.cells) == len(compiled.result.decision_evidence.access_atlas.cells) * 5
    assert compiled.result.accepted_case_count == 0
    assert all(cell.access.reachable_opportunity_count == 0 for cell in compiled.cells)
    assert all(cell.access.opportunities for cell in compiled.cells)


def test_changed_launch_or_recovery_changes_the_q1_identity_and_joint_outcome() -> None:
    _, baseline = _compile(
        launch_product_id="falcon9_transporter", recovery_package_id="synthetic:koonibba_region_demo_v0"
    )
    _, changed_launch = _compile(
        launch_product_id="rocketlab_electron", recovery_package_id="synthetic:koonibba_region_demo_v0"
    )
    _, changed_recovery = _compile(
        launch_product_id="falcon9_transporter", recovery_package_id="synthetic:azores_region_demo_v0"
    )

    assert (
        len(
            {
                baseline.result.identity.run_id,
                changed_launch.result.identity.run_id,
                changed_recovery.result.identity.run_id,
            }
        )
        == 3
    )
    assert baseline.cells != changed_launch.cells
    assert baseline.corridor != changed_recovery.corridor
    assert baseline.result.accepted_orbit != changed_recovery.result.accepted_orbit
    assert changed_recovery.result.state == "preliminary"
    assert changed_recovery.result.decision_evidence is not None
    assert changed_recovery.result.accepted_case_count == sum(
        cell.retained_sample_count for cell in changed_recovery.result.decision_evidence.access_atlas.cells
    )


@pytest.mark.parametrize(
    ("launch_product_id", "recovery_package_id", "expected_state"),
    (
        ("ariane6_leo", "synthetic:azores_region_demo_v0", "preliminary"),
        ("ariane6_leo", "synthetic:koonibba_region_demo_v0", "preliminary"),
        ("falcon9_bandwagon", "synthetic:azores_region_demo_v0", "no_solution"),
        ("falcon9_bandwagon", "synthetic:koonibba_region_demo_v0", "no_solution"),
        ("falcon9_transporter", "synthetic:azores_region_demo_v0", "preliminary"),
        ("falcon9_transporter", "synthetic:koonibba_region_demo_v0", "preliminary"),
        ("rocketlab_electron", "synthetic:azores_region_demo_v0", "preliminary"),
        ("rocketlab_electron", "synthetic:koonibba_region_demo_v0", "preliminary"),
    ),
)
def test_complete_launch_recovery_matrix_has_a_reconciled_q1_result(
    launch_product_id: str,
    recovery_package_id: str,
    expected_state: str,
) -> None:
    _, compiled = _compile(
        launch_product_id=launch_product_id,
        recovery_package_id=recovery_package_id,
    )

    result = compiled.result
    assert result.state == expected_state
    assert result.decision_evidence is not None
    assert result.attempted_case_count == sum(
        cell.attempted_sample_count for cell in result.decision_evidence.access_atlas.cells
    )
    assert result.accepted_case_count == sum(
        cell.retained_sample_count for cell in result.decision_evidence.access_atlas.cells
    )
    if expected_state == "preliminary":
        assert result.accepted_orbit is not None
        assert result.accepted_case_count > 0
    else:
        assert result.accepted_orbit is None
        assert result.accepted_case_count == 0


def test_missing_catalogue_delivery_bound_is_an_explicit_q1_block(tmp_path: Path) -> None:
    shutil.copytree(_ROOT / "data", tmp_path / "data")
    catalogue_path = tmp_path / "data/catalogue/launch/falcon9_transporter.yaml"
    catalogue = yaml.safe_load(catalogue_path.read_text())
    del catalogue["products"][0]["performance"]["altitude_max_km"]
    catalogue_path.write_text(yaml.safe_dump(catalogue, sort_keys=False))

    _, compiled = _compile(
        launch_product_id="falcon9_transporter",
        recovery_package_id="synthetic:koonibba_region_demo_v0",
        root=tmp_path,
    )

    assert compiled.result.state == "blocked"
    assert compiled.result.launch_delivery.bound_basis == "unavailable"
    assert compiled.result.accepted_orbit is None
    assert not compiled.cells
    assert "lacks reviewed altitude or inclination delivery bounds" in (compiled.result.blocked_reason or "")
