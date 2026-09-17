"""Orphaned projection code, retained pending a disposition decision.

_build_comms_payload_ops_rows has NO callers. The wiring around it is real but
incomplete: process/platform/modules/domain_modules.py emits a
'system.comms_payload_ops' evidence record, and ui/src/views/MissionPage.tsx
optimistically reads a 'comms_payload_ops' field it labels 'Legacy phase-linked
payload/comms evidence' — but api/models.py declares no such field and no
projection publishes it, so the UI's reader is always undefined.

A domain module is therefore computing evidence nothing surfaces. Arc B1 does not
fix that: publishing the field would change the frozen v2 API surface, which is
outside a no-behaviour-change decomposition. Kept rather than deleted (the record
and the UI reader suggest intended wiring) and kept out of the board modules
(filing it under a board would imply it is live)."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

from typing import Any

from process.platform.api._entry import (
    _uq_margin_factor,
)
from process.platform.api._support import (
    _to_float,
)
from process.platform.api.models import (
    CommsPayloadOpsRow,
)
from schema.analysis_contracts import AnalysisResultRecord


def _build_comms_payload_ops_rows(
    mission_entry: dict[str, Any],
    comms_margin: AnalysisResultRecord | None,
    comms_payload_ops_result: AnalysisResultRecord | None,
    visibility: AnalysisResultRecord | None,
    trade_study: dict[str, Any],
    uq_mode: str,
) -> list[CommsPayloadOpsRow]:
    # This legacy matrix is only rendered when the legacy module is present.
    # Active data-budget authority is `system.science_return`.
    if comms_payload_ops_result is None:
        return []

    ops = mission_entry.get("operational_states")
    if not isinstance(ops, list):
        return []

    comms_stack = mission_entry.get("comms_stack")
    comms_stack = comms_stack if isinstance(comms_stack, dict) else {}
    primary_link = str(comms_stack.get("primary_link") or "host link")
    backup_link = str(comms_stack.get("backup_link") or "n/a")
    data_rate_kbps = _to_float((comms_margin.values if comms_margin else {}).get("data_rate_kbps"))
    link_margin_db = _to_float((comms_margin.values if comms_margin else {}).get("margin_dB"))
    contact_windows = _to_float((visibility.values if visibility else {}).get("stations_with_contact"))

    hosted_trade = ((trade_study.get("comms_trade") or {}).get("Hosted_IOD") or {})
    if isinstance(hosted_trade, dict):
        data_rate_kbps = _to_float(hosted_trade.get("science_data_rate_kbps")) or data_rate_kbps
        link_margin_db = (
            _to_float(hosted_trade.get("worst_case_downlink_margin_dB")) or link_margin_db
        )
    uq_factor = _uq_margin_factor(uq_mode)
    if data_rate_kbps is not None:
        data_rate_kbps = data_rate_kbps / uq_factor
    if link_margin_db is not None:
        link_margin_db = link_margin_db - (uq_factor - 1.0) * 8.0

    rows: list[CommsPayloadOpsRow] = []
    for item in ops[:8]:
        if not isinstance(item, dict):
            continue
        phase = str(item.get("name") or "phase")
        actions = str(item.get("actions") or "")
        criticality = str(item.get("criticality") or "nominal")
        payload_mode = _payload_mode_from_state_name(phase)
        thermal_state = (
            "science-quality envelope controlled"
            if criticality == "nominal"
            else "survival / fault envelope"
        )
        rows.append(
            CommsPayloadOpsRow(
                phase=phase,
                payload_mode=payload_mode,
                thermal_state=thermal_state,
                link_path=f"{primary_link} (backup: {backup_link})",
                data_rate_kbps=data_rate_kbps,
                contact_windows_per_day=contact_windows,
                link_margin_db=link_margin_db,
                owner="host ops + payload controller",
                constraint=(
                    f"{actions[:120] + ('...' if len(actions) > 120 else '')}"
                    " "
                    f"[UQ={uq_mode}]"
                ).strip(),
            )
        )
    return rows


def _payload_mode_from_state_name(state_name: str) -> str:
    normalized = state_name.lower()
    if "safe" in normalized or "fault" in normalized:
        return "safe / degraded"
    if "bio" in normalized or "exchange" in normalized:
        return "payload active"
    if "impact" in normalized or "survival" in normalized:
        return "post-entry survival"
    if "prime" in normalized or "precheck" in normalized:
        return "prep + validation"
    return "housekeeping"
