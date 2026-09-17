from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from analyses.base import OperationsResult

_DEFAULT_PATH = Path("data/operations/profiles.yaml")


class OperationsAnalysis:
    """Catalogue-backed operations analysis. Reads data/operations/profiles.yaml.

    Never reads arch_evidence — values come from the authored catalogue only (D-2).
    Null YAML values propagate as Python None (float|int|None fields) or False (bool fields).
    """

    def __init__(self, catalogue_path: Path = _DEFAULT_PATH) -> None:
        raw: dict[str, Any] = yaml.safe_load(catalogue_path.read_text())
        self._by_tag: dict[str, dict[str, Any]] = {
            entry["tag"]: entry for entry in raw["architectures"]
        }

    def evaluate(self, architecture_tag: str) -> OperationsResult:
        entry = self._by_tag.get(architecture_tag)
        if entry is None:
            raise KeyError(f"No operations entry for tag '{architecture_tag}'")
        return OperationsResult(
            commanding_authority=str(entry["commanding_authority"]),
            ground_station_model=str(entry["ground_station_model"]) if entry["ground_station_model"] is not None else "UNSET",
            contact_windows_per_day=entry["contact_windows_per_day"],
            anomaly_response_required=bool(entry["anomaly_response_required"] or False),
            team_headcount_fte=entry["team_headcount_fte"],
            recovery_vessel_required=bool(entry["recovery_vessel_required"] or False),
            recovery_lead_time_days=entry["recovery_lead_time_days"],
            ops_cost_gbp=entry["ops_cost_gbp"],
        )
