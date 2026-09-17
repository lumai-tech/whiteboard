from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from analyses.arch_evidence import ArchitectureEvidenceSet, EvidenceQuality  # noqa: F401  # re-exported for downstream consumers


# ----- Frozen result dataclasses (Phase 20 — None-based sentinel scheme) -----

@dataclass(frozen=True)
class RegulatoryResult:
    """Result dataclass — None replaces -1 sentinel (Phase 20 / D-3).

    regulatory_critical_path_weeks=None means NOT_ASSESSED (genuinely unresolved).
    A real value of 0 means confirmed no licence required.
    See process/gate_readiness.py::_is_stub_result and _SENTINEL_FIELDS.
    """
    operator_licence_required: bool = False
    operator_licence_lead_weeks: int | None = None
    ofcom_filing_required: bool = False
    ofcom_lead_weeks: int | None = None
    caa_reentry_approval_required: bool = False
    caa_lead_weeks: int | None = None
    debris_mitigation_responsibility: str = "UNSET"
    biological_export_required: bool = False
    itar_ear_exposure: str = "none"
    regulatory_critical_path_weeks: int | None = None  # None = NOT_ASSESSED


@dataclass(frozen=True)
class InsuranceResult:
    """Result dataclass — Phase 20 sentinel scheme (HOLISTIC-02).

    insurance_premium_estimate_gbp=None means premium estimation is out of scope
    for Phase 20 (per REQUIREMENTS.md). expected_casualties_Ec=None means N/A
    (non-recovery architecture).
    """
    third_party_liability_required: bool = False
    expected_casualties_Ec: float | None = None  # noqa: N815  # Ec = expected casualties (FAA notation)
    required_coverage_gbp: float | None = None
    launch_policy_model: str = "UNSET"
    in_orbit_asset_value_gbp: float | None = None
    biological_payload_coverage_required: bool = False
    recovery_marine_coverage_required: bool = False
    insurance_premium_estimate_gbp: float | None = None  # None = premium estimation out of scope Phase 20


@dataclass(frozen=True)
class OperationsResult:
    """Result dataclass — Phase 20 sentinel scheme (HOLISTIC-03).

    recovery_lead_time_days=None means NOT_ASSESSED (sentinel field checked by
    _is_stub_result via _SENTINEL_FIELDS).
    """
    commanding_authority: str = "UNSET"
    ground_station_model: str = "UNSET"
    contact_windows_per_day: float | None = None
    anomaly_response_required: bool = False
    team_headcount_fte: float | None = None
    recovery_vessel_required: bool = False
    recovery_lead_time_days: int | None = None  # None = NOT_ASSESSED
    ops_cost_gbp: float | None = None


@dataclass(frozen=True)
class LaunchIntegrationResult:
    """Result dataclass — Phase 20 sentinel scheme (HOLISTIC-04).

    schedule_critical_path_weeks=None means NOT_ASSESSED (sentinel field checked by
    _is_stub_result via _SENTINEL_FIELDS). nre_cost_gbp=None means not yet computed.
    """
    interface_standard: str = "UNSET"
    structural_qual_required: bool = False
    range_safety_data_pack_required: bool = False
    biology_contamination_review_required: bool = False
    nre_cost_gbp: float | None = None  # None = not yet computed; real value set by LaunchIntegrationAnalysis
    schedule_critical_path_weeks: int | None = None  # None = NOT_ASSESSED


# ----- DriverClosure + Robustness dataclasses (Phase 19b / TRADES-01) -----

@dataclass(frozen=True)
class DriverClosureCell:
    value:            str | float | int | None
    status:           Literal["CLOSED", "OPEN", "INFEASIBLE", "N/A", "SENTINEL"]
    # P41 Bundle A: "SENTINEL" added for cells whose computation depends on
    # the system_design domain layer (P47). Semantically distinct from
    # INFEASIBLE (which means "structurally impossible for this architecture")
    # — SENTINEL means "value computation pending P47 system_design promotion".
    # select_architecture ranks SENTINEL as OPEN-equivalent (unsatisfied-
    # but-may-close), not as INFEASIBLE.
    evidence_type:    Literal["COMPUTED", "ASSERTED"]
    evidence_source:  str | None = None   # populated for ASSERTED only
    evidence_quality: str | None = None   # populated for ASSERTED only


@dataclass
class DriverClosureRow:
    driver:  str
    group:   str
    cells:   dict[str, DriverClosureCell]  # keyed by architecture tag


@dataclass
class DriverClosureTable:
    rows:          list[DriverClosureRow]
    architectures: list[str]
    generated_at:  str   # ISO-8601


@dataclass(frozen=True)
class RobustnessPoint:
    axis_value:      float
    threshold_met:   bool
    margin:          float        # value - threshold (positive = met)
    metric_value:    float
    threshold_value: float
    feasible:        bool
    converged:       bool


@dataclass
class RobustnessResult:
    architecture_tag: str
    axis_name:        str
    threshold_metric: str
    threshold_op:     str          # "gte" | "lte"
    threshold_value:  float
    points:           list[RobustnessPoint]

    @property
    def closure_status(self) -> str:
        if not self.points:
            return "N/A"
        if all(p.threshold_met for p in self.points):
            return "CLOSED"
        if any(p.threshold_met for p in self.points):
            return "OPEN"
        return "INFEASIBLE"

    @property
    def min_margin(self) -> float:
        return min(p.margin for p in self.points) if self.points else float("nan")


# ----- AnalysisSet container -----

@dataclass(slots=True)
class AnalysisSet:
    """Container for all active analyses passed to MDA.run() and to each segment.

    Phase 18: physics fields (trajectory..cost) annotated as Any because the
    real per-discipline analysis classes are introduced in Phase 23 reorganisation.
    Holistic fields (regulatory..launch_integration) are populated with stub
    instances at construction time so MDA.run() can call .evaluate() unconditionally.

    Note: slots=True requires Python 3.10+. Verified against pyproject.toml target.
    """
    trajectory: Any
    thermal: Any
    mass: Any
    orbital: Any
    power: Any
    comms: Any
    deorbit: Any
    cost: Any
    regulatory: Any          # RegulatoryAnalysisStub in Phase 18; real RegulatoryAnalysis in Phase 20
    insurance: Any           # InsuranceAnalysisStub in Phase 18; real InsuranceAnalysis in Phase 20
    operations: Any          # OperationsAnalysisStub in Phase 18; real OperationsAnalysis in Phase 20
    launch_integration: Any  # LaunchIntegrationAnalysisStub in Phase 18; real LaunchIntegrationAnalysis in Phase 20
    arch_evidence: dict[str, "ArchitectureEvidenceSet"] = field(default_factory=dict)  # Phase 19b / TRADES-01
