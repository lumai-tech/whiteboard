from __future__ import annotations

from process.platform.api.compatibility import (
    _decision_rollup,
    _display_state,
    _with_display_state,
)
from process.platform.api.models import CompatibilityRow


def _row(
    *,
    area: str,
    label: str,
    criticality: str,
    state: str,
    is_backed: bool = True,
    has_workaround: bool = False,
    evidence_result_id: str | None = "test.result",
) -> CompatibilityRow:
    return _with_display_state(
        CompatibilityRow(
            area=area,
            label=label,
            criticality=criticality,
            state=state,
            is_backed=is_backed,
            has_workaround=has_workaround,
            payload_demand="payload demand",
            platform_basis="platform basis",
            evidence_result_id=evidence_result_id,
        )
    )


def test_display_state_mapping_is_structural() -> None:
    assert _display_state("valid", has_workaround=False) == "PASS"
    assert _display_state("warning", has_workaround=True) == "WORKAROUND"
    assert _display_state("warning", has_workaround=False) == "OPEN"
    assert _display_state("blocked", has_workaround=False) == "OPEN"
    assert _display_state("failed", has_workaround=False) == "FAIL"
    assert _display_state("not_run", has_workaround=False) == "NO DATA"


def test_decision_rollup_reaches_compatible_with_only_unscored_open_icd_rows() -> None:
    rows = [
        _row(area="mass", label="Mass", criticality="critical", state="valid"),
        _row(area="thermal", label="Thermal", criticality="critical", state="valid"),
        _row(area="link", label="Link", criticality="critical", state="valid"),
        _row(
            area="data",
            label="Data ICD",
            criticality="important",
            state="warning",
            is_backed=False,
            evidence_result_id=None,
        ),
        _row(
            area="timing",
            label="Timing ICD",
            criticality="important",
            state="warning",
            is_backed=False,
            evidence_result_id="mission.visibility_contact_windows",
        ),
        _row(
            area="mechanical",
            label="Mechanical ICD",
            criticality="important",
            state="not_run",
            is_backed=False,
            evidence_result_id=None,
        ),
    ]

    decision, reasons = _decision_rollup(rows)

    assert decision == "compatible"
    assert reasons == ["All critical compatibility rows are closed with current evidence."]


def test_decision_rollup_conditional_for_critical_workaround() -> None:
    decision, reasons = _decision_rollup(
        [
            _row(area="mass", label="Mass", criticality="critical", state="valid"),
            _row(
                area="thermal",
                label="Thermal",
                criticality="critical",
                state="warning",
                has_workaround=True,
            ),
        ]
    )

    assert decision == "conditional"
    assert reasons == ["Thermal: WORKAROUND"]


def test_decision_rollup_incompatible_for_critical_failure() -> None:
    decision, reasons = _decision_rollup(
        [
            _row(area="mass", label="Mass", criticality="critical", state="failed"),
            _row(area="thermal", label="Thermal", criticality="critical", state="warning"),
        ]
    )

    assert decision == "incompatible"
    assert reasons == ["Mass: FAIL"]


def test_decision_rollup_incomplete_for_critical_missing_evidence() -> None:
    decision, reasons = _decision_rollup(
        [
            _row(area="mass", label="Mass", criticality="critical", state="valid"),
            _row(area="thermal", label="Thermal", criticality="critical", state="not_run"),
        ]
    )

    assert decision == "incomplete"
    assert reasons == ["Thermal: NO DATA"]


def test_decision_rollup_conditions_on_backed_important_missing_evidence() -> None:
    decision, reasons = _decision_rollup(
        [
            _row(area="mass", label="Mass", criticality="critical", state="valid"),
            _row(
                area="operations",
                label="Operations authority",
                criticality="important",
                state="not_run",
                is_backed=True,
                evidence_result_id="mission.operations",
            ),
        ]
    )

    assert decision == "conditional"
    assert reasons == ["Operations authority: NO DATA"]


def test_decision_rollup_does_not_scope_unbacked_important_row_with_static_evidence_id() -> None:
    decision, reasons = _decision_rollup(
        [
            _row(area="mass", label="Mass", criticality="critical", state="valid"),
            _row(
                area="timing",
                label="Timing authority",
                criticality="important",
                state="not_run",
                is_backed=False,
                evidence_result_id="mission.visibility_contact_windows",
            ),
        ]
    )

    assert decision == "compatible"
    assert reasons == ["All critical compatibility rows are closed with current evidence."]
