from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from analyses.base import RegulatoryResult

_DEFAULT_PATH = Path("data/regulatory/checklist.yaml")


class RegulatoryAnalysis:
    """Catalogue-backed regulatory analysis. Reads data/regulatory/checklist.yaml.

    Never reads arch_evidence — values come from the authored catalogue only (D-2).
    Null YAML values propagate as Python None (int|None fields) or False (bool fields).
    """

    def __init__(self, catalogue_path: Path = _DEFAULT_PATH) -> None:
        raw: dict[str, Any] = yaml.safe_load(catalogue_path.read_text())
        self._by_tag: dict[str, dict[str, Any]] = {
            entry["tag"]: entry for entry in raw["architectures"]
        }

    def evaluate(self, architecture_tag: str) -> RegulatoryResult:
        entry = self._by_tag.get(architecture_tag)
        if entry is None:
            raise KeyError(f"No regulatory entry for tag '{architecture_tag}'")
        return RegulatoryResult(
            operator_licence_required=bool(entry["operator_licence_required"] or False),
            operator_licence_lead_weeks=entry["operator_licence_lead_weeks"],
            ofcom_filing_required=bool(entry["ofcom_filing_required"] or False),
            ofcom_lead_weeks=entry["ofcom_lead_weeks"],
            caa_reentry_approval_required=bool(entry["caa_reentry_approval_required"] or False),
            caa_lead_weeks=entry["caa_lead_weeks"],
            debris_mitigation_responsibility=str(entry["debris_mitigation_responsibility"]),
            biological_export_required=bool(entry["biological_export_required"] or False),
            itar_ear_exposure=str(entry["itar_ear_exposure"]),
            regulatory_critical_path_weeks=entry["regulatory_critical_path_weeks"],
        )
