"""Step 4 subsystem CER / analogy cost functions (Phase 27 / STEP4-01).

Pure functions — no I/O, no pipeline state, no Dash.

Public API:
  compute_sscm_by_subsystem(row, subsystem_manifest, cost_rates) -> list[SubsystemCERResult]
  compute_analogy_estimate(subsystem, mass_kg, hf) -> float
  compute_learning_curve(cost_unit1, n, lc) -> float
  compute_programme_wraps(hardware_cost, wraps) -> ProgrammeWrapResult
  compute_analogy_heuristic(total_mass_kg, tier, fx_to_gbp) -> AnalogyHeuristicResult
"""
from __future__ import annotations

import math
from typing import Any

from analyses.types import AnalogyHeuristicResult, ProgrammeWrapResult, SubsystemCERResult

_FX_USD_TO_GBP_DEFAULT: float = 0.80
_KUSD_TO_GBP: float = 1000.0 * _FX_USD_TO_GBP_DEFAULT

# $/kg heuristic tiers (industry calibration — tech_demo for Hosted_IOD)
_ANALOGY_TIERS: dict[str, float] = {
    "tech_demo": 50_000.0,
    "operational": 300_000.0,
    "exploration": 2_000_000.0,
}


def compute_sscm_by_subsystem(
    row: dict[str, Any],
    subsystem_manifest: list[Any],
    cost_rates: dict[str, Any],
) -> list[SubsystemCERResult]:
    """Iterate subsystem_manifest from MISSION.yaml cost_rates_GBP.subsystem_manifest.

    For each SubsystemSpec:
      - sscm pathway:   cost = cer_a_kusd × mass^cer_b × hf × fx_to_GBP
      - analogy pathway: cost = analogy_cost_GBP_per_kg × mass_kg × hf

    mass_kg = row[spec.mass_driver_column]; 0.0 when column absent (graceful degradation).
    """
    fx = float(cost_rates.get("fx_usd_to_gbp", _FX_USD_TO_GBP_DEFAULT))
    results: list[SubsystemCERResult] = []

    for spec in subsystem_manifest:
        name = spec.name if hasattr(spec, "name") else spec.get("name", "")
        col = spec.mass_driver_column if hasattr(spec, "mass_driver_column") else spec.get("mass_driver_column", "")
        hf = float(spec.hf if hasattr(spec, "hf") else spec.get("hf", 1.0))
        pathway = spec.pathway if hasattr(spec, "pathway") else spec.get("pathway", "sscm")
        mass_kg = float(row.get(col, 0.0))

        if pathway == "sscm":
            cer_a = float(spec.cer_a_kusd if hasattr(spec, "cer_a_kusd") else spec.get("cer_a_kusd", 0.0) or 0.0)
            cer_b = float(spec.cer_b if hasattr(spec, "cer_b") else spec.get("cer_b", 1.0) or 1.0)
            if mass_kg > 0.0 and cer_a > 0.0:
                cost_gbp = cer_a * (mass_kg ** cer_b) * hf * fx * _KUSD_TO_GBP / _FX_USD_TO_GBP_DEFAULT
                # cer_a is in k-USD → multiply by 1000 for USD, then by fx for GBP
                # simplified: cer_a_kusd × 1000 × fx_usd_to_gbp = cer_a_kusd × fx × 1000
                cost_gbp = cer_a * 1000.0 * (mass_kg ** cer_b) * hf * fx
            else:
                cost_gbp = 0.0
        else:  # analogy
            per_kg = float(
                spec.analogy_cost_GBP_per_kg
                if hasattr(spec, "analogy_cost_GBP_per_kg")
                else spec.get("analogy_cost_GBP_per_kg", 0.0) or 0.0
            )
            cost_gbp = per_kg * mass_kg * hf

        results.append(SubsystemCERResult(
            subsystem=name,
            mass_kg=mass_kg,
            hf=hf,
            cer_cost_GBP=cost_gbp,
            pathway=pathway,
        ))

    return results


def compute_analogy_estimate(
    subsystem: str,
    mass_kg: float,
    hf: float,
    analogy_costs: dict[str, float] | None = None,
) -> float:
    """Analogy estimate for novel elements not covered by SSCM calibration.

    Default rates:
      TPS / HARLEM:    £45k/kg (EDL ablator analogy)
      Survival unit:   £30k/kg (structured chassis + qualification)
    """
    defaults: dict[str, float] = {
        "tps": 45_000.0,
        "harlem": 45_000.0,
        "survival_unit": 30_000.0,
    }
    if analogy_costs:
        defaults.update(analogy_costs)
    rate = defaults.get(subsystem.lower(), 30_000.0)
    return rate * mass_kg * hf


def compute_learning_curve(cost_unit1: float, n: int, lc: float = 0.85) -> float:
    """Wright's Law Nth-unit cost.

    Cost_N = Cost_1 × N^(log(lc) / log(2))
    lc = 0.85 → 15% cost reduction per doubling of cumulative units.
    """
    if n <= 1:
        return cost_unit1
    return cost_unit1 * (n ** (math.log(lc) / math.log(2)))


def compute_programme_wraps(
    hardware_cost: float,
    wraps: Any,
) -> ProgrammeWrapResult:
    """Compute SE&I / PM / PA / ATLO wrap costs as % of hardware cost.

    wraps may be a ProgrammeWraps Pydantic model or a plain dict.
    """
    def _pct(key: str, default: float = 10.0) -> float:
        if hasattr(wraps, key):
            return float(getattr(wraps, key))
        return float(wraps.get(key, default)) if isinstance(wraps, dict) else default

    sei = hardware_cost * _pct("sei_pct", 15.0) / 100.0
    pm = hardware_cost * _pct("pm_pct", 10.0) / 100.0
    pa = hardware_cost * _pct("pa_pct", 8.0) / 100.0
    atlo = hardware_cost * _pct("atlo_pct", 12.0) / 100.0
    return ProgrammeWrapResult(
        sei_GBP=sei,
        pm_GBP=pm,
        pa_GBP=pa,
        atlo_GBP=atlo,
        total_wrap_GBP=sei + pm + pa + atlo,
    )


def compute_analogy_heuristic(
    total_mass_kg: float,
    tier: str,
    fx_to_gbp: float = _FX_USD_TO_GBP_DEFAULT,
) -> AnalogyHeuristicResult:
    """System-level $/kg heuristic check (reconciliation sanity only).

    Tiers: "tech_demo" $50k/kg, "operational" $300k/kg, "exploration" $2M/kg.
    Cost split: 50% labour, 25% materials, 25% external services.
    """
    usd_per_kg = _ANALOGY_TIERS.get(tier, _ANALOGY_TIERS["tech_demo"])
    cost_usd = usd_per_kg * total_mass_kg
    cost_gbp = cost_usd * fx_to_gbp
    return AnalogyHeuristicResult(
        tier=tier,
        cost_gbp=cost_gbp,
        labour_gbp=cost_gbp * 0.50,
        materials_gbp=cost_gbp * 0.25,
        services_gbp=cost_gbp * 0.25,
    )
