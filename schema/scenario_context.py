"""Typed identity for workspace and isolated exploratory evidence runs."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
StableId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:._-]*$")]


class ScenarioRunContext(BaseModel):
    """Exact applicability boundary carried by a stored evidence group."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["active_workspace", "exploratory_child"]
    run_id: StableId
    scenario_key: StableId
    scenario_configuration: StableId | None = None
    body_id: StableId | None = None
    parent_run_id: StableId | None = None
    selection_digest: Digest
    dependency_digests: tuple[Digest, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _require_scope_specific_identity(self) -> ScenarioRunContext:
        if self.kind == "exploratory_child" and self.body_id is None:
            raise ValueError("exploratory child context requires body_id")
        if self.kind == "active_workspace" and self.scenario_configuration is None:
            raise ValueError("active workspace context requires scenario_configuration")
        return self
