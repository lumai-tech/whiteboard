from __future__ import annotations

from typing import Any, Optional

from analyses.arch_evidence import ArchitectureEvidenceSet, EvidenceQuality
from analyses.base import (
    InsuranceResult,
    LaunchIntegrationResult,
    OperationsResult,
    RegulatoryResult,
)
from analyses.operations import OperationsAnalysis as _OperationsAnalysis
from analyses.regulatory import RegulatoryAnalysis as _RegulatoryAnalysis


# ── Shared helper — maps EvidenceQuality to Optional[int] per Phase 20 D-3 ──
# CONFIRMED  →  0   (not required / 0 weeks — Driver Closure: CLOSED)
# PRELIMINARY → -2  (known but unconfirmed — Driver Closure: OPEN)
# ASSUMED    → -3   (engineering judgement — Driver Closure: OPEN)
# NOT_ASSESSED → None (genuinely unresolved — Driver Closure: NOT_COMPUTED)
#
# Phase 20 change: NOT_ASSESSED returns None (not -1). -2 and -3 are valid
# populated values from arch_evidence and do NOT trigger _is_stub_result.
_QUALITY_TO_SENTINEL: dict[EvidenceQuality, int | None] = {
    EvidenceQuality.CONFIRMED:     0,
    EvidenceQuality.PRELIMINARY:  -2,
    EvidenceQuality.ASSUMED:      -3,
    EvidenceQuality.NOT_ASSESSED: None,  # Phase 20: None replaces -1
}


def _quality_to_weeks(
    arch_evidence: Optional[ArchitectureEvidenceSet],
    driver: str,
    sentinel: int | None = None,
) -> int | None:
    """Map an arch_evidence driver's EvidenceQuality to an Optional[int].

    Returns ``sentinel`` (None by default) if no evidence is provided or the
    driver is not in the evidence set. Otherwise returns the value from
    ``_QUALITY_TO_SENTINEL``. See Phase 20 CONTEXT.md D-3, D-7.

    Phase 20 change: sentinel default changed from -1 to None.
    NOT_ASSESSED returns None (not -1); _is_stub_result checks `is None`.
    """
    if arch_evidence is None:
        return sentinel
    rec = arch_evidence.get(driver)
    if rec is None:
        return sentinel
    return _QUALITY_TO_SENTINEL.get(rec.evidence_quality, sentinel)


def _weeks_to_required(weeks: int | None) -> bool:
    """Derive a *_required bool from an Optional[int] sentinel value.

    None (NOT_ASSESSED / driver not in evidence set) → False (keep stub default).
     0   (CONFIRMED — not required / no licence needed) → False.
    -2   (PRELIMINARY) or -3 (ASSUMED) → True (engagement open, licence needed).
    """
    return weeks not in (None, 0)


class RegulatoryAnalysisStub:
    """Backward-compat stub wrapper. Delegates to RegulatoryAnalysis (Phase 20).

    When arch_evidence is provided: uses _quality_to_weeks (Phase 18/19b path).
    When arch_evidence is None: delegates to real RegulatoryAnalysis catalogue lookup.
    Keeps old evaluate() signature until Plan 09 replaces it with _build_phase20_analyses().
    """

    _delegate = _RegulatoryAnalysis()

    def evaluate(
        self,
        architecture: Any = None,
        vehicle: Any = None,
        mission: Any = None,
        registry: Any = None,
        arch_evidence: Optional[ArchitectureEvidenceSet] = None,
    ) -> RegulatoryResult:
        if arch_evidence is not None:
            op_weeks = _quality_to_weeks(arch_evidence, "operator_licence")
            ofcom_weeks = _quality_to_weeks(arch_evidence, "ofcom_filing")
            caa_weeks = _quality_to_weeks(arch_evidence, "caa_reentry_approval")
            crit_weeks = _quality_to_weeks(arch_evidence, "regulatory_critical_path")
            return RegulatoryResult(
                operator_licence_required=_weeks_to_required(op_weeks),
                operator_licence_lead_weeks=op_weeks,
                ofcom_filing_required=_weeks_to_required(ofcom_weeks),
                ofcom_lead_weeks=ofcom_weeks,
                caa_reentry_approval_required=_weeks_to_required(caa_weeks),
                caa_lead_weeks=caa_weeks,
                regulatory_critical_path_weeks=crit_weeks,
            )
        if architecture is None:
            return RegulatoryResult()
        try:
            return self._delegate.evaluate(str(architecture))
        except KeyError:
            return RegulatoryResult()


class InsuranceAnalysisStub:
    """Phase 18/20 stub. Reads from arch_evidence when provided (TRADES-01).

    Phase 20: insurance_premium_estimate_gbp stays None (out of scope per REQUIREMENTS.md).
    """

    def evaluate(
        self,
        mission: Any = None,
        landing_ellipse: Any = None,
        registry: Any = None,
        arch_evidence: Optional[ArchitectureEvidenceSet] = None,
    ) -> InsuranceResult:
        tpl_w = _quality_to_weeks(arch_evidence, "third_party_liability")
        return InsuranceResult(
            third_party_liability_required=_weeks_to_required(tpl_w),
            # insurance_premium_estimate_gbp stays None (float|None; Phase 20 out of scope)
            # expected_casualties_Ec stays None (float|None; Phase 20 computes Ec in real class)
        )


class OperationsAnalysisStub:
    """Backward-compat stub wrapper. Delegates to OperationsAnalysis (Phase 20).

    When arch_evidence is provided: uses _quality_to_weeks (Phase 18/19b path).
    When arch_evidence is None: delegates to real OperationsAnalysis catalogue lookup.
    Keeps old evaluate() signature until Plan 09 replaces it with _build_phase20_analyses().
    """

    _delegate = _OperationsAnalysis()

    def evaluate(
        self,
        architecture: Any = None,
        mission: Any = None,
        registry: Any = None,
        arch_evidence: Optional[ArchitectureEvidenceSet] = None,
    ) -> OperationsResult:
        if arch_evidence is not None:
            fte_w = _quality_to_weeks(arch_evidence, "ops_fte")
            return OperationsResult(recovery_lead_time_days=fte_w)
        if architecture is None:
            return OperationsResult()
        try:
            return self._delegate.evaluate(str(architecture))
        except KeyError:
            return OperationsResult()


class LaunchIntegrationAnalysisStub:
    """Phase 18/20 stub. Reads from arch_evidence when provided (TRADES-01).

    Phase 20: schedule_critical_path_weeks returns None for NOT_ASSESSED.
    """

    def evaluate(
        self,
        vehicle: Any = None,
        design_point: Any = None,
        registry: Any = None,
        arch_evidence: Optional[ArchitectureEvidenceSet] = None,
    ) -> LaunchIntegrationResult:
        cost_w = _quality_to_weeks(arch_evidence, "programme_cost")
        return LaunchIntegrationResult(
            schedule_critical_path_weeks=cost_w,
            # nre_cost_gbp stays None (Phase 20 computes real cost)
        )
