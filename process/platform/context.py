from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from schema.analysis_contracts import AnalysisStackSpec
from schema.mission_model import MissionConcept, MissionModel
from schema.scenario_model import ScenarioFeature, TerminalDispositionProfile

from process.platform.data_access import CatalogueService
from process.platform.result_store import ResultStore


@dataclass(slots=True)
class AnalysisContext:
    mission: MissionModel
    concept: MissionConcept
    catalogue: CatalogueService
    stack: AnalysisStackSpec
    result_store: ResultStore
    mission_path: Path
    stack_path: Path
    run_settings: dict[str, Any] = field(default_factory=dict)
    scenario_features: frozenset[ScenarioFeature] = field(default_factory=frozenset)
    terminal_dispositions: tuple[TerminalDispositionProfile, ...] = ()

    @property
    def architecture(self) -> str:
        return str(self.concept.architecture)
