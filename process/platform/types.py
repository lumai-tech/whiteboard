from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from schema.analysis_contracts import AnalysisModuleSpec, AnalysisResultRecord

if TYPE_CHECKING:
    from process.platform.context import AnalysisContext


class AnalysisModule(Protocol):
    spec: AnalysisModuleSpec

    def applies_to(self, context: "AnalysisContext") -> bool:
        ...

    def evaluate(self, context: "AnalysisContext") -> AnalysisResultRecord:
        ...
