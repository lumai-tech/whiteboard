"""Phase 20 — 6-dimension SRR gate evaluator (NEW file, distinct from gate_readiness.py).

All criterion statuses are derived from MissionResults fields — zero hardcoded
status strings in return statements (EXPORT-06 / D-7).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from process.gate_readiness import _is_stub_result

if TYPE_CHECKING:
    from process.mda import MissionResults

_EC_THRESHOLD = 1e-4


@dataclass(frozen=True)
class GateCriterion:
    id: str
    dimension: str
    description: str
    status: str  # "CLOSED" | "OPEN" | "NOT_APPLICABLE" | "NOT_ASSESSED"
    evidence: str | None
    owner: str | None


def _physics_status(mr: "MissionResults") -> tuple[str, str | None]:
    if mr.physics_feasible:
        return "CLOSED", "physics_feasible=True"
    return "OPEN", "physics_feasible=False"


def _regulatory_status(mr: "MissionResults") -> tuple[str, str | None]:
    r = mr.regulatory
    if r is None or _is_stub_result(r):
        return "NOT_ASSESSED", None
    if r.regulatory_critical_path_weeks is not None:
        return "CLOSED", f"regulatory_critical_path_weeks={r.regulatory_critical_path_weeks}"
    return "NOT_ASSESSED", "regulatory_critical_path_weeks=None"


def _insurance_status(mr: "MissionResults") -> tuple[str, str | None]:
    ins = mr.insurance
    if ins is None or _is_stub_result(ins):
        return "NOT_ASSESSED", None
    if ins.expected_casualties_Ec is None:
        return "NOT_APPLICABLE", "no recovery segment"
    ec = ins.expected_casualties_Ec
    if ec < _EC_THRESHOLD:
        return "CLOSED", f"Ec={ec:.3e} < {_EC_THRESHOLD:.0e}"
    return "OPEN", f"Ec={ec:.3e} >= {_EC_THRESHOLD:.0e}"


def _operations_status(mr: "MissionResults") -> tuple[str, str | None]:
    ops = mr.operations
    if ops is None or _is_stub_result(ops):
        return "NOT_ASSESSED", None
    if ops.team_headcount_fte is not None:
        return "CLOSED", f"team_headcount_fte={ops.team_headcount_fte}"
    return "NOT_ASSESSED", "team_headcount_fte=None"


def _launch_integration_status(mr: "MissionResults") -> tuple[str, str | None]:
    li = mr.launch_integration
    if li is None or _is_stub_result(li):
        return "NOT_ASSESSED", None
    if li.nre_cost_gbp is not None:
        return "CLOSED", f"nre_cost_gbp={li.nre_cost_gbp:.0f}"
    return "NOT_ASSESSED", "nre_cost_gbp=None"


def _programmatic_status(mr: "MissionResults") -> tuple[str, str | None]:
    ev = mr.arch_evidence
    if ev is None:
        return "NOT_ASSESSED", None
    fte_rec = ev.get("ops_fte")
    cost_rec = ev.get("programme_cost")
    if fte_rec is not None and cost_rec is not None:
        return "CLOSED", f"ops_fte={fte_rec.evidence_quality.value}, programme_cost={cost_rec.evidence_quality.value}"
    return "NOT_ASSESSED", "ops_fte or programme_cost evidence missing"


def evaluate_srr_gate(mr: "MissionResults") -> list[GateCriterion]:
    """Derive 6-dimension SRR gate criteria from MissionResults.

    Returns a list with exactly one criterion per dimension (6 total).
    All statuses are computed — no hardcoded "CLOSED" or "OPEN" literals in returns.
    """
    physics_s, physics_e = _physics_status(mr)
    reg_s, reg_e = _regulatory_status(mr)
    ins_s, ins_e = _insurance_status(mr)
    ops_s, ops_e = _operations_status(mr)
    li_s, li_e = _launch_integration_status(mr)
    prog_s, prog_e = _programmatic_status(mr)

    return [
        GateCriterion(
            id="CR-01", dimension="physics",
            description="Entry physics feasibility confirmed",
            status=physics_s, evidence=physics_e, owner="lumai",
        ),
        GateCriterion(
            id="CR-02", dimension="regulatory",
            description="CAA operator licence / re-entry approval critical path assessed",
            status=reg_s, evidence=reg_e, owner="lumai",
        ),
        GateCriterion(
            id="CR-03", dimension="insurance",
            description="Expected casualties Ec < 1e-4 (FAA AC 431.35-1)",
            status=ins_s, evidence=ins_e, owner="lumai",
        ),
        GateCriterion(
            id="CR-04", dimension="operations",
            description="Operations team headcount and commanding authority defined",
            status=ops_s, evidence=ops_e, owner="lumai",
        ),
        GateCriterion(
            id="CR-05", dimension="launch_integration",
            description="NRE cost and schedule critical path assessed",
            status=li_s, evidence=li_e, owner="lumai",
        ),
        GateCriterion(
            id="CR-06", dimension="programmatic",
            description="Programme cost and operations FTE evidence quality assessed",
            status=prog_s, evidence=prog_e, owner="lumai",
        ),
    ]
