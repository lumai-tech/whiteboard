"""T1 invariants for the frozen Hosted Demonstrator Return end-state contracts."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from schema.entry_descent import (
    AerothermalHistory,
    AtmosphericInterfaceState,
    DeltaVAllocation,
    DispersedCasePayload,
    EntryDescentAnalysisSummary,
    EntryDescentDispersedCase,
    EntryDescentIdentity,
    EntryDescentPopulationResult,
    EntryLandingDecisionEvidence,
    EntryTPSCaseResult,
    EntryTPSResult,
    InsertionAcceptanceRule,
    InsertionAccessAtlas,
    InsertionDecisionEvidence,
    InsertionOrbitEnvelopeResult,
    LandingResult,
    LaunchDeliveryEnvelope,
    NumericInterval,
    OrbitStateEnvelope,
    PropulsionDecisionEvidence,
    PropulsionDesignRegion,
    PropulsionRequirementResult,
    RecordReference,
    RecoveryRequirementLevel,
    RecoveryRequirementResult,
    RequiredPerformanceEnvelope,
    RequirementQuantity,
    TPSEnvelope,
)

_DIGEST = "a" * 64
_EPOCH = datetime(2030, 1, 1, tzinfo=UTC)


def _identity() -> EntryDescentIdentity:
    return EntryDescentIdentity(
        run_id="run-001",
        scenario_key="hosted_reentry",
        body_id="reentry_cubesat",
        launch_product_id="falcon9_transporter",
        recovery_package_id="synthetic:koonibba_region_demo_v0",
        model_versions=("entry-descent-t1",),
        dependency_digests=(
            {"name": "environment", "digest": _DIGEST},
            {"name": "recovery", "digest": "b" * 64},
        ),
    )


def _interval(unit: str = "m") -> NumericInterval:
    return NumericInterval(lower=1.0, upper=2.0, unit=unit)


def _history(case_id: str = "case-001") -> AerothermalHistory:
    return AerothermalHistory(
        lineage_id=case_id,
        storage="inline",
        time_s=(0.0, 2.0),
        heating_rate_w_m2=(10.0, 20.0),
        altitude_m=(120_000.0, 110_000.0),
        speed_m_s=(7_500.0, 7_000.0),
        density_kg_m3=(0.0, 0.01),
        peak_heat_flux_w_m2=20.0,
        integrated_heat_load_j_m2=30.0,
        integration_grid_version="entry-grid-v1",
        payload_sha256=_DIGEST,
    )


def _landed_case() -> EntryDescentDispersedCase:
    return EntryDescentDispersedCase(
        case_id="case-001",
        sample_weight=1.0,
        dispersion={
            "source_insertion_lineage_id": "q1-case-001",
            "density_log_scale": 0.0,
            "canopy_cda_fraction": 0.0,
            "wind_north_m_s": 0.0,
            "wind_east_m_s": 0.0,
        },
        terminal_outcome="preferred_target_zone",
        terminal_reason="landed and classified",
        atmospheric_interface=AtmosphericInterfaceState(
            epoch_utc=_EPOCH,
            latitude_deg=-31.0,
            longitude_deg=133.0,
            altitude_m=120_000.0,
            velocity_m_s=7_500.0,
            flight_path_angle_deg=-6.0,
            heading_deg=180.0,
            reference_frame="WGS84_EARTH_FIXED",
        ),
        entry_response={
            "peak_heating_proxy_w_m2": 20.0,
            "peak_deceleration_m_s2": 4.0,
            "integrated_heat_load_proxy_j_m2": 30.0,
            "time_to_subsonic_s": 120.0,
        },
        stability_accepted=True,
        parachute_deployed=True,
        landing=LandingResult(
            epoch_utc=_EPOCH,
            latitude_deg=-31.1,
            longitude_deg=133.1,
            speed_m_s=4.0,
            elapsed_time_s=900.0,
        ),
        containment="preferred_target_zone",
        aerothermal_history=_history(),
    )


def _available_insertion(identity: EntryDescentIdentity) -> InsertionOrbitEnvelopeResult:
    return InsertionOrbitEnvelopeResult(
        identity=identity,
        state="available",
        launch_delivery=LaunchDeliveryEnvelope(
            quoted_nominal_altitude_m=500_000.0,
            quoted_nominal_inclination_deg=97.5,
            altitude_m=NumericInterval(lower=490_000.0, upper=510_000.0, unit="m"),
            inclination_deg=NumericInterval(lower=97.0, upper=98.0, unit="deg"),
            bound_basis="catalogue_quoted",
            source="data/catalogue/launch/falcon9_transporter.yaml",
        ),
        acceptance_rule=InsertionAcceptanceRule(
            permitted_interface_corridor_record_id="mission.recovery_requirements.reentry_cubesat",
            target_perigee_altitude_m=40_000.0,
            maximum_committed_perigee_altitude_m=80_000.0,
            minimum_viable_opportunity_count=1,
            nominal_duration_s=604_800.0,
            minimum_duration_s=86_400.0,
            maximum_duration_s=604_800.0,
        ),
        accepted_orbit=OrbitStateEnvelope(
            altitude_m=(NumericInterval(lower=490_000.0, upper=500_000.0, unit="m"),),
            inclination_deg=(NumericInterval(lower=97.0, upper=98.0, unit="deg"),),
            raan_deg=(NumericInterval(lower=0.0, upper=30.0, unit="deg"),),
            eccentricity=(NumericInterval(lower=0.0, upper=0.01, unit="1"),),
            argument_of_perigee_deg=(NumericInterval(lower=0.0, upper=360.0, unit="deg"),),
            mean_anomaly_deg=(NumericInterval(lower=0.0, upper=360.0, unit="deg"),),
            deployment_windows=({"start_utc": _EPOCH, "end_utc": _EPOCH},),
            joint_region_digest=_DIGEST,
        ),
        near_circular_phase={
            "singularity_threshold_e": 0.01,
            "representation": "eccentricity_vector_and_mean_argument_of_latitude",
            "eccentricity_cos_argument_of_perigee": [{"lower": 0.001, "upper": 0.002, "unit": "1"}],
            "eccentricity_sin_argument_of_perigee": [{"lower": 0.0, "upper": 0.001, "unit": "1"}],
            "mean_argument_of_latitude_deg": [{"lower": 0.0, "upper": 2.0, "unit": "deg"}],
        },
        attempted_case_count=4,
        accepted_case_count=2,
    )


def _recovery(identity: EntryDescentIdentity) -> RecoveryRequirementResult:
    return RecoveryRequirementResult(
        identity=identity,
        levels=tuple(
            RecoveryRequirementLevel(
                level=level,
                name=f"level-{level}",
                state="available",
                source_ids=(f"source-{level}",),
                quantities=(
                    RequirementQuantity(
                        label="required bound",
                        requirement_kind="required",
                        interval=_interval(),
                        confidence_basis="declared screening",
                    ),
                ),
            )
            for level in range(1, 7)
        ),
    )


def _population(identity: EntryDescentIdentity) -> EntryDescentPopulationResult:
    case = _landed_case()
    return EntryDescentPopulationResult(
        identity=identity,
        state="available",
        sampling_seed=7,
        attempted_case_count=1,
        terminal_outcome_counts={"preferred_target_zone": 1},
        cases=DispersedCasePayload(storage="inline", cases=(case,), payload_sha256=_DIGEST),
        selected_reference_case_id=case.case_id,
    )


def _tps(identity: EntryDescentIdentity) -> EntryTPSResult:
    return EntryTPSResult(
        identity=identity,
        state="available",
        source_entry_record_id="mission.entry_descent.reentry_cubesat",
        source_entry_digest=_DIGEST,
        aerothermal_history_digest="b" * 64,
        requested_method="l1",
        effective_method="l1",
        fidelity_rung="L1",
        selected_material_id="harlem",
        material_catalogue_digest="c" * 64,
        attempted_history_count=1,
        evaluated_count=1,
        ineligible_count=0,
        failed_count=0,
        per_case=(
            EntryTPSCaseResult(
                lineage_id="case-001",
                state="evaluated",
                peak_heat_flux_w_m2=1.0,
                integrated_heat_load_j_m2=2.0,
                required_total_thickness_m=0.01,
                estimated_mass_kg=0.2,
            ),
        ),
        governing_case_ids={
            "peak_flux": "case-001",
            "heat_load": "case-001",
            "thickness": "case-001",
            "mass": "case-001",
        },
        required_tps_envelope=TPSEnvelope(
            thickness_m=0.01,
            protected_area_m2=0.1,
            mass_kg=0.2,
            allocated_tps_mass_kg=0.3,
            allocation_state="within_allocation",
        ),
    )


def _propulsion(identity: EntryDescentIdentity) -> PropulsionRequirementResult:
    return PropulsionRequirementResult(
        identity=identity,
        state="available",
        insertion_envelope_record_id="mission.insertion_orbit_envelope.reentry_cubesat",
        recovery_requirement_record_id="mission.recovery_requirements.reentry_cubesat",
        entry_population_record_id="mission.entry_descent.reentry_cubesat",
        delta_v=DeltaVAllocation(
            nominal_m_s=100.0,
            insertion_dispersion_m_s=10.0,
            execution_m_s=5.0,
            state_knowledge_m_s=3.0,
            reserve_m_s=2.0,
            total_required_m_s=120.0,
        ),
        required_performance=RequiredPerformanceEnvelope(
            thrust_min_n=1.0,
            thrust_max_n=2.0,
            burn_duration_min_s=10.0,
            burn_duration_max_s=20.0,
            required_usable_propellant_kg=0.3,
            timing_error_s=1.0,
            pointing_error_deg=0.5,
        ),
    )


def test_complete_contracts_reconcile_and_summary_requires_one_same_run_reference_per_product() -> None:
    identity = _identity()
    insertion = _available_insertion(identity)
    recovery = _recovery(identity)
    population = _population(identity)
    tps = _tps(identity)
    propulsion = _propulsion(identity)
    assert insertion.accepted_case_count == 2
    assert recovery.levels[-1].level == 6
    assert population.cases is not None
    assert tps.required_tps_envelope is not None
    assert propulsion.delta_v.total_required_m_s == 120.0

    summary = EntryDescentAnalysisSummary(
        identity=identity,
        created_utc=_EPOCH,
        purpose_statement="Define insertion, recovery and propulsion requirements.",
        insertion_orbit_envelope="available",
        entry_landing_response="available",
        entry_tps_response="available",
        propulsion_requirement="available",
        dependencies=tuple(
            RecordReference(
                role=role,
                record_id=f"mission.{role}.reentry_cubesat",
                schema_version="1.0",
                content_digest=_DIGEST,
                identity=identity,
            )
            for role in (
                "recovery_requirements",
                "insertion_orbit_envelope",
                "entry_descent",
                "entry_tps",
                "propulsion_requirement",
            )
        ),
    )
    assert len(summary.dependencies) == 5


def test_blocked_and_no_solution_states_cannot_hide_surrogate_results() -> None:
    identity = _identity()
    no_solution = InsertionOrbitEnvelopeResult(
        identity=identity,
        state="no_solution",
        launch_delivery=LaunchDeliveryEnvelope(
            altitude_m=NumericInterval(lower=490_000.0, upper=510_000.0, unit="m"),
            inclination_deg=NumericInterval(lower=97.0, upper=98.0, unit="deg"),
            bound_basis="catalogue_quoted",
            source="catalogue",
        ),
        acceptance_rule=InsertionAcceptanceRule(
            permitted_interface_corridor_record_id="recovery",
            target_perigee_altitude_m=40_000.0,
            maximum_committed_perigee_altitude_m=80_000.0,
            minimum_viable_opportunity_count=1,
            nominal_duration_s=2.0,
            minimum_duration_s=1.0,
            maximum_duration_s=3.0,
        ),
        attempted_case_count=4,
        accepted_case_count=0,
        blocked_reason="no accepted interface opportunity",
    )
    assert no_solution.accepted_orbit is None

    with pytest.raises(ValidationError, match="no-solution insertion result"):
        InsertionOrbitEnvelopeResult.model_validate(
            {**no_solution.model_dump(mode="json"), "accepted_orbit": _available_insertion(identity).accepted_orbit}
        )

    available = _available_insertion(identity)
    with pytest.raises(ValidationError, match="non-singular phase"):
        InsertionOrbitEnvelopeResult.model_validate(
            {**available.model_dump(mode="json"), "near_circular_phase": None}
        )

    with pytest.raises(ValidationError, match="blocked propulsion requirement"):
        PropulsionRequirementResult(
            identity=identity,
            state="blocked",
            insertion_envelope_record_id="insertion",
            recovery_requirement_record_id="recovery",
            entry_population_record_id="entry",
            delta_v=_propulsion(identity).delta_v,
            blocked_reason="missing recovery geometry",
        )


def test_contracts_reject_mixed_identity_bad_ordering_fabricated_landing_and_candidate_input() -> None:
    identity = _identity()
    with pytest.raises(ValidationError, match="stable name ordering"):
        EntryDescentIdentity.model_validate(
            {
                **identity.model_dump(mode="json"),
                "dependency_digests": ({"name": "z", "digest": _DIGEST}, {"name": "a", "digest": _DIGEST}),
            }
        )

    with pytest.raises(ValidationError, match="must retain all six levels"):
        RecoveryRequirementResult(identity=identity, levels=_recovery(identity).levels[::-1])

    with pytest.raises(ValidationError, match="entry failure"):
        EntryDescentDispersedCase(
            case_id="failed-case",
            sample_weight=1.0,
            dispersion={
                "source_insertion_lineage_id": "q1-failed-case",
                "density_log_scale": 0.0,
                "canopy_cda_fraction": 0.0,
                "wind_north_m_s": 0.0,
                "wind_east_m_s": 0.0,
            },
            terminal_outcome="entry_failure",
            terminal_reason="entry integration failed",
            landing=LandingResult(
                epoch_utc=_EPOCH,
                latitude_deg=0.0,
                longitude_deg=0.0,
                speed_m_s=1.0,
                elapsed_time_s=1.0,
            ),
        )

    with pytest.raises(ValidationError, match="extra_forbidden"):
        PropulsionRequirementResult.model_validate(
            {**_propulsion(identity).model_dump(mode="json"), "candidate_thrust_n": 2.0}
        )

    other_identity = EntryDescentIdentity.model_validate({**identity.model_dump(mode="json"), "run_id": "run-002"})
    dependencies = [
        RecordReference(
            role=role,
            record_id=role,
            schema_version="1.0",
            content_digest=_DIGEST,
            identity=identity,
        )
        for role in (
            "recovery_requirements",
            "insertion_orbit_envelope",
            "entry_descent",
            "entry_tps",
            "propulsion_requirement",
        )
    ]
    dependencies[-1] = RecordReference.model_validate(
        {**dependencies[-1].model_dump(mode="json"), "identity": other_identity}
    )
    with pytest.raises(ValidationError, match="must share the exact selection"):
        EntryDescentAnalysisSummary(
            identity=identity,
            created_utc=_EPOCH,
            purpose_statement="test",
            insertion_orbit_envelope="blocked",
            entry_landing_response="blocked",
            entry_tps_response="blocked",
            propulsion_requirement="blocked",
            dependencies=tuple(dependencies),
        )


def test_lossless_history_rejects_decimated_data_and_tps_accounting_reconciles() -> None:
    with pytest.raises(ValidationError, match="stored heat load"):
        AerothermalHistory.model_validate({**_history().model_dump(mode="json"), "integrated_heat_load_j_m2": 31.0})

    with pytest.raises(ValidationError, match="content-addressed histories"):
        AerothermalHistory(
            lineage_id="case-001",
            storage="content_addressed",
            time_s=(0.0, 1.0),
            peak_heat_flux_w_m2=1.0,
            integrated_heat_load_j_m2=1.0,
            integration_grid_version="grid",
            payload_sha256=_DIGEST,
        )

    with pytest.raises(ValidationError, match="TPS case states must reconcile"):
        EntryTPSResult.model_validate({**_tps(_identity()).model_dump(mode="json"), "failed_count": 1})


def test_reviewed_golden_fixture_covers_complete_blocked_and_no_solution_states() -> None:
    fixture = json.loads(Path("tests/fixtures/entry_descent/t1_contract_states.json").read_text())
    identity = EntryDescentIdentity.model_validate(fixture["identity"])
    complete_case = EntryDescentDispersedCase.model_validate(fixture["complete_dispersed_case"])
    blocked_level = RecoveryRequirementLevel.model_validate(fixture["blocked_recovery_level"])
    no_solution = InsertionOrbitEnvelopeResult.model_validate(
        {"identity": identity, **fixture["no_solution_insertion"]}
    )
    assert complete_case.aerothermal_history is not None
    assert blocked_level.quantities == ()
    assert no_solution.accepted_orbit is None


def test_u0_decision_evidence_fixture_freezes_complete_and_not_derived_payloads() -> None:
    fixture = json.loads(Path("tests/fixtures/entry_descent/u0_decision_evidence.json").read_text())

    q1 = InsertionDecisionEvidence.model_validate(fixture["q1_complete"])
    q2 = EntryLandingDecisionEvidence.model_validate(fixture["q2_complete"])
    q3 = PropulsionDecisionEvidence.model_validate(fixture["q3_complete"])
    assert q1.access_atlas.state == "available"
    assert q2.required_landing_ellipse.kind == "required"
    assert q2.achieved_landing_ellipse.kind == "achieved"
    assert q3.design_region.state == "available"

    assert InsertionAccessAtlas.model_validate(fixture["q1_atlas_not_derived"]).state == "not_derived"
    assert PropulsionDesignRegion.model_validate(fixture["q3_region_not_derived"]).state == "not_derived"


def test_u0_decision_evidence_rejects_incomplete_figure_payloads_and_unreached_chute_outputs() -> None:
    fixture = json.loads(Path("tests/fixtures/entry_descent/u0_decision_evidence.json").read_text())
    with pytest.raises(ValidationError, match="must reconcile"):
        InsertionDecisionEvidence.model_validate(
            {
                **fixture["q1_complete"],
                "access_atlas": {
                    **fixture["q1_complete"]["access_atlas"],
                    "cells": [
                        {
                            **fixture["q1_complete"]["access_atlas"]["cells"][0],
                            "terminal_counts": {"accepted": 1},
                        }
                    ],
                },
            }
        )
    with pytest.raises(ValidationError, match="distinct required and achieved ellipses"):
        EntryLandingDecisionEvidence.model_validate(
            {
                **fixture["q2_complete"],
                "achieved_landing_ellipse": fixture["q2_complete"]["required_landing_ellipse"],
            }
        )
    with pytest.raises(ValidationError, match="outcomes must reconcile"):
        EntryLandingDecisionEvidence.model_validate(
            {
                **fixture["q2_complete"],
                "entry_angle_sensitivity": {
                    **fixture["q2_complete"]["entry_angle_sensitivity"],
                    "populations": [
                        {
                            **fixture["q2_complete"]["entry_angle_sensitivity"]["populations"][0],
                            "terminal_outcome_counts": {"recovery_polygon": 2},
                        },
                        fixture["q2_complete"]["entry_angle_sensitivity"]["populations"][1],
                    ],
                },
            }
        )
    with pytest.raises(ValidationError, match="all six entry-state error sources"):
        PropulsionDecisionEvidence.model_validate(
            {
                **fixture["q3_complete"],
                "entry_state_error_allocations": [
                    *fixture["q3_complete"]["entry_state_error_allocations"][:-1],
                    {**fixture["q3_complete"]["entry_state_error_allocations"][-1], "source": "vehicle_mass"},
                ],
            }
        )
    with pytest.raises(ValidationError, match="requires a deployed parachute"):
        EntryDescentDispersedCase.model_validate(
            {
                **_landed_case().model_dump(mode="json"),
                "parachute_deployed": False,
                "parachute_deployment": {
                    "mach": 0.5,
                    "dynamic_pressure_pa": 10.0,
                    "altitude_m": 1000.0,
                    "vertical_rate_m_s": 5.0,
                },
            }
        )
