"""Strict, execution-neutral scenario models for scenario compilation.

These types intentionally contain no imports from missions, analyses, or process.
They describe scenario identity, typed phase topology, services, success evidence,
and external dependencies; compatibility projections adapt them to legacy mission
contracts separately.  P2.0 validates the graph declaration but does not execute it.
"""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _StrictScenarioModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScenarioKey(_StrictScenarioModel):
    slug: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    configuration: str = Field(min_length=1)


class ScenarioFeature(str, Enum):
    """Structural facts available to feature-gated analysis modules."""

    has_separation = "has_separation"
    has_recovery = "has_recovery"
    has_entry = "has_entry"
    is_multibody = "is_multibody"
    uses_host_regulated_thermal = "uses_host_regulated_thermal"
    uses_provider_supplied_service = "uses_provider_supplied_service"
    uses_free_surface_thermal = "uses_free_surface_thermal"
    uses_onboard_power = "uses_onboard_power"


class PropagatedBody(_StrictScenarioModel):
    kind: Literal["propagated"] = "propagated"
    id: str = Field(min_length=1)
    role: str = Field(min_length=1)


class ExternalAsset(_StrictScenarioModel):
    kind: Literal["external"] = "external"
    id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    interface_state_ref: str | None = Field(default=None, min_length=1)


ScenarioBody = Annotated[PropagatedBody | ExternalAsset, Field(discriminator="kind")]


class BodyPhase(_StrictScenarioModel):
    id: str = Field(min_length=1)
    body_id: str = Field(min_length=1)
    kind: Literal[
        "on_orbit",
        "attached",
        "deorbit_burn",
        "entry",
        "descent",
        "recovery",
        "disposal",
        "natural_decay",
    ]
    predecessors: tuple[str, ...] = ()
    services: PhaseServices
    roles: RoleSet
    state: dict[str, object] = Field(default_factory=dict)


class TransitionEvent(_StrictScenarioModel):
    id: str = Field(min_length=1)
    kind: Literal["separation", "release", "staging"]
    participants: tuple[str, ...] = Field(min_length=2)
    predecessors: tuple[str, ...] = ()
    parameters: dict[str, object] = Field(default_factory=dict)


class _ServiceBinding(_StrictScenarioModel):
    provider: str | None = Field(default=None, min_length=1)
    parameters: dict[str, object] = Field(default_factory=dict)


class EnvironmentService(_ServiceBinding):
    kind: Literal["on_orbit_flux", "aeroheating", "attached_shroud", "ground"]


class ThermalBoundaryService(_ServiceBinding):
    kind: Literal["host_regulated", "free_surface_flux", "provider_supplied"]


class PowerService(_ServiceBinding):
    kind: Literal[
        "host_provided",
        "provider_supplied",
        "solar_battery",
        "primary_battery",
        "none",
    ]


class DataService(_ServiceBinding):
    kind: Literal["nominal_downlink", "store_and_forward", "blackout_telemetry", "none"]


class PhaseServices(_StrictScenarioModel):
    environment: EnvironmentService
    thermal_boundary: ThermalBoundaryService
    power: PowerService
    data: DataService


class RoleSet(_StrictScenarioModel):
    owner: str = Field(min_length=1)
    operator: str = Field(min_length=1)
    manoeuvre_executor: str = Field(min_length=1)
    licence_holder: str = Field(min_length=1)


class ScenarioPolicy(_StrictScenarioModel):
    reuse: bool = False
    return_objective: Literal["none", "data", "object"] = "none"


class ConopsTraceBinding(_StrictScenarioModel):
    """Declared attachment of one system trace row to resolved ConOps phases."""

    trace_key: str = Field(min_length=1)
    phase_ids: tuple[str, ...] = Field(min_length=1)


class TerminalDispositionKind(str, Enum):
    """Declared terminal behaviour for one propagated body and terminal path."""

    controlled_recovery = "controlled_recovery"
    passive_decay = "passive_decay"
    burn_dictated_reentry = "burn_dictated_reentry"


class TerminalDispositionProfile(_StrictScenarioModel):
    """Versioned terminal disposition attached to a body-owned graph node."""

    body_id: str = Field(min_length=1)
    terminal_node_id: str = Field(min_length=1)
    kind: TerminalDispositionKind
    evidence_version: str = Field(default="1.0", min_length=1)
    recovery_zone_ref: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _validate_recovery_reference(self) -> TerminalDispositionProfile:
        if self.kind is TerminalDispositionKind.controlled_recovery:
            if self.recovery_zone_ref is None:
                raise ValueError("controlled_recovery requires recovery_zone_ref")
        elif self.recovery_zone_ref is not None:
            raise ValueError("only controlled_recovery may declare recovery_zone_ref")
        return self


class NativeOutputBinding(_StrictScenarioModel):
    """Map a legacy claim output to native scenario evidence records."""

    output_id: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class NativeOutputContract(_StrictScenarioModel):
    """Outputs promised by native handlers and the scenario-summary projection."""

    bindings: tuple[NativeOutputBinding, ...] = ()

    @model_validator(mode="after")
    def _validate_unique_outputs(self) -> NativeOutputContract:
        output_ids = [binding.output_id for binding in self.bindings]
        if len(output_ids) != len(set(output_ids)):
            raise ValueError("native_output_contract contains duplicate output IDs")
        return self

    def evidence_ids_for(self, output_id: str) -> tuple[str, ...] | None:
        for binding in self.bindings:
            if binding.output_id == output_id:
                return binding.evidence_ids
        return None


class LegacyAdapterContract(_StrictScenarioModel):
    """Explicit temporary adapters permitted for an unmigrated scenario."""

    adapters: tuple[Literal["controlled_return_v1"], ...] = ()

    @model_validator(mode="after")
    def _validate_unique_adapters(self) -> LegacyAdapterContract:
        if len(self.adapters) != len(set(self.adapters)):
            raise ValueError("legacy_adapter_contract contains duplicate adapter IDs")
        return self

    def permits(self, adapter_id: str) -> bool:
        return adapter_id in self.adapters


class WiringBodyDisposition(_StrictScenarioModel):
    """The terminal disposition which a scenario wiring entry is accountable for."""

    body_id: str = Field(min_length=1)
    kind: TerminalDispositionKind


class WiringCriticalPathEdge(_StrictScenarioModel):
    """A declared evidence producer-to-consumer path."""

    producer: str = Field(min_length=1)
    consumer: str = Field(min_length=1)


class WiringForbiddenBinding(_StrictScenarioModel):
    """A value which must never be supplied to the named body's execution path."""

    body_id: str = Field(min_length=1)
    prohibited_input_ref: str = Field(min_length=1)


class WiringSurfaceBinding(_StrictScenarioModel):
    """Bind scenario evidence to a named product surface."""

    evidence_id: str = Field(min_length=1)
    surface: str = Field(min_length=1)


class ScenarioWiringManifest(_StrictScenarioModel):
    """Effective-stack ownership and presentation contract for one scenario.

    ``active_modules`` and ``inactive_modules`` describe module selection after
    a scenario overlay, not per-run result status.  Applicability can depend on
    catalogue data and runtime inputs; it must not be inferred from this static
    manifest until a separate runtime-status contract is introduced.
    """

    body_dispositions: tuple[WiringBodyDisposition, ...] = Field(min_length=1)
    active_modules: tuple[str, ...] = ()
    inactive_modules: tuple[str, ...] = ()
    critical_path: tuple[WiringCriticalPathEdge, ...] = Field(min_length=1)
    forbidden_bindings: tuple[WiringForbiddenBinding, ...] = ()
    surfaces: tuple[WiringSurfaceBinding, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_manifest(self) -> ScenarioWiringManifest:
        for label, values in (
            ("body_dispositions", [item.body_id for item in self.body_dispositions]),
            ("active_modules", list(self.active_modules)),
            ("inactive_modules", list(self.inactive_modules)),
            ("forbidden_bindings", [item.body_id for item in self.forbidden_bindings]),
            ("surfaces", [item.evidence_id for item in self.surfaces]),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"wiring.{label} contains duplicates")
        overlap = set(self.active_modules) & set(self.inactive_modules)
        if overlap:
            raise ValueError(
                "wiring active_modules and inactive_modules overlap: "
                f"{sorted(overlap)}"
            )
        return self


class ExternalDependency(_StrictScenarioModel):
    id: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    obligation: str = Field(min_length=1)
    governs: tuple[str, ...] = Field(min_length=1)
    status: Literal["committed", "planned", "unproven"]
    evidence_ref: str = Field(min_length=1)
    affected_claims: tuple[str, ...] = Field(min_length=1)
    contingency: str = Field(min_length=1)


class SuccessClaim(_StrictScenarioModel):
    id: str = Field(min_length=1)
    required_outputs: tuple[str, ...] = ()


class NotApplicableClaim(_StrictScenarioModel):
    claim_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class SuccessModel(_StrictScenarioModel):
    claims: tuple[SuccessClaim, ...]
    required_claim_ids: tuple[str, ...] = ()
    alternative_claim_groups: tuple[tuple[str, ...], ...] = ()
    not_applicable: tuple[NotApplicableClaim, ...] = ()

    @model_validator(mode="after")
    def _validate_claim_algebra(self) -> SuccessModel:
        claim_ids = [claim.id for claim in self.claims]
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("claims contains duplicate IDs")
        known = set(claim_ids)
        na_ids = [entry.claim_id for entry in self.not_applicable]
        if len(na_ids) != len(set(na_ids)):
            raise ValueError("not_applicable contains duplicate claim IDs")
        unknown = (set(self.required_claim_ids) | set(na_ids)) - known
        if unknown:
            raise ValueError(f"claim references do not exist: {sorted(unknown)}")
        if set(self.required_claim_ids) & set(na_ids):
            raise ValueError("a required claim cannot be not_applicable")
        outputless_active_claims = {
            claim.id for claim in self.claims if not claim.required_outputs
        } - set(na_ids)
        if outputless_active_claims:
            raise ValueError(
                "only an explicitly not_applicable claim may omit required_outputs: "
                f"{sorted(outputless_active_claims)}"
            )
        for group in self.alternative_claim_groups:
            if not group:
                raise ValueError("alternative claim groups cannot be empty")
            missing = set(group) - known
            if missing:
                raise ValueError(f"alternative claim references do not exist: {sorted(missing)}")
            if set(group) & set(na_ids):
                raise ValueError("an alternative claim cannot be not_applicable")
        return self


class ScenarioDefinition(_StrictScenarioModel):
    key: ScenarioKey
    bodies: tuple[ScenarioBody, ...]
    phases: tuple[BodyPhase, ...]
    transitions: tuple[TransitionEvent, ...] = ()
    onboard_capability: dict[str, object] = Field(default_factory=dict)
    policy: ScenarioPolicy = Field(default_factory=ScenarioPolicy)
    conops_trace_bindings: tuple[ConopsTraceBinding, ...] = ()
    terminal_dispositions: tuple[TerminalDispositionProfile, ...] = ()
    native_output_contract: NativeOutputContract = Field(default_factory=NativeOutputContract)
    legacy_adapter_contract: LegacyAdapterContract = Field(
        default_factory=LegacyAdapterContract
    )
    wiring: ScenarioWiringManifest | None = None
    dependencies: tuple[ExternalDependency, ...] = ()
    success: SuccessModel

    @model_validator(mode="after")
    def _validate_topology(self) -> ScenarioDefinition:
        body_ids = [body.id for body in self.bodies]
        phase_ids = [phase.id for phase in self.phases]
        transition_ids = [transition.id for transition in self.transitions]
        dependency_ids = [dependency.id for dependency in self.dependencies]
        for label, values in (
            ("bodies", body_ids),
            ("phases", phase_ids),
            ("transitions", transition_ids),
            ("dependencies", dependency_ids),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"{label} contains duplicate IDs")
        node_ids = phase_ids + transition_ids
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("phases and transitions must have globally unique IDs")
        unknown_bodies = {phase.body_id for phase in self.phases} - set(body_ids)
        if unknown_bodies:
            raise ValueError(f"phases reference unknown bodies: {sorted(unknown_bodies)}")
        known_bodies = set(body_ids)
        external_body_ids = {
            body.id for body in self.bodies if isinstance(body, ExternalAsset)
        }
        propagated_external_bodies = {
            phase.body_id for phase in self.phases
        } & external_body_ids
        if propagated_external_bodies:
            raise ValueError(
                "phases cannot propagate external bodies: "
                f"{sorted(propagated_external_bodies)}"
            )
        for phase in self.phases:
            providers = {
                binding.provider
                for binding in (
                    phase.services.environment,
                    phase.services.thermal_boundary,
                    phase.services.power,
                    phase.services.data,
                )
                if binding.provider is not None
            }
            missing_providers = providers - known_bodies
            if missing_providers:
                raise ValueError(
                    f"phase {phase.id!r} services reference unknown providers: "
                    f"{sorted(missing_providers)}"
                )
        known_nodes = set(node_ids)
        disposition_keys = [
            (profile.body_id, profile.terminal_node_id)
            for profile in self.terminal_dispositions
        ]
        if len(disposition_keys) != len(set(disposition_keys)):
            raise ValueError("terminal_dispositions contains duplicate body/terminal-node pairs")
        trace_keys = [binding.trace_key for binding in self.conops_trace_bindings]
        if len(trace_keys) != len(set(trace_keys)):
            raise ValueError("conops_trace_bindings contains duplicate trace_key values")
        for profile in self.terminal_dispositions:
            if profile.body_id not in known_bodies:
                raise ValueError(
                    f"terminal disposition references unknown body {profile.body_id!r}"
                )
            if profile.terminal_node_id not in known_nodes:
                raise ValueError(
                    "terminal disposition references unknown node "
                    f"{profile.terminal_node_id!r}"
                )
            terminal_phase = next(
                (phase for phase in self.phases if phase.id == profile.terminal_node_id),
                None,
            )
            if terminal_phase is None or terminal_phase.body_id != profile.body_id:
                raise ValueError(
                    "terminal disposition terminal node must be a phase owned by its body"
                )
        if self.wiring is not None:
            declared_wiring_dispositions = {
                item.body_id: item.kind for item in self.wiring.body_dispositions
            }
            terminal_wiring_dispositions = {
                item.body_id: item.kind for item in self.terminal_dispositions
            }
            if declared_wiring_dispositions != terminal_wiring_dispositions:
                raise ValueError(
                    "wiring.body_dispositions must exactly match terminal_dispositions"
                )
            non_recovery_bodies = {
                item.body_id
                for item in self.terminal_dispositions
                if item.kind is not TerminalDispositionKind.controlled_recovery
            }
            guarded_bodies = {item.body_id for item in self.wiring.forbidden_bindings}
            if guarded_bodies != non_recovery_bodies:
                raise ValueError(
                    "wiring.forbidden_bindings must cover exactly the non-recovery terminal bodies"
                )
            for binding in self.wiring.forbidden_bindings:
                if binding.prohibited_input_ref != "recovery_zone.centre_lat_deg":
                    raise ValueError(
                        "wiring forbidden bindings must prohibit recovery_zone.centre_lat_deg"
                    )
        predecessor_map = {
            node.id: node.predecessors for node in (*self.phases, *self.transitions)
        }
        for node_id, predecessors in predecessor_map.items():
            if len(predecessors) != len(set(predecessors)):
                raise ValueError(f"node {node_id!r} contains duplicate predecessors")
            missing = set(predecessors) - known_nodes
            if missing:
                raise ValueError(f"node {node_id!r} references unknown predecessors: {sorted(missing)}")
            if node_id in predecessors:
                raise ValueError(f"node {node_id!r} cannot precede itself")
        for event in self.transitions:
            if len(event.participants) != len(set(event.participants)):
                raise ValueError(f"transition {event.id!r} contains duplicate participants")
            missing = set(event.participants) - known_bodies
            if missing:
                raise ValueError(f"transition {event.id!r} references unknown participants: {sorted(missing)}")
        _assert_acyclic(predecessor_map)
        claim_ids = {claim.id for claim in self.success.claims}
        for dependency in self.dependencies:
            if dependency.provider not in known_bodies:
                raise ValueError(
                    f"dependency {dependency.id!r} references unknown provider "
                    f"{dependency.provider!r}"
                )
            missing_nodes = set(dependency.governs) - known_nodes
            if missing_nodes:
                raise ValueError(
                    f"dependency {dependency.id!r} governs unknown nodes: {sorted(missing_nodes)}"
                )
            missing_claims = set(dependency.affected_claims) - claim_ids
            if missing_claims:
                raise ValueError(
                    f"dependency {dependency.id!r} affects unknown claims: {sorted(missing_claims)}"
                )
        if self.native_output_contract.evidence_ids_for("safety.landing_containment"):
            controlled_profiles = [
                profile
                for profile in self.terminal_dispositions
                if profile.kind is TerminalDispositionKind.controlled_recovery
            ]
            recovery_area_ids = {
                str(recovery_area["area_id"])
                for phase in self.phases
                if isinstance(
                    geographic_descent := phase.state.get("geographic_descent"),
                    dict,
                )
                and isinstance(
                    recovery_area := geographic_descent.get("recovery_area"),
                    dict,
                )
                and isinstance(recovery_area.get("area_id"), str)
                and recovery_area["area_id"]
            }
            expected_recovery_refs = {
                profile.recovery_zone_ref for profile in controlled_profiles
            }
            if len(controlled_profiles) != 1 or recovery_area_ids != expected_recovery_refs:
                raise ValueError(
                    "native landing-containment recovery_area.area_id must exactly "
                    "match the controlled terminal disposition recovery_zone_ref"
                )
        return self


def _assert_acyclic(predecessor_map: dict[str, tuple[str, ...]]) -> None:
    """Reject declared predecessor cycles before P3 scheduling is introduced."""
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            raise ValueError(f"predecessor graph contains a cycle at {node_id!r}")
        if node_id in visited:
            return
        visiting.add(node_id)
        for predecessor in predecessor_map[node_id]:
            visit(predecessor)
        visiting.remove(node_id)
        visited.add(node_id)

    for node_id in predecessor_map:
        visit(node_id)


class FactoryProjection(_StrictScenarioModel):
    """Temporary adapter from a scenario instance to a legacy factory key."""

    architecture: str = Field(min_length=1)


class ScenarioParameterControl(_StrictScenarioModel):
    """Declare a user-selectable trade parameter without changing scenario identity."""

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1)
    surface: Literal["workspace", "programme"]
    selection_field: Literal[
        "selected_host_platform_key",
        "selected_propulsion_system_key",
        "scenario_configuration",
    ]
    option_source: str = Field(min_length=1)
    default_value: str | None = Field(default=None, min_length=1)
    option_labels: dict[str, str] = Field(default_factory=dict)


class ScenarioStackOverlay(_StrictScenarioModel):
    """Scenario-owned changes to a base analysis stack."""

    removed_module_ids: tuple[str, ...] = ()
    replaced_module_ids: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_changes(self) -> ScenarioStackOverlay:
        removed = set(self.removed_module_ids)
        if len(removed) != len(self.removed_module_ids):
            raise ValueError("stack_overlay.removed_module_ids contains duplicates")
        overlap = removed & set(self.replaced_module_ids)
        if overlap:
            raise ValueError(
                "stack_overlay cannot remove and replace the same module IDs: "
                f"{sorted(overlap)}"
            )
        if any(not replacement for replacement in self.replaced_module_ids.values()):
            raise ValueError("stack_overlay replacement module IDs must be non-empty")
        return self


class ScenarioInstance(_StrictScenarioModel):
    key: ScenarioKey
    scenario_family: Literal[
        "Hosted Demonstrator",
        "Hosted Demonstrator Return",
        "Upper-stage Demonstrator",
        "Bus + Capsule Return",
        "Integrated Return Vehicle",
    ]
    active_concept: str = Field(min_length=1)
    mission_concept: str = Field(min_length=1)
    family_default: bool = False
    batch_default: bool = False
    definition_path: str = Field(
        pattern=r"^data/scenarios/[a-z0-9_.-]+\.yaml$"
    )
    catalogue_sources: tuple[str, ...] = ()
    parameter_controls: tuple[ScenarioParameterControl, ...] = ()
    stack_overlay: ScenarioStackOverlay = Field(default_factory=ScenarioStackOverlay)
    factory_projection: FactoryProjection


class ResolvedScenario(_StrictScenarioModel):
    key: ScenarioKey
    definition: ScenarioDefinition
    instance: ScenarioInstance
    configuration_sources: tuple[str, ...]
    content_hash: str = Field(min_length=1)


def derive_features(definition: ScenarioDefinition) -> frozenset[ScenarioFeature]:
    """Derive feature facts solely from declared scenario structure and services."""
    features: set[ScenarioFeature] = set()
    if any(event.kind == "separation" for event in definition.transitions):
        features.add(ScenarioFeature.has_separation)
    phase_kinds = {phase.kind for phase in definition.phases}
    if "recovery" in phase_kinds:
        features.add(ScenarioFeature.has_recovery)
    if "entry" in phase_kinds:
        features.add(ScenarioFeature.has_entry)
    participating_body_ids = {
        *(phase.body_id for phase in definition.phases),
        *(participant for event in definition.transitions for participant in event.participants),
    }
    if len(participating_body_ids) > 1:
        features.add(ScenarioFeature.is_multibody)
    for phase in definition.phases:
        services = phase.services
        if services.thermal_boundary.kind == "host_regulated":
            features.add(ScenarioFeature.uses_host_regulated_thermal)
        if any(
            binding.kind == "provider_supplied"
            for binding in (services.thermal_boundary, services.power)
        ):
            features.add(ScenarioFeature.uses_provider_supplied_service)
        if services.thermal_boundary.kind == "free_surface_flux":
            features.add(ScenarioFeature.uses_free_surface_thermal)
        if services.power.kind in {"solar_battery", "primary_battery"}:
            features.add(ScenarioFeature.uses_onboard_power)
    return frozenset(features)
