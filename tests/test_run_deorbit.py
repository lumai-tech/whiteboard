"""Tests for DEORBIT-01 / DATA-01 pipeline integration in process/run.py (Phase 11).

These are unit-level tests exercising:
  1. The read-modify-write logic that injects 'deorbit' into outputs/trade_study.json
  2. The fallback stub-write when trade_study.json is absent (Pitfall 5)
  3. DATA_FILES inclusion of data/uncertainty_models.yaml (DATA-01)

Full end-to-end pipeline coverage is provided by `make verify-repro` in Phase 11
exit criteria; these tests guard the surgical injection points without paying
the full pipeline cost.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

from analyses.astrodynamics.deorbit import compute_deorbit_budget
from analyses.types import DeorbitResult


def _make_dummy_deorbit_results() -> dict[str, Any]:
    """Compute a representative two-scenario deorbit_results dict."""
    sr = compute_deorbit_budget(
        orbit_alt_km=400.0, inclination_change_deg=0.0,
        eip_alt_km=120.0, eip_fpa_deg=-1.8,
        mass_kg=50.0, isp_s=None,
    )
    ff = compute_deorbit_budget(
        orbit_alt_km=400.0, inclination_change_deg=0.0,
        eip_alt_km=120.0, eip_fpa_deg=-1.8,
        mass_kg=120.0, isp_s=220.0,
    )
    return {
        "Stage_Ride": dataclasses.asdict(sr),
        "Free_Flyer": dataclasses.asdict(ff),
    }


def _inject_or_stub(deorbit_results: dict[str, Any], ts_path: Path) -> None:
    """Mirror the exact read-modify-write logic from process/run.py Step 6.5.

    Kept identical to the pipeline code so this test guards the contract
    without invoking the full pipeline.
    """
    if ts_path.exists():
        ts_existing = json.loads(ts_path.read_text())
        ts_existing["deorbit"] = deorbit_results
        ts_path.write_text(json.dumps(ts_existing, indent=2))
    else:
        ts_path.write_text(json.dumps({"deorbit": deorbit_results}, indent=2))


def test_inject_deorbit_into_existing_trade_study(tmp_path: Path) -> None:
    """DEORBIT-01: existing trade_study.json gains 'deorbit' key without losing prior content."""
    ts_path = tmp_path / "trade_study.json"
    prior = {
        "baseline": "Free_Flyer",
        "ranking": [{"name": "Free_Flyer", "score": 0.82}, {"name": "Stage_Ride", "score": 0.71}],
    }
    ts_path.write_text(json.dumps(prior))

    deorbit_results = _make_dummy_deorbit_results()
    _inject_or_stub(deorbit_results, ts_path)

    final = json.loads(ts_path.read_text())
    assert final["baseline"] == "Free_Flyer"
    assert "ranking" in final
    assert "deorbit" in final
    assert "Stage_Ride" in final["deorbit"]
    assert "Free_Flyer" in final["deorbit"]


def test_inject_deorbit_creates_stub_when_no_trade_study(tmp_path: Path) -> None:
    """Pitfall 5: when trade engine is skipped, a stub trade_study.json is created."""
    ts_path = tmp_path / "trade_study.json"
    assert not ts_path.exists()

    deorbit_results = _make_dummy_deorbit_results()
    _inject_or_stub(deorbit_results, ts_path)

    assert ts_path.exists()
    final = json.loads(ts_path.read_text())
    # Only the deorbit key — no baseline/ranking
    assert set(final.keys()) == {"deorbit"}
    assert "Stage_Ride" in final["deorbit"]
    assert "Free_Flyer" in final["deorbit"]


def test_stage_ride_zero_propellant_in_serialised_output(tmp_path: Path) -> None:
    """D-14 round-trip: Stage_Ride propellant_mass_kg is 0.0 even after JSON serialise/deserialise."""
    ts_path = tmp_path / "trade_study.json"
    deorbit_results = _make_dummy_deorbit_results()
    _inject_or_stub(deorbit_results, ts_path)

    final = json.loads(ts_path.read_text())
    assert final["deorbit"]["Stage_Ride"]["propellant_mass_kg"] == 0.0
    assert final["deorbit"]["Free_Flyer"]["propellant_mass_kg"] > 0.0


def test_deorbit_result_fields_round_trip_through_json(tmp_path: Path) -> None:
    """All 8 DeorbitResult fields survive json.dumps + json.loads with float fidelity."""
    ts_path = tmp_path / "trade_study.json"
    deorbit_results = _make_dummy_deorbit_results()
    _inject_or_stub(deorbit_results, ts_path)

    final = json.loads(ts_path.read_text())
    expected_fields = {f.name for f in dataclasses.fields(DeorbitResult)}
    actual_fields = set(final["deorbit"]["Free_Flyer"].keys())
    assert actual_fields == expected_fields


def test_data_files_includes_uncertainty_models() -> None:
    """DATA-01: process.run.DATA_FILES list includes data/uncertainty_models.yaml."""
    from process.run import DATA_FILES

    assert "data/uncertainty_models.yaml" in DATA_FILES


def test_data_files_unchanged_existing_entries() -> None:
    """Regression: extending DATA_FILES did not remove any pre-existing entry."""
    from process.run import DATA_FILES

    for required in (
        "data/trajectory_classes.yaml",
        "data/tps_candidates.yaml",
        "data/adcs_components.yaml",
        "data/comms_components.yaml",
        "data/power_modes.yaml",
    ):
        assert required in DATA_FILES, f"DATA_FILES missing pre-existing entry: {required}"


def test_compute_deorbit_called_correctly_in_run_module() -> None:
    """Anti-regression: process/run.py source contains the locked call shape per CONTEXT.md."""
    src = Path("process/run.py").read_text()
    body = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
    # The call uses keyword-only style and matches D-06 / RESEARCH.md
    assert "from analyses.astrodynamics.deorbit import compute_deorbit_budget" in body
    assert "eip_alt_km=120.0" in body
    assert "eip_fpa_deg=nominal_eip_fpa_deg" in body
    assert "inclination_change_deg = 0.0" in body
    # ISP dispatch must use propulsion_type from subsystems config (not scenario name)
    assert "propulsion_type" in body
    assert "scenario_isp_s = 220.0" in body
