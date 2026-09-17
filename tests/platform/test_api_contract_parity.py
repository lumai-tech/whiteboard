from __future__ import annotations

import re
from pathlib import Path

from process.platform.api.compatibility import (
    _VALID_COMPATIBILITY_STATES,
    _decision_rollup,
    _display_state,
    _with_display_state,
)
from process.platform.api.models import (
    AnalysisStackSummary,
    ArchitectureCompatibilityResponse,
    ArchitectureClosureSummary,
    ArchitecturePayloadTriad,
    AccommodationBasisRow,
    ConductanceVariantRow,
    ClosureResponse,
    DomainClosureSummary,
    CompatibilityRow,
    ConopsTimelineRow,
    ExcursionBarRow,
    FreeSurfaceFluxSensitivity,
    FreeSurfaceFluxSensitivityRow,
    HeaterDutyRow,
    HeaterEvidence,
    KitVerdict,
    OpenInterfaceChallenge,
    PayloadSubverdictRow,
    PayloadSurvivalEvidenceResponse,
    PowerModeRow,
    RequirementTierRow,
    ScienceReturnEvidenceResponse,
    ScienceReturnStoragePoint,
    ScienceReturnTierReturn,
    SunPointingCaseRow,
    SunPointingStateRow,
    SunPointingWhatIf,
    ThermalCaseRow,
    ThermalCaseTransientResponse,
    ThermalClosureEvidence,
    ThermalInterfaceRow,
    ThreeTierVerdictRow,
    SystemPhysicalEvidenceResponse,
    SystemPBSRow,
    SystemTraceRow,
)
from process.platform.api.uq import _VALID_UQ_MODES


def _contracts_ts() -> str:
    root = Path(__file__).resolve().parents[2]
    return (root / "ui" / "src" / "api" / "contracts.ts").read_text()


def _interface_body(source: str, interface_name: str) -> str:
    pattern = rf"export interface {re.escape(interface_name)}\s*\{{(?P<body>.*?)\n\}}"
    match = re.search(pattern, source, flags=re.DOTALL)
    assert match is not None, f"TypeScript interface {interface_name!r} not found."
    return match.group("body")


def _interface_fields(source: str, interface_name: str) -> dict[str, str]:
    body = _interface_body(source, interface_name)
    fields: dict[str, str] = {}
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("//"):
            continue
        match = re.match(r"^([A-Za-z0-9_]+)\??:\s*([^;]+);$", line)
        assert match is not None, f"Unexpected field syntax in {interface_name}: {line!r}"
        fields[match.group(1)] = match.group(2).strip()
    return fields


def _string_union_values(type_expr: str) -> set[str]:
    return set(re.findall(r'"([^"]+)"', type_expr))


def _compat_row(*, state: str, criticality: str = "critical", has_workaround: bool = False) -> CompatibilityRow:
    return _with_display_state(
        CompatibilityRow(
            area="test",
            label="test",
            criticality=criticality,
            state=state,
            is_backed=True,
            has_workaround=has_workaround,
            payload_demand="payload",
            platform_basis="basis",
            evidence_result_id="test.result",
        )
    )


def test_architecture_compatibility_contract_field_parity_with_typescript() -> None:
    source = _contracts_ts()
    model_to_interface = {
        ArchitectureCompatibilityResponse: "ArchitectureCompatibilityResponse",
        AnalysisStackSummary: "AnalysisStackSummary",
        AccommodationBasisRow: "AccommodationBasisRow",
        CompatibilityRow: "CompatibilityRow",
        OpenInterfaceChallenge: "OpenInterfaceChallenge",
        ConopsTimelineRow: "ConopsTimelineRow",
    }

    for model, interface_name in model_to_interface.items():
        ts_fields = set(_interface_fields(source, interface_name))
        py_fields = set(model.model_fields)
        assert ts_fields == py_fields, (
            f"Field drift for {interface_name}: "
            f"missing={sorted(py_fields - ts_fields)} extra={sorted(ts_fields - py_fields)}"
        )


def test_architecture_compatibility_uq_mode_union_matches_backend() -> None:
    source = _contracts_ts()
    response_fields = _interface_fields(source, "ArchitectureCompatibilityResponse")
    stack_fields = _interface_fields(source, "AnalysisStackSummary")

    assert _string_union_values(response_fields["uq_mode"]) == _VALID_UQ_MODES
    assert _string_union_values(stack_fields["uq_mode_default"]) == _VALID_UQ_MODES


def test_architecture_compatibility_state_vocab_matches_backend() -> None:
    source = _contracts_ts()
    compatibility_fields = _interface_fields(source, "CompatibilityRow")
    timeline_fields = _interface_fields(source, "ConopsTimelineRow")

    assert _string_union_values(compatibility_fields["state"]) == _VALID_COMPATIBILITY_STATES
    assert _string_union_values(timeline_fields["state"]) == _VALID_COMPATIBILITY_STATES
    assert _string_union_values(timeline_fields["timing_basis"]) == {
        "actual",
        "estimated",
        "duration-derived",
        "ordinal-only",
        "no-data",
    }

    display_vocab = {
        _display_state("valid", has_workaround=False),
        _display_state("warning", has_workaround=False),
        _display_state("warning", has_workaround=True),
        _display_state("blocked", has_workaround=False),
        _display_state("failed", has_workaround=False),
        _display_state("not_run", has_workaround=False),
    }
    assert _string_union_values(compatibility_fields["display_state"]) == display_vocab


def test_architecture_compatibility_decision_union_matches_backend_rollup() -> None:
    source = _contracts_ts()
    response_fields = _interface_fields(source, "ArchitectureCompatibilityResponse")

    incompatible, _ = _decision_rollup([_compat_row(state="failed")])
    incomplete, _ = _decision_rollup([_compat_row(state="not_run")])
    conditional, _ = _decision_rollup([_compat_row(state="warning", has_workaround=True)])
    compatible, _ = _decision_rollup([_compat_row(state="valid")])

    backend_decisions = {compatible, conditional, incompatible, incomplete}
    assert _string_union_values(response_fields["decision"]) == backend_decisions


def test_payload_survival_contract_field_parity_with_typescript() -> None:
    source = _contracts_ts()
    model_to_interface = {
        RequirementTierRow: "RequirementTierRow",
        ExcursionBarRow: "ExcursionBarRow",
        ThermalCaseRow: "ThermalCaseRow",
        HeaterDutyRow: "HeaterDutyRow",
        HeaterEvidence: "HeaterEvidence",
        SunPointingStateRow: "SunPointingStateRow",
        SunPointingCaseRow: "SunPointingCaseRow",
        SunPointingWhatIf: "SunPointingWhatIf",
        FreeSurfaceFluxSensitivityRow: "FreeSurfaceFluxSensitivityRow",
        FreeSurfaceFluxSensitivity: "FreeSurfaceFluxSensitivity",
        PayloadSubverdictRow: "PayloadSubverdictRow",
        ThreeTierVerdictRow: "ThreeTierVerdictRow",
        ScienceReturnStoragePoint: "ScienceReturnStoragePoint",
        ScienceReturnTierReturn: "ScienceReturnTierReturn",
        ScienceReturnEvidenceResponse: "ScienceReturnEvidenceResponse",
        PayloadSurvivalEvidenceResponse: "PayloadSurvivalEvidenceResponse",
        ThermalCaseTransientResponse: "ThermalCaseTransientResponse",
        PowerModeRow: "PowerModeRow",
        KitVerdict: "KitVerdict",
    }
    for model, interface_name in model_to_interface.items():
        ts_fields = set(_interface_fields(source, interface_name))
        py_fields = set(model.model_fields)
        assert ts_fields == py_fields, (
            f"Field drift for {interface_name}: "
            f"missing={sorted(py_fields - ts_fields)} extra={sorted(ts_fields - py_fields)}"
        )


def test_closure_contract_field_parity_with_typescript() -> None:
    source = _contracts_ts()
    model_to_interface = {
        ArchitecturePayloadTriad: "ArchitecturePayloadTriad",
        ArchitectureClosureSummary: "ArchitectureClosureSummary",
        DomainClosureSummary: "DomainClosureSummary",
        ClosureResponse: "ClosureResponse",
    }
    for model, interface_name in model_to_interface.items():
        ts_fields = set(_interface_fields(source, interface_name))
        py_fields = set(model.model_fields)
        assert ts_fields == py_fields, (
            f"Field drift for {interface_name}: "
            f"missing={sorted(py_fields - ts_fields)} extra={sorted(ts_fields - py_fields)}"
        )


def test_system_physical_contract_field_parity_with_typescript() -> None:
    source = _contracts_ts()
    model_to_interface = {
        ConductanceVariantRow: "ConductanceVariantRow",
        ThermalInterfaceRow: "ThermalInterfaceRow",
        ThermalClosureEvidence: "ThermalClosureEvidence",
        SystemPBSRow: "SystemPBSRow",
        SystemTraceRow: "SystemTraceRow",
        SystemPhysicalEvidenceResponse: "SystemPhysicalEvidenceResponse",
    }
    for model, interface_name in model_to_interface.items():
        ts_fields = set(_interface_fields(source, interface_name))
        py_fields = set(model.model_fields)
        assert ts_fields == py_fields, (
            f"Field drift for {interface_name}: "
            f"missing={sorted(py_fields - ts_fields)} extra={sorted(ts_fields - py_fields)}"
        )
