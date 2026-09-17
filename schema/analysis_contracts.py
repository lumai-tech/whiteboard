from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from schema.scenario_model import ScenarioFeature


class AnalysisDomain(str, Enum):
    mission = "mission"
    system = "system"
    regulatory = "regulatory"
    safety = "safety"
    programme = "programme"
    shared = "shared"


class AnalysisFidelity(str, Enum):
    screening = "screening"
    low = "low"
    medium = "medium"
    high = "high"
    external = "external"


class AnalysisStatus(str, Enum):
    valid = "valid"
    warning = "warning"
    failed = "failed"
    not_applicable = "not_applicable"
    not_run = "not_run"
    blocked = "blocked"
    unsupported = "unsupported"


class AnalysisModuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    domain: AnalysisDomain
    discipline: str
    fidelity: AnalysisFidelity
    version: str
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    capabilities: dict[str, bool] = Field(default_factory=dict)
    requires_features: set[ScenarioFeature] = Field(default_factory=set)


class AnalysisResultRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    module_id: str
    status: AnalysisStatus
    values: dict[str, Any] = Field(default_factory=dict)
    units: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)


class AnalysisStackSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    name: str = "default"
    selection_defaults: dict[str, Any] = Field(default_factory=dict)
    modules: dict[str, dict[str, str]] = Field(default_factory=dict)

    def module_ids(self) -> list[str]:
        ids: list[str] = []
        for domain in self.modules.values():
            ids.extend(domain.values())
        return ids


class ResultStorePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    run_metadata: dict[str, Any] = Field(default_factory=dict)
    stack_metadata: dict[str, Any] = Field(default_factory=dict)
    results: list[AnalysisResultRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
