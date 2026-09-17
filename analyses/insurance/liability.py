from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import yaml

from analyses.base import InsuranceResult

_DEFAULT_PATH = Path("data/environments/population.yaml")
_RECOVERY_ARCHITECTURES = frozenset({"free_flyer_tug", "free_flyer_bus", "free_flyer_inhouse"})
_DEFAULT_1SIGMA_KM = 150.0  # until D-Orbit confirms targeting spec
_Pd = 1.0  # TPS-protected intact survival; not a discount factor


def _casualty_area_m2(diameter_m: float) -> float:
    """FAA AC 431.35-1 casualty area formula."""
    r_object = diameter_m / 2.0
    r_person = math.sqrt(0.6 / math.pi)  # ≈ 0.4370 m (0.6 m² human silhouette)
    return math.pi * (r_object + r_person) ** 2


def _worst_case_density_in_ellipse(
    zones: dict[str, Any],
    landing_ellipse_1sigma_km: float = _DEFAULT_1SIGMA_KM,
) -> float:
    """Bounding zone model: worst-case density within 3-sigma UTTR landing ellipse."""
    sigma3_km = 3.0 * landing_ellipse_1sigma_km
    uttr_zones = {zid: z for zid, z in zones.items() if zid.startswith("uttr")}
    candidates = [
        z["population_density_per_km2"]
        for z in uttr_zones.values()
        if z["radius_km"] <= sigma3_km
    ]
    if not candidates:
        return 0.0
    return float(max(candidates)) * 1e-6  # persons/km² → persons/m²


class InsuranceAnalysis:
    """Catalogue-backed insurance analysis with Ec = Pd × Ac × ρ_pop.

    Reads data/environments/population.yaml at construction.
    evaluate() never reads arch_evidence (D-2).
    Non-recovery architectures return expected_casualties_Ec=None.
    """

    def __init__(self, population_path: Path = _DEFAULT_PATH) -> None:
        raw: dict[str, Any] = yaml.safe_load(population_path.read_text())
        self._zones: dict[str, Any] = {z["id"]: z for z in raw["zones"]}

    def evaluate(self, architecture_tag: str, capsule_diameter_m: float = 0.75) -> InsuranceResult:
        if architecture_tag not in _RECOVERY_ARCHITECTURES:
            return InsuranceResult(expected_casualties_Ec=None)
        Ac = _casualty_area_m2(capsule_diameter_m)
        rho = _worst_case_density_in_ellipse(self._zones)
        Ec = _Pd * Ac * rho
        return InsuranceResult(
            third_party_liability_required=True,
            expected_casualties_Ec=Ec,
        )
