"""Native P2 execution for the two-body Hosted controlled-return screen."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING

from analyses.astrodynamics.oed_acceptance import screen_insertion_acceptance_grid
from analyses.astrodynamics.oed_access import screen_impulsive_orbital_access
from analyses.astrodynamics.oed_burn import screen_finite_burn_orbital_access
from analyses.astrodynamics.oed_descent import propagate_geographic_descent
from analyses.astrodynamics.oed_dispersion import propagate_coupled_dispersion
from analyses.astrodynamics.oed_entry import propagate_geographic_entry
from analyses.astrodynamics.oed_targeting import (
    ControlAllocationPreparation,
    ControlAllocationVerificationInput,
    LandingTargetingContext,
    control_allocation_verification_inputs,
    prepare_control_allocation,
    state_vector_sensitivities,
    target_landing_state_vector,
    target_state_vector,
)
from process.platform.scenario_graph import NodeHandlerResult, NodeState, ScheduledScenarioNode
from process.platform.terminal_disposition import record_for_terminal_node
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.oed import (
    BurnExecutionModel,
    CoarseEntryCorridor,
    ControlAllocationLandingVerifier,
    ControlAllocationRequest,
    ControlAllocationResult,
    ControlAllocationVerifierCase,
    CorrelatedSamplingPlan,
    EntryVehicleModel,
    EnvironmentModel,
    FiniteBurnAccessMap,
    FiniteBurnScreeningRequest,
    FlatTerrainModel,
    GeographicDescentRequest,
    GeographicEntryCase,
    GeographicEntryCorridorComparison,
    GeographicEntryPopulation,
    GeographicEntryRequest,
    GeographicVertex,
    InsertionAcceptanceGrid,
    LaunchInsertionEnvelope,
    OrbitalAccessScreeningRequest,
    ParachuteDescentSystem,
    RecoveryAreaModel,
    StateVectorTargetingRequest,
    StateVectorTargetingResult,
    WindLayer,
)
from schema.scenario_model import BodyPhase, ScenarioDefinition

if TYPE_CHECKING:
    from process.platform.native_execution import TerminalAnalysisInputs


_LAUNCH_CATALOGUE_PATHS = (
    "data/catalogue/launch/falcon9_transporter.yaml",
    "data/catalogue/launch/falcon9_bandwagon.yaml",
    "data/catalogue/launch/ariane6_leo.yaml",
    "data/catalogue/launch/rocketlab_electron.yaml",
)


class HostedControlledRecoveryPhaseHandler:
    """Emit body-scoped P2 access evidence for the declared Hosted topology."""

    def __init__(self, *, terminal_inputs: TerminalAnalysisInputs | None = None) -> None:
        self._terminal_inputs = terminal_inputs

    @staticmethod
    def supports(definition: ScenarioDefinition) -> bool:
        propagated_ids = {body.id for body in definition.bodies if body.kind == "propagated"}
        return (
            propagated_ids == {"service_module", "reentry_cubesat"}
            and len(definition.transitions) == 1
            and definition.transitions[0].kind == "separation"
            and definition.policy.return_objective == "object"
        )

    def evaluate(
        self,
        node: ScheduledScenarioNode,
        predecessor_states: Mapping[tuple[str, str], NodeState],
    ) -> NodeHandlerResult:
        phase = node.node
        if not isinstance(phase, BodyPhase):
            raise ValueError("HostedControlledRecoveryPhaseHandler requires a phase node")
        inherited = next(iter(predecessor_states.values()), None)
        values = dict(inherited.values) if inherited is not None else {}
        values.update(phase.state)
        values["phase_kind"] = phase.kind
        records = [
            AnalysisResultRecord(
                id=f"scenario.hosted_controlled_recovery.{phase.id}",
                module_id="scenario.hosted_controlled_recovery.execution",
                status=AnalysisStatus.valid,
                values=values,
                provenance={
                    "handler": "HostedControlledRecoveryPhaseHandler",
                    "terminal_inputs_supplied": self._terminal_inputs is not None,
                },
            )
        ]
        control_allocation_request: ControlAllocationRequest | None = None
        control_allocation_preparation = None
        state_vector_targeting_result = None
        if phase.kind == "deorbit_burn":
            request = _screening_request(phase)
            access_map = screen_impulsive_orbital_access(request)
            access_values = access_map.model_dump(mode="json")
            request_values = request.model_dump(mode="json")
            input_sha256 = hashlib.sha256(
                json.dumps(request_values, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            access_values["screening_input"] = request_values
            records.extend(
                (
                    AnalysisResultRecord(
                        id=f"mission.orbit_access.{request.body_id}",
                        module_id="mission.oed_orbit_access.screening",
                        status=AnalysisStatus.warning,
                        values=access_values,
                        warnings=[
                            "Architecture-envelope screening only; not a provider commitment, "
                            "landing prediction or range authorisation."
                        ],
                        assumptions=list(access_map.limitations),
                        provenance={
                            "body_id": request.body_id,
                            "mode": access_map.mode,
                            "model_version": access_map.model_version,
                            "input_owner": f"scenario.phase.{phase.id}",
                            "input_sha256": input_sha256,
                        },
                        dependencies=[f"scenario.graph.{phase.id}"],
                    ),
                    AnalysisResultRecord(
                        id=f"mission.deorbit_opportunities.{request.body_id}",
                        module_id="mission.oed_orbit_access.screening",
                        status=AnalysisStatus.warning,
                        values={
                            "body_id": request.body_id,
                            "attempted_candidate_count": len(access_map.opportunities),
                            "reachable_opportunity_count": access_map.reachable_opportunity_count,
                            "geometrically_reachable_opportunity_count": (
                                access_map.geometrically_reachable_opportunity_count
                            ),
                            "rejected_opportunity_count": access_map.rejected_opportunity_count,
                            "opportunities": access_values["opportunities"],
                        },
                        warnings=[
                            "Every attempted candidate is retained; rejected candidates are not "
                            "removed from the screening population."
                        ],
                        assumptions=list(access_map.limitations),
                        provenance={
                            "body_id": request.body_id,
                            "mode": access_map.mode,
                            "source_record": f"mission.orbit_access.{request.body_id}",
                        },
                        dependencies=[f"mission.orbit_access.{request.body_id}"],
                    ),
                )
            )
            values["orbit_access_record_id"] = f"mission.orbit_access.{request.body_id}"
            finite_burn_request = _finite_burn_screening_request(phase)
            if finite_burn_request is not None:
                finite_burn_map = screen_finite_burn_orbital_access(finite_burn_request)
                finite_burn_values = finite_burn_map.model_dump(mode="json")
                finite_burn_request_values = finite_burn_request.model_dump(mode="json")
                finite_burn_input_sha256 = hashlib.sha256(
                    json.dumps(finite_burn_request_values, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
                finite_burn_values["screening_input"] = finite_burn_request_values
                records.append(
                    AnalysisResultRecord(
                        id=f"mission.burn_execution.{finite_burn_request.body_id}",
                        module_id="mission.oed_burn_execution.screening",
                        status=AnalysisStatus.warning,
                        values=finite_burn_values,
                        warnings=[
                            "Architecture-envelope finite-burn screening only; not a provider "
                            "commitment, landing prediction or range authorisation."
                        ],
                        assumptions=list(finite_burn_map.limitations),
                        provenance={
                            "body_id": finite_burn_request.body_id,
                            "mode": finite_burn_map.mode,
                            "model_version": finite_burn_map.model_version,
                            "input_owner": f"scenario.phase.{phase.id}",
                            "input_sha256": finite_burn_input_sha256,
                            "supersedes_result_ids": [f"mission.orbit_access.{finite_burn_request.body_id}"],
                            "authority_scope": "finite-burn EIP corridor screening for this body/path",
                        },
                        dependencies=[f"scenario.graph.{phase.id}"],
                    )
                )
                values["burn_execution_record_id"] = f"mission.burn_execution.{finite_burn_request.body_id}"
                targeting_request = _state_vector_targeting_request(phase)
                control_allocation_request = _control_allocation_request(phase, targeting_request)
                if targeting_request is not None:
                    if targeting_request.body_id != finite_burn_request.body_id:
                        raise ValueError("F1 state-vector targeting body_id must match finite_burn_screening")
                    if targeting_request.recovery_site_id != _recovery_site_id(phase):
                        raise ValueError(
                            "F1 state-vector targeting recovery_site_id must match geographic_descent recovery_area"
                        )
                    targeting_result = (
                        _landing_targeted_state_vector_result(
                            phase=phase,
                            request=targeting_request,
                            burn_execution=finite_burn_request.burn_execution,
                            corridor=finite_burn_request.corridor,
                            coarse_epoch_spacing_s=finite_burn_request.injection_envelope.candidate_spacing_s,
                        )
                        if control_allocation_request is not None
                        else target_state_vector(
                            request=targeting_request,
                            burn_execution=finite_burn_request.burn_execution,
                        )
                    )
                    state_vector_targeting_result = targeting_result
                    targeting_values = targeting_result.model_dump(mode="json")
                    targeting_input_sha256 = hashlib.sha256(
                        json.dumps(
                            {
                                "targeting_request": targeting_request.model_dump(mode="json"),
                                "burn_execution": finite_burn_request.burn_execution.model_dump(mode="json"),
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                    ).hexdigest()
                    targeting_id = f"mission.state_vector_targeting.{targeting_result.body_id}"
                    records.append(
                        AnalysisResultRecord(
                            id=targeting_id,
                            module_id="mission.oed_state_vector_targeting.f1",
                            status=AnalysisStatus.warning,
                            values=targeting_values,
                            warnings=[
                                "F1 bounded open-loop EIP targeting only; it is not a landing-containment "
                                "or operational-recovery result.",
                                "The declared initial state is synthetic test data; it proves the targeter "
                                "contract but is not provider or flight evidence.",
                            ],
                            assumptions=list(targeting_result.limitations),
                            provenance={
                                "body_id": targeting_result.body_id,
                                "recovery_site_id": targeting_result.recovery_site_id,
                                "fidelity_rung": targeting_result.fidelity_rung,
                                "model_version": targeting_result.model_version,
                                "state_source_kind": targeting_result.state_source.kind,
                                "state_source": targeting_result.state_source.source,
                                "input_owner": f"scenario.phase.{phase.id}",
                                "input_sha256": targeting_input_sha256,
                                "authority_scope": "synthetic F1 open-loop EIP-targeting contract exercise",
                            },
                            dependencies=[f"mission.burn_execution.{finite_burn_request.body_id}"],
                        )
                    )
                    values["state_vector_targeting_record_id"] = targeting_id
                if control_allocation_request is not None:
                    if targeting_request is None:
                        raise ValueError("F1-R control allocation requires a state_vector_targeting request")
                    control_allocation_preparation = prepare_control_allocation(
                        request=control_allocation_request,
                        burn_execution=finite_burn_request.burn_execution,
                        targeting_result=state_vector_targeting_result,
                    )
                insertion_acceptance = _insertion_acceptance_grid(
                    phase=phase,
                    request=finite_burn_request,
                    terminal_inputs=self._terminal_inputs,
                )
                if insertion_acceptance is not None:
                    acceptance_values = insertion_acceptance.model_dump(mode="json")
                    acceptance_input_sha256 = hashlib.sha256(
                        json.dumps(
                            {
                                "launch_envelope": acceptance_values["launch_envelope"],
                                "recovery_site_id": acceptance_values["recovery_site_id"],
                                "reference_radius_m": acceptance_values["reference_radius_m"],
                                "finite_burn_input_sha256": finite_burn_input_sha256,
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                    ).hexdigest()
                    acceptance_id = f"mission.insertion_acceptance.{finite_burn_request.body_id}"
                    records.append(
                        AnalysisResultRecord(
                            id=acceptance_id,
                            module_id="mission.oed_insertion_acceptance.screening",
                            status=AnalysisStatus.warning,
                            values=acceptance_values,
                            warnings=[
                                (
                                    "P2/P3 launch-envelope screening only; a reachable cell is not a launch "
                                    "service, time-tagged window, landing prediction or range authorisation."
                                )
                            ],
                            assumptions=list(insertion_acceptance.limitations),
                            provenance={
                                "body_id": insertion_acceptance.body_id,
                                "recovery_site_id": insertion_acceptance.recovery_site_id,
                                "launch_vehicle": insertion_acceptance.launch_envelope.vehicle_name,
                                "launch_vehicle_tag": insertion_acceptance.launch_envelope.vehicle_tag,
                                "launch_catalogue_source": insertion_acceptance.launch_envelope.catalogue_source,
                                "model_version": insertion_acceptance.model_version,
                                "input_sha256": acceptance_input_sha256,
                            },
                            dependencies=[f"mission.burn_execution.{finite_burn_request.body_id}"],
                        )
                    )
                    values["insertion_acceptance_record_id"] = acceptance_id
                entry_request = _geographic_entry_request(phase, finite_burn_map)
                if entry_request is not None:
                    entry_population = _with_eip_corridor_intercept_comparison(
                        propagate_geographic_entry(entry_request),
                        finite_burn_request.corridor,
                    )
                    entry_values = entry_population.model_dump(mode="json")
                    entry_request_values = entry_request.model_dump(mode="json")
                    entry_input_sha256 = hashlib.sha256(
                        json.dumps(
                            entry_request_values,
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                    ).hexdigest()
                    entry_interface_id = f"mission.entry_interface.{entry_request.body_id}"
                    entry_descent_id = f"mission.entry_descent.{entry_request.body_id}"
                    records.extend(
                        (
                            AnalysisResultRecord(
                                id=entry_interface_id,
                                module_id="mission.oed_entry_interface.screening",
                                status=AnalysisStatus.warning,
                                values={
                                    "body_id": entry_request.body_id,
                                    "mode": entry_population.mode,
                                    "reference_frame": entry_population.reference_frame,
                                    "source_record_id": f"mission.burn_execution.{entry_request.body_id}",
                                    "accepted_eip_count": len(entry_request.cases),
                                    "eip_states": [case.model_dump(mode="json") for case in entry_request.cases],
                                },
                                warnings=[
                                    "Architecture-envelope EIP handoff only; covariance transport "
                                    "and provider state evidence remain pending."
                                ],
                                assumptions=list(entry_population.limitations),
                                provenance={
                                    "body_id": entry_request.body_id,
                                    "mode": entry_population.mode,
                                    "model_version": entry_population.model_version,
                                    "input_owner": f"scenario.phase.{phase.id}",
                                    "input_sha256": entry_input_sha256,
                                    "frame_transform": "J2000 to WGS84 Earth-fixed via GMST(1982), UTC≈UT1",
                                },
                                dependencies=[f"mission.burn_execution.{entry_request.body_id}"],
                            ),
                            AnalysisResultRecord(
                                id=entry_descent_id,
                                module_id="mission.oed_geographic_entry.screening",
                                status=AnalysisStatus.warning,
                                values=entry_values,
                                warnings=[
                                    "Architecture-envelope geographic entry only; surface intercept "
                                    "is not a descent, touchdown, containment or range-authorisation result.",
                                    "The P3 EIP corridor does not localise surface intercepts; P5 must "
                                    "derive a new upstream EIP envelope from its permitted landing geometry.",
                                ],
                                assumptions=list(entry_population.limitations),
                                provenance={
                                    "body_id": entry_request.body_id,
                                    "mode": entry_population.mode,
                                    "model_version": entry_population.model_version,
                                    "input_owner": f"scenario.phase.{phase.id}",
                                    "input_sha256": entry_input_sha256,
                                    "entry_interface_record_id": entry_interface_id,
                                    "longitudinal_comparison": (
                                        "integrate_3dof parity case with Earth rotation disabled"
                                    ),
                                    "authority_scope": (
                                        "geographic atmospheric propagation for P3 corridor-reachable EIP states"
                                    ),
                                },
                                dependencies=[entry_interface_id],
                            ),
                        )
                    )
                    values["entry_interface_record_id"] = entry_interface_id
                    values["entry_descent_record_id"] = entry_descent_id
                    descent_request = _geographic_descent_request(
                        phase=phase,
                        entry_population=entry_population,
                        environment=entry_request.environment,
                    )
                    if descent_request is not None:
                        descent_population = propagate_geographic_descent(descent_request)
                        descent_id = f"safety.landing_containment.{entry_request.body_id}"
                        descent_values = descent_population.model_dump(mode="json")
                        descent_request_values = descent_request.model_dump(mode="json")
                        descent_input_sha256 = hashlib.sha256(
                            json.dumps(
                                descent_request_values,
                                sort_keys=True,
                                separators=(",", ":"),
                            ).encode()
                        ).hexdigest()
                        records.append(
                            AnalysisResultRecord(
                                id=descent_id,
                                module_id="safety.oed_parachute_descent.screening",
                                status=AnalysisStatus.warning,
                                values=descent_values,
                                warnings=[
                                    "P5 architecture-envelope descent only; no range authorisation or "
                                    "landing probability is represented.",
                                    "Recovery geometry is OPEN: touchdown locations are propagated but "
                                    "containment and a recovery-linked EIP envelope are blocked.",
                                ],
                                assumptions=list(descent_population.limitations),
                                provenance={
                                    "body_id": entry_request.body_id,
                                    "mode": descent_population.mode,
                                    "model_version": descent_population.model_version,
                                    "input_owner": f"scenario.phase.{phase.id}",
                                    "input_sha256": descent_input_sha256,
                                    "entry_descent_record_id": entry_descent_id,
                                    "authority_scope": (
                                        "parachute descent and recovery classification for this body/path"
                                    ),
                                },
                                dependencies=[entry_descent_id],
                            )
                        )
                        values["landing_containment_record_id"] = descent_id
                        if control_allocation_request is not None:
                            allocation_id = f"mission.control_allocation.{entry_request.body_id}"
                            allocation_result = _control_allocation_result(
                                request=control_allocation_request,
                                preparation=control_allocation_preparation,
                                burn_execution=finite_burn_request.burn_execution,
                                entry_request=entry_request,
                                phase=phase,
                            )
                            allocation_values = allocation_result.model_dump(mode="json")
                            allocation_input_sha256 = hashlib.sha256(
                                json.dumps(
                                    {
                                        "control_allocation": control_allocation_request.model_dump(mode="json"),
                                        "geographic_entry": entry_request.model_dump(mode="json"),
                                        "geographic_descent": descent_request.model_dump(mode="json"),
                                    },
                                    sort_keys=True,
                                    separators=(",", ":"),
                                ).encode()
                            ).hexdigest()
                            records.append(
                                AnalysisResultRecord(
                                    id=allocation_id,
                                    module_id="mission.oed_control_allocation.f1r",
                                    status=AnalysisStatus.warning,
                            values=allocation_values,
                            warnings=[
                                "F1-R deterministic screening allocation only; it is not an F2 "
                                "containment probability.",
                                "Synthetic state/covariance and recovery geometry prove the contract "
                                "only; they are not provider, flight or authority evidence.",
                                    ],
                                    assumptions=list(allocation_result.limitations),
                                    provenance={
                                        "body_id": allocation_result.body_id,
                                        "recovery_site_id": allocation_result.recovery_site_id,
                                        "fidelity_rung": allocation_result.fidelity_rung,
                                        "model_version": allocation_result.model_version,
                                        "state_source_kind": allocation_result.state_source.kind,
                                        "input_owner": f"scenario.phase.{phase.id}",
                                        "input_sha256": allocation_input_sha256,
                                "authority_scope": (
                                    "synthetic F1-R deterministic control-allocation contract exercise"
                                ),
                                    },
                                    dependencies=[targeting_id, entry_descent_id, descent_id]
                                    if targeting_request is not None
                                    else [entry_descent_id, descent_id],
                                )
                            )
                            values["control_allocation_record_id"] = allocation_id
                        sampling_plan = _coupled_dispersion_plan(phase)
                        if sampling_plan is not None:
                            coupled_population = propagate_coupled_dispersion(
                                burn_request=finite_burn_request,
                                burn_population=finite_burn_map,
                                entry_template=entry_request,
                                descent_template=descent_request,
                                baseline_descent=descent_population,
                                sampling_plan=sampling_plan,
                            )
                            coupled_values = coupled_population.model_dump(mode="json")
                            coupled_input_sha256 = hashlib.sha256(
                                json.dumps(
                                    {
                                        "sampling_plan": sampling_plan.model_dump(mode="json"),
                                        "burn_input_sha256": finite_burn_input_sha256,
                                        "entry_input_sha256": entry_input_sha256,
                                        "descent_input_sha256": descent_input_sha256,
                                    },
                                    sort_keys=True,
                                    separators=(",", ":"),
                                ).encode()
                            ).hexdigest()
                            coupled_id = f"mission.coupled_dispersion.{entry_request.body_id}"
                            records.append(
                                AnalysisResultRecord(
                                    id=coupled_id,
                                    module_id="mission.oed_coupled_dispersion.screening",
                                    status=AnalysisStatus.warning,
                                    values=coupled_values,
                                    warnings=[
                                        "P6 correlated architecture-envelope screening only; declared input "
                                        "distributions are not calibrated flight probabilities.",
                                        "Recovery geometry is OPEN: the containment estimator and its "
                                        "confidence interval are blocked rather than defaulted.",
                                    ],
                                    assumptions=list(coupled_population.limitations),
                                    provenance={
                                        "body_id": entry_request.body_id,
                                        "mode": coupled_population.mode,
                                        "model_version": coupled_population.model_version,
                                        "input_owner": f"scenario.phase.{phase.id}",
                                        "input_sha256": coupled_input_sha256,
                                        "detailed_sample_sha256": coupled_population.detailed_sample_sha256,
                                        "authority_scope": "P6 full-chain correlated architecture screening",
                                    },
                                    dependencies=[
                                        f"mission.burn_execution.{entry_request.body_id}",
                                        entry_descent_id,
                                        descent_id,
                                    ],
                                )
                            )
                            values["coupled_dispersion_record_id"] = coupled_id
        disposition_record = record_for_terminal_node(self._terminal_inputs, node)
        if disposition_record is not None:
            records.append(disposition_record)
        return NodeHandlerResult(
            states=(NodeState(body_id=phase.body_id, node_id=phase.id, values=values),),
            analysis_records=tuple(records),
            provenance=("handler:hosted_controlled_recovery", f"phase:{phase.kind}"),
        )


def _screening_request(phase: BodyPhase) -> OrbitalAccessScreeningRequest:
    raw = phase.state.get("orbital_access_screening")
    if not isinstance(raw, Mapping):
        raise ValueError("deorbit_burn phase requires an orbital_access_screening mapping")
    return OrbitalAccessScreeningRequest.model_validate(raw)


def _finite_burn_screening_request(phase: BodyPhase) -> FiniteBurnScreeningRequest | None:
    raw = phase.state.get("finite_burn_screening")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("finite_burn_screening must be a mapping when declared")
    return FiniteBurnScreeningRequest.model_validate(raw)


def _state_vector_targeting_request(phase: BodyPhase) -> StateVectorTargetingRequest | None:
    raw = phase.state.get("state_vector_targeting")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("state_vector_targeting must be a mapping when declared")
    return StateVectorTargetingRequest.model_validate(raw)


def _control_allocation_request(
    phase: BodyPhase, targeting_request: StateVectorTargetingRequest | None
) -> ControlAllocationRequest | None:
    raw = phase.state.get("control_allocation")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("control_allocation must be a mapping when declared")
    if targeting_request is None:
        raise ValueError("control_allocation requires state_vector_targeting")
    return ControlAllocationRequest.model_validate(
        {"targeting_request": targeting_request.model_dump(mode="json"), **raw}
    )


def _landing_targeted_state_vector_result(
    *,
    phase: BodyPhase,
    request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    corridor: CoarseEntryCorridor,
    coarse_epoch_spacing_s: float,
) -> StateVectorTargetingResult:
    """Adapt declared scenario data to the analysis-owned P3→P5 targeter."""
    selection = target_landing_state_vector(
        request=request,
        burn_execution=burn_execution,
        coarse_epoch_spacing_s=coarse_epoch_spacing_s,
        context=_landing_targeting_context(phase=phase, body_id=request.body_id, corridor=corridor),
    )
    return StateVectorTargetingResult(
        body_id=request.body_id,
        recovery_site_id=request.recovery_site_id,
        mode="bounded_open_loop_state_vector_targeting",
        model_version="oed-f1r-landing-targeting-v1",
        state_source=request.state_source,
        target_eip=request.target_eip,
        attempted_candidate_count=selection.attempted_candidate_count,
        feasible_candidate_count=selection.p5_touchdown_candidate_count,
        selected_candidate=selection.selected_candidate,
        sensitivities=state_vector_sensitivities(
            request=request,
            burn_execution=burn_execution,
            selected=selection.selected_candidate,
        ),
        limitations=(
            "F1-R selects its nominal command by deterministic P3→P5 touchdown miss; it is not a "
            "containment probability or guidance law.",
            "The coarse pass samples the declared pointing bounds and zero at the P3 600 s epoch "
            "resolution, then refines every declared pointing value around the best landing basin.",
            "The initial state is explicitly synthetic_test data and proves software behaviour only; "
            "it is not provider or flight evidence.",
        ),
    )


def _landing_targeting_context(
    *, phase: BodyPhase, body_id: str, corridor: CoarseEntryCorridor
) -> LandingTargetingContext:
    """Parse the scenario-owned P4/P5 declarations for the pure targeter."""
    raw_entry = phase.state.get("geographic_entry")
    raw_descent = phase.state.get("geographic_descent")
    if not isinstance(raw_entry, Mapping) or not isinstance(raw_descent, Mapping):
        raise ValueError("landing targeter requires geographic_entry and geographic_descent inputs")
    vehicle_raw = raw_entry.get("vehicle")
    environment_raw = raw_entry.get("environment")
    descent_system_raw = raw_descent.get("descent_system")
    terrain_raw = raw_descent.get("terrain")
    recovery_area_raw = raw_descent.get("recovery_area")
    wind_layers_raw = raw_descent.get("wind_layers", ())
    if not all(
        isinstance(value, Mapping)
        for value in (vehicle_raw, environment_raw, descent_system_raw, terrain_raw, recovery_area_raw)
    ) or not isinstance(wind_layers_raw, (list, tuple)) or not all(
        isinstance(value, Mapping) for value in wind_layers_raw
    ):
        raise ValueError("landing targeter requires complete typed P4/P5 declarations")
    return LandingTargetingContext(
        body_id=body_id,
        corridor=corridor,
        vehicle=EntryVehicleModel.model_validate(vehicle_raw),
        environment=EnvironmentModel.model_validate(environment_raw),
        descent_system=ParachuteDescentSystem.model_validate(descent_system_raw),
        wind_mode=str(raw_descent.get("wind_mode")),
        wind_layers=tuple(WindLayer.model_validate(value) for value in wind_layers_raw),
        wind_maturity=str(raw_descent.get("wind_maturity", "declared_screening")),
        wind_source=str(raw_descent.get("wind_source")),
        wind_limitations=tuple(str(value) for value in raw_descent.get("wind_limitations", ())),
        terrain=FlatTerrainModel.model_validate(terrain_raw),
        recovery_area=RecoveryAreaModel.model_validate(recovery_area_raw),
    )
def _control_allocation_result(
    *,
    request: ControlAllocationRequest,
    preparation: ControlAllocationPreparation | None,
    burn_execution: BurnExecutionModel,
    entry_request: GeographicEntryRequest,
    phase: BodyPhase,
) -> ControlAllocationResult:
    """Attach a deterministic P3 → P5 screen to a prepared F1-R ledger."""
    if request.covariance_partition.mode != "independent_declared":
        return ControlAllocationResult(
            body_id=request.targeting_request.body_id,
            recovery_site_id=request.targeting_request.recovery_site_id,
            mode="f1r_deterministic_control_allocation",
            model_version="oed-f1r-control-allocation-v1",
            state_source=request.targeting_request.state_source,
            covariance_partition=request.covariance_partition,
            confidence_sigma=request.confidence_sigma,
            status="blocked_unknown_covariance_partition",
            limitations=(
                "F1-R cannot publish separately summed insertion and navigation terms without a "
                "declared independent or joint covariance partition.",
            ),
        )
    if preparation is None:
        return ControlAllocationResult(
            body_id=request.targeting_request.body_id,
            recovery_site_id=request.targeting_request.recovery_site_id,
            mode="f1r_deterministic_control_allocation",
            model_version="oed-f1r-control-allocation-v1",
            state_source=request.targeting_request.state_source,
            covariance_partition=request.covariance_partition,
            confidence_sigma=request.confidence_sigma,
            status="no_feasible_nominal",
            limitations=(
                "No bounded nominal state-vector candidate was available for the declared F1-R control search.",
            ),
        )
    selected = preparation.selected_candidate
    verification_inputs = control_allocation_verification_inputs(
        request=request,
        burn_execution=burn_execution,
        selected=selected,
    )
    verifier = _control_allocation_landing_verifier(
        verification_inputs=verification_inputs,
        entry_request=entry_request,
        phase=phase,
    )
    return ControlAllocationResult(
        body_id=request.targeting_request.body_id,
        recovery_site_id=request.targeting_request.recovery_site_id,
        mode="f1r_deterministic_control_allocation",
        model_version="oed-f1r-control-allocation-v1",
        state_source=request.targeting_request.state_source,
        covariance_partition=request.covariance_partition,
        confidence_sigma=request.confidence_sigma,
        status=(
            "screened_margin_retained"
            if verifier.status == "screened_margin_retained"
            else "screened_envelope_violated"
        ),
        selected_candidate=selected,
        terms=preparation.terms,
        required_capability_delta_v_m_s=preparation.required_capability_delta_v_m_s,
        usable_capability_delta_v_m_s=preparation.usable_capability_delta_v_m_s,
        capability_margin_delta_v_m_s=preparation.capability_margin_delta_v_m_s,
        capability_status=(
            "margin_retained"
            if preparation.capability_margin_delta_v_m_s >= 0.0
            else "margin_exceeded"
        ),
        verifier=verifier,
        limitations=preparation.limitations,
    )


def _control_allocation_landing_verifier(
    *,
    verification_inputs: tuple[ControlAllocationVerificationInput, ...],
    entry_request: GeographicEntryRequest,
    phase: BodyPhase,
) -> ControlAllocationLandingVerifier:
    """Run the explicitly finite deterministic verification cases through P4/P5."""
    cases: list[ControlAllocationVerifierCase] = []
    target = _recovery_target(phase)
    for verification_input in verification_inputs:
        entry_population = propagate_geographic_entry(
            GeographicEntryRequest(
                body_id=entry_request.body_id,
                cases=(
                    GeographicEntryCase(
                        lineage_id=verification_input.case_id,
                        eip_state=verification_input.eip_state,
                    ),
                ),
                vehicle=entry_request.vehicle,
                environment=entry_request.environment,
            )
        )
        descent_request = _geographic_descent_request(
            phase=phase,
            entry_population=entry_population,
            environment=entry_request.environment,
        )
        if descent_request is None:
            raise ValueError("F1-R landing verifier requires geographic_descent inputs")
        descent_population = propagate_geographic_descent(descent_request)
        sample = descent_population.samples[0]
        latitude = sample.touchdown_latitude_deg
        longitude = sample.touchdown_longitude_deg
        miss = (
            _great_circle_distance_m(latitude, longitude, target[0], target[1])
            if latitude is not None and longitude is not None
            else None
        )
        inside = sample.outcome == "touchdown_inside_permitted_area"
        boundary_margin = (
            _signed_recovery_boundary_margin_m(
                latitude_deg=latitude,
                longitude_deg=longitude,
                recovery_area=descent_request.recovery_area,
                inside_permitted_area=inside,
            )
            if latitude is not None and longitude is not None
            else None
        )
        cases.append(
            ControlAllocationVerifierCase(
                case_id=verification_input.case_id,
                source_group=verification_input.source_group,
                outcome=sample.outcome,
                touchdown_latitude_deg=latitude,
                touchdown_longitude_deg=longitude,
                touchdown_target_miss_m=miss,
                touchdown_boundary_margin_m=boundary_margin,
                inside_permitted_area=inside if miss is not None else False,
            )
        )
    inside_count = sum(case.inside_permitted_area is True for case in cases)
    outside_count = len(cases) - inside_count
    misses = [case.touchdown_target_miss_m for case in cases if case.touchdown_target_miss_m is not None]
    boundary_cases = [case for case in cases if case.touchdown_boundary_margin_m is not None]
    governing = min(boundary_cases, key=lambda case: case.touchdown_boundary_margin_m or 0.0, default=None)
    return ControlAllocationLandingVerifier(
        status="screened_margin_retained" if cases and outside_count == 0 else "screened_envelope_violated",
        cases=tuple(cases),
        attempted_case_count=len(cases),
        inside_permitted_area_count=inside_count,
        outside_permitted_area_count=outside_count,
        touchdown_target_miss_min_m=min(misses) if misses else None,
        touchdown_boundary_margin_min_m=(
            governing.touchdown_boundary_margin_m if governing is not None else None
        ),
        governing_case_id=governing.case_id if governing is not None else None,
        limitations=(
            "Every listed deterministic P3/P4/P5 case is screened; this finite case set is not a "
            "containment probability or landing ellipse.",
        ),
    )


def _recovery_target(phase: BodyPhase) -> tuple[float, float]:
    raw = phase.state.get("geographic_descent")
    if not isinstance(raw, Mapping) or not isinstance(raw.get("recovery_area"), Mapping):
        raise ValueError("F1-R requires geographic_descent recovery_area")
    target = raw["recovery_area"].get("target")
    if not isinstance(target, Mapping):
        raise ValueError("F1-R requires an explicit recovery target")
    latitude = target.get("latitude_deg")
    longitude = target.get("longitude_deg")
    if not isinstance(latitude, (int, float)) or not isinstance(longitude, (int, float)):
        raise ValueError("F1-R recovery target must contain numeric latitude_deg and longitude_deg")
    return float(latitude), float(longitude)


def _great_circle_distance_m(
    from_latitude_deg: float,
    from_longitude_deg: float,
    to_latitude_deg: float,
    to_longitude_deg: float,
) -> float:
    latitude_delta = math.radians(to_latitude_deg - from_latitude_deg)
    longitude_delta = math.radians(to_longitude_deg - from_longitude_deg)
    from_latitude = math.radians(from_latitude_deg)
    to_latitude = math.radians(to_latitude_deg)
    haversine = (
        math.sin(latitude_delta / 2.0) ** 2
        + math.cos(from_latitude) * math.cos(to_latitude) * math.sin(longitude_delta / 2.0) ** 2
    )
    return 2.0 * 6_378_137.0 * math.atan2(math.sqrt(haversine), math.sqrt(1.0 - haversine))


def _signed_recovery_boundary_margin_m(
    *,
    latitude_deg: float,
    longitude_deg: float,
    recovery_area: RecoveryAreaModel,
    inside_permitted_area: bool,
) -> float:
    """Return signed local-tangent distance to the nearest declared area boundary.

    P5's containment classifier uses a longitude-relative planar polygon.  The
    verifier uses the same local convention for this screen-only margin, so the
    sign and the classifier cannot disagree at the antimeridian.  Positive is
    inside the permitted area and outside every exclusion; negative is outside
    or inside an exclusion.  This is not an F2 landing-ellipse metric.
    """
    polygons = (recovery_area.permitted_polygon, *recovery_area.exclusion_polygons)
    nearest_m = min(
        _distance_to_polygon_boundary_m(
            latitude_deg=latitude_deg,
            longitude_deg=longitude_deg,
            polygon=polygon,
        )
        for polygon in polygons
    )
    return nearest_m if inside_permitted_area else -nearest_m


def _distance_to_polygon_boundary_m(
    *,
    latitude_deg: float,
    longitude_deg: float,
    polygon: tuple[GeographicVertex, ...],
) -> float:
    """Calculate the local-tangent distance from a point to a polygon edge."""
    latitude_scale_m = math.pi * 6_378_137.0 / 180.0
    longitude_scale_m = latitude_scale_m * math.cos(math.radians(latitude_deg))
    vertices = [
        (
            _relative_longitude(vertex.longitude_deg, longitude_deg) * longitude_scale_m,
            (vertex.latitude_deg - latitude_deg) * latitude_scale_m,
        )
        for vertex in polygon
    ]
    if len(vertices) < 3:
        raise ValueError("F1-R recovery boundary requires a polygon with at least three vertices")
    return min(
        _distance_to_line_segment_m(0.0, 0.0, start[0], start[1], end[0], end[1])
        for start, end in zip(vertices, [*vertices[1:], vertices[0]], strict=True)
    )


def _distance_to_line_segment_m(
    point_x: float,
    point_y: float,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
) -> float:
    segment_x = end_x - start_x
    segment_y = end_y - start_y
    segment_norm_sq = segment_x * segment_x + segment_y * segment_y
    if segment_norm_sq == 0.0:
        return math.hypot(point_x - start_x, point_y - start_y)
    factor = max(
        0.0,
        min(1.0, ((point_x - start_x) * segment_x + (point_y - start_y) * segment_y) / segment_norm_sq),
    )
    return math.hypot(point_x - (start_x + factor * segment_x), point_y - (start_y + factor * segment_y))


def _relative_longitude(longitude_deg: float, reference_longitude_deg: float) -> float:
    """Express longitude relative to a nearby reference in [-180, 180)."""
    return (longitude_deg - reference_longitude_deg + 180.0) % 360.0 - 180.0


def _insertion_acceptance_grid(
    *,
    phase: BodyPhase,
    request: FiniteBurnScreeningRequest,
    terminal_inputs: TerminalAnalysisInputs | None,
) -> InsertionAcceptanceGrid | None:
    """Build the selected-product grid without copying launch bounds into scenario data."""
    if terminal_inputs is None or terminal_inputs.catalogue is None:
        return None
    recovery_site_id = _recovery_site_id(phase)
    reference_radius_m = _entry_reference_radius_m(phase)
    launch_envelope = _selected_launch_insertion_envelope(terminal_inputs)
    return screen_insertion_acceptance_grid(
        request=request,
        launch_envelope=launch_envelope,
        recovery_site_id=recovery_site_id,
        reference_radius_m=reference_radius_m,
    )


def _recovery_site_id(phase: BodyPhase) -> str:
    geographic_descent = phase.state.get("geographic_descent")
    if not isinstance(geographic_descent, Mapping):
        raise ValueError("insertion acceptance requires geographic_descent recovery geometry")
    recovery_area = geographic_descent.get("recovery_area")
    if not isinstance(recovery_area, Mapping):
        raise ValueError("insertion acceptance requires a recovery_area mapping")
    area_id = recovery_area.get("area_id")
    if not isinstance(area_id, str) or not area_id.strip():
        raise ValueError("insertion acceptance recovery_area requires area_id")
    return area_id.strip()


def _entry_reference_radius_m(phase: BodyPhase) -> float:
    geographic_entry = phase.state.get("geographic_entry")
    if not isinstance(geographic_entry, Mapping):
        raise ValueError("insertion acceptance requires geographic_entry environment")
    environment = geographic_entry.get("environment")
    radius = environment.get("earth_semi_major_axis_m") if isinstance(environment, Mapping) else None
    if not isinstance(radius, (int, float)) or radius <= 0.0:
        raise ValueError("insertion acceptance requires positive earth_semi_major_axis_m")
    return float(radius)


def _selected_launch_insertion_envelope(terminal_inputs: TerminalAnalysisInputs) -> LaunchInsertionEnvelope:
    """Resolve the shell selection against sourced product performance entries."""
    catalogue = terminal_inputs.catalogue
    candidates: list[tuple[LaunchInsertionEnvelope, tuple[str, ...]]] = []
    for source_path in _LAUNCH_CATALOGUE_PATHS:
        raw_catalogue = catalogue.read_yaml(source_path).data
        if not isinstance(raw_catalogue, Mapping):
            raise ValueError(f"{source_path} must contain a launch-product mapping")
        suppliers = raw_catalogue.get("suppliers")
        products = raw_catalogue.get("products")
        if not isinstance(products, list):
            raise ValueError(f"{source_path} must contain a products list")
        supplier_names = {
            str(item.get("tag")): str(item.get("entity"))
            for item in suppliers
            if isinstance(item, Mapping) and isinstance(item.get("tag"), str) and isinstance(item.get("entity"), str)
        } if isinstance(suppliers, list) else {}
        for raw_product in products:
            if not isinstance(raw_product, Mapping):
                raise ValueError(f"{source_path} contains a malformed launch product")
            performance = raw_product.get("performance")
            if not isinstance(performance, Mapping):
                raise ValueError(f"{source_path} product lacks performance")
            try:
                envelope = LaunchInsertionEnvelope(
                    vehicle_tag=str(raw_product["tag"]),
                    vehicle_name=str(raw_product["model"]),
                    catalogue_source=source_path,
                    inclination_min_deg=float(performance["inclination_min_deg"]),
                    inclination_nominal_deg=float(performance["nominal_inclination_deg"]),
                    inclination_max_deg=float(performance["inclination_max_deg"]),
                    altitude_min_km=float(performance["altitude_min_km"]),
                    altitude_nominal_km=float(performance["nominal_altitude_km"]),
                    altitude_max_km=float(performance["altitude_max_km"]),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{source_path} contains invalid launch insertion limits") from exc
            supplier = supplier_names.get(str(raw_product.get("supplier_tag")), "")
            candidates.append((envelope, (envelope.vehicle_tag, envelope.vehicle_name, supplier)))
    requested = terminal_inputs.selection.get("selected_launch_vehicle")
    token = _normalised_launch_token(requested) if isinstance(requested, str) else ""
    if token:
        matches = [
            envelope
            for envelope, aliases in candidates
            if any(_launch_tokens_match(token, alias) for alias in aliases)
        ]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise ValueError(f"selected launch vehicle {requested!r} is absent from data/catalogue/launch")
        raise ValueError(f"selected launch vehicle {requested!r} matches multiple catalogue products")
    provider = getattr(getattr(terminal_inputs.mission, "launch", None), "provider", "")
    provider_token = _normalised_launch_token(provider)
    provider_matches = [
        envelope
        for envelope, aliases in candidates
        if provider_token and _launch_tokens_match(provider_token, aliases[2])
    ]
    if provider_matches:
        return provider_matches[0]
    # The existing shell defaults to the first launch option when it has no
    # explicit selection. Preserve that deterministic behaviour while still
    # taking the limits only from the product catalogue.
    return candidates[0][0]


def _normalised_launch_token(value: object) -> str:
    return "".join(character for character in str(value).lower() if character.isalnum())


def _launch_tokens_match(requested: str, candidate: str) -> bool:
    normalised_candidate = _normalised_launch_token(candidate)
    return requested == normalised_candidate or normalised_candidate.startswith(requested)


def _geographic_entry_request(
    phase: BodyPhase,
    finite_burn_map: FiniteBurnAccessMap,
) -> GeographicEntryRequest | None:
    raw = phase.state.get("geographic_entry")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("geographic_entry must be a mapping when declared")
    vehicle_raw = raw.get("vehicle")
    environment_raw = raw.get("environment")
    if not isinstance(vehicle_raw, Mapping) or not isinstance(environment_raw, Mapping):
        raise ValueError("geographic_entry requires vehicle and environment mappings")
    cases = tuple(
        GeographicEntryCase(lineage_id=item.lineage_id, eip_state=item.eip_state)
        for item in finite_burn_map.opportunities
        if item.status == "reachable" and item.eip_state is not None
    )
    if not cases:
        return None
    return GeographicEntryRequest(
        body_id=finite_burn_map.body_id,
        cases=cases,
        vehicle=EntryVehicleModel.model_validate(vehicle_raw),
        environment=EnvironmentModel.model_validate(environment_raw),
    )


def _geographic_descent_request(
    *,
    phase: BodyPhase,
    entry_population: GeographicEntryPopulation,
    environment: EnvironmentModel,
) -> GeographicDescentRequest | None:
    raw = phase.state.get("geographic_descent")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("geographic_descent must be a mapping when declared")
    descent_system_raw = raw.get("descent_system")
    terrain_raw = raw.get("terrain")
    recovery_area_raw = raw.get("recovery_area")
    wind_layers_raw = raw.get("wind_layers", ())
    if not isinstance(descent_system_raw, Mapping):
        raise ValueError("geographic_descent requires a descent_system mapping")
    if not isinstance(terrain_raw, Mapping):
        raise ValueError("geographic_descent requires a terrain mapping")
    if not isinstance(recovery_area_raw, Mapping):
        raise ValueError("geographic_descent requires a recovery_area mapping")
    if not isinstance(wind_layers_raw, (list, tuple)) or not all(isinstance(item, Mapping) for item in wind_layers_raw):
        raise ValueError("geographic_descent wind_layers must be a list of mappings")
    return GeographicDescentRequest(
        body_id=entry_population.body_id,
        entry_population=entry_population,
        descent_system=ParachuteDescentSystem.model_validate(descent_system_raw),
        environment=environment,
        wind_mode=str(raw.get("wind_mode")),
        wind_layers=tuple(WindLayer.model_validate(item) for item in wind_layers_raw),
        wind_maturity=str(raw.get("wind_maturity", "declared_screening")),
        wind_source=str(raw.get("wind_source")),
        wind_limitations=tuple(str(item) for item in raw.get("wind_limitations", ())),
        terrain=FlatTerrainModel.model_validate(terrain_raw),
        recovery_area=RecoveryAreaModel.model_validate(recovery_area_raw),
    )


def _coupled_dispersion_plan(phase: BodyPhase) -> CorrelatedSamplingPlan | None:
    raw = phase.state.get("coupled_dispersion")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("coupled_dispersion must be a mapping when declared")
    return CorrelatedSamplingPlan.model_validate(raw)


def _with_eip_corridor_intercept_comparison(
    population: GeographicEntryPopulation,
    corridor: object,
) -> GeographicEntryPopulation:
    """Attach the decision-relevant P3 EIP-screen versus P4 intercept comparison."""
    if not isinstance(corridor, CoarseEntryCorridor):
        raise ValueError("P4 geographic entry requires the declared P3 EIP corridor")
    intercepts = [sample for sample in population.samples if sample.outcome == "surface_intercept"]
    latitudes = [sample.end_latitude_deg for sample in intercepts]
    longitudes = [sample.end_longitude_deg for sample in intercepts]
    downranges = [sample.downrange_m for sample in intercepts]
    if any(value is None for value in (*latitudes, *longitudes, *downranges)):
        raise ValueError("surface-intercept samples require geographic terminal metrics")
    typed_latitudes = [float(value) for value in latitudes if value is not None]
    typed_longitudes = [float(value) for value in longitudes if value is not None]
    typed_downranges = [float(value) for value in downranges if value is not None]
    in_eip_corridor = sum(
        corridor.minimum_latitude_deg <= latitude <= corridor.maximum_latitude_deg
        and abs((longitude - corridor.central_longitude_deg + 180.0) % 360.0 - 180.0)
        <= corridor.longitude_half_width_deg
        for latitude, longitude in zip(typed_latitudes, typed_longitudes, strict=True)
    )
    comparison = GeographicEntryCorridorComparison(
        eip_corridor=corridor,
        surface_intercept_count=len(intercepts),
        surface_intercept_inside_eip_corridor_count=in_eip_corridor,
        surface_intercept_downrange_min_m=min(typed_downranges) if typed_downranges else None,
        surface_intercept_downrange_max_m=max(typed_downranges) if typed_downranges else None,
        surface_intercept_latitude_min_deg=min(typed_latitudes) if typed_latitudes else None,
        surface_intercept_latitude_max_deg=max(typed_latitudes) if typed_latitudes else None,
        surface_intercept_longitude_min_deg=min(typed_longitudes) if typed_longitudes else None,
        surface_intercept_longitude_max_deg=max(typed_longitudes) if typed_longitudes else None,
    )
    return population.model_copy(update={"eip_corridor_intercept_comparison": comparison})
