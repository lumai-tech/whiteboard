from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from analyses.base import LaunchIntegrationResult

_DEFAULT_PATH = Path("data/launch_integration/burden.yaml")


class LaunchIntegrationAnalysis:
    """Catalogue-backed launch integration analysis. Reads data/launch_integration/burden.yaml.

    Never reads arch_evidence — values come from the authored catalogue only (D-2).
    schedule_critical_path_weeks=None propagates from YAML null (free_flyer_bus).
    """

    def __init__(self, catalogue_path: Path = _DEFAULT_PATH) -> None:
        raw: dict[str, Any] = yaml.safe_load(catalogue_path.read_text())
        self._by_tag: dict[str, dict[str, Any]] = {
            entry["tag"]: entry for entry in raw["architectures"]
        }

    def evaluate(self, architecture_tag: str) -> LaunchIntegrationResult:
        entry = self._by_tag.get(architecture_tag)
        if entry is None:
            raise KeyError(f"No launch integration entry for tag '{architecture_tag}'")
        return LaunchIntegrationResult(
            nre_cost_gbp=entry["nre_cost_gbp"],
            schedule_critical_path_weeks=entry["schedule_critical_path_weeks"],
        )
