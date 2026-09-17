"""Step 7.67 — launch-vehicle compatibility trade (LAUNCH-01).

Extracted verbatim from `process/run.py::main()` in Arc C1. The parameter list
is the measured set of names this segment read from `main()`'s scope — nothing
was added or generalised.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from process.steps.state import StepStatus

if TYPE_CHECKING:
    from schema.mission_model import MissionModel


def run_launch_vehicle_trade_step(
    mission: MissionModel,
    status: StepStatus,
    scenarios_to_run: list[Any],
) -> None:
    """Step 7.67 — launch-vehicle compatibility trade (LAUNCH-01)."""
    # Step 7.67: Launch vehicle compatibility trade (LAUNCH-01)
    print("\n--- Launch Vehicle Trade ---")
    try:
        from analyses.astrodynamics.launch_trade import (  # noqa: PLC0415
            evaluate_launch_compatibility,
            load_launch_vehicles,
        )

        _lv_raw = yaml.safe_load(Path("data/launch_vehicles.yaml").read_text())
        _vehicles = load_launch_vehicles(_lv_raw.get("launch_vehicles", []))

        _recovery: Any = mission.recovery_zone
        if isinstance(_recovery, dict):
            _rec_lat = float(_recovery.get("centre_lat_deg", 0.0))
            _rec_lon = float(_recovery.get("centre_lon_deg", 0.0))
        else:
            _rec_lat = float(getattr(_recovery, "centre_lat_deg", 0.0))
            _rec_lon = float(getattr(_recovery, "centre_lon_deg", 0.0))

        launch_trade_results: dict[str, Any] = {}
        for scenario in scenarios_to_run:
            sc_mass = float(getattr(scenario, "entry_mass_kg", 120.0))
            compat = evaluate_launch_compatibility(
                landing_lat_deg=_rec_lat,
                landing_lon_deg=_rec_lon,
                spacecraft_mass_kg=sc_mass,
                vehicles=_vehicles,
            )
            import dataclasses as _dc  # noqa: PLC0415 — reuse stdlib import
            launch_trade_results[scenario.name] = [_dc.asdict(r) for r in compat]

        # Inject into trade_study.json alongside deorbit / propulsion_trade keys
        ts_path = Path("outputs/trade_study.json")
        try:
            ts_existing: dict[str, Any] = json.loads(ts_path.read_text()) if ts_path.exists() else {}
        except json.JSONDecodeError:
            ts_existing = {}
        ts_existing["launch_trade"] = launch_trade_results
        ts_path.write_text(json.dumps(ts_existing, indent=2))
        status.report("launch_trade", "pass")
        print(
            f"[launch_trade] {len(_vehicles)} vehicles evaluated against "
            f"({_rec_lat:.2f}°N, {_rec_lon:.2f}°E)"
        )
    except Exception as exc:
        print(f"Launch trade error: {exc}")
        status.report("launch_trade", "error")
