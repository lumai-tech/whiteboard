from __future__ import annotations

import pytest
from pydantic import ValidationError

from schema.scenario_model import (
    BodyPhase,
    DataService,
    EnvironmentService,
    ExternalAsset,
    ExternalDependency,
    FactoryProjection,
    ScenarioParameterControl,
    NotApplicableClaim,
    PhaseServices,
    PowerService,
    PropagatedBody,
    RoleSet,
    ScenarioDefinition,
    ScenarioFeature,
    ScenarioKey,
    SuccessClaim,
    SuccessModel,
    ThermalBoundaryService,
    TransitionEvent,
    derive_features,
)


def _services(**updates: object) -> PhaseServices:
    payload: dict[str, object] = {
        "environment": EnvironmentService(kind="on_orbit_flux"),
        "thermal_boundary": ThermalBoundaryService(kind="host_regulated"),
        "power": PowerService(kind="host_provided"),
        "data": DataService(kind="nominal_downlink"),
    }
    payload.update(updates)
    return PhaseServices.model_validate(payload)


def _roles() -> RoleSet:
    return RoleSet(
        owner="host",
        operator="payload_team",
        manoeuvre_executor="host",
        licence_holder="host",
    )


def _definition(**updates: object) -> ScenarioDefinition:
    payload: dict[str, object] = {
        "key": ScenarioKey(slug="hosted_reentry", configuration="baseline"),
        "bodies": [PropagatedBody(id="payload", role="payload")],
        "phases": [
            BodyPhase(
                id="return",
                body_id="payload",
                kind="on_orbit",
                services=_services(),
                roles=_roles(),
            )
        ],
        "success": SuccessModel(
            claims=[
                SuccessClaim(
                    id="data_return",
                    required_outputs=["system.science_return"],
                )
            ],
            required_claim_ids=["data_return"],
        ),
    }
    payload.update(updates)
    return ScenarioDefinition.model_validate(payload)


def test_definition_is_immutable_and_rejects_unknown_fields() -> None:
    definition = _definition()
    with pytest.raises(ValidationError, match="frozen"):
        definition.key = ScenarioKey(slug="other", configuration="baseline")  # type: ignore[misc]
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ScenarioKey.model_validate({"slug": "hosted_reentry", "configuration": "baseline", "extra": True})


def test_definition_rejects_duplicate_or_dangling_topology_ids() -> None:
    with pytest.raises(ValidationError, match="duplicate IDs"):
        _definition(bodies=[PropagatedBody(id="payload", role="payload")] * 2)
    with pytest.raises(ValidationError, match="unknown bodies"):
        _definition(
            phases=[
                BodyPhase(
                    id="return",
                    body_id="missing",
                    kind="on_orbit",
                    services=_services(),
                    roles=_roles(),
                )
            ]
        )


def test_success_algebra_rejects_not_applicable_required_claim() -> None:
    with pytest.raises(ValidationError, match="required claim cannot be not_applicable"):
        SuccessModel.model_validate(
            {
                "claims": [{"id": "return", "required_outputs": ["system.return"]}],
                "required_claim_ids": ["return"],
                "not_applicable": [{"claim_id": "return", "reason": "not flown"}],
            }
        )


def test_success_algebra_allows_outputless_claim_only_when_explicitly_not_applicable() -> None:
    success = SuccessModel(
        claims=[SuccessClaim(id="sample_return")],
        not_applicable=[
            NotApplicableClaim(
                claim_id="sample_return",
                reason="data-only mission has no recovery objective",
            )
        ],
    )

    assert success.not_applicable[0].claim_id == "sample_return"
    with pytest.raises(ValidationError, match="only an explicitly not_applicable"):
        SuccessModel(claims=[SuccessClaim(id="sample_return")])


def test_factory_projection_accepts_only_an_architecture_key() -> None:
    projection = FactoryProjection(architecture="free_flyer_bus")
    assert projection.architecture == "free_flyer_bus"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        FactoryProjection.model_validate(
            {"architecture": "free_flyer_bus", "mission_id": "M3"}
        )


def test_scenario_parameter_control_keeps_trade_choices_out_of_identity() -> None:
    control = ScenarioParameterControl(
        id="reuse_strategy",
        label="TPS Operations Strategy",
        surface="programme",
        selection_field="scenario_configuration",
        option_source="data/catalogue/reuse/integrated_return_vehicle.yaml#configurations",
        option_labels={
            "replaceable_tps": "Replace after each flight",
            "reusable_tps": "Inspect, refurbish, and reuse",
        },
    )

    assert control.id == "reuse_strategy"
    assert control.surface == "programme"


def test_multibody_separation_external_dependency_and_alternative_shape() -> None:
    definition = _definition(
        bodies=[
            PropagatedBody(id="carrier", role="carrier"),
            PropagatedBody(id="capsule", role="return_object"),
            ExternalAsset(id="recovery_team", role="recovery"),
        ],
        phases=[
            BodyPhase(
                id="carrier_orbit",
                body_id="carrier",
                kind="on_orbit",
                services=_services(
                    thermal_boundary=ThermalBoundaryService(
                        kind="provider_supplied", provider="carrier"
                    ),
                    power=PowerService(kind="provider_supplied", provider="carrier"),
                ),
                roles=_roles(),
            ),
            BodyPhase(
                id="capsule_entry",
                body_id="capsule",
                kind="entry",
                predecessors=("separate",),
                services=_services(
                    environment=EnvironmentService(kind="aeroheating"),
                    thermal_boundary=ThermalBoundaryService(kind="free_surface_flux"),
                    power=PowerService(kind="primary_battery"),
                    data=DataService(kind="blackout_telemetry"),
                ),
                roles=_roles(),
            ),
        ],
        transitions=[
            TransitionEvent(
                id="separate",
                kind="separation",
                participants=("carrier", "capsule"),
                predecessors=("carrier_orbit",),
            )
        ],
        dependencies=[
            ExternalDependency(
                id="recovery",
                provider="carrier",
                obligation="recovery coordination",
                governs=("capsule_entry",),
                status="planned",
                evidence_ref="recovery-plan-v1",
                affected_claims=("object",),
                contingency="telemetry-only",
            )
        ],
        success=SuccessModel(
            claims=[
                SuccessClaim(id="data", required_outputs=["system.science_return"]),
                SuccessClaim(id="object", required_outputs=["safety.recovery"]),
                SuccessClaim(id="survival", required_outputs=["system.payload_thermal_control"]),
                SuccessClaim(id="optional", required_outputs=["programme.cost"]),
            ],
            required_claim_ids=["data"],
            alternative_claim_groups=[("object", "survival")],
            not_applicable=[NotApplicableClaim(claim_id="optional", reason="not flown")],
        ),
    )

    assert definition.transitions[0].kind == "separation"
    assert definition.bodies[2].kind == "external"


def test_phase_services_are_axis_typed_and_provider_references_are_checked() -> None:
    with pytest.raises(ValidationError, match="Input should be"):
        EnvironmentService.model_validate({"kind": "legacy"})
    with pytest.raises(ValidationError, match="unknown providers"):
        _definition(
            phases=[
                BodyPhase(
                    id="return",
                    body_id="payload",
                    kind="on_orbit",
                    services=_services(power=PowerService(kind="host_provided", provider="missing")),
                    roles=_roles(),
                )
            ]
        )


def test_predecessor_graph_and_dependency_references_are_validated() -> None:
    with pytest.raises(ValidationError, match="contains a cycle"):
        _definition(
            phases=[
                BodyPhase(
                    id="first",
                    body_id="payload",
                    kind="on_orbit",
                    predecessors=("second",),
                    services=_services(),
                    roles=_roles(),
                ),
                BodyPhase(
                    id="second",
                    body_id="payload",
                    kind="entry",
                    predecessors=("first",),
                    services=_services(),
                    roles=_roles(),
                ),
            ]
        )


def test_features_are_derived_from_typed_structure_not_identity() -> None:
    definition = _definition(
        bodies=[
            PropagatedBody(id="carrier", role="carrier"),
            PropagatedBody(id="capsule", role="return_object"),
        ],
        phases=[
            BodyPhase(
                id="attached",
                body_id="capsule",
                kind="attached",
                services=_services(
                    thermal_boundary=ThermalBoundaryService(kind="provider_supplied"),
                    power=PowerService(kind="provider_supplied"),
                ),
                roles=_roles(),
            ),
            BodyPhase(
                id="entry",
                body_id="capsule",
                kind="entry",
                predecessors=("release",),
                services=_services(
                    environment=EnvironmentService(kind="aeroheating"),
                    thermal_boundary=ThermalBoundaryService(kind="free_surface_flux"),
                    power=PowerService(kind="primary_battery"),
                ),
                roles=_roles(),
            ),
        ],
        transitions=[
            TransitionEvent(
                id="release",
                kind="release",
                participants=("carrier", "capsule"),
                predecessors=("attached",),
            )
        ],
    )

    assert derive_features(definition) == {
        ScenarioFeature.has_entry,
        ScenarioFeature.is_multibody,
        ScenarioFeature.uses_provider_supplied_service,
        ScenarioFeature.uses_free_surface_thermal,
        ScenarioFeature.uses_onboard_power,
    }
    with pytest.raises(ValidationError, match="affects unknown claims"):
        _definition(
            dependencies=[
                ExternalDependency(
                    id="provider",
                    provider="payload",
                    obligation="burn",
                    governs=("return",),
                    status="unproven",
                    evidence_ref="none",
                    affected_claims=("missing",),
                    contingency="none",
                )
            ]
        )
