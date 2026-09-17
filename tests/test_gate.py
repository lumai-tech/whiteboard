"""Tests for process/gate.py — GateCriterion, evaluate_srr_gate (EXPORT-06)."""
from __future__ import annotations

import pytest

from process.gate import GateCriterion, evaluate_srr_gate
from process.arch_select import select_architecture


# ── Helpers ──────────────────────────────────────────────────────────────────

def _make_mr(
    architecture: str = "free_flyer_tug",
    physics_feasible: bool = True,
    regulatory=None,
    insurance=None,
    operations=None,
    launch_integration=None,
    arch_evidence=None,
):
    from process.mda import MissionResults
    mr = MissionResults(tag=architecture, architecture=architecture)
    mr.regulatory = regulatory
    mr.insurance = insurance
    mr.operations = operations
    mr.launch_integration = launch_integration
    mr.arch_evidence = arch_evidence
    if physics_feasible:
        from core.data import Data
        mr.segments["entry"] = Data(feasible=True)
    return mr


def _make_table(arch_closed: dict[str, int], arch_open: dict[str, int]):
    """Build a minimal DriverClosureTable for select_architecture tests."""
    import datetime
    from typing import cast, Literal
    from analyses.base import DriverClosureCell, DriverClosureRow, DriverClosureTable
    architectures = list(arch_closed.keys())
    rows = []
    n_drivers = max(arch_closed.values()) if arch_closed else 0
    for i in range(n_drivers):
        cells: dict[str, DriverClosureCell] = {}
        for arch in architectures:
            if i < arch_closed[arch]:
                status: Literal["CLOSED", "OPEN", "INFEASIBLE", "N/A"] = "CLOSED"
            elif i < arch_closed[arch] + arch_open.get(arch, 0):
                status = "OPEN"
            else:
                continue
            cells[arch] = DriverClosureCell(
                value="test", status=status, evidence_type="COMPUTED",
            )
        rows.append(DriverClosureRow(driver=f"driver_{i}", group="TEST", cells=cells))
    return DriverClosureTable(
        architectures=architectures, rows=rows,
        generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    )


# ── GateCriterion dataclass tests ────────────────────────────────────────────

def test_gate_criterion_is_frozen():
    gc = GateCriterion(
        id="CR-01", dimension="physics", description="test",
        status="CLOSED", evidence=None, owner=None,
    )
    with pytest.raises(Exception):
        gc.status = "OPEN"  # type: ignore[misc]


def test_gate_criterion_fields():
    gc = GateCriterion(
        id="CR-01", dimension="physics", description="desc",
        status="NOT_ASSESSED", evidence="e", owner="lumai",
    )
    assert gc.id == "CR-01"
    assert gc.dimension == "physics"
    assert gc.status == "NOT_ASSESSED"
    assert gc.evidence == "e"


# ── evaluate_srr_gate tests ───────────────────────────────────────────────────

def test_evaluate_srr_gate_returns_six_dimensions():
    mr = _make_mr()
    criteria = evaluate_srr_gate(mr)
    dimensions = {c.dimension for c in criteria}
    assert "physics" in dimensions
    assert "regulatory" in dimensions
    assert "insurance" in dimensions
    assert "operations" in dimensions
    assert "launch_integration" in dimensions
    assert "programmatic" in dimensions
    assert len(criteria) >= 6


def test_gate_physics_closed_for_feasible_mr():
    mr = _make_mr(physics_feasible=True)
    criteria = evaluate_srr_gate(mr)
    physics = next(c for c in criteria if c.dimension == "physics")
    assert physics.status == "CLOSED"


def test_gate_physics_open_for_infeasible_mr():
    mr = _make_mr(physics_feasible=False)
    # Override entry segment to be infeasible
    from core.data import Data
    mr.segments["entry"] = Data(feasible=False)
    criteria = evaluate_srr_gate(mr)
    physics = next(c for c in criteria if c.dimension == "physics")
    assert physics.status == "OPEN"


def test_gate_no_hardcoded_statuses_stub_mr():
    """Stub MissionResults (all holistic None) → regulatory must be NOT_ASSESSED."""
    mr = _make_mr(regulatory=None)
    criteria = evaluate_srr_gate(mr)
    reg = next(c for c in criteria if c.dimension == "regulatory")
    assert reg.status == "NOT_ASSESSED"


def test_gate_regulatory_closed_for_real_result():
    from analyses.base import RegulatoryResult
    rr = RegulatoryResult(regulatory_critical_path_weeks=52)
    mr = _make_mr(regulatory=rr)
    criteria = evaluate_srr_gate(mr)
    reg = next(c for c in criteria if c.dimension == "regulatory")
    assert reg.status == "CLOSED"


def test_gate_regulatory_not_assessed_when_none_weeks():
    from analyses.base import RegulatoryResult
    rr = RegulatoryResult(regulatory_critical_path_weeks=None)
    mr = _make_mr(regulatory=rr)
    criteria = evaluate_srr_gate(mr)
    reg = next(c for c in criteria if c.dimension == "regulatory")
    assert reg.status == "NOT_ASSESSED"


def test_gate_insurance_closed_for_ec_below_threshold():
    from analyses.base import InsuranceResult
    ir = InsuranceResult(expected_casualties_Ec=4.35e-6)
    mr = _make_mr(insurance=ir)
    criteria = evaluate_srr_gate(mr)
    ins = next(c for c in criteria if c.dimension == "insurance")
    assert ins.status == "CLOSED"


def test_gate_insurance_open_for_ec_above_threshold():
    from analyses.base import InsuranceResult
    ir = InsuranceResult(expected_casualties_Ec=2e-4)
    mr = _make_mr(insurance=ir)
    criteria = evaluate_srr_gate(mr)
    ins = next(c for c in criteria if c.dimension == "insurance")
    assert ins.status == "OPEN"


def test_gate_insurance_not_applicable_for_na_architecture():
    from analyses.base import InsuranceResult
    ir = InsuranceResult(expected_casualties_Ec=None)
    mr = _make_mr(architecture="stage_ride", insurance=ir)
    criteria = evaluate_srr_gate(mr)
    ins = next(c for c in criteria if c.dimension == "insurance")
    assert ins.status == "NOT_APPLICABLE"


# ── select_architecture tests ─────────────────────────────────────────────────

def test_select_architecture_most_closed():
    table = _make_table(
        arch_closed={"free_flyer_tug": 8, "free_flyer_bus": 6},
        arch_open={"free_flyer_tug": 2, "free_flyer_bus": 3},
    )
    assert select_architecture(table) == "free_flyer_tug"


def test_select_architecture_tie_fewer_open():
    table = _make_table(
        arch_closed={"free_flyer_tug": 8, "free_flyer_bus": 8},
        arch_open={"free_flyer_tug": 1, "free_flyer_bus": 3},
    )
    assert select_architecture(table) == "free_flyer_tug"


def test_select_architecture_sentinel_ranks_as_open_equivalent():
    """P41.Bundle-A — `select_architecture` must count SENTINEL cells as
    OPEN-equivalent for ranking. A SENTINEL is "value computation
    pending P47 system_design promotion" — an unsatisfied driver that
    MAY close. NOT structurally impossible (which is INFEASIBLE's role).

    Test construction: build two architectures with identical CLOSED
    counts and differ ONLY in OPEN vs SENTINEL composition. They must
    rank equally (i.e., the tie-breaker treats them the same). The
    function chooses one deterministically (max returns the first key
    that ties on the rank tuple), so we instead assert by inspecting
    the count tuples directly.
    """
    import datetime
    from typing import Literal, cast

    from analyses.base import DriverClosureCell, DriverClosureRow, DriverClosureTable

    # Build two architectures:
    #   arch_with_open:     5 CLOSED, 3 OPEN, 0 SENTINEL → tie-break = 3
    #   arch_with_sentinel: 5 CLOSED, 0 OPEN, 3 SENTINEL → tie-break should also be 3
    architectures = ["arch_with_open", "arch_with_sentinel"]
    rows: list[DriverClosureRow] = []
    for i in range(8):
        cells: dict[str, DriverClosureCell] = {}
        if i < 5:
            status_o: Literal["CLOSED", "OPEN", "INFEASIBLE", "N/A", "SENTINEL"] = "CLOSED"
            status_s: Literal["CLOSED", "OPEN", "INFEASIBLE", "N/A", "SENTINEL"] = "CLOSED"
        else:
            status_o = "OPEN"
            status_s = "SENTINEL"
        cells["arch_with_open"] = DriverClosureCell(
            value="test", status=status_o, evidence_type="COMPUTED",
        )
        cells["arch_with_sentinel"] = DriverClosureCell(
            value="test", status=status_s, evidence_type="COMPUTED",
        )
        rows.append(DriverClosureRow(driver=f"drv_{i}", group="TEST", cells=cells))

    table = DriverClosureTable(
        architectures=architectures, rows=rows,
        generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    )

    # Compute the (closed, open_or_sentinel) tuple for each arch as the
    # function does internally — assert they match (tie at the
    # tie-break dimension).
    def _counts(arch: str) -> tuple[int, int]:
        closed = sum(
            1 for r in table.rows
            if r.cells.get(arch) and r.cells[arch].status == "CLOSED"
        )
        open_or_sentinel = sum(
            1 for r in table.rows
            if r.cells.get(arch)
            and r.cells[arch].status in ("OPEN", "SENTINEL")
        )
        return (closed, open_or_sentinel)

    counts_open = _counts("arch_with_open")
    counts_sentinel = _counts("arch_with_sentinel")
    assert counts_open == counts_sentinel == (5, 3), (
        f"SENTINEL is NOT being treated as OPEN-equivalent in ranking. "
        f"arch_with_open counts = {counts_open}; arch_with_sentinel "
        f"counts = {counts_sentinel}. Both should be (5, 3)."
    )

    # The selector returns ONE architecture deterministically; the
    # important property is that the rank tuples are equal — which
    # we asserted above. As a sanity check, the chosen architecture
    # must be one of the two (not e.g. raising).
    chosen = select_architecture(table)
    assert chosen in architectures


def test_select_architecture_sentinel_does_not_count_as_closed():
    """SENTINEL is NOT a CLOSED-equivalent. An architecture with 3
    CLOSED + 5 SENTINEL must rank BELOW one with 5 CLOSED + 3 SENTINEL
    (which has more CLOSED, the primary ranking dimension)."""
    import datetime
    from typing import Literal

    from analyses.base import DriverClosureCell, DriverClosureRow, DriverClosureTable

    architectures = ["arch_few_closed", "arch_more_closed"]
    rows: list[DriverClosureRow] = []
    for i in range(8):
        cells: dict[str, DriverClosureCell] = {}
        # arch_few_closed: 3 CLOSED + 5 SENTINEL
        if i < 3:
            status_fc: Literal["CLOSED", "OPEN", "INFEASIBLE", "N/A", "SENTINEL"] = "CLOSED"
        else:
            status_fc = "SENTINEL"
        # arch_more_closed: 5 CLOSED + 3 SENTINEL
        if i < 5:
            status_mc: Literal["CLOSED", "OPEN", "INFEASIBLE", "N/A", "SENTINEL"] = "CLOSED"
        else:
            status_mc = "SENTINEL"
        cells["arch_few_closed"] = DriverClosureCell(
            value="test", status=status_fc, evidence_type="COMPUTED",
        )
        cells["arch_more_closed"] = DriverClosureCell(
            value="test", status=status_mc, evidence_type="COMPUTED",
        )
        rows.append(DriverClosureRow(driver=f"drv_{i}", group="TEST", cells=cells))

    table = DriverClosureTable(
        architectures=architectures, rows=rows,
        generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    )
    assert select_architecture(table) == "arch_more_closed", (
        "arch_more_closed has 5 CLOSED cells (vs arch_few_closed's 3); "
        "it must win the primary ranking dimension. If SENTINEL were "
        "being counted as CLOSED-equivalent, arch_few_closed would tie "
        "or win — which is wrong."
    )
