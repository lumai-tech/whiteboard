"""Step 7.68 — inclination-aware visibility and groundtrack fan-out.

Extracted verbatim from `process/run.py::main()` in Arc C1. The parameter list
is the measured set of names this segment read from `main()`'s scope — nothing
was added or generalised.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import yaml

from process.steps.state import StepStatus

if TYPE_CHECKING:
    from process.steps.entry_corridor import EntryCorridorArtefact
    from schema.mission_model import MissionModel


def run_inclination_visibility_step(
    mission: MissionModel,
    status: StepStatus,
    scenarios_to_run: list[Any],
    entry_corridor: EntryCorridorArtefact,
) -> None:
    """Step 7.68 — inclination-aware visibility and groundtrack fan-out."""
    # Step 7.68: Inclination-aware visibility + groundtrack fan-out (Phase 14 gap A)
    print("\n--- Inclination-aware Visibility + Groundtrack ---")
    try:
        from analyses.astrodynamics.visibility import (  # noqa: PLC0415
            back_calculate_eip,
            compute_contact_windows,
            ground_track_arc,
        )

        # Collect ALL distinct inclinations from launch_vehicles.yaml.
        # We already loaded `_lv_raw` in Step 7.67; reload defensively here so
        # this block is independent of Step 7.67 success/failure.
        _lv_raw_inc = yaml.safe_load(Path("data/launch_vehicles.yaml").read_text())
        _vehicle_entries = _lv_raw_inc.get("launch_vehicles", []) or []

        # Resolve Step 7.6 variables defensively so this block does not fail with
        # NameError if Step 7.6 raised before its assignments completed.
        _shared_inc68 = mission.shared
        _orbit_alt_inc68 = _shared_inc68.orbit_alt_km
        orbit_alt_km_vis_val_68 = (
            float(_orbit_alt_inc68.value) if hasattr(_orbit_alt_inc68, "value") else float(_orbit_alt_inc68)
        )
        inc_deg_vis_68 = float(_shared_inc68.inclination_deg if _shared_inc68.inclination_deg is not None else 97.5)
        stations_68: list[dict[str, Any]] = yaml.safe_load(Path("data/ground_stations.yaml").read_text()).get(
            "ground_stations", []
        )
        _r_apo_68 = 6_371.0 + orbit_alt_km_vis_val_68
        _r_peri_68 = 6_371.0 + 120.0
        _a_68 = (_r_apo_68 + _r_peri_68) / 2.0
        import math as _math68  # noqa: PLC0415 — stdlib, Step 7.68 defensive resolution

        _burn_epoch_s_68 = -round(_math68.pi * _math68.sqrt(_a_68**3 / 398_600.4418))
        phases_68: dict[str, Any] = {
            "deorbit": {"start_s": _burn_epoch_s_68, "end_s": 0},
            "entry": {"start_s": 0, "end_s": 210},
            "descent": {"start_s": 210, "end_s": 700},
        }

        _shared_incl = inc_deg_vis_68
        # Phase 14 gap A: include shared inclination in by-vehicle file for self-contained comparison.
        catalogue_incl_set: list[float] = sorted(
            {
                round(float(v.get("nominal_inclination_deg", _shared_incl)), 1)
                for v in _vehicle_entries
                if v.get("nominal_inclination_deg") is not None
            }
        )

        # Reload recovery zone defensively (may not be in scope if Step 7.65/7.67 failed)
        _recovery_inc = getattr(mission, "recovery_zone", None) or {}
        if hasattr(_recovery_inc, "model_dump"):
            _recovery_inc = _recovery_inc.model_dump()
        _rec_lat = float(_recovery_inc.get("centre_lat_deg", 0.0))
        _rec_lon = float(_recovery_inc.get("centre_lon_deg", 0.0))

        visibility_by_inclination: dict[str, Any] = {}
        groundtrack_by_inclination: dict[str, Any] = {}
        blackout_intervals = entry_corridor.blackout_intervals()

        for scenario in scenarios_to_run:
            for inc_var in catalogue_incl_set:
                key = f"{scenario.name}_{inc_var:.1f}"

                vis = compute_contact_windows(
                    orbit_alt_km=orbit_alt_km_vis_val_68,
                    inc_deg=inc_var,
                    stations=stations_68,
                    phases=phases_68,
                    blackout_intervals=blackout_intervals,
                )
                visibility_by_inclination[key] = vis

                entry_dr_km_var = entry_corridor.entry_downrange_km(scenario.name)
                if entry_dr_km_var <= 0.0:
                    entry_dr_km_var = 1050.0
                eip_lat_var, eip_lon_var = back_calculate_eip(
                    recovery_lat_deg=_rec_lat,
                    recovery_lon_deg=_rec_lon,
                    incl_deg=inc_var,
                    entry_downrange_km=entry_dr_km_var,
                )
                deorbit_pts_var = cast(
                    list[dict[str, Any]],
                    ground_track_arc(
                        eip_lat_deg=eip_lat_var,
                        eip_lon_deg=eip_lon_var,
                        incl_deg=inc_var,
                        orbit_alt_km=orbit_alt_km_vis_val_68,
                        t_start_s=float(_burn_epoch_s_68),
                        t_end_s=0.0,
                        n_points=200,
                    ),
                )
                for pt in deorbit_pts_var:
                    pt["phase"] = "deorbit"
                n_entry = 100
                _entry_end_t = 530.0
                entry_pts_var: list[dict[str, Any]] = []
                for _i in range(n_entry):
                    _frac = _i / (n_entry - 1)
                    _t = _frac * _entry_end_t
                    _phase = "entry" if _t <= 210.0 else "descent"
                    entry_pts_var.append(
                        {
                            "lat_deg": eip_lat_var + _frac * (_rec_lat - eip_lat_var),
                            "lon_deg": eip_lon_var + _frac * (_rec_lon - eip_lon_var),
                            "t_s": _t,
                            "phase": _phase,
                        }
                    )
                arc_pts_var = deorbit_pts_var + entry_pts_var

                groundtrack_by_inclination[key] = {
                    "inclination_deg": inc_var,
                    "scenario": scenario.name,
                    "eip_lat_deg": round(eip_lat_var, 4),
                    "eip_lon_deg": round(eip_lon_var, 4),
                    "recovery_lat_deg": _rec_lat,
                    "recovery_lon_deg": _rec_lon,
                    "entry_downrange_km": round(entry_dr_km_var, 1),
                    "arc": arc_pts_var,
                }

        Path("outputs/visibility_by_inclination.json").write_text(json.dumps(visibility_by_inclination, indent=2))
        Path("outputs/groundtrack_by_inclination.json").write_text(json.dumps(groundtrack_by_inclination, indent=2))
        status.report("visibility_by_inclination", "pass")
        print(
            f"[visibility_by_inclination] {len(catalogue_incl_set)} catalogue "
            f"inclinations × {len(scenarios_to_run)} scenarios"
        )
    except Exception as exc:
        print(f"Inclination-aware visibility/groundtrack error: {exc}")
        status.report("visibility_by_inclination", "error")
