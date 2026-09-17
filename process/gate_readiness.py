"""Gate readiness evaluation — Phase 21 re-mapping to Option A step semantics.

4 single-criterion steps evaluated from pipeline outputs:
  - Step 1: Driver Closure Table populated (outputs/whiteboard_export.json trusted_picture)
  - Step 2: Engagement items actioned (outputs/whiteboard_export.json)
  - Step 3: Hardware baseline confirmed (supply registry procurement status)
  - Step 4: SRR gate criteria met (outputs/whiteboard_export.json gate_readiness.verdict)

Decisions enforced:
  D-03: Step verdict priority: not_computed > not_met > approaching > met.
  D-04 (REQS-04): NaN source values produce status="not_computed", never raise.

This module is pure: no Dash imports, no I/O outside outputs/ reads.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

_OUTPUTS = Path("outputs")

# Phase 20 (Plan 02 / D-3 / D-7): sentinel fields that trigger _is_stub_result.
# These int|None fields default to None in analyses/base.py result dataclasses.
# A None value means NOT_ASSESSED (genuinely unresolved, not a real computation result).
# Gate criteria must call _is_stub_result() and return "not_computed" when True.
_SENTINEL_FIELDS: frozenset[str] = frozenset({
    "regulatory_critical_path_weeks",
    "schedule_critical_path_weeks",
    "recovery_lead_time_days",
})


def _is_stub_result(result: Any) -> bool:
    """Return True if result is a holistic stub (Phase 20 None-based sentinel scheme).

    Phase 20 sentinel scheme (D-3, D-7):
      None on a _SENTINEL_FIELDS field = NOT_ASSESSED (this predicate fires)
      int value (including 0) on a _SENTINEL_FIELDS field = real computed value

    _SENTINEL_FIELDS = {"regulatory_critical_path_weeks",
                        "schedule_critical_path_weeks",
                        "recovery_lead_time_days"}

    Gate criteria functions that read holistic analysis results must call
    ``_is_stub_result(result)`` and return ``"not_computed"`` when True, before
    evaluating any threshold comparison.

    Note: 0 is a valid sentinel field value (e.g. regulatory_critical_path_weeks=0
    means confirmed no licence required). Only None triggers stub detection.
    """
    if result is None:
        return True
    import dataclasses  # noqa: PLC0415  # local import — predicate is rarely called
    if not dataclasses.is_dataclass(result):
        return False
    for f in dataclasses.fields(result):
        val = getattr(result, f.name)
        if f.name in _SENTINEL_FIELDS and val is None:
            return True
    return False

# Backwards compat with Phase 10 stub (D-03: empty criteria → not_computed)
_NOT_COMPUTED: dict[str, Any] = {"met": 0, "total": 0, "overall": "not_computed"}

# ───────── pipeline-output readers (no caching — process layer) ─────────────

def _load_json(filename: str) -> dict[str, Any] | None:
    path = _OUTPUTS / filename
    if not path.exists():
        return None
    try:
        result: dict[str, Any] = json.loads(path.read_text())
        return result
    except (json.JSONDecodeError, OSError):
        return None


def _load_parquet(filename: str) -> pd.DataFrame | None:
    path = _OUTPUTS / filename
    if not path.exists():
        return None
    try:
        return pd.read_parquet(path)
    except (OSError, ValueError):
        return None


def _safe_float(val: Any) -> float:
    """Return val as float, or float('nan') if not coercible."""
    try:
        f = float(val)
        return f
    except (TypeError, ValueError):
        return float("nan")


def _step_overall(statuses: list[str]) -> str:
    """D-03 verdict priority: not_computed > not_met > approaching > met.

    Empty list → not_computed (matches Phase 10 stub behaviour).
    """
    if not statuses:
        return "not_computed"
    if any(s == "not_computed" for s in statuses):
        return "not_computed"
    if any(s == "not_met" for s in statuses):
        return "not_met"
    if any(s == "approaching" for s in statuses):
        return "approaching"
    return "met"


# ─── Phase 21 new step semantics (Option A) ────────────────────────────

def _step1_dct_criteria(manifest_hash: str | None) -> list[dict[str, Any]]:  # noqa: ARG001
    """Step 1: Driver Closure Table populated."""
    wb = _load_json("whiteboard_export.json")
    if wb is None or not isinstance(wb.get("trusted_picture"), dict):
        return [{"text": "Driver Closure Table populated",
                 "status": "not_computed",
                 "computed_value": "—"}]
    trusted_picture = wb["trusted_picture"]
    closed_raw = trusted_picture.get("closed_cells")
    open_raw = trusted_picture.get("open_cells")
    try:
        closed = int(closed_raw)
        open_cells = int(open_raw)
    except (TypeError, ValueError):
        return [{"text": "Driver Closure Table populated",
                 "status": "not_computed",
                 "computed_value": "—"}]
    total = closed + open_cells
    if total <= 0:
        return [{"text": "Driver Closure Table populated",
                 "status": "not_computed",
                 "computed_value": "—"}]
    frac = closed / total
    if frac >= 0.50:
        status = "met"
    elif frac >= 0.25:
        status = "approaching"
    else:
        status = "not_met"
    return [{"text": "Driver Closure Table populated",
             "status": status,
             "computed_value": f"{closed}/{total} cells closed"}]


def _step2_engagement_criteria(manifest_hash: str | None) -> list[dict[str, Any]]:  # noqa: ARG001
    """Step 2: Engagement items actioned."""
    wb = _load_json("whiteboard_export.json")
    if wb is None or not isinstance(wb.get("external_dependencies"), list):
        return [{"text": "Engagement items actioned",
                 "status": "not_computed",
                 "computed_value": "—"}]
    items = wb["external_dependencies"]
    non_na = [i for i in items if i.get("engagement_status") not in (None, "N/A")]
    if not non_na:
        return [{"text": "Engagement items actioned",
                 "status": "not_computed",
                 "computed_value": "—"}]
    actioned = sum(
        1 for i in non_na
        if i.get("engagement_status") in ("COMPLETE", "IN_PROGRESS")
    )
    frac = actioned / len(non_na)
    if frac == 1.0:
        status = "met"
    elif frac >= 0.50:
        status = "approaching"
    else:
        status = "not_met"
    return [{"text": "Engagement items actioned",
             "status": status,
             "computed_value": f"{actioned}/{len(non_na)} actioned"}]


def _step3_hardware_criteria(manifest_hash: str | None) -> list[dict[str, Any]]:  # noqa: ARG001
    """Step 3: Hardware baseline confirmed."""
    try:
        from supply.registry import SupplyRegistry  # noqa: PLC0415
        registry = SupplyRegistry(catalogue_dir=Path("data/catalogue"))
        confirmed = 0
        total = 0
        for supplier in registry._suppliers.values():
            for product in supplier.products:
                total += 1
                if supplier.status.value in ("contracted", "delivered"):
                    confirmed += 1
    except Exception:  # noqa: BLE001
        return [{"text": "Hardware baseline confirmed",
                 "status": "not_computed",
                 "computed_value": "—"}]
    if total == 0:
        return [{"text": "Hardware baseline confirmed",
                 "status": "not_computed",
                 "computed_value": "—"}]
    if confirmed >= 5:
        status = "met"
    elif confirmed >= 1:
        status = "approaching"
    else:
        status = "not_met"
    return [{"text": "Hardware baseline confirmed",
             "status": status,
             "computed_value": f"{confirmed}/{total} confirmed"}]


def _step4_srr_criteria(manifest_hash: str | None) -> list[dict[str, Any]]:  # noqa: ARG001
    """Step 4: SRR gate criteria met."""
    wb = _load_json("whiteboard_export.json")
    if wb is None or not isinstance(wb.get("gate_readiness"), dict):
        return [{"text": "SRR gate criteria met",
                 "status": "not_computed",
                 "computed_value": "—"}]
    verdict = wb["gate_readiness"].get("verdict", "NOT_ASSESSED")
    verdict_to_status = {
        "READY":       "met",
        "APPROACHING": "approaching",
        "NOT_READY":   "not_met",
    }
    status = verdict_to_status.get(verdict, "not_computed")
    return [{"text": "SRR gate criteria met",
             "status": status,
             "computed_value": verdict}]


# ───────── public API ─────────────

def evaluate_step(
    mission: dict[str, Any] | None = None,
    step: int = 1,
    concept: str = "",
    manifest_hash: str | None = None,
) -> list[dict[str, Any]]:
    """Return list of criterion dicts for a single step (1..4).

    Each dict has keys: text:str, status:str, computed_value:str.
    Returns [] for steps outside [1,4] (matches Phase 10 stub default behaviour).
    """
    if step == 1:
        return _step1_dct_criteria(manifest_hash)
    if step == 2:
        return _step2_engagement_criteria(manifest_hash)
    if step == 3:
        return _step3_hardware_criteria(manifest_hash)
    if step == 4:
        return _step4_srr_criteria(manifest_hash)
    return []


def evaluate_all_steps(
    mission: dict[str, Any] | None = None,
    concept: str = "",
    manifest_hash: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Return summary dict for steps 1..4.

    Each step entry: {met: int, total: int, overall: str}
      met = count of criteria with status == "met"
      total = total criterion count for the step
      overall = D-03 verdict priority
    """
    summary: dict[str, dict[str, Any]] = {}
    for step in (1, 2, 3, 4):
        criteria = evaluate_step(mission, step, concept, manifest_hash)
        statuses = [c["status"] for c in criteria]
        met = sum(1 for s in statuses if s == "met")
        summary[str(step)] = {
            "met": met,
            "total": len(criteria),
            "overall": _step_overall(statuses),
        }
    return summary
