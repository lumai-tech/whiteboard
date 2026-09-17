from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pandas as pd

from analyses.requirements_risk.requirements import generate_requirement
from schema.mission_model import MissionModel

OUTPUT_PATH = "outputs/requirements.json"

_OUTPUTS_DIR = Path("outputs")

# ECSS-compliant verification methods (REQS-02)
_ECSS_METHODS: tuple[str, ...] = ("Analysis", "Test", "Inspection", "Demonstration")

# Concept short-code map for PHYS-{short}-NNN stub IDs (D-04)
_CONCEPT_SHORT_CODES: dict[str, str] = {
    "Stage_Ride": "SR",
    "Free_Flyer": "FF",
}


def _short_code(concept: str) -> str:
    """Return short-code for stub ID. Stage_Ride → SR, Free_Flyer → FF, else first-2-uppercase."""
    return _CONCEPT_SHORT_CODES.get(concept, concept[:2].upper() if concept else "XX")


def _safe_float(val: Any) -> float:
    try:
        f = float(val)
        return f
    except (TypeError, ValueError):
        return float("nan")


def _is_finite(val: float) -> bool:
    """True if val is a finite (non-NaN, non-inf) float."""
    return not math.isnan(val) and not math.isinf(val)


def _placeholder_stub(
    stub_id: str,
    label: str,
    basis: str,
    level: str,
    source_step: str,
    verification_method: str,
) -> dict[str, Any]:
    """Build a not_computed stub when source data is missing or NaN (REQS-04)."""
    return {
        "id": stub_id,
        "statement": f"The system SHALL achieve {label} [TBD - source data not available].",
        "verification_method": verification_method,
        "basis": basis,
        "level": level,
        "source_step": source_step,
        "status": "not_computed",
        "auto_derived": True,
    }


def _load_json(filename: str) -> dict[str, Any] | None:
    path = _OUTPUTS_DIR / filename
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def _load_parquet(filename: str) -> pd.DataFrame | None:
    path = _OUTPUTS_DIR / filename
    if not path.exists():
        return None
    try:
        return pd.read_parquet(path)
    except (OSError, ValueError):
        return None


# Stub metadata used only by the all-9-placeholder loop (when nominal row missing for a concept)
_PHYS_STUB_META: list[tuple[str, str, str, str, str]] = [
    # (label, level, source_step, verification_method, basis_short)
    ("peak entry deceleration target",      "L1", "step_1", "Analysis",   "solution_space.parquet nominal peak_decel_g"),
    ("peak heat flux capability",           "L2", "step_1", "Analysis",   "entry_corridor.json sizing_trajectories.hf_sizing.heating_rate_W_m2"),
    ("minimum entry corridor width",        "L1", "step_1", "Analysis",   "entry_corridor.json corridor_width_deg"),
    ("terminal velocity P95 envelope",      "L1", "step_1", "Test",       "monte_carlo.parquet terminal_velocity_ms P95"),
    ("DRS deployment altitude floor",       "L2", "step_1", "Test",       "monte_carlo.parquet drs_deploy_alt_km P5"),
    ("landing ellipse 3σ radius bound", "L1", "step_1", "Analysis",  "monte_carlo.parquet sqrt(lat²+lon²).quantile(0.997)"),
    ("de-orbit ΔV budget",              "L2", "step_2", "Analysis",   "trade_study.json deorbit.<concept>.delta_v_total_ms"),
    ("ground contact duration floor",       "L2", "step_2", "Analysis",   "visibility.json min total_contact_min"),
    ("system mass vs entry mass budget",    "L1", "step_2", "Inspection", "solution_space.parquet nominal total_mass_kg vs entry_mass_kg"),
]


def _derive_physics_stubs(
    corridor_by_concept: Mapping[str, Mapping[str, Any]] | None = None,
    solution_space: pd.DataFrame | None = None,
) -> list[dict[str, Any]]:
    """Generate 9 physics-derived stubs per concept from pipeline outputs (D-04, REQS-01).

    Returns a list of dicts matching the AG Grid schema in
    app/views/technology_requirements.py::_tab_reqs (lines 1362-1377).

    NaN-safe (REQS-04): missing source fields produce status='not_computed'
    placeholder stubs rather than raising.

    `solution_space` is passed by the pipeline (TD-055): the parquet is published
    once, *after* this step, so reading it from disk here would consume a previous
    run's file. The path fallback remains for post-run callers, which legitimately
    read the finished artefact.

    `corridor_by_concept` must be keyed by *mission-concept* name — the same key the
    sweep rows use. There is **no disk fallback**, on purpose: the artefact on disk is
    keyed by *active-concept* name, so the `_load_json` path this replaces could never
    match the concepts this function iterates, and every corridor-derived stub
    recorded `not_computed` while the data existed (TD-058). Re-adding a fallback
    would silently restore that. Omitting the argument means "no corridor was
    produced", not "read it yourself". See `process.steps.concept_naming`; the
    pipeline always passes records, which `tests/test_run_corridor.py` enforces.
    """
    df = solution_space if solution_space is not None else _load_parquet("solution_space.parquet")
    if df is None or "scenario" not in df.columns:
        # No solution_space → cannot iterate concepts → no physics stubs
        print("requirements_gen: no solution space available — skipping physics stubs")
        return []

    corridor: Mapping[str, Any] = corridor_by_concept or {}
    mc = _load_parquet("monte_carlo.parquet")
    trade = _load_json("trade_study.json") or {}
    vis = _load_json("visibility.json") or {}

    stubs: list[dict[str, Any]] = []
    concepts = sorted(df["scenario"].unique().tolist())

    for concept in concepts:
        sc = _short_code(concept)
        nom_df = df[(df["scenario"] == concept) & (df.get("is_nominal", False) == True)]  # noqa: E712
        if len(nom_df) == 0:
            # No nominal row for this concept — emit all 9 as placeholders
            for i, (label, level, step, vmethod, basis_short) in enumerate(_PHYS_STUB_META, start=1):
                stubs.append(_placeholder_stub(
                    f"PHYS-{sc}-{i:03d}", label,
                    f"{basis_short} (concept={concept})", level, step, vmethod,
                ))
            continue
        nom = nom_df.iloc[0]

        # Stub 1: Peak deceleration (Analysis, L1, step_1)
        v = _safe_float(nom["peak_decel_g"])
        sid = f"PHYS-{sc}-001"
        if _is_finite(v):
            stubs.append({
                "id": sid,
                "statement": f"The system SHALL achieve peak entry deceleration ≤ {v:.1f} g for {concept} concept.",
                "verification_method": "Analysis",
                "basis": f"solution_space.parquet nominal peak_decel_g (concept={concept})",
                "level": "L1",
                "source_step": "step_1",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "peak entry deceleration target",
                "solution_space.parquet nominal peak_decel_g",
                "L1", "step_1", "Analysis",
            ))

        # Stub 2: TPS peak heat flux (Analysis, L2, step_1)
        sid = f"PHYS-{sc}-002"
        # `Mapping`, not `dict`. `EntryCorridorArtefact.record_for` returns a
        # MappingProxyType (the artefact is frozen), and its nested blocks are frozen
        # too, so an `isinstance(..., dict)` guard is False for every real record and
        # silently produced a not_computed stub. Same trap the Arc C3 review fixed in
        # run.py; this reader had not learned it.
        c_block = corridor.get(concept) if isinstance(corridor, Mapping) else None
        sizing = (c_block or {}).get("sizing_trajectories", {}) if isinstance(c_block, Mapping) else {}
        hf = sizing.get("hf_sizing", {}) if isinstance(sizing, Mapping) else {}
        hr_list = hf.get("heating_rate_W_m2", []) if isinstance(hf, Mapping) else []
        hf_max = max((_safe_float(x) for x in hr_list if _is_finite(_safe_float(x))), default=float("nan"))
        if _is_finite(hf_max):
            stubs.append({
                "id": sid,
                "statement": f"TPS SHALL withstand peak heat flux of {hf_max/1e6:.2f} MW/m² (HF sizing trajectory).",
                "verification_method": "Analysis",
                "basis": f"entry_corridor.json [{concept}].sizing_trajectories.hf_sizing.heating_rate_W_m2 (max)",
                "level": "L2",
                "source_step": "step_1",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "peak heat flux capability",
                f"entry_corridor.json [{concept}].sizing_trajectories.hf_sizing.heating_rate_W_m2",
                "L2", "step_1", "Analysis",
            ))

        # Stub 3: Entry corridor width (Analysis, L1, step_1)
        sid = f"PHYS-{sc}-003"
        cw = _safe_float((c_block or {}).get("corridor_width_deg")) if c_block else float("nan")
        if _is_finite(cw):
            stubs.append({
                "id": sid,
                "statement": f"Entry corridor width SHALL exceed {cw:.2f}° at MCR (binding constraints maintained).",
                "verification_method": "Analysis",
                "basis": f"entry_corridor.json [{concept}].corridor_width_deg",
                "level": "L1",
                "source_step": "step_1",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "minimum entry corridor width",
                f"entry_corridor.json [{concept}].corridor_width_deg",
                "L1", "step_1", "Analysis",
            ))

        # Stub 4: Terminal velocity P95 (Test, L1, step_1)
        sid = f"PHYS-{sc}-004"
        if mc is not None and "terminal_velocity_ms" in mc.columns and len(mc) > 0:
            tv = _safe_float(mc["terminal_velocity_ms"].quantile(0.95))
        else:
            tv = float("nan")
        if _is_finite(tv):
            stubs.append({
                "id": sid,
                "statement": f"Terminal velocity SHALL not exceed {tv:.1f} m/s (P95 across MC dispersions).",
                "verification_method": "Test",
                "basis": "monte_carlo.parquet terminal_velocity_ms P95",
                "level": "L1",
                "source_step": "step_1",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "terminal velocity P95 envelope",
                "monte_carlo.parquet terminal_velocity_ms P95",
                "L1", "step_1", "Test",
            ))

        # Stub 5: DRS deployment altitude P5 (Test, L2, step_1)
        sid = f"PHYS-{sc}-005"
        if mc is not None and "drs_deploy_alt_km" in mc.columns and len(mc) > 0:
            drs = _safe_float(mc["drs_deploy_alt_km"].quantile(0.05))
        else:
            drs = float("nan")
        if _is_finite(drs):
            stubs.append({
                "id": sid,
                "statement": f"DRS SHALL deploy at altitude ≥ {drs:.1f} km (P5 across MC dispersions).",
                "verification_method": "Test",
                "basis": "monte_carlo.parquet drs_deploy_alt_km P5",
                "level": "L2",
                "source_step": "step_1",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "DRS deployment altitude floor",
                "monte_carlo.parquet drs_deploy_alt_km P5",
                "L2", "step_1", "Test",
            ))

        # Stub 6: Landing ellipse 3sigma (Analysis, L1, step_1)
        sid = f"PHYS-{sc}-006"
        if (mc is not None and "touchdown_lat_offset_m" in mc.columns
                and "touchdown_lon_offset_m" in mc.columns and len(mc) > 0):
            radii = (mc["touchdown_lat_offset_m"]**2 + mc["touchdown_lon_offset_m"]**2)**0.5
            le = _safe_float(radii.quantile(0.997))
        else:
            le = float("nan")
        if _is_finite(le):
            stubs.append({
                "id": sid,
                "statement": f"Landing ellipse 3σ radius SHALL not exceed {le/1000:.2f} km from nominal touchdown.",
                "verification_method": "Analysis",
                "basis": "monte_carlo.parquet sqrt(touchdown_lat_offset²+touchdown_lon_offset²).quantile(0.997)",
                "level": "L1",
                "source_step": "step_1",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "landing ellipse 3σ radius bound",
                "monte_carlo.parquet sqrt(lat²+lon²).quantile(0.997)",
                "L1", "step_1", "Analysis",
            ))

        # Stub 7: De-orbit DeltaV (Analysis, L2, step_2)
        sid = f"PHYS-{sc}-007"
        deorbit_block = trade.get("deorbit", {}) if isinstance(trade, dict) else {}
        dv = _safe_float(deorbit_block.get(concept, {}).get("delta_v_total_ms")) if isinstance(deorbit_block, dict) else float("nan")
        if _is_finite(dv):
            stubs.append({
                "id": sid,
                "statement": f"De-orbit propulsion SHALL deliver ΔV ≥ {dv:.0f} m/s for {concept} concept.",
                "verification_method": "Analysis",
                "basis": f"trade_study.json deorbit.{concept}.delta_v_total_ms",
                "level": "L2",
                "source_step": "step_2",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "de-orbit ΔV budget",
                f"trade_study.json deorbit.{concept}.delta_v_total_ms",
                "L2", "step_2", "Analysis",
            ))

        # Stub 8: Ground contact (Analysis, L2, step_2)
        sid = f"PHYS-{sc}-008"
        vis_block = vis.get(concept, {}) if isinstance(vis, dict) else {}
        if isinstance(vis_block, dict) and vis_block:
            station_minutes = [
                _safe_float(s.get("total_contact_min"))
                for s in vis_block.values()
                if isinstance(s, dict)
            ]
            station_minutes = [x for x in station_minutes if _is_finite(x)]
            gc = min(station_minutes) if station_minutes else float("nan")
        else:
            gc = float("nan")
        if _is_finite(gc):
            stubs.append({
                "id": sid,
                "statement": f"Comms architecture SHALL achieve ground contact ≥ {gc:.1f} min per pass (worst-case station).",
                "verification_method": "Analysis",
                "basis": f"visibility.json [{concept}] min(total_contact_min) across stations",
                "level": "L2",
                "source_step": "step_2",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "ground contact duration floor",
                f"visibility.json [{concept}] min total_contact_min",
                "L2", "step_2", "Analysis",
            ))

        # Stub 9: Total system mass (Inspection, L1, step_2)
        sid = f"PHYS-{sc}-009"
        tm = _safe_float(nom["total_mass_kg"])
        em = _safe_float(nom["entry_mass_kg"])
        if _is_finite(tm) and _is_finite(em):
            stubs.append({
                "id": sid,
                "statement": (
                    f"Total system mass SHALL not exceed {em:.1f} kg (entry mass budget); "
                    f"current nominal: {tm:.1f} kg."
                ),
                "verification_method": "Inspection",
                "basis": f"solution_space.parquet nominal total_mass_kg vs entry_mass_kg (concept={concept})",
                "level": "L1",
                "source_step": "step_2",
                "status": "derived",
                "auto_derived": True,
            })
        else:
            stubs.append(_placeholder_stub(
                sid, "system mass vs entry mass budget",
                f"solution_space.parquet nominal total_mass_kg vs entry_mass_kg (concept={concept})",
                "L1", "step_2", "Inspection",
            ))

    return stubs


def run_requirements_gen(
    mission: MissionModel,
    corridor_by_concept: Mapping[str, Mapping[str, Any]] | None = None,
    solution_space: pd.DataFrame | None = None,
) -> None:
    """Derive L1 and L2 requirements from MISSION.yaml and write outputs/requirements.json.

    L1 requirements derive from the programme section.
    L2 requirements derive from each CTQ entry with parent_id = ctq.id.

    Args:
        mission: Validated MissionModel instance.
        corridor_by_concept: entry-corridor records keyed by mission-concept name,
            passed so this step neither re-reads a same-run artefact (ADR-0006
            rule 3) nor mis-keys it (TD-058). Never loaded from disk.
        solution_space: the in-memory sweep frame, passed by the pipeline so this
            step does not read a parquet that is published later in the run.

    Still loads three same-run artefacts off disk — `trade_study.json`,
    `visibility.json` and `monte_carlo.parquet` (TD-059). Those are the same rule-3
    class as the corridor read closed here, and are not fixed by this change.
    """
    reqs: list[dict[str, Any]] = []
    owner = "systems_engineer"

    # L1 requirements from programme section
    prog = mission.programme
    l1_entries: list[tuple[str, str, str, str]] = [
        ("L1-001", "Performance",
         f"The system SHALL support the {prog.phase.value} programme phase.",
         "Analysis"),
        ("L1-002", "Operational",
         f"The system SHALL achieve the gate target: {prog.gate_target}.",
         "Demonstration"),
    ]
    if prog.funding_envelope_GBP is not None:
        l1_entries.append((
            "L1-003", "Functional",
            f"The programme SHALL operate within a funding envelope of "
            f"£{prog.funding_envelope_GBP:,.0f}.",
            "Analysis",
        ))

    for req_id, req_type, text, v_method in l1_entries:
        r = generate_requirement(
            req_type=req_type,
            text=text,
            priority="SHALL",
            parent_id=None,
            verification_method=v_method,
            owner=owner,
            req_id=req_id,
            level=1,
        )
        reqs.append({**asdict(r), "type": r.req_type, "source": "programme"})

    # L2 requirements derived from CTQs
    _CTQ_OVERRIDES: dict[str, tuple[str, str]] = {  # noqa: N806  # local lookup table constant
        "Peak deceleration": ("Performance", "Test"),
        "Average power demand": ("Power", "Test"),
        "Terminal velocity": ("Performance", "Test"),
    }
    ctqs = mission.ctqs or []
    for ctq in ctqs:
        ctq_name = ctq.name
        req_type, v_method = _CTQ_OVERRIDES.get(ctq_name, ("Functional", "Analysis"))
        if ctq_name == "Peak deceleration":
            text = (
                f"The system SHALL demonstrate peak deceleration performance "
                f"consistent with CTQ-01 ({ctq.value} {ctq.unit or ''}).".strip()
            )
        elif ctq_name == "Average power demand":
            text = (
                f"The system SHALL consume no more than {ctq.value} "
                f"{ctq.unit or ''} average power (CTQ-02).".strip()
            )
        elif ctq_name == "Terminal velocity":
            text = (
                f"The system SHALL achieve a terminal velocity not exceeding "
                f"{ctq.value} {ctq.unit or ''} (CTQ-03).".strip()
            )
        else:
            text = f"The system SHALL satisfy CTQ {ctq.id}: {ctq.name}."

        req_id = f"L2-{ctq.id}-001"
        r = generate_requirement(
            req_type=req_type,
            text=text,
            priority="SHALL",
            parent_id=ctq.id,   # MUST equal ctq.id exactly (e.g. "CTQ-02")
            verification_method=v_method,
            owner=owner,
            req_id=req_id,
            level=2,
        )
        reqs.append({**asdict(r), "type": r.req_type, "source": "ctq"})

    # Phase 15 — append 9 physics-derived stubs per concept (REQS-01, REQS-04)
    physics_stubs = _derive_physics_stubs(corridor_by_concept, solution_space)
    reqs.extend(physics_stubs)

    output_path = Path(OUTPUT_PATH)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(reqs, indent=2, sort_keys=True))
    print(
        f"requirements_gen: wrote {len(reqs)} requirements to {OUTPUT_PATH} "
        f"(L1+L2: {len(reqs) - len(physics_stubs)}, physics-derived: {len(physics_stubs)})"
    )
