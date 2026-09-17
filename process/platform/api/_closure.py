"""Closure-status machinery shared across boards.

Status ranking and rollup, domain evidence combination, closure driver/blocker
detail, per-discipline budget checks, and the screening triads the architecture
closure summaries are built from. Consumed by Mission, Safety, System and the
architecture-compatibility rollup.

Grouped by position in the call graph rather than by topic. An earlier topical
mission/closure split cut across the dependency chain (screening states -> triad ->
comparison entries -> closure summaries) and produced a circular import; this
grouping was verified acyclic before the move."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from analyses.astrodynamics.orbit import orbital_period
from analyses.comms.data_budget import compute_data_budget
from process.biology.envelopes import (
    MISSION_ENVELOPE_SENTINEL,
    resolve_effective_envelope,
)
from process.platform.api._payload import (
    _closure_worst_status,
    _system_status_to_bus_verdict,
)
from process.platform.api._selection import (
    _resolve_orbit_access_context,
)
from process.platform.api._support import (
    _closure_status_rank,
    _find_mission_entry,
    _load_optional_json,
    _load_yaml,
    _normalize_status,
    _ordered_concepts,
    _resolve_concept_from_mission,
    _to_float,
    _triad_state_rank,
)
from process.platform.api.models import (
    ArchitectureClosureSummary,
    ArchitecturePayloadTriad,
    ClosureBlockerDetail,
    ClosureDriverDetail,
    DomainClosureInsight,
    GateConclusion,
    ThreeTierVerdictRow,
)
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.controlled_return import ControlledReturnDecisionEvidence
from schema.scenario_context import ScenarioRunContext

_LOGGER = logging.getLogger(__name__)


def _empty_status_counts() -> dict[str, int]:
    return {status.value: 0 for status in AnalysisStatus}


def _status_counts(records: list[AnalysisResultRecord]) -> dict[str, int]:
    counts = _empty_status_counts()
    for record in records:
        counts[record.status.value] += 1
    return counts


_GATE_DOMAIN_GROUPS: tuple[tuple[str, frozenset[str]], ...] = (
    ("mission", frozenset({"mission"})),
    ("system", frozenset({"system"})),
    ("safety_reg", frozenset({"safety", "regulatory"})),
    ("programme", frozenset({"programme"})),
)
_GATE_SOURCE_DOMAINS = frozenset(
    source_domain
    for _gate_domain, source_domains in _GATE_DOMAIN_GROUPS
    for source_domain in source_domains
)


def _gate_scoped_records(
    records: list[AnalysisResultRecord],
    *,
    active_run_id: str | None = None,
) -> list[AnalysisResultRecord]:
    scoped: list[AnalysisResultRecord] = []
    for record in records:
        if record.id.split(".", 1)[0] not in _GATE_SOURCE_DOMAINS:
            continue
        raw_context = record.provenance.get("run_context")
        if raw_context is None:
            scoped.append(record)
            continue
        try:
            run_context = ScenarioRunContext.model_validate(raw_context)
        except ValueError:
            _LOGGER.warning("gate rejected invalid run context for result %s", record.id)
            continue
        if run_context.kind == "exploratory_child":
            _LOGGER.info(
                "gate excluded exploratory child result %s from run %s",
                record.id,
                run_context.run_id,
            )
            continue
        if active_run_id is not None and run_context.run_id != active_run_id:
            _LOGGER.warning(
                "gate rejected result %s from inactive workspace run %s",
                record.id,
                run_context.run_id,
            )
            continue
        scoped.append(record)
    return scoped


def _controlled_return_gate_posture(
    controlled_return: ControlledReturnDecisionEvidence | None,
) -> tuple[AnalysisStatus | None, str | None, str | None]:
    if controlled_return is None:
        return None, None, None
    containment_reference = next(
        (
            reference
            for reference in controlled_return.evidence
            if reference.logical_output_id == "safety.landing_containment"
        ),
        None,
    )
    result_id = (
        containment_reference.record_ids[0]
        if containment_reference is not None
        else None
    )
    recovery = controlled_return.recovery
    if recovery.geometry_status == "open" or recovery.containment_status.startswith("blocked"):
        return (
            AnalysisStatus.blocked,
            result_id,
            "Recovery geometry is OPEN; controlled-return containment and landing authority are blocked.",
        )
    statuses = [status for reference in controlled_return.evidence for status in reference.statuses]
    status = (
        max(statuses, key=lambda item: _closure_status_rank(item.value))
        if statuses
        else AnalysisStatus.not_run
    )
    return status, result_id, "Descriptor-bound controlled-return evidence controls this gate posture."


def _build_gate_conclusion(
    records: list[AnalysisResultRecord],
    controlled_return: ControlledReturnDecisionEvidence | None = None,
) -> GateConclusion:
    domain_records: dict[str, list[AnalysisResultRecord]] = {
        gate_domain: [
            record
            for record in records
            if record.id.split(".", 1)[0] in source_domains
        ]
        for gate_domain, source_domains in _GATE_DOMAIN_GROUPS
    }
    domain_statuses: dict[str, AnalysisStatus] = {}
    for gate_domain, _source_domains in _GATE_DOMAIN_GROUPS:
        candidates = domain_records[gate_domain]
        domain_statuses[gate_domain] = (
            max(candidates, key=lambda record: _closure_status_rank(record.status.value)).status
            if candidates
            else AnalysisStatus.not_run
        )

    controlled_status, controlled_result_id, controlled_driver = (
        _controlled_return_gate_posture(controlled_return)
    )
    raw_safety_status = domain_statuses["safety_reg"]
    if controlled_status is not None and _closure_status_rank(
        controlled_status.value
    ) > _closure_status_rank(raw_safety_status.value):
        domain_statuses["safety_reg"] = controlled_status

    controlling_domain, controlling_status = max(
        domain_statuses.items(),
        key=lambda item: _closure_status_rank(item[1].value),
    )
    controlling_candidates = [
        record
        for record in domain_records[controlling_domain]
        if record.status == controlling_status
    ]
    controlling_record = (
        sorted(controlling_candidates, key=lambda record: record.id)[0]
        if controlling_candidates
        else None
    )
    controlled_return_controls = (
        controlling_domain == "safety_reg"
        and controlled_status == controlling_status
        and controlled_status is not None
        and _closure_status_rank(controlled_status.value)
        > _closure_status_rank(raw_safety_status.value)
    )
    if controlled_return_controls:
        controlling_record = None
        controlling_driver = controlled_driver or "Controlled-return evidence controls the gate conclusion."
    elif controlling_record is not None:
        messages = _closure_driver_messages(controlling_record)
        controlling_driver = (
            messages[0][0]
            if messages
            else f"{controlling_record.status.value} result controls the gate conclusion."
        )
    else:
        controlling_driver = f"No active {controlling_domain} results are available for this gate."

    if controlling_status == AnalysisStatus.valid:
        verdict = "CARRY-FORWARD"
    elif controlling_status == AnalysisStatus.warning:
        verdict = "CONDITIONAL"
    else:
        verdict = "HOLD"

    all_domains_present = all(domain_records.values())
    confidence = (
        "high"
        if all_domains_present and controlling_status == AnalysisStatus.valid
        else "medium"
        if all_domains_present and controlling_status == AnalysisStatus.warning
        else "low"
    )
    open_domain_count = sum(
        1 for status in domain_statuses.values() if status != AnalysisStatus.valid
    )
    blocker_count = sum(
        1
        for candidates in domain_records.values()
        for record in candidates
        if record.status in {AnalysisStatus.blocked, AnalysisStatus.failed}
    )
    native_semantic_blocker = (
        controlled_status in {
            AnalysisStatus.blocked,
            AnalysisStatus.failed,
        }
        and controlled_result_id is not None
        and not any(
            record.id == controlled_result_id
            and record.status in {AnalysisStatus.blocked, AnalysisStatus.failed}
            for record in records
        )
    )
    if native_semantic_blocker:
        blocker_count += 1
    reported_controlling_domain = (
        None if controlling_status == AnalysisStatus.valid else controlling_domain
    )
    reported_controlling_result_id = (
        None
        if controlling_status == AnalysisStatus.valid
        else controlled_result_id
        if controlled_return_controls
        else controlling_record.id
        if controlling_record is not None
        else None
    )
    if controlling_status == AnalysisStatus.valid:
        controlling_driver = "No active gate blocker in the scoped domain evidence."
    return GateConclusion(
        status=controlling_status,
        verdict=verdict,
        confidence=confidence,
        open_domain_count=open_domain_count,
        blocker_count=blocker_count,
        controlling_domain=reported_controlling_domain,
        controlling_result_id=reported_controlling_result_id,
        controlling_driver=controlling_driver,
        controlled_return_status=controlled_status,
        controlled_return_result_id=controlled_result_id,
        controlled_return_driver=controlled_driver,
        domain_statuses=domain_statuses,
    )


def _default_closure_driver_text(record: AnalysisResultRecord) -> str:
    if record.status == AnalysisStatus.blocked:
        return "Blocked result with no explicit warning text. Resolve dependency chain and rerun."
    if record.status == AnalysisStatus.failed:
        return "Failed result with no explicit warning text. Recover failed requirement and rerun."
    if record.status == AnalysisStatus.warning:
        return "Warning result with no explicit warning text. Review driver and close action."
    return "No open driver text available."


def _closure_action_hint(status: AnalysisStatus) -> str:
    if status == AnalysisStatus.blocked:
        return "Resolve blocking dependency/assumption and rerun this module."
    if status == AnalysisStatus.failed:
        return "Recover failed constraint, update design/input, and rerun this module."
    if status == AnalysisStatus.warning:
        return "Close warning driver and rerun closure evidence."
    return "Review result posture."


def _closure_driver_messages(
    record: AnalysisResultRecord,
) -> list[tuple[str, str]]:
    messages: list[tuple[str, str]] = []
    warnings = [
        str(raw).strip()
        for raw in (record.warnings or [])
        if str(raw).strip()
    ]
    for idx, warning in enumerate(warnings):
        messages.append((warning, f"{record.id}.warnings[{idx}]"))
    if messages:
        return messages
    if record.status in {
        AnalysisStatus.warning,
        AnalysisStatus.failed,
        AnalysisStatus.blocked,
    }:
        return [(_default_closure_driver_text(record), record.id)]
    return []


def _build_closure_driver_details(
    records: list[AnalysisResultRecord],
) -> list[ClosureDriverDetail]:
    details: list[ClosureDriverDetail] = []
    for record in sorted(records, key=lambda item: item.id):
        domain = record.id.split(".", 1)[0]
        for message, evidence_path in _closure_driver_messages(record):
            details.append(
                ClosureDriverDetail(
                    domain=domain,
                    result_id=record.id,
                    module_id=record.module_id,
                    status=record.status.value,
                    driver=message,
                    action_hint=_closure_action_hint(record.status),
                    evidence_path=evidence_path,
                )
            )
    return details


def _build_closure_blocker_details(
    records: list[AnalysisResultRecord],
) -> list[ClosureBlockerDetail]:
    details: list[ClosureBlockerDetail] = []
    for record in sorted(records, key=lambda item: item.id):
        if record.status not in {AnalysisStatus.blocked, AnalysisStatus.failed}:
            continue
        domain = record.id.split(".", 1)[0]
        messages = _closure_driver_messages(record)
        blocker, evidence_path = messages[0]
        details.append(
            ClosureBlockerDetail(
                domain=domain,
                result_id=record.id,
                module_id=record.module_id,
                status=record.status.value,
                blocker=blocker,
                action_hint=_closure_action_hint(record.status),
                evidence_path=evidence_path,
            )
        )
    return details


def _build_domain_closure_insights(
    *,
    domain_names: list[str],
    driver_details: list[ClosureDriverDetail],
    blocker_details: list[ClosureBlockerDetail],
) -> list[DomainClosureInsight]:
    insights: list[DomainClosureInsight] = []
    for domain in sorted(domain_names):
        domain_drivers = [item for item in driver_details if item.domain == domain]
        domain_blockers = [item for item in blocker_details if item.domain == domain]
        warning_count = sum(
            1 for item in domain_drivers if item.status == AnalysisStatus.warning.value
        )
        if domain_drivers:
            top_driver = sorted(
                domain_drivers,
                key=lambda item: (
                    _closure_status_rank(item.status),
                    1 if item.status in {AnalysisStatus.failed.value, AnalysisStatus.blocked.value} else 0,
                ),
                reverse=True,
            )[0]
            insights.append(
                DomainClosureInsight(
                    domain=domain,
                    top_status=top_driver.status,
                    top_result_id=top_driver.result_id,
                    top_driver=top_driver.driver,
                    warning_count=warning_count,
                    blocker_count=len(domain_blockers),
                )
            )
            continue
        insights.append(
            DomainClosureInsight(
                domain=domain,
                top_status=AnalysisStatus.valid.value,
                top_driver="No open drivers.",
                warning_count=0,
                blocker_count=len(domain_blockers),
            )
        )
    return insights


def _status_from_quality(quality: str) -> str:
    normalized = quality.strip().upper()
    if normalized == "CONFIRMED":
        return "valid"
    if normalized in {"PRELIMINARY", "ASSUMED"}:
        return "warning"
    return "warning"


def _arch_evidence_domain(key: str) -> str:
    normalized = key.strip().lower()
    if any(
        token in normalized
        for token in (
            "operator_licence",
            "caa_",
            "ofcom",
            "liability",
            "expected_casual",
            "range_safety",
        )
    ):
        return "safety_reg"
    if any(
        token in normalized
        for token in (
            "programme_cost",
            "ops_fte",
            "critical_path",
            "service_commitment",
        )
    ):
        return "programme"
    if any(
        token in normalized
        for token in (
            "payload_bay",
            "platform_compatibility",
            "tps_",
            "tvac",
            "trl_gap",
            "deorbit_executor_qual",
        )
    ):
        return "system"
    return "mission"


def _arch_evidence_quality_by_domain(
    arch_evidence: dict[str, Any],
) -> dict[str, list[str]]:
    by_domain: dict[str, list[str]] = {
        "mission": [],
        "system": [],
        "safety_reg": [],
        "programme": [],
    }
    for key, value in arch_evidence.items():
        if not isinstance(value, dict):
            continue
        quality = value.get("evidence_quality")
        if not isinstance(quality, str) or not quality.strip():
            continue
        domain = _arch_evidence_domain(str(key))
        by_domain[domain].append(quality.strip().upper())
    return by_domain


def _status_from_qualities(qualities: list[str]) -> tuple[str, int, int]:
    if not qualities:
        return "not_run", 0, 0
    statuses = [_status_from_quality(quality) for quality in qualities]
    warning_count = sum(
        1 for status in statuses if status in {"warning", "failed", "blocked"}
    )
    return ("valid" if warning_count == 0 else "warning"), warning_count, len(qualities)


def _system_budget_check_statuses(
    architecture_budget: dict[str, Any],
) -> list[str]:
    checks: list[str] = []

    mass_budget = architecture_budget.get("mass_budget")
    if isinstance(mass_budget, dict):
        margin = _to_float(mass_budget.get("mass_margin_kg"))
        if margin is not None:
            checks.append("valid" if margin >= 0.0 else "warning")

    power_budget = architecture_budget.get("power_budget")
    if isinstance(power_budget, dict):
        margin_fraction = _to_float(power_budget.get("power_margin_fraction"))
        if margin_fraction is not None:
            checks.append("valid" if margin_fraction >= 0.0 else "warning")

    pointing_budget = architecture_budget.get("pointing_budget")
    if isinstance(pointing_budget, dict):
        within_limits = pointing_budget.get("within_limits")
        if isinstance(within_limits, bool):
            checks.append("valid" if within_limits else "warning")
        else:
            margin_deg = _to_float(pointing_budget.get("margin_deg"))
            if margin_deg is not None:
                checks.append("valid" if margin_deg >= 0.0 else "warning")

    link_budget = architecture_budget.get("link_budget")
    if isinstance(link_budget, dict):
        downlink_margin = _to_float(link_budget.get("downlink_margin_dB"))
        uplink_margin = _to_float(link_budget.get("uplink_margin_dB"))
        observed = [value for value in (downlink_margin, uplink_margin) if value is not None]
        if observed:
            minimum = min(observed)
            if minimum >= 3.0:
                checks.append("valid")
            elif minimum >= 0.0:
                checks.append("warning")
            else:
                checks.append("failed")

    thermal_budget = architecture_budget.get("thermal_budget")
    if isinstance(thermal_budget, dict):
        within_limits = thermal_budget.get("within_limits")
        if isinstance(within_limits, bool):
            checks.append("valid" if within_limits else "warning")

    volume_budget = architecture_budget.get("volume_budget")
    if isinstance(volume_budget, dict):
        quality = volume_budget.get("evidence_quality")
        if isinstance(quality, str) and quality.strip():
            checks.append(_status_from_quality(quality))

    return checks


def _mission_budget_check_statuses(
    architecture_budget: dict[str, Any],
) -> list[str]:
    checks: list[str] = []
    segments = architecture_budget.get("conops_segments")
    if isinstance(segments, list):
        checks.append("valid" if len(segments) > 0 else "warning")

    entry_analysis = architecture_budget.get("entry_analysis")
    if isinstance(entry_analysis, dict):
        stable = entry_analysis.get("stability_stable")
        if isinstance(stable, bool):
            checks.append("valid" if stable else "warning")
        caveat = entry_analysis.get("stability_fidelity_caveat")
        if isinstance(caveat, str) and caveat.strip():
            checks.append("warning")

    return checks


def _safety_budget_check_statuses(
    architecture_budget: dict[str, Any],
) -> list[str]:
    checks: list[str] = []
    entry_analysis = architecture_budget.get("entry_analysis")
    if not isinstance(entry_analysis, dict):
        return checks

    expected_casualty = _to_float(
        entry_analysis.get("expected_casualty_Ec")
        or entry_analysis.get("ec_mc_p95")
        or entry_analysis.get("ec_mc_mean")
    )
    if expected_casualty is not None:
        checks.append("valid" if expected_casualty < 1.0e-4 else "failed")

    stable = entry_analysis.get("stability_stable")
    if isinstance(stable, bool):
        checks.append("valid" if stable else "warning")
    return checks


def _combine_domain_evidence(
    *,
    quality_status: str,
    quality_warning_count: int,
    quality_total_count: int,
    check_statuses: list[str],
) -> tuple[str, int, int]:
    normalized_checks = [_normalize_status(status) for status in check_statuses]
    statuses = list(normalized_checks)
    if quality_total_count > 0:
        statuses.insert(0, _normalize_status(quality_status))
    total = quality_total_count + len(normalized_checks)
    warning_count = quality_warning_count + sum(
        1 for status in normalized_checks if status in {"warning", "failed", "blocked"}
    )
    if total == 0:
        return "not_run", 0, 0
    return _closure_worst_status(statuses), warning_count, total


def _load_architecture_budgets(
    outputs_dir: Path,
) -> tuple[dict[str, dict[str, Any]], str]:
    for file_name in ("whiteboard_export.platform_adapter.json", "whiteboard_export.json"):
        payload = _load_optional_json(outputs_dir / file_name)
        if not isinstance(payload, dict):
            continue
        budgets = payload.get("architecture_budgets")
        if not isinstance(budgets, dict):
            continue
        normalized = {
            str(key): value
            for key, value in budgets.items()
            if isinstance(value, dict)
        }
        if normalized:
            return normalized, f"outputs/{file_name}:architecture_budgets"
    return {}, "mission.arch_evidence"


def _screening_science_return_assumptions() -> tuple[float, float, float, float, float, str]:
    defaults = (
        0.05,
        0.15,
        0.60,
        0.25,
        12.0,
        "science_return.defaults",
    )
    payload = _load_yaml(Path("data/catalogue/biology/science_return_assumptions.yaml")) or {}
    if not isinstance(payload, dict):
        return defaults
    raw = payload.get("science_return")
    if not isinstance(raw, dict):
        return defaults
    l0 = _to_float(raw.get("l0_health_kbps"))
    l1 = _to_float(raw.get("l1_fraction_of_science"))
    l2 = _to_float(raw.get("l2_fraction_of_science"))
    l3 = _to_float(raw.get("l3_fraction_of_science"))
    duration = _to_float(raw.get("default_contact_duration_min"))
    if (
        l0 is None
        or l1 is None
        or l2 is None
        or l3 is None
        or duration is None
        or l0 < 0.0
        or l1 < 0.0
        or l2 < 0.0
        or l3 < 0.0
        or abs((l1 + l2 + l3) - 1.0) > 1e-6
        or duration <= 0.0
    ):
        return defaults
    return (
        float(l0),
        float(l1),
        float(l2),
        float(l3),
        float(duration),
        "data/catalogue/biology/science_return_assumptions.yaml#science_return",
    )


def _screening_contact_windows_from_profile(architecture: str) -> tuple[float | None, str | None]:
    payload = _load_yaml(Path("data/operations/profiles.yaml")) or {}
    if not isinstance(payload, dict):
        return None, None
    rows = payload.get("architectures")
    if not isinstance(rows, list):
        return None, None
    architecture_key = architecture.strip()
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("tag") or "").strip() != architecture_key:
            continue
        value = _to_float(row.get("contact_windows_per_day"))
        if value is None or value < 0.0:
            return None, None
        return float(value), "data/operations/profiles.yaml"
    return None, None


def _screening_payload_state(
    *,
    mission_entry: dict[str, Any],
    selected_requirement_envelope: str | None,
) -> tuple[str, str]:
    vehicle = mission_entry.get("vehicle")
    payload = vehicle.get("payload") if isinstance(vehicle, dict) else {}
    if not isinstance(payload, dict):
        return "OPEN", "payload spec missing; screening payload verdict remains OPEN"
    resolved_envelope = resolve_effective_envelope(
        payload,
        (
            selected_requirement_envelope
            if selected_requirement_envelope not in {None, MISSION_ENVELOPE_SENTINEL}
            else None
        ),
    )
    envelope = resolved_envelope.envelope
    unsourced_tiers = [
        tier_name
        for tier_name, tier in (
            ("science", envelope.science_quality),
            ("survival", envelope.survival),
            ("storage", envelope.storage),
        )
        if bool(tier.is_placeholder) or not bool(str(tier.source or "").strip())
    ]
    biology = payload.get("biological_requirements")
    biology = biology if isinstance(biology, dict) else {}
    host_min_k = _to_float(biology.get("host_interface_min_K"))
    host_max_k = _to_float(biology.get("host_interface_max_K"))
    if host_min_k is None or host_max_k is None:
        science_quality_state = "OPEN"
        survival_thermal_state = "OPEN"
        thermal_note = "host interface thermal range unsourced"
    else:
        science_hot_margin_k = float(envelope.science_quality.max_K) - host_max_k
        science_cold_margin_k = host_min_k - float(envelope.science_quality.min_K)
        science_quality_state = (
            "INFEASIBLE"
            if min(science_hot_margin_k, science_cold_margin_k) < 0.0
            else "CLOSED"
        )
        survival_hot_margin_k = float(envelope.survival.max_K) - host_max_k
        survival_cold_margin_k = host_min_k - float(envelope.survival.min_K)
        survival_thermal_state = (
            "INFEASIBLE"
            if min(survival_hot_margin_k, survival_cold_margin_k) < 0.0
            else "CLOSED"
        )
        thermal_note = "host interface range screened against science/survival tiers"

    required_hold_h = (
        float(envelope.survival.max_duration_s) / 3600.0
        if envelope.survival.max_duration_s is not None
        else None
    )
    installed_heater_w = _to_float(biology.get("thermal_heater_installed_W"))
    available_energy_wh = _to_float(biology.get("battery_capacity_Wh"))
    if available_energy_wh is None:
        reentry_kit = mission_entry.get("reentry_kit")
        if isinstance(reentry_kit, dict):
            survival_unit = reentry_kit.get("survival_unit")
            if isinstance(survival_unit, dict):
                available_energy_wh = _to_float(survival_unit.get("battery_reserve_wh"))
    aux_load_values = [
        _to_float(biology.get("media_pump_power_W")),
        _to_float(biology.get("co2_controller_power_W")),
        _to_float(biology.get("avionics_power_W")),
        _to_float(biology.get("comms_power_W")),
        _to_float(biology.get("adcs_power_W")),
    ]
    all_aux_declared = all(value is not None for value in aux_load_values)
    energy_state = "OPEN"
    if (
        required_hold_h is not None
        and installed_heater_w is not None
        and available_energy_wh is not None
    ):
        if all_aux_declared:
            required_wh = (installed_heater_w + sum(float(value) for value in aux_load_values if value is not None)) * required_hold_h
            energy_state = "CLOSED" if available_energy_wh >= required_wh else "INFEASIBLE"
        else:
            minimum_required_wh = installed_heater_w * required_hold_h
            energy_state = "INFEASIBLE" if available_energy_wh < minimum_required_wh else "OPEN"

    if "INFEASIBLE" in {survival_thermal_state, energy_state}:
        survival_state = "INFEASIBLE"
    elif survival_thermal_state == "CLOSED" and energy_state == "CLOSED":
        survival_state = "CLOSED"
    else:
        survival_state = "OPEN"
    if "NA" in {science_quality_state, survival_state}:
        payload_state = "OPEN"
    else:
        payload_state = (
            science_quality_state
            if _triad_state_rank(science_quality_state) >= _triad_state_rank(survival_state)
            else survival_state
        )
    if payload_state == "CLOSED" and len(unsourced_tiers) > 0:
        payload_state = "OPEN"
    note_parts = [thermal_note]
    if len(unsourced_tiers) > 0:
        note_parts.append(f"unsourced tiers: {', '.join(unsourced_tiers)}")
    if energy_state == "OPEN":
        note_parts.append("survival energy screening remains OPEN")
    return payload_state, "; ".join(note_parts)


def _screening_science_state(
    *,
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
    selected_requirement_envelope: str | None,
    run_metadata: dict[str, Any],
    concept: str,
) -> tuple[str, str]:
    vehicle = mission_entry.get("vehicle")
    payload = vehicle.get("payload") if isinstance(vehicle, dict) else {}
    if not isinstance(payload, dict):
        return "OPEN", "payload science spec missing"
    resolved_envelope = resolve_effective_envelope(
        payload,
        (
            selected_requirement_envelope
            if selected_requirement_envelope not in {None, MISSION_ENVELOPE_SENTINEL}
            else None
        ),
    )
    _ = resolved_envelope
    science_rate_kbps = _to_float(payload.get("science_data_rate_kbps"))
    if science_rate_kbps is None or science_rate_kbps <= 0.0:
        return "OPEN", "science_data_rate_kbps missing"

    l0, l1, l2, l3, default_contact_duration_min, _source = _screening_science_return_assumptions()
    generation_by_tier_kbps = {
        "l0": float(l0),
        "l1": float(science_rate_kbps * l1),
        "l2": float(science_rate_kbps * l2),
        "l3": float(science_rate_kbps * l3),
    }
    selected_architecture = (
        str(mission_entry.get("architecture")).strip()
        if isinstance(mission_entry.get("architecture"), str)
        else ""
    )
    screening_metadata = dict(run_metadata)
    if selected_architecture:
        screening_metadata["selected_architecture"] = selected_architecture
    screening_metadata["selected_concept"] = concept
    orbit_context = _resolve_orbit_access_context(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=screening_metadata,
    )
    selected_platform = orbit_context.get("selected_platform")
    onorbit_comms = selected_platform.get("onorbit_comms") if isinstance(selected_platform, dict) else {}
    if not isinstance(onorbit_comms, dict):
        onorbit_comms = {}
    downlink_rate_kbps = (
        _to_float(onorbit_comms.get("allocated_downlink_kbps"))
        or _to_float(onorbit_comms.get("bus_downlink_rate_kbps"))
        or _to_float(onorbit_comms.get("host_downlink_rate_kbps"))
    )
    contact_windows_per_day = _to_float(onorbit_comms.get("contact_windows_per_day"))
    if contact_windows_per_day is None:
        contact_windows_per_day, _ = _screening_contact_windows_from_profile(selected_architecture)
    contact_duration_min = (
        _to_float(onorbit_comms.get("contact_duration_min"))
        or _to_float(onorbit_comms.get("pass_duration_min"))
        or default_contact_duration_min
    )
    biology = payload.get("biological_requirements")
    biology = biology if isinstance(biology, dict) else {}
    storage_capacity_gb = _to_float(biology.get("storage_gb"))
    if storage_capacity_gb is None:
        reentry_kit = mission_entry.get("reentry_kit")
        if isinstance(reentry_kit, dict):
            survival_unit = reentry_kit.get("survival_unit")
            if isinstance(survival_unit, dict):
                storage_capacity_gb = _to_float(survival_unit.get("storage_gb"))
    shared = mission.get("shared")
    shared = shared if isinstance(shared, dict) else {}
    shared_orbit_alt = shared.get("orbit_alt_km")
    shared_orbit_alt_km = (
        _to_float(shared_orbit_alt.get("value"))
        if isinstance(shared_orbit_alt, dict)
        else _to_float(shared_orbit_alt)
    )
    orbit_alt_km = (
        _to_float((orbit_context.get("selected_platform") or {}).get("orbit_alt_km"))
        or _to_float(orbit_context.get("selected_launch_nominal_altitude_km"))
        or shared_orbit_alt_km
        or 550.0
    )
    period_s = max(1.0, float(orbital_period(float(orbit_alt_km)).period_s))
    orbits_per_day = 86_400.0 / period_s
    mission_duration_days = _to_float(mission_entry.get("mission_duration_days")) or 90.0

    budget = compute_data_budget(
        generation_kbps_by_tier=generation_by_tier_kbps,
        downlink_rate_kbps=downlink_rate_kbps,
        contact_windows_per_day=contact_windows_per_day,
        contact_duration_min=contact_duration_min,
        storage_capacity_gb=storage_capacity_gb,
        mission_duration_days=max(1.0, mission_duration_days),
        orbits_per_day=orbits_per_day,
    )
    if not budget.cadence_known:
        return "OPEN", "contact cadence unsourced"
    if storage_capacity_gb is None:
        return "OPEN", "storage capacity unsourced"
    if budget.mvp_returns is True:
        return "CLOSED", "screening data-budget MVP closure"
    if budget.mvp_returns is False:
        return "INFEASIBLE", "screening data-budget MVP does not close"
    return "OPEN", "science-return screening unresolved"


def _build_screening_payload_triad(
    *,
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
    run_metadata: dict[str, Any],
    concept: str,
    system_bus_state: str,
    selected_requirement_envelope: str | None,
) -> ArchitecturePayloadTriad:
    payload_state, payload_note = _screening_payload_state(
        mission_entry=mission_entry,
        selected_requirement_envelope=selected_requirement_envelope,
    )
    science_state, science_note = _screening_science_state(
        mission=mission,
        mission_entry=mission_entry,
        selected_requirement_envelope=selected_requirement_envelope,
        run_metadata=run_metadata,
        concept=concept,
    )
    note = (
        f"screening payload: {payload_note}. screening science: {science_note}. "
        "select architecture for full-fidelity payload/science evidence."
    )
    return ArchitecturePayloadTriad(
        bus=(
            system_bus_state
            if system_bus_state in {"CLOSED", "OPEN", "INFEASIBLE", "NA"}
            else "NA"
        ),
        payload=(
            payload_state
            if payload_state in {"CLOSED", "OPEN", "INFEASIBLE", "NA"}
            else "OPEN"
        ),
        science=(
            science_state
            if science_state in {"CLOSED", "OPEN", "INFEASIBLE", "NA"}
            else "OPEN"
        ),
        evidence_level="screening",
        payload_deferred=False,
        science_deferred=False,
        note=note,
    )


def _build_architecture_closure_summaries(
    *,
    mission: dict[str, Any],
    run_metadata: dict[str, Any],
    outputs_dir: Path,
    selected_payload_triad: ThreeTierVerdictRow | None = None,
    selected_requirement_envelope: str | None = None,
) -> list[ArchitectureClosureSummary]:
    architecture_budgets, source = _load_architecture_budgets(outputs_dir)
    scenario_entries = _scenario_comparison_entries(
        mission=mission,
        run_metadata=run_metadata,
    )
    if not scenario_entries:
        return []

    selected_scenario = run_metadata.get("selected_scenario")
    selected_slug = selected_scenario.get("slug") if isinstance(selected_scenario, dict) else None
    selected_configuration = (
        selected_scenario.get("configuration") if isinstance(selected_scenario, dict) else None
    )
    selected_concept = str(run_metadata.get("selected_concept") or "")
    legacy_selected_concept = _resolve_concept_from_mission(
        mission=mission,
        selected_architecture=str(run_metadata.get("selected_architecture") or ""),
        selected_concept=selected_concept,
        requested_concept=None,
    )

    summaries: list[ArchitectureClosureSummary] = []
    for entry in scenario_entries:
        concept = entry["label"]
        mission_concept = entry["mission_concept"]
        mission_entry = _find_mission_entry(
            mission=mission,
            selected_architecture="",
            selected_concept=mission_concept,
        ) or {}
        arch_evidence = mission_entry.get("arch_evidence")
        evidence = arch_evidence if isinstance(arch_evidence, dict) else {}
        evidence_by_domain = _arch_evidence_quality_by_domain(evidence)
        budget = architecture_budgets.get(mission_concept) or architecture_budgets.get(concept)
        budget_data = budget if isinstance(budget, dict) else {}

        mission_quality = _status_from_qualities(evidence_by_domain["mission"])
        mission_status, mission_warning_count, mission_total_count = _combine_domain_evidence(
            quality_status=mission_quality[0],
            quality_warning_count=mission_quality[1],
            quality_total_count=mission_quality[2],
            check_statuses=_mission_budget_check_statuses(budget_data),
        )

        system_quality = _status_from_qualities(evidence_by_domain["system"])
        system_status, system_warning_count, system_total_count = _combine_domain_evidence(
            quality_status=system_quality[0],
            quality_warning_count=system_quality[1],
            quality_total_count=system_quality[2],
            check_statuses=_system_budget_check_statuses(budget_data),
        )

        safety_quality = _status_from_qualities(evidence_by_domain["safety_reg"])
        safety_status, safety_warning_count, safety_total_count = _combine_domain_evidence(
            quality_status=safety_quality[0],
            quality_warning_count=safety_quality[1],
            quality_total_count=safety_quality[2],
            check_statuses=_safety_budget_check_statuses(budget_data),
        )

        programme_quality = _status_from_qualities(evidence_by_domain["programme"])
        programme_status, programme_warning_count, programme_total_count = _combine_domain_evidence(
            quality_status=programme_quality[0],
            quality_warning_count=programme_quality[1],
            quality_total_count=programme_quality[2],
            check_statuses=[],
        )

        selected = (
            entry.get("slug") == selected_slug
            and entry.get("configuration") == selected_configuration
        ) or (
            not isinstance(selected_slug, str)
            and mission_concept in {selected_concept, legacy_selected_concept}
        )
        system_bus_state = _system_status_to_bus_verdict(system_status)
        if selected and selected_payload_triad is not None:
            payload_triad = ArchitecturePayloadTriad(
                bus=selected_payload_triad.bus,
                payload=selected_payload_triad.payload,
                science=selected_payload_triad.science,
                evidence_level="full",
                payload_deferred=False,
                science_deferred=False,
                note="live payload/science verdict for selected architecture",
            )
        elif selected:
            payload_triad = _build_screening_payload_triad(
                mission=mission,
                mission_entry=mission_entry,
                run_metadata=run_metadata,
                concept=concept,
                system_bus_state=system_bus_state,
                selected_requirement_envelope=selected_requirement_envelope,
            )
        else:
            payload_triad = _build_screening_payload_triad(
                mission=mission,
                mission_entry=mission_entry,
                run_metadata=run_metadata,
                concept=concept,
                system_bus_state=system_bus_state,
                selected_requirement_envelope=selected_requirement_envelope,
            )
        if selected:
            note = "active scenario (full-fidelity result-store evidence)"
        elif (
            mission_total_count
            + system_total_count
            + safety_total_count
            + programme_total_count
        ) == 0:
            note = "comparative evidence unavailable for this concept"
        else:
            note = (
                "screening-level comparative evidence; select this scenario "
                "to run full-fidelity module stack"
            )

        summaries.append(
            ArchitectureClosureSummary(
                architecture=concept,
                selected=selected,
                mission_status=mission_status,
                mission_warning_count=mission_warning_count,
                mission_total_count=mission_total_count,
                system_status=system_status,
                system_warning_count=system_warning_count,
                system_total_count=system_total_count,
                safety_reg_status=safety_status,
                safety_reg_warning_count=safety_warning_count,
                safety_reg_total_count=safety_total_count,
                programme_status=programme_status,
                programme_warning_count=programme_warning_count,
                programme_total_count=programme_total_count,
                payload_triad=payload_triad,
                source=source,
                note=note,
            )
        )

    return summaries


def _scenario_comparison_entries(
    *,
    mission: dict[str, Any],
    run_metadata: dict[str, Any],
) -> list[dict[str, str]]:
    """Return the four user-facing scenario choices with their backing mission data.

    The closure board is a decision surface, not a factory catalogue.  Scenario
    instances can carry several internal configurations (for example Pioneer/
    Mira or reusable/replaceable TPS), but those configurations remain controls
    within one standalone scenario row.
    """
    raw_instances = mission.get("scenario_instances")
    if isinstance(raw_instances, list):
        grouped: dict[str, list[dict[str, str | bool]]] = {}
        order: list[str] = []
        for raw in raw_instances:
            if not isinstance(raw, dict):
                continue
            key = raw.get("key")
            if not isinstance(key, dict):
                continue
            slug = key.get("slug")
            configuration = key.get("configuration")
            label = raw.get("active_concept")
            mission_concept = raw.get("mission_concept")
            if not all(
                isinstance(value, str) and value.strip()
                for value in (slug, configuration, label, mission_concept)
            ):
                continue
            normalized_label = str(label).strip()
            if normalized_label not in grouped:
                grouped[normalized_label] = []
                order.append(normalized_label)
            grouped[normalized_label].append(
                {
                    "label": normalized_label,
                    "slug": str(slug).strip(),
                    "configuration": str(configuration).strip(),
                    "mission_concept": str(mission_concept).strip(),
                    "batch_default": bool(raw.get("batch_default")),
                }
            )

        selected_scenario = run_metadata.get("selected_scenario")
        selected_slug = selected_scenario.get("slug") if isinstance(selected_scenario, dict) else None
        selected_configuration = (
            selected_scenario.get("configuration") if isinstance(selected_scenario, dict) else None
        )
        entries: list[dict[str, str]] = []
        for label in order:
            candidates = grouped[label]
            selected = next(
                (
                    candidate
                    for candidate in candidates
                    if candidate["slug"] == selected_slug
                    and candidate["configuration"] == selected_configuration
                ),
                None,
            )
            default = next(
                (candidate for candidate in candidates if candidate["batch_default"]), candidates[0]
            )
            if selected is None and not any(candidate["batch_default"] for candidate in candidates):
                continue
            chosen = selected or default
            entries.append(
                {
                    "label": str(chosen["label"]),
                    "slug": str(chosen["slug"]),
                    "configuration": str(chosen["configuration"]),
                    "mission_concept": str(chosen["mission_concept"]),
                }
            )
        if entries:
            return entries

    # Isolated legacy fixtures that predate authored scenario instances retain
    # their historical comparison projection only outside the primary runtime.
    return [
        {"label": concept, "mission_concept": concept, "slug": "", "configuration": ""}
        for concept in _ordered_concepts(
            mission=mission,
            run_metadata=run_metadata,
            architecture_budgets={},
        )
    ]
