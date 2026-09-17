"""Phase 19b / Plan 03 — DriverClosure + RobustnessResult + AnalysisSet.arch_evidence (TRADES-01)."""
from __future__ import annotations

import dataclasses
import math
import pytest


def test_driver_closure_cell_frozen_and_literals() -> None:
    """Test 1: DriverClosureCell is frozen; status/evidence_type are Literal-typed."""
    from analyses.base import DriverClosureCell
    cell = DriverClosureCell(value=12.5, status="CLOSED", evidence_type="COMPUTED")
    with pytest.raises(dataclasses.FrozenInstanceError):
        cell.value = 99  # type: ignore[misc]
    # Optional fields default to None
    assert cell.evidence_source is None
    assert cell.evidence_quality is None


def test_driver_closure_cell_status_literal_includes_sentinel() -> None:
    """P41.Bundle-A — exact-delta Literal expansion per §14.9.10
    refinement B. The status Literal must accept exactly the 5 values
    {"CLOSED", "OPEN", "INFEASIBLE", "N/A", "SENTINEL"} — not more,
    not fewer.

    SENTINEL was added in P41.Bundle-A for cells whose computation
    depends on the system_design domain layer (P47) or other
    not-yet-migrated analyses. Semantically distinct from INFEASIBLE
    (structurally impossible) — see analyses/base.py docstring.
    """
    import typing

    from analyses.base import DriverClosureCell

    # 1. Construct with SENTINEL — the legitimate-diff additive case.
    cell = DriverClosureCell(
        value=None, status="SENTINEL", evidence_type="COMPUTED",
    )
    assert cell.status == "SENTINEL"

    # 2. Exact-delta Literal-set assertion — the set is EXACTLY these
    #    5 values, not 4 (pre-P41) or 6+ (future drift).
    status_field_type = (
        DriverClosureCell.__dataclass_fields__["status"].type
    )
    # Type annotations are typically stored as strings under
    # `from __future__ import annotations`. Resolve via typing.get_type_hints.
    hints = typing.get_type_hints(DriverClosureCell)
    status_hint = hints["status"]
    # Literal[...] members are accessible via typing.get_args
    literal_values = set(typing.get_args(status_hint))
    expected = {"CLOSED", "OPEN", "INFEASIBLE", "N/A", "SENTINEL"}
    assert literal_values == expected, (
        f"DriverClosureCell.status Literal drift — expected exactly "
        f"{sorted(expected)}, got {sorted(literal_values)}. Per §14.9.10 "
        f"refinement B, the Literal set assertion is exact-delta: adding "
        f"a new value requires a deliberate Literal expansion + this "
        f"assertion update, not a weakening of the check."
    )


def test_driver_closure_row_shape() -> None:
    """Test 2: DriverClosureRow has fields driver, group, cells: dict[str, DriverClosureCell]."""
    from analyses.base import DriverClosureCell, DriverClosureRow
    cell = DriverClosureCell(value=None, status="N/A", evidence_type="ASSERTED")
    row = DriverClosureRow(driver="biology_minimum", group="MISSION",
                           cells={"stage_ride": cell})
    fields = [f.name for f in dataclasses.fields(row)]
    assert fields == ["driver", "group", "cells"]
    assert row.cells["stage_ride"] is cell


def test_driver_closure_table_shape() -> None:
    """Test 3: DriverClosureTable has rows, architectures, generated_at."""
    from analyses.base import DriverClosureTable
    tbl = DriverClosureTable(rows=[], architectures=["stage_ride", "hosted_cubelab_iod"],
                             generated_at="2026-05-11T15:00:00Z")
    fields = [f.name for f in dataclasses.fields(tbl)]
    assert fields == ["rows", "architectures", "generated_at"]
    assert tbl.architectures == ["stage_ride", "hosted_cubelab_iod"]


def test_robustness_point_frozen_and_fields() -> None:
    """Test 4: RobustnessPoint is frozen and has 7 named fields."""
    from analyses.base import RobustnessPoint
    p = RobustnessPoint(axis_value=14.0, threshold_met=False, margin=-14.0,
                        metric_value=14.0, threshold_value=28.0,
                        feasible=True, converged=True)
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.threshold_met = True  # type: ignore[misc]
    fields = [f.name for f in dataclasses.fields(p)]
    assert fields == ["axis_value", "threshold_met", "margin", "metric_value",
                      "threshold_value", "feasible", "converged"]


def test_robustness_result_closure_status() -> None:
    """Test 5: closure_status returns CLOSED/OPEN/INFEASIBLE/N/A per threshold_met logic."""
    from analyses.base import RobustnessPoint, RobustnessResult

    def _r(points):
        return RobustnessResult(architecture_tag="t", axis_name="x", threshold_metric="m",
                                threshold_op="gte", threshold_value=10.0, points=points)
    p_met = RobustnessPoint(axis_value=1, threshold_met=True, margin=1, metric_value=11,
                            threshold_value=10, feasible=True, converged=True)
    p_not = RobustnessPoint(axis_value=2, threshold_met=False, margin=-1, metric_value=9,
                            threshold_value=10, feasible=True, converged=True)
    assert _r([p_met, p_met]).closure_status == "CLOSED"
    assert _r([p_met, p_not]).closure_status == "OPEN"
    assert _r([p_not, p_not]).closure_status == "INFEASIBLE"
    assert _r([]).closure_status == "N/A"


def test_robustness_result_min_margin() -> None:
    """Test 6: min_margin returns min(margin) over points or NaN when empty."""
    from analyses.base import RobustnessPoint, RobustnessResult
    pts = [
        RobustnessPoint(axis_value=1, threshold_met=True, margin=5.0, metric_value=15,
                        threshold_value=10, feasible=True, converged=True),
        RobustnessPoint(axis_value=2, threshold_met=False, margin=-2.5, metric_value=7.5,
                        threshold_value=10, feasible=True, converged=True),
    ]
    r = RobustnessResult(architecture_tag="t", axis_name="x", threshold_metric="m",
                         threshold_op="gte", threshold_value=10.0, points=pts)
    assert r.min_margin == -2.5

    r_empty = RobustnessResult(architecture_tag="t", axis_name="x", threshold_metric="m",
                               threshold_op="gte", threshold_value=10.0, points=[])
    assert math.isnan(r_empty.min_margin)


def test_analysis_set_has_arch_evidence_field_with_slots() -> None:
    """Test 7: AnalysisSet retains __slots__ and now has 13 fields including arch_evidence default-factory dict."""
    from analyses.base import AnalysisSet
    assert hasattr(AnalysisSet, "__slots__"), "AnalysisSet must keep slots=True"
    fields = list(AnalysisSet.__dataclass_fields__)
    assert len(fields) == 13, f"Expected 13 fields after Plan 19b-03; got {len(fields)}: {fields}"
    assert fields[-1] == "arch_evidence", "arch_evidence must be LAST field for slots compat"
    # Instantiate with the existing 12 positional/keyword args — arch_evidence should default to {}
    aset = AnalysisSet(
        trajectory=object(), thermal=object(), mass=object(), orbital=object(),
        power=object(), comms=object(), deorbit=object(), cost=object(),
        regulatory=object(), insurance=object(), operations=object(), launch_integration=object(),
    )
    assert aset.arch_evidence == {}
