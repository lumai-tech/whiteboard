"""Compile scenario-owned phase topology into a deterministic ConOps projection."""

from __future__ import annotations

from dataclasses import dataclass

from schema.scenario_model import PhaseServices, RoleSet, ScenarioDefinition, ScenarioKey

_PHASE_LABELS = {
    "on_orbit": "On-orbit operations",
    "attached": "Attached operations",
    "deorbit_burn": "De-orbit burn",
    "entry": "Atmospheric entry",
    "descent": "Descent",
    "recovery": "Recovery",
    "disposal": "Disposal",
    "natural_decay": "Passive orbital decay",
}
_PHASE_TYPES = {
    "on_orbit": "operations",
    "attached": "operations",
    "deorbit_burn": "return",
    "entry": "return",
    "descent": "return",
    "recovery": "recovery",
    "disposal": "disposal",
    "natural_decay": "disposal",
}


@dataclass(frozen=True)
class CompiledConopsPhase:
    """One descriptor phase with no legacy-template aliases or inferred ownership."""

    phase_id: str
    label: str
    sequence_index: int
    body_id: str
    phase_kind: str
    predecessor_ids: tuple[str, ...]
    services: PhaseServices
    roles: RoleSet
    phase_type: str
    interface_focus: tuple[str, ...]
    duration_days: float | None
    timing_basis: str


@dataclass(frozen=True)
class CompiledConopsTransition:
    """One explicit graph transition retained for phase-predecessor interpretation."""

    transition_id: str
    transition_kind: str
    participant_ids: tuple[str, ...]
    predecessor_ids: tuple[str, ...]


@dataclass(frozen=True)
class CompiledScenarioConops:
    """Scenario-native topology ready for API projection without global templates."""

    scenario_key: ScenarioKey
    phases: tuple[CompiledConopsPhase, ...]
    transitions: tuple[CompiledConopsTransition, ...]


def compile_scenario_conops(definition: ScenarioDefinition) -> CompiledScenarioConops:
    """Compile exact descriptor topology and ownership into a stable ConOps model."""

    return CompiledScenarioConops(
        scenario_key=definition.key,
        phases=tuple(
            CompiledConopsPhase(
                phase_id=phase.id,
                label=f"{_PHASE_LABELS[phase.kind]} · {phase.body_id}",
                sequence_index=index,
                body_id=phase.body_id,
                phase_kind=phase.kind,
                predecessor_ids=phase.predecessors,
                services=phase.services,
                roles=phase.roles,
                phase_type=_PHASE_TYPES[phase.kind],
                interface_focus=_interface_focus(phase.kind, phase.services),
                duration_days=_declared_duration_days(phase.kind, phase.state),
                timing_basis=(
                    "duration-derived"
                    if _declared_duration_days(phase.kind, phase.state) is not None
                    else "ordinal-only"
                ),
            )
            for index, phase in enumerate(definition.phases)
        ),
        transitions=tuple(
            CompiledConopsTransition(
                transition_id=transition.id,
                transition_kind=transition.kind,
                participant_ids=transition.participants,
                predecessor_ids=transition.predecessors,
            )
            for transition in definition.transitions
        ),
    )


def _declared_duration_days(
    phase_kind: str,
    state: dict[str, object],
) -> float | None:
    if phase_kind != "on_orbit":
        return None
    value = state.get("science_duration_days")
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return float(value)


def _interface_focus(
    phase_kind: str,
    services: PhaseServices,
) -> tuple[str, ...]:
    focus: list[str] = ["thermal"]
    if services.power.kind != "none":
        focus.append("power")
    if services.data.kind != "none":
        focus.extend(("link", "data"))
    if phase_kind == "deorbit_burn":
        focus.extend(("deorbit", "timing"))
    if phase_kind in {"entry", "descent", "recovery", "disposal", "natural_decay"}:
        focus.append("safety")
    return tuple(dict.fromkeys(focus))
