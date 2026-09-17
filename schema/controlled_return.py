"""Typed cross-route decision evidence for one controlled-return body."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from schema.analysis_contracts import AnalysisStatus
from schema.scenario_context import Digest, ScenarioRunContext, StableId


class _StrictControlledReturnModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ControlledReturnEvidenceReference(_StrictControlledReturnModel):
    logical_output_id: StableId
    record_ids: tuple[StableId, ...] = Field(min_length=1)
    statuses: tuple[AnalysisStatus, ...] = Field(min_length=1)


class ControlledReturnPopulations(_StrictControlledReturnModel):
    """Explicit denominators; the correlated sample count is not a lineage count."""

    entry_descent_lineage_count: int = Field(ge=0)
    coupled_parent_lineage_count: int = Field(ge=0)
    coupled_sample_count: int = Field(ge=0)


class ControlledReturnRecovery(_StrictControlledReturnModel):
    area_id: StableId
    geometry_status: str = Field(min_length=1)
    authority: str | None = None
    containment_status: str = Field(min_length=1)
    confidence_level: float = Field(gt=0.5, lt=1.0)


class ControlledReturnDecisionEvidence(_StrictControlledReturnModel):
    """One descriptor-bound evidence group shared by decision-support routes."""

    schema_version: Literal["1.0"] = "1.0"
    authority: Literal["native"] = "native"
    run_context: ScenarioRunContext
    body_id: StableId
    terminal_disposition_result_id: StableId
    recovery_zone_ref: StableId
    evidence: tuple[ControlledReturnEvidenceReference, ...] = Field(min_length=1)
    populations: ControlledReturnPopulations
    recovery: ControlledReturnRecovery
    group_digest: Digest
    limitations: tuple[str, ...] = ()
