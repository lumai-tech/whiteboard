"""Focused coverage for the standalone synthetic targeting-campaign runner."""

from __future__ import annotations

import json
from pathlib import Path

from process.targeting_campaign import _load_launch_envelopes, run_campaign


def test_campaign_runner_uses_all_catalogue_products_in_declared_order() -> None:
    assert [envelope.vehicle_tag for envelope in _load_launch_envelopes()] == [
        "ariane6_leo",
        "falcon9_bandwagon",
        "falcon9_transporter",
        "rocketlab_electron",
    ]


def test_campaign_runner_retains_explicit_no_p3_outcome_for_a_filtered_cell(tmp_path: Path) -> None:
    progress_path = tmp_path / "progress.json"
    result = run_campaign(
        campaign_version="test-v1",
        scenario_paths=(
            Path("data/scenarios/hosted_reentry.controlled_recovery_azores_targeting_synthetic.yaml"),
        ),
        raan_values_deg=(0.0,),
        launch_product_tags=("ariane6_leo",),
        altitude_axes=("minimum",),
        inclination_axes=("minimum",),
        local_delta_v_pointing_refinement=False,
        progress_out=progress_path,
    )

    assert result.cache_status == "disabled"
    assert len(result.cells) == 1
    cell = result.cells[0]
    assert cell.launch_envelope.vehicle_tag == "ariane6_leo"
    assert (cell.altitude_axis, cell.inclination_axis) == ("minimum", "minimum")
    assert cell.outcome == "no_p3_opportunity"
    assert cell.local_delta_v_pointing_refinement is False
    assert cell.selected_candidate is None
    assert cell.p3_admissible_candidate_count == cell.p4_attempted_candidate_count == 0
    progress = json.loads(progress_path.read_text())
    assert progress["status"] == "complete"
    assert progress["completed_cell_count"] == progress["total_cell_count"] == 1
    assert progress["outcome_counts"] == {"no_p3_opportunity": 1}
    assert progress["last_completed_cell"]["launch_product"] == "ariane6_leo"
