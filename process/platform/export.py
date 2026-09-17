from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from schema.analysis_contracts import AnalysisStatus

from process.export import ExportPayloadV4
from process.platform.result_store import ResultStore


def assemble_platform_export(store: ResultStore) -> dict[str, Any]:
    blockers = [
        record.model_dump(mode="json")
        for record in store.records
        if record.status in {AnalysisStatus.blocked, AnalysisStatus.failed}
    ]
    warnings = [
        record.model_dump(mode="json")
        for record in store.records
        if record.status == AnalysisStatus.warning or record.warnings
    ]
    results = {
        record.id: {
            "module_id": record.module_id,
            "status": record.status.value,
            "values": record.values,
            "units": record.units,
            "dependencies": record.dependencies,
            "provenance": record.provenance,
        }
        for record in store.records
    }
    return {
        "schema_version": "1.0",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "run_metadata": store.run_metadata,
        "stack_metadata": store.stack_metadata,
        "results": results,
        "blockers": blockers,
        "warnings": warnings,
        "migration_note": (
            "First platform export generated from ResultStore only; "
            "not yet a replacement for outputs/whiteboard_export.json."
        ),
    }


def write_platform_export(store: ResultStore, path: Path | str) -> dict[str, Any]:
    payload = assemble_platform_export(store)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return payload


def _record(store: ResultStore, result_id: str) -> dict[str, Any] | None:
    rec = store.get(result_id)
    return rec.model_dump(mode="json") if rec else None


def _record_status(store: ResultStore, result_id: str) -> AnalysisStatus | None:
    rec = store.get(result_id)
    return rec.status if rec else None


def _status_to_gate(status: AnalysisStatus | None) -> str:
    if status is None:
        return "NOT_ASSESSED"
    if status is AnalysisStatus.valid:
        return "CLOSED"
    if status in {AnalysisStatus.warning, AnalysisStatus.failed, AnalysisStatus.blocked}:
        return "OPEN"
    if status is AnalysisStatus.not_applicable:
        return "NOT_APPLICABLE"
    return "NOT_ASSESSED"


def _trusted_picture(store: ResultStore) -> dict[str, Any]:
    selected_scenario = store.run_metadata.get("selected_scenario")
    if not isinstance(selected_scenario, dict):
        raise ValueError("platform export requires run_metadata.selected_scenario")

    mass_budget = _record(store, "system.mass_budget") or {}
    mass_values = mass_budget.get("values", {})
    nominal_total_mass_kg = None
    for key in ("entry_mass_kg", "closed_dry_mass_kg"):
        raw = mass_values.get(key)
        if raw is None:
            continue
        try:
            nominal_total_mass_kg = float(raw)
            break
        except (TypeError, ValueError):
            continue

    failed_or_blocked = any(
        rec.status in {AnalysisStatus.failed, AnalysisStatus.blocked}
        for rec in store.records
    )
    physics_feasible = not failed_or_blocked
    this_lap = _this_lap(store)
    open_cells = len(this_lap)
    # Canonical v4 trusted_picture.closed_cells reflects closure-table semantics.
    # For the adapter path, keep a conservative binary summary until closure-table
    # synthesis is available from result-store records.
    closed_cells = 1 if physics_feasible else 0

    statuses = [row.get("status") for row in _gate_readiness(store)]
    if "OPEN" in statuses:
        gate_status = "AMBER"
    elif all(status in {"CLOSED", "NOT_APPLICABLE"} for status in statuses):
        gate_status = "GREEN"
    else:
        gate_status = "NOT_ASSESSED"

    return {
        "selected_scenario": selected_scenario,
        "nominal_total_mass_kg": nominal_total_mass_kg,
        "physics_feasible": physics_feasible,
        "open_cells": open_cells,
        "closed_cells": closed_cells,
        "gate_status": gate_status,
    }


def _this_lap(store: ResultStore) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for rec in store.records:
        if rec.status not in {AnalysisStatus.failed, AnalysisStatus.blocked}:
            continue
        rows.append(
            {
                "driver": rec.id,
                "group": rec.module_id.split(".", 1)[0].upper(),
                "value": ", ".join(rec.warnings) if rec.warnings else rec.status.value,
                "evidence_type": "COMPUTED",
            }
        )
    return rows


def _blockers(store: ResultStore) -> list[dict[str, Any]]:
    blocked_records = [
        rec
        for rec in store.records
        if rec.status in {AnalysisStatus.blocked, AnalysisStatus.failed}
    ]
    return [
        {
            "id": f"BLK-{i + 1:02d}",
            "scenario": store.run_metadata.get("selected_scenario"),
            "driver": rec.id,
            "engagement_status": "REQUIRED",
            "owner": rec.module_id,
            "description": ", ".join(rec.warnings) if rec.warnings else rec.status.value,
        }
        for i, rec in enumerate(blocked_records)
    ]


def _gate_readiness(store: ResultStore) -> list[dict[str, Any]]:
    cr2_status = _record_status(store, "regulatory.operator_licensing_posture")
    cr4_status = _record_status(store, "mission.visibility_contact_windows")
    cr5_status = _record_status(store, "programme.schedule_critical_path")
    cr6_status = _record_status(store, "programme.risk_gate_readiness")

    def _assessed_or_open(status: AnalysisStatus | None) -> str:
        if status in {AnalysisStatus.blocked, AnalysisStatus.failed}:
            return "OPEN"
        return "NOT_ASSESSED"

    criteria = [
        {
            "id": "CR-01",
            "dimension": "physics",
            "description": "Mission/system physics module health",
            "status": _status_to_gate(_record_status(store, "mission.entry_trajectory")),
            "evidence": "mission.entry_trajectory",
            "owner": "platform",
        },
        {
            "id": "CR-02",
            "dimension": "regulatory",
            "description": "Operator/licensing posture",
            "status": _assessed_or_open(cr2_status),
            "evidence": "regulatory.operator_licensing_posture",
            "owner": "platform",
        },
        {
            "id": "CR-03",
            "dimension": "insurance",
            "description": "Expected casualty Ec threshold",
            "status": _status_to_gate(_record_status(store, "safety.expected_casualty_ec")),
            "evidence": "safety.expected_casualty_ec",
            "owner": "platform",
        },
        {
            "id": "CR-04",
            "dimension": "operations",
            "description": "Mission contact and operations envelope",
            "status": _assessed_or_open(cr4_status),
            "evidence": "mission.visibility_contact_windows",
            "owner": "platform",
        },
        {
            "id": "CR-05",
            "dimension": "launch_integration",
            "description": "Schedule critical path posture",
            "status": _assessed_or_open(cr5_status),
            "evidence": "programme.schedule_critical_path",
            "owner": "platform",
        },
        {
            "id": "CR-06",
            "dimension": "programmatic",
            "description": "Cost and risk gate readiness",
            "status": _assessed_or_open(cr6_status),
            "evidence": "programme.risk_gate_readiness",
            "owner": "platform",
        },
    ]
    return criteria


def _architecture_budgets(store: ResultStore) -> dict[str, dict[str, Any]]:
    concept = str(store.run_metadata.get("selected_concept", "selected_concept"))
    all_concepts = store.run_metadata.get("available_concepts", [concept]) or [concept]

    def _budget_template() -> dict[str, Any]:
        return {
            "mass_budget": {},
            "power_budget": {},
            "link_budget": {},
            "conops_segments": {},
            "cog_budget": {},
            "thermal_budget": {},
            "pointing_budget": {},
            "volume_budget": {},
            "entry_analysis": {},
        }

    budgets = {str(name): _budget_template() for name in all_concepts}

    mass_values = (_record(store, "system.mass_budget") or {}).get("values", {})
    power_values = (_record(store, "system.power_budget") or {}).get("values", {})
    link_values = (_record(store, "system.comms_link_margin") or {}).get("values", {})
    mission_values = (_record(store, "mission.deorbit_disposal") or {}).get("values", {})
    budgets[concept] = {
        "mass_budget": {
            "total_mass_kg": mass_values.get("entry_mass_kg"),
            "subsystem_mass_kg": mass_values.get("closed_dry_mass_kg"),
            "mass_margin_kg": mass_values.get("mass_margin_kg"),
            "tps_mass_kg": mass_values.get("tps_mass_kg"),
        },
        "power_budget": {
            "power_margin_fraction": power_values.get("power_margin_fraction"),
            "battery_mass_kg": power_values.get("battery_mass_kg"),
            "solar_mass_kg": power_values.get("solar_array_mass_kg"),
        },
        "link_budget": {
            "downlink_margin_dB": link_values.get("margin_dB"),
            "freq_MHz": link_values.get("frequency_MHz"),
            "data_rate_kbps": link_values.get("data_rate_kbps"),
        },
        "conops_segments": {
            "deorbit": {
                "duration_min": mission_values.get("coast_duration_min"),
            }
        },
        "cog_budget": {},
        "thermal_budget": {},
        "pointing_budget": (_record(store, "system.pointing_budget") or {}).get("values", {}),
        "volume_budget": {},
        "entry_analysis": (_record(store, "mission.entry_trajectory") or {}).get("values", {}),
    }
    return budgets


def _external_dependencies() -> list[dict[str, Any]]:
    try:
        from supply.registry import SupplyRegistry  # noqa: PLC0415
        catalogue_dir = Path("data/catalogue")
        if not catalogue_dir.exists():
            return []
        registry = SupplyRegistry(catalogue_dir)
        return [
            {
                "tag": supplier.tag,
                "entity": supplier.entity,
                "country": supplier.country,
                "status": supplier.status.value,
                "health": supplier.health,
            }
            for supplier in registry.all_suppliers().values()
        ]
    except Exception:  # noqa: BLE001
        return []


def assemble_platform_canonical_export(store: ResultStore) -> dict[str, Any]:
    """Build a v4-compatible canonical export adapter from ResultStore only."""
    snapshot_seed = json.dumps(store.payload().model_dump(mode="json"), sort_keys=True).encode("utf-8")
    payload = {
        "schema_version": "4.0",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "snapshot_hash": hashlib.sha256(snapshot_seed).hexdigest(),
        "trusted_picture": _trusted_picture(store),
        "this_lap": _this_lap(store),
        "blockers": _blockers(store),
        "gate_readiness": _gate_readiness(store),
        "external_dependencies": _external_dependencies(),
        "architecture_budgets": _architecture_budgets(store),
    }
    # Validate against the canonical v4 export contract to keep adapter output strict.
    validated = ExportPayloadV4(**payload)
    return validated.model_dump(mode="json")


def write_platform_canonical_export(store: ResultStore, path: Path | str) -> dict[str, Any]:
    payload = assemble_platform_canonical_export(store)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return payload
