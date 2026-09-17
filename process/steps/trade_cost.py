"""Step 12 — trade-study cost computation; writes cost.* into trade_study.json.

Extracted verbatim from `process/run.py::main()` in Arc C1. The parameter list
is the measured set of names this segment read from `main()`'s scope — nothing
was added or generalised.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from process.steps.state import StepStatus

if TYPE_CHECKING:
    import pandas as pd

    from analyses.types import SubsystemCERResult
    from schema.mission_model import MissionModel


def run_trade_cost_step(
    mission: MissionModel,
    status: StepStatus,
    solution_space: pd.DataFrame | None = None,
) -> None:
    """Step 12 — trade-study cost computation; writes cost.* into trade_study.json.

    `solution_space` is the published frame, passed rather than re-read (TD-055).
    """
    # Step 12: Trade study cost computation — writes cost.* keys to trade_study.json
    print("\n--- Step 12: Trade Study Cost ---")
    try:
        from analyses.cost.cost_v2 import (  # noqa: PLC0415
            CostInputMissing,
            compute_topdown,
        )
        from analyses.cost.schedule import (  # noqa: PLC0415
            compute_cost_floor,
            confidence_bounds,
            gate_commit_profile,
        )
        from analyses.cost.schedule import (
            compute_programme_configs as _compute_programme_configs_12,
        )
        from analyses.cost.sscm import (  # noqa: PLC0415
            compute_learning_curve,
        )
        from analyses.cost.sscm import (
            compute_sscm_by_subsystem as _compute_sscm_12,
        )

        _mission_dict = {
            "programme": mission.programme.model_dump() if mission.programme else {},
            "cost_rates_GBP": mission.cost_rates_GBP.model_dump() if mission.cost_rates_GBP else {},
        }
        try:
            _topdown = compute_topdown(_mission_dict)
        except CostInputMissing:
            # Fallback with defaults when programme scalars absent
            from analyses.types import TopDownResult  # noqa: PLC0415
            _topdown = TopDownResult(
                team_burn_GBP=0.0, hardware_GBP=0.0, launch_cost_GBP=0.0,
                test_overhead_GBP=0.0, programme_margin_GBP=0.0,
                p50_GBP=0.0, p10_GBP=0.0, p90_GBP=0.0, staffing_detail=None,
            )

        _schedule_costs = None
        _gate_commits = None
        _p10, _p90 = _topdown.p10_GBP, _topdown.p90_GBP

        if mission.cost_model:
            try:
                from analyses.cost.schedule import compute_schedule_costs as _csc  # noqa: PLC0415
                _schedule_costs = _csc(mission.cost_model)
                _gate_commits = gate_commit_profile(
                    _schedule_costs.loaded_schedule,
                    _schedule_costs.per_track_cost,
                )
                _p10, _p90 = confidence_bounds(
                    _schedule_costs.loaded_schedule, _topdown.p50_GBP
                )
            except Exception as _exc_sc:  # noqa: BLE001
                print(f"[trade_cost] schedule_costs error: {_exc_sc}")

        _programme_direct_GBP = 0.0
        if mission.cost_model:
            _programme_direct_GBP = sum(
                float(item.amount_GBP)
                for item in mission.cost_model.programme_direct_costs
            )

        _nre_result = None
        if mission.reuse_assumptions and _schedule_costs:
            _ra = mission.reuse_assumptions
            _unit_n = compute_learning_curve(
                _topdown.p50_GBP, _ra.return_cycles, _ra.learning_curve
            )
            _amort_nre = _schedule_costs.nre_total_GBP / _ra.return_cycles
            _nre_result = {
                "nre_GBP": _schedule_costs.nre_total_GBP,
                "recurring_per_unit_GBP": _schedule_costs.recurring_total_GBP,
                "unit_n_cost_GBP": _unit_n,
                "amortised_nre_per_mission_GBP": _amort_nre,
                "per_mission_cost_GBP": _schedule_costs.recurring_total_GBP + _amort_nre,
                "return_cycles": _ra.return_cycles,
            }

        _cost_milestone_overlay = (
            _schedule_costs.total_schedule_cost_GBP + _programme_direct_GBP
        ) if _schedule_costs else None

        _programme_configs_result = None
        if mission.programme_configurations and mission.cost_model and mission.maut_weights:
            try:
                import pandas as _pd2  # noqa: PLC0415
                _df2 = solution_space
                if _df2 is not None and not _df2.empty:
                    _nom2 = _df2[_df2.get("is_nominal", _pd2.Series([False] * len(_df2))) == True]  # noqa: E712
                    _nom2_row = cast(
                        dict[str, Any],
                        _nom2.iloc[0].to_dict() if len(_nom2) > 0 else _df2.iloc[0].to_dict(),
                    )
                    _cr2 = mission.cost_rates_GBP
                    _sscm2: list[SubsystemCERResult] = []
                    if _cr2 and _cr2.subsystem_manifest:
                        _sscm2 = _compute_sscm_12(
                            row=_nom2_row,
                            subsystem_manifest=_cr2.subsystem_manifest,
                            cost_rates=_cr2.model_dump(),
                        )
                    _programme_configs_result = _compute_programme_configs_12(
                        cost_model=mission.cost_model,
                        programme_configurations=mission.programme_configurations,
                        baseline_sscm_results=_sscm2,
                        baseline_physics=_nom2_row,
                        maut_weights=mission.maut_weights,
                    )
            except Exception as _exc_pc:  # noqa: BLE001
                print(f"[trade_cost] programme_configs error: {_exc_pc}")

        _cost_floor = None
        if _programme_configs_result:
            _cost_floor = compute_cost_floor(_programme_configs_result)

        _cost_block: dict[str, Any] = {
            "topdown": dataclasses.asdict(_topdown),
            "milestone_costs": dataclasses.asdict(_schedule_costs) if _schedule_costs else None,
            "bottomup": None,
            "programme_direct": _programme_direct_GBP,
            "gate_commits": [dataclasses.asdict(g) for g in _gate_commits] if _gate_commits else None,
            "p10": _p10,
            "p50": _topdown.p50_GBP,
            "p90": _p90,
            "reconciliation": None,
            "nre_split": _nre_result,
            "programme_configs": [dataclasses.asdict(c) for c in _programme_configs_result] if _programme_configs_result else None,
            "cost_floor": _cost_floor,
            "cost_milestone_overlay_GBP": _cost_milestone_overlay,
        }

        # Remove non-serialisable loaded_schedule from milestone_costs before JSON write
        if _cost_block["milestone_costs"]:
            _cost_block["milestone_costs"].pop("loaded_schedule", None)

        ts_path_12 = Path("outputs/trade_study.json")
        try:
            ts_12: dict[str, Any] = json.loads(ts_path_12.read_text()) if ts_path_12.exists() else {}
        except json.JSONDecodeError:
            ts_12 = {}
        ts_12["cost"] = _cost_block
        ts_path_12.write_text(json.dumps(ts_12, indent=2))

        status.report("trade_cost", "pass")
        _n_configs = len(_programme_configs_result) if _programme_configs_result else 0
        print(f"[trade_cost] p50=£{_topdown.p50_GBP:,.0f}  {_n_configs} programme configs")
    except Exception as _exc_trade:  # noqa: BLE001
        print(f"Trade study cost error: {_exc_trade}")
        status.report("trade_cost", "error")
