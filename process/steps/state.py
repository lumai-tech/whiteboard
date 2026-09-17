"""Explicit state categories used by extracted pipeline chains.

The pipeline deliberately keeps immutable run inputs, produced artefacts, and
the mutable status accumulator separate; see ADR-0006.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from schema.mission_model import MissionModel
    from supply.registry import SupplyRegistry


@dataclass(frozen=True)
class RunConfiguration:
    """Resolved command-line settings that influence a pipeline run."""

    workers: int
    scenario: str | None


@dataclass(frozen=True)
class RunInputs:
    """Read-only values constructed once for the pipeline run.

    The dataclass is intentionally frozen. Values which a step produces belong
    in an artefact, and reporting belongs in :class:`StepStatus`.
    """

    mission: MissionModel
    data: Mapping[str, Any]
    methods: Mapping[str, Any]
    registry: SupplyRegistry | None
    configuration: RunConfiguration


@dataclass
class StepStatus:
    """The pipeline's dedicated mutable status sink."""

    values: dict[str, str]

    def report(self, step: str, outcome: str) -> None:
        """Record the outcome reported by one step."""
        self.values[step] = outcome
