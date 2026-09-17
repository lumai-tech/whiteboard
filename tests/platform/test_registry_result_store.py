from __future__ import annotations

from dataclasses import dataclass

import pytest

from process.platform.registry import AnalysisRegistry
from process.platform.result_store import ResultStore
from schema.analysis_contracts import (
    AnalysisDomain,
    AnalysisFidelity,
    AnalysisModuleSpec,
    AnalysisResultRecord,
    AnalysisStatus,
)


@dataclass(frozen=True)
class _Module:
    spec: AnalysisModuleSpec

    def applies_to(self, context: object) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: object) -> AnalysisResultRecord:  # noqa: ARG002
        return AnalysisResultRecord(
            id=self.spec.outputs[0],
            module_id=self.spec.id,
            status=AnalysisStatus.valid,
        )


def _spec(module_id: str, output: str) -> AnalysisModuleSpec:
    return AnalysisModuleSpec(
        id=module_id,
        domain=AnalysisDomain.mission,
        discipline="unit",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        outputs=[output],
    )


def test_registry_rejects_duplicate_module_ids() -> None:
    module = _Module(_spec("mission.unit.low", "mission.unit"))
    registry = AnalysisRegistry([module])

    with pytest.raises(ValueError, match="duplicate analysis module id"):
        registry.register(module)


def test_registry_rejects_duplicate_output_providers() -> None:
    registry = AnalysisRegistry([_Module(_spec("mission.a.low", "mission.unit"))])

    with pytest.raises(ValueError, match="duplicate provider"):
        registry.register(_Module(_spec("mission.b.low", "mission.unit")))


def test_registry_reports_unresolved_outputs() -> None:
    registry = AnalysisRegistry()

    with pytest.raises(KeyError, match="no analysis module provides output"):
        registry.provider_for("mission.missing")


def test_result_store_round_trip(tmp_path) -> None:
    store = ResultStore(run_metadata={"run": "unit"}, stack_metadata={"stack": "unit"})
    store.add(AnalysisResultRecord(
        id="mission.unit",
        module_id="mission.unit.low",
        status=AnalysisStatus.valid,
        values={"answer": 42},
    ))
    path = tmp_path / "result_store.json"

    store.write_json(path)
    restored = ResultStore.load_json(path)

    assert restored.require("mission.unit").values["answer"] == 42
    assert restored.run_metadata["run"] == "unit"
