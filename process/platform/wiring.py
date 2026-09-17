"""Runtime enforcement for scenario-owned analysis wiring manifests."""
from __future__ import annotations

from schema.analysis_contracts import AnalysisStackSpec
from schema.scenario_model import ScenarioDefinition


def validate_execution_wiring(
    definition: ScenarioDefinition,
    stack: AnalysisStackSpec,
    *,
    enforce_module_ownership: bool = True,
) -> None:
    """Fail closed when a scenario's effective stack diverges from its manifest.

    This deliberately validates ownership after applying the scenario overlay.
    A manifest may only list modules the runner will actually evaluate; removing a
    singleton therefore becomes an explicit, testable contract change. This is a
    stack-selection invariant, not an assertion about an individual module's
    runtime ``valid``/``not_applicable`` result status.
    """
    if definition.wiring is None:
        return
    if not enforce_module_ownership:
        return
    effective_modules = set(stack.module_ids())
    active_modules = set(definition.wiring.active_modules)
    inactive_modules = set(definition.wiring.inactive_modules)
    if active_modules != effective_modules:
        missing = sorted(effective_modules - active_modules)
        unexpected = sorted(active_modules - effective_modules)
        raise ValueError(
            "scenario wiring active_modules does not match the effective stack; "
            f"missing={missing}, unexpected={unexpected}"
        )
    active_inactive_overlap = sorted(inactive_modules & effective_modules)
    if active_inactive_overlap:
        raise ValueError(
            "scenario wiring marks effective modules inactive: "
            f"{active_inactive_overlap}"
        )
