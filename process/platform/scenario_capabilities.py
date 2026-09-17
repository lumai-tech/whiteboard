"""Structural scenario architecture and declared native-input introspection."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from schema.scenario_model import ScenarioDefinition, TerminalDispositionKind


@dataclass(frozen=True)
class DeclaredInputSet:
    body_id: str
    phase_id: str
    input_set_id: str
    parameter_paths: tuple[str, ...]


_PROPAGATED_STATE_FIELDS = {
    "available_power_w",
    "battery_energy_wh",
    "mass_kg",
    "navigation_covariance_trace_m2",
    "thermal_energy_j",
}


def architecture_pattern(definition: ScenarioDefinition) -> str:
    """Classify mission architecture from declared topology and terminal paths."""
    kinds = {profile.kind for profile in definition.terminal_dispositions}
    separated = any(transition.kind == "separation" for transition in definition.transitions)
    if kinds == {TerminalDispositionKind.passive_decay}:
        return "passive_decay_mission"
    if kinds == {TerminalDispositionKind.burn_dictated_reentry}:
        return "burn_dictated_entry"
    if kinds == {TerminalDispositionKind.controlled_recovery}:
        return "integrated_controlled_recovery"
    if TerminalDispositionKind.controlled_recovery in kinds and separated:
        return "separated_controlled_recovery"
    return "mixed_terminal_paths"


def declared_input_sets(definition: ScenarioDefinition) -> tuple[DeclaredInputSet, ...]:
    """Expose scenario-owned analysis input sets without duplicating their values."""
    declared: list[DeclaredInputSet] = []
    for phase in definition.phases:
        for input_set_id, value in phase.state.items():
            if input_set_id in _PROPAGATED_STATE_FIELDS:
                continue
            declared.append(
                DeclaredInputSet(
                    body_id=phase.body_id,
                    phase_id=phase.id,
                    input_set_id=input_set_id,
                    parameter_paths=_leaf_paths(value),
                )
            )
    return tuple(declared)


def _leaf_paths(value: Any, prefix: str = "") -> tuple[str, ...]:
    if isinstance(value, dict):
        paths: list[str] = []
        for key in sorted(value):
            child_prefix = f"{prefix}.{key}" if prefix else str(key)
            paths.extend(_leaf_paths(value[key], child_prefix))
        return tuple(paths)
    if isinstance(value, (list, tuple)):
        if not value:
            return (prefix,)
        paths: list[str] = []
        for item in value:
            paths.extend(_leaf_paths(item, f"{prefix}[]"))
        return tuple(dict.fromkeys(paths))
    return (prefix,)
