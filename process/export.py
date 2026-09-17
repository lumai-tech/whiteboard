"""OS export bridge — assembles whiteboard export artifacts.

v1.0 (Phase 17): assemble_export() compatibility path (retired in Phase 8).
v4.0 (Phase 20): assemble_export_v4() accepts live MissionResults + DriverClosureTable;
    validated via Pydantic ExportPayloadV4 before writing canonical
    outputs/whiteboard_export.json.

The exported file is non-deterministic (timestamp_utc) and excluded from verify-repro SHA-256 gate.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError  # noqa: F401 (ValidationError re-exported)

_OUTPUTS_DIR = Path("outputs")
_MISSION_YAML = Path("MISSION.yaml")
_SCHEMA_VERSION = "1.0"


class CompatibilityExportRetired(Exception):  # noqa: N818  # compatibility gate error
    """Raised when retired compatibility export path is called."""


class ExportInputMissing(Exception):  # noqa: N818  # plan-locked name (EXPORT-01 must-haves)
    """Raised when required pipeline outputs are absent for export assembly."""

    def __init__(self, missing: list[str]) -> None:
        self.missing = missing
        super().__init__(f"Required outputs missing: {missing}")


def assemble_export(
    outputs_dir: Path = _OUTPUTS_DIR,
    mission_yaml_path: Path = _MISSION_YAML,
    export_path: Path | None = None,
) -> dict[str, Any]:
    """Retired compatibility export surface.

    Compatibility exports are removed from runtime flow in Phase 8.
    Canonical export is assembled by `assemble_export_v4()` in process/run.py.
    """
    raise CompatibilityExportRetired(
        "Compatibility export path is retired in Phase 8. "
        "Use canonical v4 export from process/run.py."
    )


# ── v4.0 Pydantic models ──────────────────────────────────────────────────────

class TrustedPicture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected_scenario: dict[str, str]
    nominal_total_mass_kg: float | None
    physics_feasible: bool
    open_cells: int
    closed_cells: int
    gate_status: str


class ExportPayloadV4(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str
    timestamp_utc: str
    snapshot_hash: str
    trusted_picture: TrustedPicture
    this_lap: list[dict[str, Any]]
    blockers: list[dict[str, Any]]
    gate_readiness: list[dict[str, Any]]
    external_dependencies: list[dict[str, Any]]
    # Phase 22 Plan 01 Task 4 — per-architecture mass / power / link / conops
    # budget snapshot for the Three-Question Funnel views. All inner fields
    # are best-effort (None when not available); the dict may be empty when
    # no MissionResults are provided.
    architecture_budgets: dict[str, dict[str, Any]] = {}


# ── v4.0 assembly ─────────────────────────────────────────────────────────────

def _scenario_identity_for_legacy_architecture(architecture: str) -> dict[str, str]:
    """Project an internal batch lookup tag to the public scenario identity."""
    from process.platform.scenario_compiler import compile_legacy_scenarios

    for scenario in compile_legacy_scenarios():
        if scenario.legacy_architecture == architecture:
            return scenario.resolved.key.model_dump(mode="json")
    raise ValueError(f"no declared scenario projects legacy architecture {architecture!r}")

def _sha256_path(path: Path) -> str:
    if not path.exists():
        return "not_computed"
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ── Phase 22 Plan 01 Task 4 — architecture_budgets serializer ─────────────────
#
# Per Phase 22 CONTEXT.md, Views 2-4 of the Three-Question Funnel need per-
# architecture mass / power / link / conops snapshots. This helper extracts
# them in a "best-effort, never raise" mode: every field defaults to None
# when the underlying MissionResults segment lacks the value. The export
# itself must never fail because an architecture is incomplete.

_LINK_BUDGET_FIELDS = ("downlink_margin_dB", "uplink_margin_dB",
                       "freq_MHz", "data_rate_kbps", "gs_passes_per_day",
                       "pass_duration_min")


def _safe_float(value: Any) -> float | None:
    """Convert numpy scalars / Python numerics to plain float; None on failure."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    """Convert numpy/Python integer-ish to plain int; None on failure."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _segment_get(segment: Any, key: str) -> Any:
    """Read ``key`` from a segment whether it's a Data dict, mapping, or
    plain object — returning None on every failure mode."""
    if segment is None:
        return None
    try:
        if hasattr(segment, "get") and callable(segment.get):
            return segment.get(key)
        if hasattr(segment, key):
            return getattr(segment, key)
        if isinstance(segment, dict):
            return segment.get(key)
    except (AttributeError, KeyError, TypeError):
        return None
    return None


def _extract_mass_budget(mr: Any) -> dict[str, float | None]:
    """Pull mass-budget fields out of a MissionResults' segments. All values
    nullable; never raises.

    Phase 26 / Plan 26-06 / D-20 + D-21 — adds tps_forebody_mass_kg /
    tps_backshell_mass_kg (60/40 split of sizing.m_TPS_kg, written by
    process/run.py Step 10.4b) and the dry/entry mass + 20% system contingency
    + budgeted total + mass margin trio. All new keys default to None for
    backwards compatibility with consumers that don't yet read them.
    """
    out: dict[str, float | None] = {
        "payload_mass_kg":     None,
        "structure_mass_kg":   None,
        "tps_mass_kg":         None,
        "tps_forebody_mass_kg": None,   # Plan 26-06 / D-20
        "tps_backshell_mass_kg": None,  # Plan 26-06 / D-20
        "battery_mass_kg":     None,
        "solar_mass_kg":       None,
        "adcs_mass_kg":        None,
        "comms_mass_kg":       None,
        "thermal_ctrl_mass_kg": None,
        "harness_mass_kg":     None,
        "subsystem_mass_kg":   None,
        "total_mass_kg":       None,
        # Plan 26-06 / D-21 — mass margin trio (20% system contingency)
        "dry_mass_kg":         None,
        "entry_mass_kg":       None,
        "system_contingency_kg": None,
        "budgeted_total_kg":   None,
        "mass_margin_kg":      None,
    }
    try:
        segments = getattr(mr, "segments", None)
        if segments is None:
            return out
        # Entry (or stage_disposal_ride / destructive_entry / natural_decay)
        # carries total + tps + subsystem + Plan 26-06 mass margin fields.
        entry = None
        try:
            entry = (
                (segments.get("entry") if hasattr(segments, "get") else None)
                or (segments.get("stage_disposal_ride") if hasattr(segments, "get") else None)
                or (segments.get("destructive_entry") if hasattr(segments, "get") else None)
                or (segments.get("natural_decay") if hasattr(segments, "get") else None)
            )
        except (AttributeError, KeyError, TypeError):
            entry = None
        # On-orbit alone for orbital subsystem masses (used when no Entry seg)
        on_orbit = None
        try:
            on_orbit = segments.get("on_orbit") if hasattr(segments, "get") else None
        except (AttributeError, KeyError, TypeError):
            on_orbit = None

        primary = entry if entry is not None else on_orbit
        for key in (
            "tps_mass_kg", "tps_forebody_mass_kg", "tps_backshell_mass_kg",
            "battery_mass_kg", "solar_mass_kg",
            "adcs_mass_kg", "comms_mass_kg", "thermal_ctrl_mass_kg",
            "harness_mass_kg", "subsystem_mass_kg", "total_mass_kg",
            "structure_mass_kg", "payload_mass_kg",
            # Plan 26-06 / D-21 mass margin trio
            "dry_mass_kg", "entry_mass_kg",
            "system_contingency_kg", "budgeted_total_kg", "mass_margin_kg",
        ):
            out[key] = _safe_float(_segment_get(primary, key))
        # If entry lacks payload_mass_kg, try on_orbit (rare but harmless)
        if out["payload_mass_kg"] is None and on_orbit is not None and primary is not on_orbit:
            out["payload_mass_kg"] = _safe_float(_segment_get(on_orbit, "payload_mass_kg"))
        # Mass margin trio + TPS split — also try on_orbit if missing on primary
        # (the Plan 26-06 enrichment writes to the chosen "entry-like" segment;
        # the priority order in Step 10.4b matches what we resolve above).
        for fallback_key in (
            "dry_mass_kg", "entry_mass_kg",
            "system_contingency_kg", "budgeted_total_kg", "mass_margin_kg",
            "tps_forebody_mass_kg", "tps_backshell_mass_kg",
        ):
            if out[fallback_key] is None and on_orbit is not None and primary is not on_orbit:
                out[fallback_key] = _safe_float(_segment_get(on_orbit, fallback_key))
    except (AttributeError, KeyError, TypeError):
        pass
    return out


def _extract_power_budget(mr: Any) -> dict[str, float | None]:
    """Pull power-budget fields out of a MissionResults. Never raises.

    Phase 26 / Plan 26-06 / D-22 — adds ``solar_eol_factor`` (0.78 by default,
    SMAD GaAs convention) so the view can render the EoL factor row without
    having to re-derive it. ``solar_array_power_W`` is the EoL value (raw ×
    factor) — the pipeline applies the factor before writing (see
    process/run.py Step 10.4b).
    """
    out: dict[str, float | None] = {
        "quiescent_W":             None,
        "payload_active_W":        None,
        "comms_tx_W":              None,
        "power_margin_fraction":   None,
        "solar_array_power_W":     None,
        "solar_eol_factor":        None,  # Plan 26-06 / D-22
        "battery_capacity_Wh":     None,
        "eclipse_energy_Wh":       None,  # Battery DoD = eclipse_energy_Wh / battery_capacity_Wh
        # Hosted_IOD biology breakdown sub-rows (written by Step 10.4b for hosted_* only)
        "_pl_avionics_W":          None,
        "_pl_media_pump_W":        None,
        "_pl_co2_controller_W":    None,
        "_pl_thermal_heater_W":    None,
    }
    try:
        segments = getattr(mr, "segments", None)
        if segments is None:
            return out
        on_orbit = None
        try:
            on_orbit = segments.get("on_orbit") if hasattr(segments, "get") else None
        except (AttributeError, KeyError, TypeError):
            on_orbit = None
        for key in out:
            out[key] = _safe_float(_segment_get(on_orbit, key))
        # power_margin_fraction sometimes lives on entry too — try fallback
        if out["power_margin_fraction"] is None:
            try:
                entry = segments.get("entry") if hasattr(segments, "get") else None
            except (AttributeError, KeyError, TypeError):
                entry = None
            out["power_margin_fraction"] = _safe_float(
                _segment_get(entry, "power_margin_fraction")
            )
    except (AttributeError, KeyError, TypeError):
        pass
    return out


def _extract_link_budget(mr: Any) -> dict[str, float | None]:
    """Pull link-budget fields out of a MissionResults' on_orbit segment.

    Computes data_volume_per_day_MB = data_rate_kbps × gs_passes_per_day ×
    pass_duration_min × 60 / (8 × 1024) when all three inputs are non-None.
    Never raises.
    """
    out: dict[str, float | None] = dict.fromkeys(_LINK_BUDGET_FIELDS)
    out["data_volume_per_day_MB"] = None
    try:
        segments = getattr(mr, "segments", None)
        if segments is None:
            return out
        on_orbit = None
        try:
            on_orbit = segments.get("on_orbit") if hasattr(segments, "get") else None
        except (AttributeError, KeyError, TypeError):
            on_orbit = None
        for key in _LINK_BUDGET_FIELDS:
            out[key] = _safe_float(_segment_get(on_orbit, key))
        rate = out.get("data_rate_kbps")
        passes = out.get("gs_passes_per_day")
        dur = out.get("pass_duration_min")
        if rate is not None and passes is not None and dur is not None:
            # kbps × min × 60 s/min × passes  /  (8 b/B × 1024 B/MB)
            try:
                out["data_volume_per_day_MB"] = round(
                    (rate * passes * dur * 60.0) / (8.0 * 1024.0), 3
                )
            except (TypeError, ValueError, ZeroDivisionError):
                out["data_volume_per_day_MB"] = None
    except (AttributeError, KeyError, TypeError):
        pass
    return out


def _extract_conops_segments(mr: Any) -> list[dict[str, Any]]:
    """Return a list of {type, duration_label, platform, key_outputs, status}
    one entry per segment present in MissionResults.segments. Order follows
    the segments mapping's iteration order. Never raises."""
    out: list[dict[str, Any]] = []
    try:
        segments = getattr(mr, "segments", None)
        if segments is None:
            return out
        try:
            keys = list(segments.keys()) if hasattr(segments, "keys") else []
        except (AttributeError, TypeError):
            keys = []
        for seg_key in keys:
            try:
                seg = segments.get(seg_key) if hasattr(segments, "get") else None
            except (AttributeError, KeyError, TypeError):
                seg = None
            seg_type = str(seg_key)

            # Duration — segment-type-aware extraction
            duration_label: str | None = None
            duration_days = _safe_float(_segment_get(seg, "duration_days"))
            if duration_days is not None:
                duration_label = f"{duration_days:.1f} days"
            elif seg_type == "deorbit_burn":
                coast_min = _safe_float(_segment_get(seg, "coast_duration_min"))
                if coast_min is not None:
                    duration_label = f"{coast_min:.0f} min"
            elif seg_type == "natural_decay":
                lifetime = _safe_float(_segment_get(seg, "decay_lifetime_days"))
                if lifetime is not None and lifetime != -1.0:
                    duration_label = f"{lifetime:.1f} days"
                else:
                    duration_label = "not modelled"

            platform = _segment_get(seg, "platform")
            if platform is not None and not isinstance(platform, str):
                platform = None

            # Key outputs — surface the most decision-relevant values per segment
            key_outputs: dict[str, Any] = {}
            if seg_type == "on_orbit":
                pm = _safe_float(_segment_get(seg, "power_margin_fraction"))
                bm = _safe_float(_segment_get(seg, "battery_mass_kg"))
                if pm is not None:
                    key_outputs["pwr_margin"] = round(pm, 2)
                if bm is not None:
                    key_outputs["battery_kg"] = round(bm, 1)
            elif seg_type == "deorbit_burn":
                dv = _safe_float(_segment_get(seg, "delta_v_total_ms"))
                prop = _safe_float(_segment_get(seg, "propellant_mass_kg"))
                if dv is not None:
                    key_outputs["ΔV_ms"] = round(dv, 1)
                if prop is not None:
                    key_outputs["prop_kg"] = round(prop, 2)
            elif seg_type == "entry":
                gload = _safe_float(_segment_get(seg, "peak_decel_g"))
                tps = _safe_float(_segment_get(seg, "tps_thickness_m"))
                if gload is not None:
                    key_outputs["peak_g"] = round(gload, 1)
                if tps is not None:
                    key_outputs["tps_m"] = round(tps, 4)
            elif seg_type == "natural_decay":
                alt = _safe_float(_segment_get(seg, "initial_alt_km"))
                if alt is not None:
                    key_outputs["alt_km"] = round(alt, 0)

            # status heuristics: feasible/converged flags → CLOSED/OPEN
            feasible = _segment_get(seg, "feasible")
            converged = _segment_get(seg, "converged")
            orbital_converged = _segment_get(seg, "orbital_converged")
            status: str
            if feasible is False or converged is False or orbital_converged is False:
                status = "INFEASIBLE"
            elif feasible is True or converged is True or orbital_converged is True:
                status = "CLOSED"
            else:
                status = "N/A"
            out.append({
                "type": seg_type,
                "duration_label": duration_label,
                "platform": platform,
                "key_outputs": key_outputs,
                "status": status,
            })
    except (AttributeError, KeyError, TypeError):
        pass
    return out


# ── Phase 24 / Plan 24-06 — extractors for the 4 new architecture_budgets keys
#
# Each extractor follows the existing None-safe pattern from _extract_mass_budget
# (above): return dict[str, Any]; populate values from typed MissionResults
# fields when present; populate with None when absent. Never raises.
#
# Coverage:
#   _extract_cog_budget       — BUDGET-03 — reads mr.mass_properties
#   _extract_thermal_budget   — BUDGET-02 — reads mr.payload_thermal_budget
#   _extract_pointing_budget  — BUDGET-04 — reads mr.pointing_budget
#   _extract_volume_budget    — BUDGET-01 — reads concept arch_evidence +
#                                vehicle.payload.volume_m3 (no MissionResults
#                                field — computed at export time per D-13/D-14)


def _extract_cog_budget(mr: Any) -> dict[str, float | None]:
    """Pull CoG / mass-properties fields out of MissionResults.mass_properties.

    Returns dict-of-all-None when mr.mass_properties is None (matches the
    existing None-safe extractor pattern). Never raises.
    D-06: cog_margin_m and cp_from_datum_m default None until CP is available
    from aero data (deferred to a future phase).
    """
    out: dict[str, float | None] = {
        "cog_from_datum_m":     None,
        "cog_wet_from_datum_m": None,
        "total_dry_mass_kg":    None,
        "total_wet_mass_kg":    None,
        "cog_margin_m":         None,
        "cp_from_datum_m":      None,
    }
    try:
        mp = getattr(mr, "mass_properties", None)
        if mp is None:
            return out
        for key in out:
            out[key] = _safe_float(getattr(mp, key, None))
    except (AttributeError, TypeError):
        pass
    return out


def _extract_thermal_budget(mr: Any) -> dict[str, Any]:
    """Pull payload thermal budget fields out of mr.payload_thermal_budget.

    Returns dict-of-all-None when the field is None. The `within_limits` key
    is bool when populated, None when absent. Never raises.
    """
    out: dict[str, Any] = {
        "launch_T_min_K":      None,
        "launch_T_max_K":      None,
        "cruise_T_min_K":      None,
        "cruise_T_max_K":      None,
        "entry_bondline_T_K":  None,
        "descent_T_min_K":     None,
        "recovery_T_max_K":    None,
        "biology_req_min_K":   None,
        "biology_req_max_K":   None,
        "within_limits":       None,
    }
    try:
        ptb = getattr(mr, "payload_thermal_budget", None)
        if ptb is None:
            return out
        for key in (
            "launch_T_min_K", "launch_T_max_K",
            "cruise_T_min_K", "cruise_T_max_K",
            "entry_bondline_T_K",
            "descent_T_min_K",
            "recovery_T_max_K",
            "biology_req_min_K", "biology_req_max_K",
        ):
            out[key] = _safe_float(getattr(ptb, key, None))
        wl = getattr(ptb, "within_limits", None)
        out["within_limits"] = bool(wl) if wl is not None else None
    except (AttributeError, TypeError):
        pass
    return out


def _extract_pointing_budget(mr: Any) -> dict[str, Any]:
    """Pull pointing budget fields out of mr.pointing_budget. Never raises."""
    out: dict[str, Any] = {
        "pointing_accuracy_deg":    None,
        "pointing_requirement_deg": None,
        "margin_deg":               None,
        "within_limits":            None,
        "method":                   None,
    }
    try:
        pb = getattr(mr, "pointing_budget", None)
        if pb is None:
            return out
        out["pointing_accuracy_deg"]    = _safe_float(getattr(pb, "pointing_accuracy_deg", None))
        out["pointing_requirement_deg"] = _safe_float(getattr(pb, "pointing_requirement_deg", None))
        out["margin_deg"]               = _safe_float(getattr(pb, "margin_deg", None))
        wl = getattr(pb, "within_limits", None)
        out["within_limits"] = bool(wl) if wl is not None else None
        method = getattr(pb, "method", None)
        out["method"] = str(method) if method is not None else None
    except (AttributeError, TypeError):
        pass
    return out


def _extract_volume_budget(
    mr: Any,
    concept_data: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compute volume budget classification at export time.

    Reads architecture string from mr + (optional) concept arch_evidence to
    derive the constraint class per D-13..D-15. Returns a defensive default
    (design_variable) when concept_data is missing.

    Detection rule (D-14 + Pitfall 2 mitigation):
      host_constrained if architecture in {'stage_ride', 'hosted_iod',
                                            'hosted_cubelab_iod'}
                          OR arch_evidence.payload_bay_compatibility present
      bus_constrained  if architecture in {'free_flyer_tug', 'free_flyer_bus'}
      design_variable  otherwise (free_flyer_inhouse)
    """
    out: dict[str, Any] = {
        "constraint_class":  None,
        "payload_volume_m3": None,
        "claim":             None,
        "evidence_quality":  None,
    }
    try:
        arch = str(getattr(mr, "architecture", "") or "")
        if concept_data is None:
            # Defensive default per plan: design_variable when no concept data
            out["constraint_class"] = "design_variable"
            return out

        arch_evidence = (
            concept_data.get("arch_evidence", {})
            if isinstance(concept_data, dict) else {}
        )
        has_payload_bay_compat = (
            isinstance(arch_evidence, dict)
            and arch_evidence.get("payload_bay_compatibility") is not None
        )

        # Host-constrained: Stage_Ride and Hosted_IOD (canonical + legacy
        # the hosted compatibility key is 'hosted_cubelab_iod').
        if (
            arch in ("stage_ride", "hosted_iod", "hosted_cubelab_iod")
            or has_payload_bay_compat
        ):
            out["constraint_class"] = "host_constrained"
            if has_payload_bay_compat:
                pbc = arch_evidence["payload_bay_compatibility"]
                if isinstance(pbc, dict):
                    claim = pbc.get("claim")
                    out["claim"] = str(claim) if claim else None
                    eq = pbc.get("evidence_quality")
                    out["evidence_quality"] = str(eq) if eq else None
        elif arch in ("free_flyer_tug", "free_flyer_bus"):
            out["constraint_class"] = "bus_constrained"
        else:
            out["constraint_class"] = "design_variable"

        vehicle = (
            concept_data.get("vehicle", {})
            if isinstance(concept_data, dict) else {}
        )
        payload = vehicle.get("payload", {}) if isinstance(vehicle, dict) else {}
        out["payload_volume_m3"] = _safe_float(
            payload.get("volume_m3") if isinstance(payload, dict) else None
        )
    except (AttributeError, KeyError, TypeError):
        pass
    return out


def _extract_entry_analysis(mr: Any) -> dict[str, float | bool | str | None]:
    """Pull destructive-entry analysis fields from the destructive_entry segment.

    All values nullable; never raises.  Returns a flat dict for JSON serialisation
    (trajectory time-series is excluded — too large for the export snapshot).
    """
    out: dict[str, float | bool | str | None] = {
        "peak_decel_g":                    None,
        "peak_heating_rate_W_m2":          None,
        "heat_load_J":                     None,
        "ablated_mass_fraction":           None,
        "surviving_mass_kg":               None,
        "ground_impact_velocity_ms":       None,
        "expected_casualty_Ec":            None,
        "ec_mc_mean":                      None,
        "ec_mc_p95":                       None,
        # stability fields (None when cuboid geometry not provided)
        "stability_stable":                None,
        "stability_static_margin":         None,
        "stability_x_cp_m":               None,
        "stability_x_cg_m":               None,
        "stability_fidelity_caveat":       None,
        # Cd-band sensitivity fields
        "cd_band_heat_load_ratio":         None,
        "cd_band_peak_decel_ratio":        None,
    }
    try:
        segments = getattr(mr, "segments", None)
        if not segments:
            return out
        de_seg = segments.get("destructive_entry") if hasattr(segments, "get") else None
        if de_seg is None:
            return out
        scalar_keys = {
            "peak_decel_g", "peak_heating_rate_W_m2", "heat_load_J",
            "ablated_mass_fraction", "surviving_mass_kg",
            "ground_impact_velocity_ms", "expected_casualty_Ec",
        }
        for key in scalar_keys:
            out[key] = _safe_float(_segment_get(de_seg, key))
        # ec_mc_mean mirrors expected_casualty_Ec (already the MC mean after update)
        out["ec_mc_mean"] = out["expected_casualty_Ec"]
        out["ec_mc_p95"] = _safe_float(_segment_get(de_seg, "ec_mc_p95"))
        # Stability fields — read from nested stability_result on the entry_analysis object
        entry_result = _segment_get(de_seg, "entry_analysis")
        if entry_result is not None:
            sr = getattr(entry_result, "stability_result", None)
            if sr is not None:
                out["stability_stable"]          = bool(sr.stable)
                out["stability_static_margin"]   = _safe_float(sr.static_margin)
                out["stability_x_cp_m"]          = _safe_float(sr.x_cp_m)
                out["stability_x_cg_m"]          = _safe_float(sr.x_cg_m)
                out["stability_fidelity_caveat"] = str(sr.fidelity_caveat)
            cb = getattr(entry_result, "cd_band", None)
            if cb is not None:
                out["cd_band_heat_load_ratio"]   = _safe_float(cb.heat_load_ratio)
                out["cd_band_peak_decel_ratio"]  = _safe_float(cb.peak_decel_ratio)
    except (AttributeError, KeyError, TypeError):
        pass
    return out


def _build_architecture_budgets(
    nominal_results: dict[str, Any] | None,
    concept_by_arch_name: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Serialize per-architecture mass / power / link / conops budgets plus the
    four Phase 24 budget keys (cog, thermal, pointing, volume).

    Key is the MissionResults.tag (mission name from MISSION.yaml).
    Returns {} if nominal_results is None / empty / not a mapping.

    ``concept_by_arch_name`` maps an architecture key (typically the
    declared architecture key or the MissionResults tag) to the concept dict
    (e.g. from MissionConcept.model_dump()) — used solely by
    _extract_volume_budget to read arch_evidence.payload_bay_compatibility and
    vehicle.payload.volume_m3. When None, volume_budget falls back to a
    defensive default per architecture.

    Designed so the export never fails when a MissionResults is partial —
    every nested field defaults to None and every extraction is wrapped in
    try/except.
    """
    if not nominal_results or not hasattr(nominal_results, "items"):
        return {}
    out: dict[str, dict[str, Any]] = {}
    try:
        items = list(nominal_results.items())
    except (AttributeError, TypeError):
        return {}
    for tag, mr in items:
        if mr is None:
            continue
        try:
            arch_name = str(getattr(mr, "tag", None) or tag)
            # Resolve concept_data: try arch_name (tag) first, then
            # mr.architecture as a fallback (covers callers that key the
            # lookup by declared architecture key rather than tag).
            concept_data: dict[str, Any] | None = None
            if concept_by_arch_name is not None:
                concept_data = concept_by_arch_name.get(arch_name)
                if concept_data is None:
                    concept_data = concept_by_arch_name.get(
                        str(getattr(mr, "architecture", "") or "")
                    )
            out[arch_name] = {
                "mass_budget":      _extract_mass_budget(mr),
                "power_budget":     _extract_power_budget(mr),
                "link_budget":      _extract_link_budget(mr),
                "conops_segments":  _extract_conops_segments(mr),
                "cog_budget":       _extract_cog_budget(mr),         # Phase 24 / BUDGET-03
                "thermal_budget":   _extract_thermal_budget(mr),     # Phase 24 / BUDGET-02
                "pointing_budget":  _extract_pointing_budget(mr),    # Phase 24 / BUDGET-04
                "volume_budget":    _extract_volume_budget(mr, concept_data),  # Phase 24 / BUDGET-01
                "entry_analysis":   _extract_entry_analysis(mr),     # Hosted_IOD / NaturalDecay destructive entry
            }
        except (AttributeError, KeyError, TypeError):
            # Skip this architecture but keep going — export must not fail.
            continue
    return out


def assemble_export_v4(
    nominal_results: dict[str, Any],
    driver_closure_table: Any,
    catalogue_dir: Path = Path("data/catalogue"),
    outputs_dir: Path = Path("outputs"),
    export_path: Path = Path("outputs/whiteboard_export.json"),
    concept_by_arch_name: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble whiteboard_export.json v4.0 from live MissionResults + DriverClosureTable.

    Validates via Pydantic before write — raises ValidationError on schema violation.
    Not included in SHA-256 gate (timestamp_utc is non-deterministic).

    ``concept_by_arch_name`` (Phase 24 / Plan 24-06) maps architecture key →
    concept dict (e.g. MissionConcept.model_dump()), threaded through to
    _build_architecture_budgets so _extract_volume_budget can read
    arch_evidence.payload_bay_compatibility and vehicle.payload.volume_m3.
    Optional — when None, volume_budget falls back to a defensive default.
    """
    from dataclasses import asdict as _asdict  # noqa: PLC0415
    from process.arch_select import build_engagement_checklist, select_architecture  # noqa: PLC0415
    from process.gate import evaluate_srr_gate  # noqa: PLC0415

    selected_tag = select_architecture(driver_closure_table)
    selected_mr = nominal_results.get(selected_tag)

    # Count CLOSED/OPEN cells for selected architecture
    closed_cells = sum(
        1 for row in driver_closure_table.rows
        if row.cells.get(selected_tag) and row.cells[selected_tag].status == "CLOSED"
    )
    open_cells = sum(
        1 for row in driver_closure_table.rows
        if row.cells.get(selected_tag) and row.cells[selected_tag].status == "OPEN"
    )

    # trusted_picture
    nominal_total: float | None = None
    physics_feasible = False
    if selected_mr is not None:
        physics_feasible = bool(getattr(selected_mr, "physics_feasible", False))
        seg = (selected_mr.segments.get("entry")
               or selected_mr.segments.get("stage_disposal_ride"))
        if seg is not None:
            raw = seg.get("total_mass_kg") if hasattr(seg, "get") else getattr(seg, "total_mass_kg", None)
            nominal_total = float(raw) if raw is not None else None

    # gate_status derived from SRR gate criteria
    gate_readiness_list: list[dict[str, Any]] = []
    gate_status = "NOT_ASSESSED"
    if selected_mr is not None:
        gate_criteria = evaluate_srr_gate(selected_mr)
        gate_readiness_list = [_asdict(gc) for gc in gate_criteria]
        statuses = {gc.status for gc in gate_criteria}
        if "OPEN" in statuses:
            gate_status = "AMBER"
        elif all(s in ("CLOSED", "NOT_APPLICABLE") for s in statuses):
            gate_status = "GREEN"
        else:
            gate_status = "NOT_ASSESSED"

    trusted_picture = TrustedPicture(
        selected_scenario=_scenario_identity_for_legacy_architecture(selected_tag),
        nominal_total_mass_kg=nominal_total,
        physics_feasible=physics_feasible,
        open_cells=open_cells,
        closed_cells=closed_cells,
        gate_status=gate_status,
    )

    # this_lap: OPEN cells for selected architecture
    this_lap: list[dict[str, Any]] = []
    for row in driver_closure_table.rows:
        cell = row.cells.get(selected_tag)
        if cell and cell.status == "OPEN":
            this_lap.append({
                "driver": row.driver,
                "group": row.group,
                "value": cell.value,
                "evidence_type": cell.evidence_type,
            })

    # blockers: REQUIRED engagement items for selected architecture
    all_engagement = build_engagement_checklist(nominal_results)
    required_items = [
        item for item in all_engagement
        if item["engagement_status"] == "REQUIRED" and item["architecture"] == selected_tag
    ]
    blockers: list[dict[str, Any]] = [
        {"id": f"BLK-{i + 1:02d}", **item}
        for i, item in enumerate(required_items)
    ]

    # external_dependencies: SupplyRegistry suppliers for selected architecture
    external_dependencies: list[dict[str, Any]] = []
    try:
        from supply.registry import SupplyRegistry  # noqa: PLC0415
        if catalogue_dir.exists():
            registry = SupplyRegistry(catalogue_dir)
            for sup in registry.all_suppliers().values():
                external_dependencies.append({
                    "tag": sup.tag,
                    "entity": sup.entity,
                    "country": sup.country,
                    "status": sup.status.value,
                    "health": sup.health,
                })
    except Exception:  # noqa: BLE001
        pass

    snapshot_hash = _sha256_path(outputs_dir / "run_manifest.json")

    # Phase 22 Plan 01 Task 4 — per-architecture budget snapshot
    # Phase 24 Plan 06: thread concept_by_arch_name through so volume_budget
    # can read arch_evidence.payload_bay_compatibility + vehicle.payload.volume_m3.
    try:
        architecture_budgets = _build_architecture_budgets(
            nominal_results,
            concept_by_arch_name=concept_by_arch_name,
        )
    except Exception:  # noqa: BLE001  # export must never fail
        architecture_budgets = {}

    payload = ExportPayloadV4(
        schema_version="4.0",
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        snapshot_hash=snapshot_hash,
        trusted_picture=trusted_picture,
        this_lap=this_lap,
        blockers=blockers,
        gate_readiness=gate_readiness_list,
        external_dependencies=external_dependencies,
        architecture_budgets=architecture_budgets,
    )

    export_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.write_text(json.dumps(payload.model_dump(), sort_keys=True, indent=2))
    return payload.model_dump()


if __name__ == "__main__":
    raise SystemExit(
        "Compatibility export CLI path is retired. "
        "Use canonical pipeline export via `make run`."
    )
