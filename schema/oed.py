"""Immutable, frame-safe contracts for coupled orbit–entry–descent evidence.

These contracts deliberately describe a handoff only.  They contain no scenario,
catalogue, result-store or API dependency and do not alter the current F0 path.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_STATE_COMPONENT_ORDER = ("x", "y", "z", "vx", "vy", "vz")
_Vector3 = tuple[float, float, float]
_Matrix6 = tuple[
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
]


def _is_positive_semidefinite(matrix: _Matrix6, *, tolerance: float = 1e-10) -> bool:
    """Return whether a symmetric 6x6 matrix admits a tolerance-aware Cholesky factor.

    Covariances may be positive *semi*-definite (for example, when a declared
    component is constrained exactly).  The pivot handling below consequently
    accepts a near-zero diagonal only when its remaining column is also zero,
    instead of requiring a strictly positive-definite matrix.
    """
    factor = [[0.0 for _ in range(6)] for _ in range(6)]
    for row_index in range(6):
        for column_index in range(row_index + 1):
            residual = matrix[row_index][column_index] - sum(
                factor[row_index][inner] * factor[column_index][inner]
                for inner in range(column_index)
            )
            if row_index == column_index:
                if residual < -tolerance:
                    return False
                factor[row_index][column_index] = math.sqrt(max(0.0, residual))
            elif factor[column_index][column_index] > tolerance:
                factor[row_index][column_index] = residual / factor[column_index][column_index]
            elif abs(residual) > tolerance:
                return False
    return True


class _FrozenOedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CartesianState(_FrozenOedModel):
    """A Cartesian position/velocity state with explicit UTC epoch and frame."""

    epoch_utc: datetime
    reference_frame: str = Field(min_length=1)
    position_m: _Vector3
    velocity_m_s: _Vector3

    @field_validator("epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("epoch_utc must be timezone-aware UTC")
        return value

    @field_validator("position_m", "velocity_m_s")
    @classmethod
    def _require_finite_vector(cls, value: _Vector3) -> _Vector3:
        if not all(math.isfinite(component) for component in value):
            raise ValueError("Cartesian state vectors must contain only finite values")
        return value


class CartesianCovariance(_FrozenOedModel):
    """A symmetric covariance for the declared Cartesian state convention."""

    epoch_utc: datetime
    reference_frame: str = Field(min_length=1)
    component_order: tuple[str, str, str, str, str, str] = _STATE_COMPONENT_ORDER
    matrix: _Matrix6

    @field_validator("epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("epoch_utc must be timezone-aware UTC")
        return value

    @model_validator(mode="after")
    def _validate_matrix(self) -> CartesianCovariance:
        if self.component_order != _STATE_COMPONENT_ORDER:
            raise ValueError("component_order must be (x, y, z, vx, vy, vz)")
        for row in self.matrix:
            if not all(math.isfinite(value) for value in row):
                raise ValueError("covariance matrix must contain only finite values")
        for index in range(6):
            if self.matrix[index][index] <= 0.0:
                raise ValueError("covariance diagonal must be positive")
            for other_index in range(index):
                if not math.isclose(
                    self.matrix[index][other_index],
                    self.matrix[other_index][index],
                    rel_tol=0.0,
                    abs_tol=1e-12,
                ):
                    raise ValueError("covariance matrix must be symmetric")
        if not _is_positive_semidefinite(self.matrix):
            raise ValueError("covariance matrix must be positive semidefinite")
        return self


class EipHandoff(_FrozenOedModel):
    """The nominal state and covariance passed across the orbit-to-entry seam."""

    nominal_state: CartesianState
    covariance: CartesianCovariance

    @model_validator(mode="after")
    def _require_matching_context(self) -> EipHandoff:
        if self.nominal_state.epoch_utc != self.covariance.epoch_utc:
            raise ValueError("nominal state and covariance must have the same epoch_utc")
        if self.nominal_state.reference_frame != self.covariance.reference_frame:
            raise ValueError("nominal state and covariance must have the same reference_frame")
        return self


class ControlledRecoveryPackage(_FrozenOedModel):
    """Immutable, body-owned recovery-area reference for a controlled return."""

    body_id: str = Field(min_length=1)
    recovery_area_reference: str = Field(min_length=1)
    maturity: Literal["open", "screening", "authority_backed"]
    limitations: tuple[str, ...] = ()


class InsertionOrbit(_FrozenOedModel):
    """Keplerian insertion orbit for deterministic architecture screening.

    Angles are degrees and SI is used everywhere else.  This deliberately
    bounded contract supports the circular and near-circular LEO families in
    OED P2; it is not a general mission-design ephemeris format.
    """

    epoch_utc: datetime
    semi_major_axis_m: float = Field(gt=6_371_000.0)
    eccentricity: float = Field(ge=0.0, lt=0.2)
    inclination_deg: float = Field(ge=0.0, le=180.0)
    raan_deg: float
    argument_of_perigee_deg: float = 0.0
    true_anomaly_deg: float = 0.0

    @field_validator("epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("epoch_utc must be timezone-aware UTC")
        return value

    @field_validator(
        "raan_deg",
        "argument_of_perigee_deg",
        "true_anomaly_deg",
    )
    @classmethod
    def _require_finite_angle(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("orbital angles must be finite")
        return value


class EntryInterfaceDefinition(_FrozenOedModel):
    """The single, descending altitude-crossing event used by OED kernels."""

    altitude_m: float = Field(gt=0.0)
    direction: Literal["descending"] = "descending"
    event_tolerance_m: float = Field(gt=0.0, default=10.0)


class CoarseEntryCorridor(_FrozenOedModel):
    """Latitude/longitude bounds for the P2 upstream entry screen only."""

    minimum_latitude_deg: float = Field(ge=-90.0, le=90.0)
    maximum_latitude_deg: float = Field(ge=-90.0, le=90.0)
    central_longitude_deg: float = Field(ge=-180.0, le=180.0)
    longitude_half_width_deg: float = Field(gt=0.0, le=180.0)

    @model_validator(mode="after")
    def _require_ordered_latitudes(self) -> CoarseEntryCorridor:
        if self.minimum_latitude_deg > self.maximum_latitude_deg:
            raise ValueError("minimum_latitude_deg must not exceed maximum_latitude_deg")
        return self


class OrbitalAccessScreeningRequest(_FrozenOedModel):
    """Declared bounded population for an impulsive orbital-access screen."""

    body_id: str = Field(min_length=1)
    insertion_orbit: InsertionOrbit
    mission_duration_s: float = Field(gt=0.0)
    candidate_spacing_s: float = Field(gt=0.0)
    retrograde_delta_v_m_s: float | None = Field(default=None, gt=0.0)
    target_perigee_altitude_m: float | None = Field(default=None, ge=-100_000.0, le=120_000.0)
    maximum_committed_perigee_altitude_m: float = Field(ge=-100_000.0, le=120_000.0)
    entry_interface: EntryInterfaceDefinition
    corridor: CoarseEntryCorridor

    @model_validator(mode="after")
    def _require_one_impulsive_burn_definition(self) -> OrbitalAccessScreeningRequest:
        if (self.retrograde_delta_v_m_s is None) == (self.target_perigee_altitude_m is None):
            raise ValueError("define exactly one of retrograde_delta_v_m_s or target_perigee_altitude_m")
        if (
            self.target_perigee_altitude_m is not None
            and self.target_perigee_altitude_m > self.maximum_committed_perigee_altitude_m
        ):
            raise ValueError("target perigee must satisfy the atmospheric-commitment threshold")
        return self


class OrbitalAccessOpportunity(_FrozenOedModel):
    """One attempted impulsive opportunity with an inspectable outcome."""

    candidate_index: int = Field(ge=0)
    burn_epoch_utc: datetime
    status: Literal[
        "reachable",
        "no_orbital_access",
        "no_deorbit_opportunity",
        "burn_infeasible",
        "solver_failure",
    ]
    rejection_reason: (
        Literal[
            "unreachable_latitude",
            "outside_entry_corridor",
            "no_descending_entry_interface",
            "retrograde_delta_v_exceeds_speed",
            "invalid_physical_delta_v",
            "insufficient_propellant",
            "grazing_entry_not_committed",
            "solver_nonconvergence",
        ]
        | None
    ) = None
    eip_state: CartesianState | None = None
    eip_latitude_deg: float | None = None
    eip_longitude_deg: float | None = None
    applied_retrograde_delta_v_m_s: float | None = Field(default=None, ge=0.0)
    osculating_perigee_altitude_m: float | None = None
    geometrically_reachable: bool = False
    entry_committed: bool = False

    @field_validator("burn_epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("burn_epoch_utc must be timezone-aware UTC")
        return value

    @model_validator(mode="after")
    def _require_consistent_outcome(self) -> OrbitalAccessOpportunity:
        if self.status == "reachable" and self.rejection_reason is not None:
            raise ValueError("reachable opportunities cannot carry a rejection_reason")
        if self.status != "reachable" and self.rejection_reason is None:
            raise ValueError("rejected opportunities require a rejection_reason")
        if self.eip_state is None and (self.eip_latitude_deg is not None or self.eip_longitude_deg is not None):
            raise ValueError("EIP coordinates require an EIP state")
        if self.eip_state is not None and (self.eip_latitude_deg is None or self.eip_longitude_deg is None):
            raise ValueError("an EIP state requires both EIP coordinates")
        if self.eip_state is None and self.osculating_perigee_altitude_m is not None:
            raise ValueError("osculating perigee evidence requires an EIP state")
        if self.eip_state is not None and self.applied_retrograde_delta_v_m_s is None:
            raise ValueError("an EIP state requires its applied ideal retrograde delta-v")
        if self.geometrically_reachable and self.eip_state is None:
            raise ValueError("geometric reachability requires an EIP state")
        if self.entry_committed and (self.status != "reachable" or not self.geometrically_reachable):
            raise ValueError("entry commitment requires a reachable geometric corridor intersection")
        if self.status == "reachable" and not self.entry_committed:
            raise ValueError("reachable opportunities must be atmospherically committed")
        if self.rejection_reason == "grazing_entry_not_committed" and not self.geometrically_reachable:
            raise ValueError("grazing-entry rejection requires a geometric corridor intersection")
        return self


class OrbitalAccessMap(_FrozenOedModel):
    """Body-scoped, deterministic P2 screening outcome for one orbit family."""

    body_id: str = Field(min_length=1)
    mode: Literal["architecture_envelope_screening"] = "architecture_envelope_screening"
    model_version: str = Field(min_length=1)
    opportunities: tuple[OrbitalAccessOpportunity, ...]
    reachable_opportunity_count: int = Field(ge=0)
    geometrically_reachable_opportunity_count: int = Field(ge=0)
    rejected_opportunity_count: int = Field(ge=0)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_complete_accounting(self) -> OrbitalAccessMap:
        if self.reachable_opportunity_count + self.rejected_opportunity_count != len(self.opportunities):
            raise ValueError("opportunity counts must account for every attempted candidate")
        if sum(item.status == "reachable" for item in self.opportunities) != self.reachable_opportunity_count:
            raise ValueError("reachable_opportunity_count must match opportunities")
        if sum(item.geometrically_reachable for item in self.opportunities) != (
            self.geometrically_reachable_opportunity_count
        ):
            raise ValueError("geometrically_reachable_opportunity_count must match opportunities")
        if self.reachable_opportunity_count > self.geometrically_reachable_opportunity_count:
            raise ValueError("committed opportunities cannot exceed geometric corridor intersections")
        return self


class InjectionOrbitCase(_FrozenOedModel):
    """One named, declared insertion-orbit case in a P3 screening envelope."""

    case_id: str = Field(min_length=1)
    insertion_orbit: InsertionOrbit


class InjectionEnvelope(_FrozenOedModel):
    """Finite set of named orbit cases; P3 does not infer a launch distribution."""

    cases: tuple[InjectionOrbitCase, ...] = Field(min_length=1)
    mission_duration_s: float = Field(gt=0.0)
    candidate_spacing_s: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _require_unique_case_ids(self) -> InjectionEnvelope:
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("injection-envelope case_id values must be unique")
        return self


class PhysicalExecutionAllocation(_FrozenOedModel):
    """Physical burn allocation consumed by the finite-burn model."""

    commanded_delta_v_m_s: float = Field(gt=0.0)
    delta_v_error_cases_m_s: tuple[float, ...] = (0.0,)
    burn_duration_fraction_cases: tuple[float, ...] = (1.0,)

    @model_validator(mode="after")
    def _require_nominal_error_case(self) -> PhysicalExecutionAllocation:
        if not all(math.isfinite(value) for value in self.delta_v_error_cases_m_s):
            raise ValueError("delta_v_error_cases_m_s must contain finite values")
        if 0.0 not in self.delta_v_error_cases_m_s:
            raise ValueError("delta_v_error_cases_m_s must include the nominal zero-error case")
        if len(self.delta_v_error_cases_m_s) != len(set(self.delta_v_error_cases_m_s)):
            raise ValueError("delta_v_error_cases_m_s must be unique")
        if any(self.commanded_delta_v_m_s + value <= 0.0 for value in self.delta_v_error_cases_m_s):
            raise ValueError("physical delta-v cases must remain positive")
        if not all(math.isfinite(value) and 0.0 < value <= 1.0 for value in self.burn_duration_fraction_cases):
            raise ValueError("burn_duration_fraction_cases must be finite values in (0, 1]")
        if 1.0 not in self.burn_duration_fraction_cases:
            raise ValueError("burn_duration_fraction_cases must include the nominal full-duration case")
        if len(self.burn_duration_fraction_cases) != len(set(self.burn_duration_fraction_cases)):
            raise ValueError("burn_duration_fraction_cases must be unique")
        return self


class ProgrammeContingency(_FrozenOedModel):
    """Non-physical programme reserve, deliberately excluded from burn dynamics."""

    delta_v_m_s: float = Field(ge=0.0)
    rationale: str = Field(min_length=1)


class BurnExecutionCase(_FrozenOedModel):
    """One named physical execution case; never a programme reserve.

    Navigation-state offsets use the local radial, along-track and normal
    (RTN) frame evaluated at the actual ignition epoch. They are deterministic
    screening cases, not a covariance or probability distribution.
    """

    case_id: str = Field(min_length=1)
    maturity: Literal["declared_screening", "sourced"] = "declared_screening"
    source: str = Field(min_length=1)
    thrust_scale: float = Field(gt=0.0)
    specific_impulse_scale: float = Field(gt=0.0)
    pointing_offset_deg: float = Field(gt=-90.0, lt=90.0)
    ignition_delay_s: float = Field(ge=0.0)
    minimum_burn_duration_s: float = Field(ge=0.0)
    pre_burn_position_offset_rtn_m: _Vector3 = (0.0, 0.0, 0.0)
    pre_burn_velocity_offset_rtn_m_s: _Vector3 = (0.0, 0.0, 0.0)

    @field_validator("pre_burn_position_offset_rtn_m", "pre_burn_velocity_offset_rtn_m_s")
    @classmethod
    def _require_finite_rtn_offset(cls, value: _Vector3) -> _Vector3:
        if not all(math.isfinite(component) for component in value):
            raise ValueError("RTN execution-case offsets must contain only finite values")
        return value


class BurnExecutionModel(_FrozenOedModel):
    """Constant-thrust finite-burn model for P3 architecture screening."""

    thrust_n: float = Field(gt=0.0)
    specific_impulse_s: float = Field(gt=0.0)
    initial_mass_kg: float = Field(gt=0.0)
    dry_mass_kg: float = Field(gt=0.0)
    physical_allocation: PhysicalExecutionAllocation
    programme_contingency: ProgrammeContingency
    execution_cases: tuple[BurnExecutionCase, ...] = Field(min_length=1)
    integration_step_s: float = Field(gt=0.0, le=10.0, default=1.0)

    @model_validator(mode="after")
    def _require_positive_propellant(self) -> BurnExecutionModel:
        if self.dry_mass_kg >= self.initial_mass_kg:
            raise ValueError("dry_mass_kg must remain below initial_mass_kg")
        case_ids = [case.case_id for case in self.execution_cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("execution_cases case_id values must be unique")
        if "nominal" not in case_ids:
            raise ValueError("execution_cases must include the nominal case")
        return self


class FiniteBurnScreeningRequest(_FrozenOedModel):
    """P3 deterministic injection-envelope / finite-burn EIP screen request."""

    body_id: str = Field(min_length=1)
    injection_envelope: InjectionEnvelope
    burn_execution: BurnExecutionModel
    entry_interface: EntryInterfaceDefinition
    corridor: CoarseEntryCorridor


class FiniteBurnOpportunity(_FrozenOedModel):
    """One fully accounted P3 injection case, burn-error case and epoch."""

    lineage_id: str = Field(min_length=1)
    injection_case_id: str = Field(min_length=1)
    execution_case_id: str = Field(min_length=1)
    delta_v_error_m_s: float
    burn_duration_fraction: float = Field(gt=0.0, le=1.0)
    candidate_index: int = Field(ge=0)
    burn_epoch_utc: datetime
    ignition_epoch_utc: datetime | None = None
    status: Literal[
        "reachable",
        "no_orbital_access",
        "no_deorbit_opportunity",
        "burn_truncated",
        "burn_infeasible",
        "solver_failure",
    ]
    rejection_reason: (
        Literal[
            "unreachable_latitude",
            "outside_entry_corridor",
            "no_descending_entry_interface",
            "early_termination",
            "retrograde_delta_v_exceeds_speed",
            "invalid_physical_delta_v",
            "insufficient_propellant",
            "minimum_impulse_not_met",
            "solver_nonconvergence",
        ]
        | None
    ) = None
    burn_duration_s: float | None = Field(default=None, ge=0.0)
    propellant_consumed_kg: float | None = Field(default=None, ge=0.0)
    delivered_delta_v_m_s: float | None = Field(default=None, ge=0.0)
    ideal_delta_v_m_s: float | None = Field(default=None, ge=0.0)
    integrated_delta_v_m_s: float | None = Field(default=None, ge=0.0)
    gravity_steering_loss_m_s: float | None = None
    post_burn_state: CartesianState | None = None
    eip_state: CartesianState | None = None
    eip_latitude_deg: float | None = None
    eip_longitude_deg: float | None = None

    @field_validator("burn_epoch_utc", "ignition_epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("burn_epoch_utc must be timezone-aware UTC")
        return value

    @model_validator(mode="after")
    def _require_consistent_outcome(self) -> FiniteBurnOpportunity:
        if self.status == "reachable" and self.rejection_reason is not None:
            raise ValueError("reachable opportunities cannot carry a rejection_reason")
        if self.status != "reachable" and self.rejection_reason is None:
            raise ValueError("rejected opportunities require a rejection_reason")
        if self.eip_state is None and (self.eip_latitude_deg is not None or self.eip_longitude_deg is not None):
            raise ValueError("EIP coordinates require an EIP state")
        if self.eip_state is not None and (self.eip_latitude_deg is None or self.eip_longitude_deg is None):
            raise ValueError("an EIP state requires both EIP coordinates")
        return self


class FiniteBurnAccessMap(_FrozenOedModel):
    """Exhaustive P3 finite-burn screening result for a declared envelope."""

    body_id: str = Field(min_length=1)
    mode: Literal["architecture_envelope_screening"] = "architecture_envelope_screening"
    model_version: str = Field(min_length=1)
    opportunities: tuple[FiniteBurnOpportunity, ...]
    reachable_opportunity_count: int = Field(ge=0)
    rejected_opportunity_count: int = Field(ge=0)
    eligible_opportunity_count: int = Field(ge=0)
    corridor_eligible_opportunity_count: int = Field(ge=0)
    physical_terminal_opportunity_count: int = Field(ge=0)
    numerical_failure_opportunity_count: int = Field(ge=0)
    physical_allocation: PhysicalExecutionAllocation
    programme_contingency: ProgrammeContingency
    execution_cases: tuple[BurnExecutionCase, ...]
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_complete_accounting(self) -> FiniteBurnAccessMap:
        if self.reachable_opportunity_count + self.rejected_opportunity_count != len(self.opportunities):
            raise ValueError("opportunity counts must account for every attempted candidate")
        if sum(item.status == "reachable" for item in self.opportunities) != self.reachable_opportunity_count:
            raise ValueError("reachable_opportunity_count must match opportunities")
        if self.eligible_opportunity_count != sum(
            item.status not in {"burn_infeasible", "solver_failure"} for item in self.opportunities
        ):
            raise ValueError("eligible_opportunity_count must exclude only terminal physical/numerical failures")
        if self.corridor_eligible_opportunity_count != sum(
            item.status not in {"burn_infeasible", "solver_failure", "burn_truncated"} for item in self.opportunities
        ):
            raise ValueError(
                "corridor_eligible_opportunity_count must exclude physical, numerical and early-termination outcomes"
            )
        if self.physical_terminal_opportunity_count != sum(
            item.status == "burn_infeasible" for item in self.opportunities
        ):
            raise ValueError("physical_terminal_opportunity_count must match burn-infeasible outcomes")
        if self.numerical_failure_opportunity_count != sum(
            item.status == "solver_failure" for item in self.opportunities
        ):
            raise ValueError("numerical_failure_opportunity_count must match solver failures")
        case_ids = {case.case_id for case in self.execution_cases}
        if not case_ids or any(item.execution_case_id not in case_ids for item in self.opportunities):
            raise ValueError("every opportunity must reference a declared execution case")
        return self


class PassiveStabilityEnvelope(_FrozenOedModel):
    """Declared EIP envelope within which passive zero-lift entry is accepted."""

    minimum_fpa_deg: float = Field(ge=-90.0, lt=0.0)
    maximum_fpa_deg: float = Field(gt=-90.0, le=0.0)
    minimum_speed_m_s: float = Field(gt=0.0)
    maximum_speed_m_s: float = Field(gt=0.0)
    maturity: Literal["declared_screening", "sourced"] = "declared_screening"
    source: str = Field(min_length=1)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_ordered_envelope(self) -> PassiveStabilityEnvelope:
        if self.minimum_fpa_deg > self.maximum_fpa_deg:
            raise ValueError("minimum_fpa_deg must not exceed maximum_fpa_deg")
        if self.minimum_speed_m_s > self.maximum_speed_m_s:
            raise ValueError("minimum_speed_m_s must not exceed maximum_speed_m_s")
        return self


class EntryVehicleModel(_FrozenOedModel):
    """Body-specific passive entry inputs; no solver dispatch depends on identity."""

    mass_kg: float = Field(gt=0.0)
    reference_diameter_m: float = Field(gt=0.0)
    drag_coefficient: float = Field(gt=0.0)
    nose_radius_m: float = Field(gt=0.0)
    lift_to_drag_ratio: float = Field(default=0.0, ge=0.0, le=0.0)
    stability_envelope: PassiveStabilityEnvelope
    maturity: Literal["declared_screening", "sourced"] = "declared_screening"
    source: str = Field(min_length=1)
    limitations: tuple[str, ...] = ()


class EnvironmentModel(_FrozenOedModel):
    """Declared rotating-Earth, gravity and atmosphere basis for P4 entry."""

    gravity_model: Literal["point_mass"] = "point_mass"
    atmosphere_model: Literal["exponential"] = "exponential"
    earth_shape: Literal["wgs84", "sphere"] = "wgs84"
    gravitational_parameter_m3_s2: float = Field(gt=0.0)
    earth_semi_major_axis_m: float = Field(gt=0.0)
    earth_flattening: float = Field(ge=0.0, lt=0.1)
    earth_rotation_rate_rad_s: float
    sea_level_density_kg_m3: float = Field(ge=0.0)
    density_scale_height_m: float = Field(gt=0.0)
    density_scale: float = Field(gt=0.0)
    maximum_duration_s: float = Field(gt=0.0, le=10_000.0, default=2_400.0)
    integration_step_s: float = Field(gt=0.0, le=20.0, default=2.0)
    subsonic_speed_m_s: float = Field(gt=0.0, default=343.0)
    maturity: Literal["declared_screening", "sourced"] = "declared_screening"
    source: str = Field(min_length=1)
    limitations: tuple[str, ...] = ()

    @field_validator("earth_rotation_rate_rad_s")
    @classmethod
    def _require_finite_rotation_rate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("earth_rotation_rate_rad_s must be finite")
        return value


class GeographicEntryCase(_FrozenOedModel):
    """One P3 EIP lineage selected for P4 atmospheric propagation."""

    lineage_id: str = Field(min_length=1)
    eip_state: CartesianState


class GeographicEntryRequest(_FrozenOedModel):
    """Body-scoped P4 entry population assembled from accepted P3 EIP states."""

    body_id: str = Field(min_length=1)
    cases: tuple[GeographicEntryCase, ...] = Field(min_length=1)
    vehicle: EntryVehicleModel
    environment: EnvironmentModel

    @model_validator(mode="after")
    def _require_unique_lineage(self) -> GeographicEntryRequest:
        lineage_ids = [case.lineage_id for case in self.cases]
        if len(lineage_ids) != len(set(lineage_ids)):
            raise ValueError("geographic entry lineage_id values must be unique")
        return self


class GeographicEntryTracePoint(_FrozenOedModel):
    """One aligned Earth-fixed trace point from a P4 atmospheric trajectory."""

    time_s: float = Field(ge=0.0)
    latitude_deg: float = Field(ge=-90.0, le=90.0)
    longitude_deg: float = Field(ge=-180.0, le=180.0)
    altitude_m: float
    speed_m_s: float = Field(ge=0.0)
    flight_path_angle_deg: float = Field(ge=-90.0, le=90.0)
    downrange_m: float
    crossrange_m: float
    heating_rate_w_m2: float = Field(ge=0.0)
    dynamic_pressure_pa: float = Field(ge=0.0)
    deceleration_g: float = Field(ge=0.0)


class GeographicEntrySample(_FrozenOedModel):
    """One explicit P4 atmospheric outcome with stable P3 lineage."""

    lineage_id: str = Field(min_length=1)
    eip_epoch_utc: datetime
    eip_reference_frame: str = Field(min_length=1)
    outcome: Literal[
        "surface_intercept",
        "skip_out",
        "duration_limit_exceeded",
        "stability_outside_envelope",
        "solver_failure",
    ]
    stability_accepted: bool
    initial_fpa_deg: float
    initial_speed_m_s: float = Field(ge=0.0)
    end_epoch_utc: datetime | None = None
    end_latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    end_longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    end_altitude_m: float | None = None
    downrange_m: float | None = None
    crossrange_m: float | None = None
    peak_heating_rate_w_m2: float | None = Field(default=None, ge=0.0)
    heat_load_j_m2: float | None = Field(default=None, ge=0.0)
    peak_deceleration_g: float | None = Field(default=None, ge=0.0)
    peak_dynamic_pressure_pa: float | None = Field(default=None, ge=0.0)
    time_to_subsonic_s: float | None = Field(default=None, ge=0.0)
    trace: tuple[GeographicEntryTracePoint, ...] = ()

    @field_validator("eip_epoch_utc", "end_epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value)):
            raise ValueError("entry epochs must be timezone-aware UTC")
        return value

    @model_validator(mode="after")
    def _require_outcome_payload(self) -> GeographicEntrySample:
        if self.outcome == "stability_outside_envelope":
            if self.stability_accepted or self.trace:
                raise ValueError("stability rejection cannot contain an accepted trajectory")
            return self
        if not self.stability_accepted:
            raise ValueError("propagated entry outcomes require accepted stability")
        if not self.trace or self.end_epoch_utc is None:
            raise ValueError("propagated entry outcomes require a trace and end epoch")
        return self


class GeographicEntryCorridorComparison(_FrozenOedModel):
    """P4 surface-intercept comparison against the upstream P3 EIP screen."""

    eip_corridor: CoarseEntryCorridor
    surface_intercept_count: int = Field(ge=0)
    surface_intercept_inside_eip_corridor_count: int = Field(ge=0)
    surface_intercept_downrange_min_m: float | None = Field(default=None, ge=0.0)
    surface_intercept_downrange_max_m: float | None = Field(default=None, ge=0.0)
    surface_intercept_latitude_min_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    surface_intercept_latitude_max_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    surface_intercept_longitude_min_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    surface_intercept_longitude_max_deg: float | None = Field(default=None, ge=-180.0, le=180.0)

    @model_validator(mode="after")
    def _require_consistent_surface_comparison(self) -> GeographicEntryCorridorComparison:
        if self.surface_intercept_inside_eip_corridor_count > self.surface_intercept_count:
            raise ValueError("surface-intercept corridor count cannot exceed surface-intercept count")
        metrics = (
            self.surface_intercept_downrange_min_m,
            self.surface_intercept_downrange_max_m,
            self.surface_intercept_latitude_min_deg,
            self.surface_intercept_latitude_max_deg,
            self.surface_intercept_longitude_min_deg,
            self.surface_intercept_longitude_max_deg,
        )
        if self.surface_intercept_count == 0:
            if any(metric is not None for metric in metrics):
                raise ValueError("surface-intercept metrics require at least one surface intercept")
            return self
        if any(metric is None for metric in metrics):
            raise ValueError("surface-intercept metrics are required when intercepts exist")
        downrange_min = self.surface_intercept_downrange_min_m
        downrange_max = self.surface_intercept_downrange_max_m
        latitude_min = self.surface_intercept_latitude_min_deg
        latitude_max = self.surface_intercept_latitude_max_deg
        longitude_min = self.surface_intercept_longitude_min_deg
        longitude_max = self.surface_intercept_longitude_max_deg
        if any(
            value is None
            for value in (
                downrange_min,
                downrange_max,
                latitude_min,
                latitude_max,
                longitude_min,
                longitude_max,
            )
        ):
            raise ValueError("surface-intercept metrics are required when intercepts exist")
        assert downrange_min is not None
        assert downrange_max is not None
        assert latitude_min is not None
        assert latitude_max is not None
        assert longitude_min is not None
        assert longitude_max is not None
        if downrange_min > downrange_max or latitude_min > latitude_max or longitude_min > longitude_max:
            raise ValueError("surface-intercept comparison bounds must be ordered")
        return self


class GeographicEntryPopulation(_FrozenOedModel):
    """Exhaustive body-scoped P4 entry population for the accepted P3 cases."""

    body_id: str = Field(min_length=1)
    mode: Literal["architecture_envelope_screening"] = "architecture_envelope_screening"
    model_version: str = Field(min_length=1)
    reference_frame: Literal["WGS84_EARTH_FIXED"] = "WGS84_EARTH_FIXED"
    samples: tuple[GeographicEntrySample, ...]
    attempted_sample_count: int = Field(ge=0)
    surface_intercept_count: int = Field(ge=0)
    skip_out_count: int = Field(ge=0)
    duration_limit_exceeded_count: int = Field(ge=0)
    stability_rejection_count: int = Field(ge=0)
    solver_failure_count: int = Field(ge=0)
    vehicle: EntryVehicleModel
    environment: EnvironmentModel
    representative_lineage_id: str | None = None
    eip_corridor_intercept_comparison: GeographicEntryCorridorComparison | None = None
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_complete_accounting(self) -> GeographicEntryPopulation:
        counts = {
            "surface_intercept": self.surface_intercept_count,
            "skip_out": self.skip_out_count,
            "duration_limit_exceeded": self.duration_limit_exceeded_count,
            "stability_outside_envelope": self.stability_rejection_count,
            "solver_failure": self.solver_failure_count,
        }
        if self.attempted_sample_count != len(self.samples):
            raise ValueError("attempted_sample_count must match the entry population")
        if sum(counts.values()) != self.attempted_sample_count:
            raise ValueError("entry outcome counts must account for every attempted sample")
        for outcome, expected in counts.items():
            if sum(sample.outcome == outcome for sample in self.samples) != expected:
                raise ValueError(f"{outcome} count must match entry samples")
        lineage_ids = {sample.lineage_id for sample in self.samples}
        if self.representative_lineage_id is not None and self.representative_lineage_id not in lineage_ids:
            raise ValueError("representative_lineage_id must reference an entry sample")
        comparison = self.eip_corridor_intercept_comparison
        if comparison is not None and comparison.surface_intercept_count != self.surface_intercept_count:
            raise ValueError("surface-intercept corridor comparison must match the entry population")
        return self


class DescentDeploymentEnvelope(_FrozenOedModel):
    """Combined P5 deployment limits; all three conditions must hold."""

    minimum_altitude_m: float = Field(ge=0.0)
    maximum_altitude_m: float = Field(gt=0.0)
    minimum_mach: float = Field(ge=0.0)
    maximum_mach: float = Field(gt=0.0)
    minimum_dynamic_pressure_pa: float = Field(ge=0.0)
    maximum_dynamic_pressure_pa: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _require_ordered_limits(self) -> DescentDeploymentEnvelope:
        if (
            self.minimum_altitude_m > self.maximum_altitude_m
            or self.minimum_mach > self.maximum_mach
            or self.minimum_dynamic_pressure_pa > self.maximum_dynamic_pressure_pa
        ):
            raise ValueError("deployment envelope limits must be ordered")
        return self


class ParachuteDescentSystem(_FrozenOedModel):
    """Declared P5 screening model for one canopy descent system."""

    mass_kg: float = Field(gt=0.0)
    canopy_cda_m2: float = Field(gt=0.0)
    canopy_rise_time_s: float = Field(ge=0.0)
    deployment_envelope: DescentDeploymentEnvelope
    integration_step_s: float = Field(gt=0.0, le=0.1, default=0.1)
    maximum_duration_s: float = Field(gt=0.0, le=20_000.0, default=10_000.0)
    maturity: Literal["declared_screening", "sourced"] = "declared_screening"
    source: str = Field(min_length=1)
    limitations: tuple[str, ...] = ()


class WindLayer(_FrozenOedModel):
    """A constant north/east wind vector over an altitude interval."""

    minimum_altitude_m: float = Field(ge=0.0)
    maximum_altitude_m: float = Field(gt=0.0)
    north_m_s: float
    east_m_s: float

    @model_validator(mode="after")
    def _require_ordered_altitudes(self) -> WindLayer:
        if self.minimum_altitude_m > self.maximum_altitude_m:
            raise ValueError("wind-layer altitudes must be ordered")
        return self


class FlatTerrainModel(_FrozenOedModel):
    """P5 flat-terrain screening interface; terrain catalogues are a later promotion."""

    elevation_m: float = Field(default=0.0, ge=-500.0, le=10_000.0)
    maturity: Literal["declared_screening", "sourced"] = "declared_screening"
    source: str = Field(min_length=1)
    limitations: tuple[str, ...] = ()


class GeographicVertex(_FrozenOedModel):
    """One longitude-normalised geographic recovery-area vertex."""

    latitude_deg: float = Field(ge=-90.0, le=90.0)
    longitude_deg: float = Field(ge=-180.0, le=180.0)


class RecoveryAreaModel(_FrozenOedModel):
    """Recovery geometry with an explicit open state that cannot imply containment."""

    area_id: str = Field(min_length=1)
    status: Literal["open", "synthetic_test", "authority_backed"]
    permitted_polygon: tuple[GeographicVertex, ...] = ()
    exclusion_polygons: tuple[tuple[GeographicVertex, ...], ...] = ()
    target: GeographicVertex | None = None
    eip_back_propagation_distance_min_m: float | None = Field(default=None, gt=0.0)
    eip_back_propagation_distance_max_m: float | None = Field(default=None, gt=0.0)
    eip_approach_heading_deg: float | None = Field(default=None, ge=0.0, lt=360.0)
    authority: str | None = None
    source: str = Field(min_length=1)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_geometry_when_not_open(self) -> RecoveryAreaModel:
        if self.status == "open":
            if (
                self.permitted_polygon
                or self.exclusion_polygons
                or self.target is not None
                or self.eip_back_propagation_distance_min_m is not None
                or self.eip_back_propagation_distance_max_m is not None
                or self.eip_approach_heading_deg is not None
            ):
                raise ValueError("open recovery geometry cannot include a containment polygon or target")
            return self
        if (
            len(self.permitted_polygon) < 3
            or self.target is None
            or self.eip_back_propagation_distance_min_m is None
            or self.eip_back_propagation_distance_max_m is None
            or self.eip_approach_heading_deg is None
        ):
            raise ValueError("recovery geometry requires polygon, target and EIP back-propagation inputs")
        if any(len(polygon) < 3 for polygon in self.exclusion_polygons):
            raise ValueError("recovery exclusion polygons require at least three vertices")
        if self.eip_back_propagation_distance_min_m > self.eip_back_propagation_distance_max_m:
            raise ValueError("recovery EIP back-propagation distances must be ordered")
        return self


class RecoveryLinkedEipEnvelope(_FrozenOedModel):
    """Geographic screening envelope derived only from a supplied P5 recovery polygon."""

    status: Literal["derived", "blocked_recovery_geometry_open"]
    vertices: tuple[GeographicVertex, ...] = ()
    source_recovery_area_id: str
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_vertices_for_derived(self) -> RecoveryLinkedEipEnvelope:
        if self.status == "derived" and len(self.vertices) < 3:
            raise ValueError("derived EIP envelope requires at least three vertices")
        if self.status == "blocked_recovery_geometry_open" and self.vertices:
            raise ValueError("blocked EIP envelope cannot contain invented vertices")
        return self


class StateVectorTargetingSource(_FrozenOedModel):
    """Provenance and validity bounds for an F1 initial state.

    A synthetic source exists only to exercise the targeter contract.  It is
    intentionally distinct from a provider-planned or post-separation state so
    no caller can promote an architecture test into flight evidence.
    """

    kind: Literal["synthetic_test", "provider_planned", "post_separation_measured"]
    source: str = Field(min_length=1)
    issued_utc: datetime
    valid_until_utc: datetime

    @field_validator("issued_utc", "valid_until_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("state-vector source timestamps must be timezone-aware UTC")
        return value

    @model_validator(mode="after")
    def _require_ordered_validity(self) -> StateVectorTargetingSource:
        if self.valid_until_utc < self.issued_utc:
            raise ValueError("state-vector source valid_until_utc must not precede issued_utc")
        return self


class StateVectorTargetingControls(_FrozenOedModel):
    """Bounded, declared F1 controls; these are not a guidance law."""

    search_duration_s: float = Field(gt=0.0, le=604_800.0)
    coarse_epoch_spacing_s: float = Field(gt=0.0)
    refinement_epoch_spacing_s: float = Field(gt=0.0)
    landing_refinement_delta_v_spacing_m_s: float | None = Field(default=None, gt=0.0)
    landing_refinement_pointing_spacing_deg: float | None = Field(default=None, gt=0.0)
    refinement_seed_count: int = Field(ge=1, le=16, default=8)
    commanded_delta_v_m_s: tuple[float, ...] = Field(min_length=1, max_length=24)
    in_plane_pointing_offset_deg: tuple[float, ...] = Field(min_length=1, max_length=25)

    @field_validator("commanded_delta_v_m_s")
    @classmethod
    def _require_unique_delta_v(cls, values: tuple[float, ...]) -> tuple[float, ...]:
        if not all(math.isfinite(value) and value > 0.0 for value in values):
            raise ValueError("F1 commanded_delta_v_m_s values must be finite and positive")
        if len(values) != len(set(values)):
            raise ValueError("F1 commanded_delta_v_m_s values must be unique")
        return values

    @field_validator("in_plane_pointing_offset_deg")
    @classmethod
    def _require_unique_offsets(cls, values: tuple[float, ...]) -> tuple[float, ...]:
        if not all(math.isfinite(value) and -45.0 <= value <= 45.0 for value in values):
            raise ValueError("F1 in-plane pointing offsets must be finite values in [-45, 45]")
        if len(values) != len(set(values)):
            raise ValueError("F1 in-plane pointing offsets must be unique")
        return values

    @model_validator(mode="after")
    def _require_refinement_not_coarser(self) -> StateVectorTargetingControls:
        if self.refinement_epoch_spacing_s > self.coarse_epoch_spacing_s:
            raise ValueError("F1 refinement_epoch_spacing_s must not exceed coarse_epoch_spacing_s")
        control_spacings = (
            self.landing_refinement_delta_v_spacing_m_s,
            self.landing_refinement_pointing_spacing_deg,
        )
        if any(value is not None for value in control_spacings) and any(
            value is None for value in control_spacings
        ):
            raise ValueError("F1 landing control refinement requires both delta-v and pointing spacing")
        return self


class StateVectorTargetingRequest(_FrozenOedModel):
    """Declared F1 open-loop target search input for one body and recovery site."""

    body_id: str = Field(min_length=1)
    recovery_site_id: str = Field(min_length=1)
    initial_state: CartesianState
    injection_covariance: CartesianCovariance
    state_source: StateVectorTargetingSource
    entry_interface: EntryInterfaceDefinition
    target_eip: GeographicVertex
    controls: StateVectorTargetingControls

    @model_validator(mode="after")
    def _require_matching_state_context(self) -> StateVectorTargetingRequest:
        if self.initial_state.reference_frame != "J2000":
            raise ValueError("F1 state-vector targeting currently requires a J2000 initial state")
        if self.injection_covariance.reference_frame != self.initial_state.reference_frame:
            raise ValueError("F1 state-vector covariance must use the initial-state reference frame")
        if self.injection_covariance.epoch_utc != self.initial_state.epoch_utc:
            raise ValueError("F1 state-vector covariance must share the initial-state epoch")
        if self.state_source.issued_utc > self.initial_state.epoch_utc:
            raise ValueError("F1 state-vector source cannot be issued after the initial-state epoch")
        latest_epoch = self.initial_state.epoch_utc.timestamp() + self.controls.search_duration_s
        if self.state_source.valid_until_utc.timestamp() < latest_epoch:
            raise ValueError("F1 state-vector source validity must cover the complete target-search window")
        return self


class StateVectorTargetingCandidate(_FrozenOedModel):
    """One selected nominal F1 burn solution with separate EIP and landing diagnostics.

    ``target_miss_m`` is always the EIP-to-aim-point diagnostic retained from
    the original F1 contract.  Landing fields are populated only by a caller
    that has actually propagated the candidate through P4 and P5; they must
    never be inferred from the EIP metric.
    """

    burn_epoch_utc: datetime
    commanded_delta_v_m_s: float = Field(gt=0.0)
    in_plane_pointing_offset_deg: float = Field(ge=-45.0, le=45.0)
    burn_direction_frame: Literal["RTN"] = "RTN"
    burn_direction_rtn_unit_vector: _Vector3
    burn_duration_s: float = Field(ge=0.0)
    delivered_delta_v_m_s: float = Field(ge=0.0)
    eip_state: CartesianState
    eip_latitude_deg: float = Field(ge=-90.0, le=90.0)
    eip_longitude_deg: float = Field(ge=-180.0, le=180.0)
    target_miss_m: float = Field(ge=0.0)
    search_stage: Literal["coarse", "refined"]
    touchdown_latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    touchdown_longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    touchdown_target_miss_m: float | None = Field(default=None, ge=0.0)
    touchdown_inside_permitted_area: bool | None = None
    touchdown_exclusion_violated: bool | None = None

    @field_validator("burn_epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("F1 burn epoch must be timezone-aware UTC")
        return value

    @model_validator(mode="after")
    def _require_complete_touchdown_diagnostic(self) -> StateVectorTargetingCandidate:
        touchdown_fields = (
            self.touchdown_latitude_deg,
            self.touchdown_longitude_deg,
            self.touchdown_target_miss_m,
            self.touchdown_inside_permitted_area,
            self.touchdown_exclusion_violated,
        )
        if any(value is not None for value in touchdown_fields) and any(
            value is None for value in touchdown_fields
        ):
            raise ValueError("F1 landing diagnostic requires touchdown coordinates, miss and classification")
        return self


class StateVectorTargetingSensitivity(_FrozenOedModel):
    """One fixed-control ±1σ initial-state sensitivity around the selected F1 burn."""

    component: Literal["x", "y", "z", "vx", "vy", "vz"]
    standard_deviation: float = Field(gt=0.0)
    unit: Literal["m", "m/s"]
    negative_one_sigma_target_miss_m: float | None = Field(default=None, ge=0.0)
    positive_one_sigma_target_miss_m: float | None = Field(default=None, ge=0.0)


class StateVectorTargetingResult(_FrozenOedModel):
    """F1 bounded open-loop targeting evidence, never a landing-containment result."""

    body_id: str = Field(min_length=1)
    recovery_site_id: str = Field(min_length=1)
    mode: Literal["bounded_open_loop_state_vector_targeting"]
    model_version: str = Field(min_length=1)
    fidelity_rung: Literal["F1"] = "F1"
    state_source: StateVectorTargetingSource
    target_eip: GeographicVertex
    attempted_candidate_count: int = Field(ge=0)
    feasible_candidate_count: int = Field(ge=0)
    selected_candidate: StateVectorTargetingCandidate | None = None
    sensitivities: tuple[StateVectorTargetingSensitivity, ...] = ()
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_consistent_selection(self) -> StateVectorTargetingResult:
        if self.feasible_candidate_count > self.attempted_candidate_count:
            raise ValueError("F1 feasible candidates cannot exceed attempted candidates")
        if self.feasible_candidate_count == 0 and self.selected_candidate is not None:
            raise ValueError("F1 selection requires a feasible candidate")
        if self.feasible_candidate_count > 0 and self.selected_candidate is None:
            raise ValueError("F1 feasible candidates require a selected candidate")
        if self.selected_candidate is not None and len(self.sensitivities) != 6:
            raise ValueError("a selected F1 candidate requires six Cartesian ±1σ sensitivities")
        return self


class ControlAllocationCovariancePartition(_FrozenOedModel):
    """Declared relation between insertion delivery and navigation residuals."""

    mode: Literal["independent_declared", "joint_not_separable", "unknown"]
    source: str = Field(min_length=1)


class ControlAllocationRequest(_FrozenOedModel):
    """F1-R input that keeps state-error groups explicit and non-overlapping."""

    targeting_request: StateVectorTargetingRequest
    navigation_covariance: CartesianCovariance | None = None
    navigation_source: StateVectorTargetingSource | None = None
    covariance_partition: ControlAllocationCovariancePartition
    confidence_sigma: float = Field(gt=0.0, le=6.0, default=3.0)
    execution_case_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _require_partitioned_navigation_source(self) -> ControlAllocationRequest:
        request = self.targeting_request
        covariance = self.navigation_covariance
        source = self.navigation_source
        if self.covariance_partition.mode == "independent_declared":
            if covariance is None or source is None:
                raise ValueError("independent F1-R allocation requires navigation covariance and source")
            if covariance.reference_frame != request.initial_state.reference_frame:
                raise ValueError("F1-R navigation covariance must use the initial-state reference frame")
            if covariance.epoch_utc != request.initial_state.epoch_utc:
                raise ValueError("F1-R navigation covariance must share the initial-state epoch")
            if source.issued_utc > request.initial_state.epoch_utc:
                raise ValueError("F1-R navigation source cannot be issued after the initial-state epoch")
        elif covariance is not None or source is not None:
            raise ValueError("unseparated F1-R covariance may not carry a misleading navigation split")
        if len(self.execution_case_ids) != len(set(self.execution_case_ids)):
            raise ValueError("F1-R execution_case_ids must be unique")
        return self


class ControlAllocationTerm(_FrozenOedModel):
    """One transparent F1-R control-allocation contribution."""

    term: Literal["nominal", "insertion", "execution", "state", "reserve"]
    delta_v_m_s: float = Field(ge=0.0)
    method: str = Field(min_length=1)
    source: str = Field(min_length=1)
    maturity: Literal["synthetic_test", "declared_screening", "sourced"]


class ControlAllocationVerifierCase(_FrozenOedModel):
    """One deterministic P3 → P5 case retained by the F1-R landing screen."""

    case_id: str = Field(min_length=1)
    source_group: Literal["nominal", "insertion", "execution", "state"]
    outcome: str = Field(min_length=1)
    touchdown_latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    touchdown_longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    touchdown_target_miss_m: float | None = Field(default=None, ge=0.0)
    touchdown_boundary_margin_m: float | None = None
    inside_permitted_area: bool | None = None


class ControlAllocationLandingVerifier(_FrozenOedModel):
    """One-sided deterministic P3 → P5 screen, never a probability result."""

    status: Literal["screened_margin_retained", "screened_envelope_violated", "not_derived"]
    cases: tuple[ControlAllocationVerifierCase, ...] = ()
    attempted_case_count: int = Field(ge=0)
    inside_permitted_area_count: int = Field(ge=0)
    outside_permitted_area_count: int = Field(ge=0)
    touchdown_target_miss_min_m: float | None = Field(default=None, ge=0.0)
    touchdown_boundary_margin_min_m: float | None = None
    governing_case_id: str | None = Field(default=None, min_length=1)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_complete_case_accounting(self) -> ControlAllocationLandingVerifier:
        if self.attempted_case_count != len(self.cases):
            raise ValueError("F1-R verifier attempted_case_count must match cases")
        classified = self.inside_permitted_area_count + self.outside_permitted_area_count
        if classified > self.attempted_case_count:
            raise ValueError("F1-R verifier classified count cannot exceed attempted cases")
        if self.status == "screened_margin_retained" and (
            self.attempted_case_count == 0 or self.outside_permitted_area_count != 0
        ):
            raise ValueError("F1-R retained screen requires non-empty all-inside cases")
        if self.status == "screened_envelope_violated" and self.outside_permitted_area_count == 0:
            raise ValueError("F1-R violated screen requires an outside case")
        if self.cases and self.governing_case_id not in {case.case_id for case in self.cases}:
            raise ValueError("F1-R governing_case_id must identify a retained verifier case")
        return self


class ControlAllocationResult(_FrozenOedModel):
    """Typed F1-R allocation; deterministic screening is not F2 containment."""

    body_id: str = Field(min_length=1)
    recovery_site_id: str = Field(min_length=1)
    mode: Literal["f1r_deterministic_control_allocation"]
    model_version: str = Field(min_length=1)
    fidelity_rung: Literal["F1-R"] = "F1-R"
    state_source: StateVectorTargetingSource
    covariance_partition: ControlAllocationCovariancePartition
    confidence_sigma: float = Field(gt=0.0)
    status: Literal[
        "blocked_missing_source_state",
        "blocked_unknown_covariance_partition",
        "no_feasible_nominal",
        "screened_envelope_violated",
        "screened_margin_retained",
    ]
    selected_candidate: StateVectorTargetingCandidate | None = None
    terms: tuple[ControlAllocationTerm, ...] = ()
    required_capability_delta_v_m_s: float | None = Field(default=None, ge=0.0)
    usable_capability_delta_v_m_s: float | None = Field(default=None, ge=0.0)
    capability_margin_delta_v_m_s: float | None = None
    capability_status: Literal["margin_retained", "margin_exceeded"] | None = None
    verifier: ControlAllocationLandingVerifier | None = None
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_allocation_consistency(self) -> ControlAllocationResult:
        term_names = [term.term for term in self.terms]
        has_allocation = self.status in {"screened_envelope_violated", "screened_margin_retained"}
        if has_allocation:
            if term_names != ["nominal", "insertion", "execution", "state", "reserve"]:
                raise ValueError("F1-R allocation must retain the ordered five-term ledger")
            if self.selected_candidate is None or self.verifier is None:
                raise ValueError("F1-R allocation requires selected candidate and landing verifier")
            if self.required_capability_delta_v_m_s is None or self.usable_capability_delta_v_m_s is None:
                raise ValueError("F1-R allocation requires required and usable capability")
            if self.capability_status is None:
                raise ValueError("F1-R allocation requires a server-owned capability status")
            expected = sum(term.delta_v_m_s for term in self.terms)
            if not math.isclose(self.required_capability_delta_v_m_s, expected, abs_tol=1e-9):
                raise ValueError("F1-R required capability must equal the ordered term sum")
            expected_margin = self.usable_capability_delta_v_m_s - self.required_capability_delta_v_m_s
            if not math.isclose(self.capability_margin_delta_v_m_s or 0.0, expected_margin, abs_tol=1e-9):
                raise ValueError("F1-R capability margin must reconcile arithmetically")
            expected_status = "margin_retained" if expected_margin >= 0.0 else "margin_exceeded"
            if self.capability_status != expected_status:
                raise ValueError("F1-R capability status must match the arithmetic margin")
        elif (
            self.terms
            or self.required_capability_delta_v_m_s is not None
            or self.capability_status is not None
            or self.verifier is not None
        ):
            raise ValueError("blocked or infeasible F1-R result cannot contain a partial allocation")
        return self


class GeographicDescentRequest(_FrozenOedModel):
    """P5 descent request built from stored P4 lineages and declared local inputs."""

    body_id: str = Field(min_length=1)
    entry_population: GeographicEntryPopulation
    descent_system: ParachuteDescentSystem
    environment: EnvironmentModel
    wind_mode: Literal["calm", "layered"]
    wind_layers: tuple[WindLayer, ...] = Field(min_length=1)
    wind_maturity: Literal["declared_screening", "sourced"] = "declared_screening"
    wind_source: str = Field(min_length=1)
    wind_limitations: tuple[str, ...] = ()
    terrain: FlatTerrainModel
    recovery_area: RecoveryAreaModel

    @model_validator(mode="after")
    def _require_matching_body_and_wind_order(self) -> GeographicDescentRequest:
        if self.body_id != self.entry_population.body_id:
            raise ValueError("descent body_id must match the entry population")
        layers = self.wind_layers
        if any(right.minimum_altitude_m < left.maximum_altitude_m for left, right in zip(layers, layers[1:])):
            raise ValueError("wind layers must be altitude-ordered and non-overlapping")
        if any(right.minimum_altitude_m > left.maximum_altitude_m for left, right in zip(layers, layers[1:])):
            raise ValueError("wind layers must be contiguous across the descent band")
        if (
            layers[0].minimum_altitude_m > self.terrain.elevation_m
            or layers[-1].maximum_altitude_m < self.descent_system.deployment_envelope.maximum_altitude_m
        ):
            raise ValueError("wind layers must cover terrain through the deployment altitude ceiling")
        if self.wind_mode == "calm" and any(layer.north_m_s != 0.0 or layer.east_m_s != 0.0 for layer in layers):
            raise ValueError("calm wind mode requires zero-valued wind layers")
        return self


class GeographicDescentSample(_FrozenOedModel):
    """One P5 lineage outcome, including explicit non-touchdown classes."""

    lineage_id: str = Field(min_length=1)
    outcome: Literal[
        "touchdown_inside_permitted_area",
        "touchdown_outside_permitted_area",
        "recovery_geometry_open",
        "deployment_envelope_missed",
        "entry_terminal_non_surface",
        "solver_failure",
    ]
    deployment_time_s: float | None = Field(default=None, ge=0.0)
    deployment_latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    deployment_longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    deployment_altitude_m: float | None = None
    deployment_mach: float | None = Field(default=None, ge=0.0)
    deployment_dynamic_pressure_pa: float | None = Field(default=None, ge=0.0)
    deployment_vertical_rate_m_s: float | None = None
    touchdown_time_s: float | None = Field(default=None, ge=0.0)
    touchdown_latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    touchdown_longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    touchdown_speed_m_s: float | None = Field(default=None, ge=0.0)
    wind_drift_north_m: float | None = None
    wind_drift_east_m: float | None = None
    # These are deliberately separate: an excluded point can lie inside the
    # outer permitted polygon, while an ordinary outside point does not.
    touchdown_inside_permitted_polygon: bool | None = None
    touchdown_inside_exclusion: bool | None = None

    @model_validator(mode="after")
    def _require_touchdown_payload(self) -> GeographicDescentSample:
        touchdown = self.outcome in {
            "touchdown_inside_permitted_area",
            "touchdown_outside_permitted_area",
            "recovery_geometry_open",
        }
        values = (
            self.deployment_time_s,
            self.deployment_latitude_deg,
            self.deployment_longitude_deg,
            self.deployment_altitude_m,
            self.deployment_mach,
            self.deployment_dynamic_pressure_pa,
            self.deployment_vertical_rate_m_s,
            self.touchdown_time_s,
            self.touchdown_latitude_deg,
            self.touchdown_longitude_deg,
            self.touchdown_speed_m_s,
            self.wind_drift_north_m,
            self.wind_drift_east_m,
        )
        if touchdown and any(value is None for value in values):
            raise ValueError("touchdown outcomes require deployment and touchdown metrics")
        classification = (
            self.touchdown_inside_permitted_polygon,
            self.touchdown_inside_exclusion,
        )
        if any(value is not None for value in classification) and any(value is None for value in classification):
            raise ValueError("touchdown classification requires both polygon and exclusion fields")
        if self.outcome == "touchdown_inside_permitted_area" and classification != (True, False):
            raise ValueError("inside-permitted touchdown requires an inside polygon and no exclusion")
        if not touchdown and any(value is not None for value in values):
            raise ValueError("non-touchdown descent outcomes cannot contain touchdown metrics")
        return self


class GeographicDescentPopulation(_FrozenOedModel):
    """Exhaustively-accounted P5 touchdown population and recovery classification."""

    body_id: str = Field(min_length=1)
    mode: Literal["architecture_envelope_screening"] = "architecture_envelope_screening"
    model_version: str = Field(min_length=1)
    samples: tuple[GeographicDescentSample, ...]
    attempted_sample_count: int = Field(ge=0)
    touchdown_inside_permitted_area_count: int = Field(ge=0)
    touchdown_outside_permitted_area_count: int = Field(ge=0)
    recovery_geometry_open_count: int = Field(ge=0)
    deployment_envelope_missed_count: int = Field(ge=0)
    entry_terminal_non_surface_count: int = Field(ge=0)
    solver_failure_count: int = Field(ge=0)
    descent_system: ParachuteDescentSystem
    terrain: FlatTerrainModel
    recovery_area: RecoveryAreaModel
    recovery_linked_eip_envelope: RecoveryLinkedEipEnvelope
    representative_lineage_id: str | None = None
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_exhaustive_accounting(self) -> GeographicDescentPopulation:
        counts = {
            "touchdown_inside_permitted_area": self.touchdown_inside_permitted_area_count,
            "touchdown_outside_permitted_area": self.touchdown_outside_permitted_area_count,
            "recovery_geometry_open": self.recovery_geometry_open_count,
            "deployment_envelope_missed": self.deployment_envelope_missed_count,
            "entry_terminal_non_surface": self.entry_terminal_non_surface_count,
            "solver_failure": self.solver_failure_count,
        }
        if self.attempted_sample_count != len(self.samples) or sum(counts.values()) != len(self.samples):
            raise ValueError("descent outcome counts must account for every attempted sample")
        for outcome, count in counts.items():
            if sum(sample.outcome == outcome for sample in self.samples) != count:
                raise ValueError(f"{outcome} count must match descent samples")
        lineage_ids = {sample.lineage_id for sample in self.samples}
        if self.representative_lineage_id is not None and self.representative_lineage_id not in lineage_ids:
            raise ValueError("representative_lineage_id must reference a descent sample")
        if (
            self.recovery_area.status == "open"
            and self.recovery_linked_eip_envelope.status != "blocked_recovery_geometry_open"
        ):
            raise ValueError("open recovery geometry must block the recovery-linked EIP envelope")
        return self


# P6 contracts deliberately retain both the parent P3 lineage and the new sample
# identity.  A sample is never an anonymous draw: it can always be walked back to
# the injection/burn opportunity that supplied its initial state.
_P6_VARIABLE_ORDER = (
    "injection_raan_deg",
    "burn_pointing_deg",
    "atmosphere_density_log_scale",
    "canopy_cda_fraction",
    "wind_north_m_s",
    "wind_east_m_s",
)
_MatrixP6 = tuple[
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
    tuple[float, float, float, float, float, float],
]


class CorrelatedSamplingPlan(_FrozenOedModel):
    """Declared P6 screening sampler; source/maturity prevents probability promotion."""

    seed: int = Field(ge=0)
    sample_count: int = Field(ge=32, le=2_048)
    parent_population: Literal["reachable"] = "reachable"
    variable_order: tuple[str, str, str, str, str, str] = _P6_VARIABLE_ORDER
    standard_deviations: tuple[float, float, float, float, float, float]
    correlation_matrix: _MatrixP6
    confidence_level: float = Field(default=0.95, gt=0.5, lt=1.0)
    convergence_batch_size: int = Field(default=32, ge=8, le=512)
    convergence_half_width: float = Field(default=0.10, gt=0.0, le=1.0)
    maturity: Literal["declared_screening", "sourced"] = "declared_screening"
    source: str = Field(min_length=1)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_correlated_sampler_contract(self) -> CorrelatedSamplingPlan:
        if self.variable_order != _P6_VARIABLE_ORDER:
            raise ValueError("P6 sampling variable_order must preserve the declared six-variable ordering")
        if not all(math.isfinite(value) and value > 0.0 for value in self.standard_deviations):
            raise ValueError("P6 standard_deviations must be finite and positive")
        for index, row in enumerate(self.correlation_matrix):
            if not math.isclose(row[index], 1.0, rel_tol=0.0, abs_tol=1e-12):
                raise ValueError("P6 correlation_matrix diagonal must be one")
            for other_index in range(index):
                if not math.isfinite(row[other_index]) or abs(row[other_index]) > 1.0:
                    raise ValueError("P6 correlation coefficients must be finite values in [-1, 1]")
                if not math.isclose(row[other_index], self.correlation_matrix[other_index][index], abs_tol=1e-12):
                    raise ValueError("P6 correlation_matrix must be symmetric")
        if self.sample_count % self.convergence_batch_size != 0:
            raise ValueError("P6 sample_count must be an exact multiple of convergence_batch_size")
        return self


class CoupledDispersionSample(_FrozenOedModel):
    """One full P6 draw from injection through the explicit terminal outcome."""

    sample_id: str = Field(min_length=1)
    parent_lineage_id: str = Field(min_length=1)
    terminal_outcome: str = Field(min_length=1)
    standard_normal_draws: tuple[float, float, float, float, float, float]
    correlated_perturbations: tuple[float, float, float, float, float, float]
    eip_latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    eip_longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    touchdown_latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    touchdown_longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    touchdown_speed_m_s: float | None = Field(default=None, ge=0.0)
    footprint_offset_north_m: float | None = None
    footprint_offset_east_m: float | None = None


class ProportionInterval(_FrozenOedModel):
    """A stated denominator and Wilson interval; never an unstated flight probability."""

    successes: int = Field(ge=0)
    denominator: int = Field(gt=0)
    confidence_level: float = Field(gt=0.5, lt=1.0)
    lower: float = Field(ge=0.0, le=1.0)
    upper: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _require_consistent_interval(self) -> ProportionInterval:
        if self.successes > self.denominator or self.lower > self.upper:
            raise ValueError("P6 confidence interval must have an ordered, stated denominator")
        return self


class ErrorBudgetContribution(_FrozenOedModel):
    """One disclosed term in the P6 footprint-variance accounting."""

    group: str = Field(min_length=1)
    standard_deviation: float | None = Field(default=None, gt=0.0)
    correlation_basis: str = Field(min_length=1)
    variance_fraction: float


class CoupledDispersionPopulation(_FrozenOedModel):
    """P6 deterministic, correlated full-chain architecture-screening evidence."""

    body_id: str = Field(min_length=1)
    mode: Literal["architecture_envelope_screening"] = "architecture_envelope_screening"
    model_version: str = Field(min_length=1)
    sampling_plan: CorrelatedSamplingPlan
    samples: tuple[CoupledDispersionSample, ...]
    attempted_sample_count: int = Field(ge=0)
    parent_population_count: int = Field(gt=0)
    opportunity_count: int = Field(ge=0)
    terminal_outcome_counts: dict[str, int]
    opportunity_estimator_basis: Literal["conditional_on_reachable_parent"]
    opportunity_interval: ProportionInterval
    containment_interval: ProportionInterval | None = None
    containment_status: Literal["available", "blocked_recovery_geometry_open", "unavailable_no_landings"]
    convergence_met: bool
    convergence_batches: tuple[float, ...]
    error_budget: tuple[ErrorBudgetContribution, ...]
    detailed_sample_sha256: str = Field(min_length=64, max_length=64)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_p6_accounting(self) -> CoupledDispersionPopulation:
        if self.attempted_sample_count != len(self.samples):
            raise ValueError("P6 attempted_sample_count must match samples")
        if self.opportunity_count > self.attempted_sample_count:
            raise ValueError("P6 opportunity_count cannot exceed attempted samples")
        if sum(self.terminal_outcome_counts.values()) != self.attempted_sample_count:
            raise ValueError("P6 terminal outcomes must account for every attempted sample")
        if self.opportunity_interval.denominator != self.attempted_sample_count:
            raise ValueError("P6 opportunity interval must retain the attempted denominator")
        if self.opportunity_interval.successes != self.opportunity_count:
            raise ValueError("P6 opportunity interval must match opportunity_count")
        if not math.isclose(sum(item.variance_fraction for item in self.error_budget), 1.0, abs_tol=1e-9):
            raise ValueError("P6 error budget must explicitly account for all footprint variance")
        if (
            self.containment_status in {"blocked_recovery_geometry_open", "unavailable_no_landings"}
            and self.containment_interval is not None
        ):
            raise ValueError("unavailable P6 containment states cannot publish a confidence interval")
        if len({sample.sample_id for sample in self.samples}) != len(self.samples):
            raise ValueError("P6 sample_id values must be unique")
        if (
            len(self.convergence_batches)
            != self.sampling_plan.sample_count // self.sampling_plan.convergence_batch_size
        ):
            raise ValueError("P6 convergence batches must cover the declared sampler")
        return self


class EvidenceCaveat(_FrozenOedModel):
    """One derived reading caveat about an OED evidence record.

    A caveat is a conclusion about live numbers, so it is emitted as data by a
    rule that reads the record rather than authored as prose in a consumer: an
    authored statement becomes false the moment the numbers move and keeps
    rendering anyway.  `basis_fields` names the record fields the rule read, so
    every statement can be walked back to what produced it.
    """

    severity: Literal["info", "caution"]
    statement: str = Field(min_length=1)
    basis_fields: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _require_named_basis(self) -> EvidenceCaveat:
        if any(not field.strip() for field in self.basis_fields):
            raise ValueError("caveat basis_fields must each name a record field")
        return self


class LaunchInsertionEnvelope(_FrozenOedModel):
    """A selected launch product's sourced insertion limits for the P2/P3 grid."""

    vehicle_tag: str = Field(min_length=1)
    vehicle_name: str = Field(min_length=1)
    catalogue_source: str = Field(min_length=1)
    inclination_min_deg: float = Field(ge=0.0, le=180.0)
    inclination_nominal_deg: float = Field(ge=0.0, le=180.0)
    inclination_max_deg: float = Field(ge=0.0, le=180.0)
    altitude_min_km: float = Field(gt=0.0)
    altitude_nominal_km: float = Field(gt=0.0)
    altitude_max_km: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _require_ordered_bounds(self) -> LaunchInsertionEnvelope:
        if not self.inclination_min_deg <= self.inclination_nominal_deg <= self.inclination_max_deg:
            raise ValueError("launch inclination limits must contain the nominal value")
        if not self.altitude_min_km <= self.altitude_nominal_km <= self.altitude_max_km:
            raise ValueError("launch altitude limits must contain the nominal value")
        return self


class SyntheticTargetingCampaignCell(_FrozenOedModel):
    """One immutable synthetic site/product/phasing landing-search result.

    This is deliberately a campaign artefact rather than a normal scenario
    result: launch-product limits and RAAN are screening inputs, not provider
    commitments or operational launch opportunities.
    """

    campaign_version: str = Field(min_length=1)
    recovery_site_id: str = Field(min_length=1)
    launch_envelope: LaunchInsertionEnvelope
    altitude_axis: Literal["minimum", "nominal", "maximum"]
    inclination_axis: Literal["minimum", "nominal", "maximum"]
    altitude_km: float = Field(gt=0.0)
    inclination_deg: float = Field(ge=0.0, le=180.0)
    synthetic_raan_deg: float
    initial_state: CartesianState
    coarse_epoch_spacing_s: float = Field(gt=0.0)
    refinement_epoch_spacing_s: float = Field(gt=0.0)
    local_delta_v_pointing_refinement: bool
    commanded_delta_v_m_s: tuple[float, ...] = Field(min_length=1)
    in_plane_pointing_offset_deg: tuple[float, ...] = Field(min_length=1)
    attempted_candidate_count: int = Field(ge=0)
    p3_admissible_candidate_count: int = Field(ge=0)
    p4_attempted_candidate_count: int = Field(ge=0)
    p5_touchdown_candidate_count: int = Field(ge=0)
    outcome: Literal[
        "no_p3_opportunity",
        "no_touchdown_solution",
        "target_miss",
        "within_200_km_screening_gate",
        "inside_preliminary_polygon",
    ]
    selected_candidate: StateVectorTargetingCandidate | None = None
    input_sha256: str = Field(min_length=64, max_length=64)
    model_versions: tuple[str, ...] = Field(min_length=1)
    limitations: tuple[str, ...] = ()

    @field_validator("synthetic_raan_deg")
    @classmethod
    def _require_finite_raan(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("synthetic_raan_deg must be finite")
        return value

    @model_validator(mode="after")
    def _require_explicit_stage_accounting(self) -> SyntheticTargetingCampaignCell:
        if not (
            self.p5_touchdown_candidate_count
            <= self.p4_attempted_candidate_count
            <= self.p3_admissible_candidate_count
            <= self.attempted_candidate_count
        ):
            raise ValueError("campaign P3/P4/P5 counts must be monotonically bounded by attempts")
        if self.refinement_epoch_spacing_s > self.coarse_epoch_spacing_s:
            raise ValueError("campaign refinement spacing must not exceed coarse spacing")
        candidate = self.selected_candidate
        if self.outcome == "no_p3_opportunity":
            if self.p3_admissible_candidate_count or candidate is not None:
                raise ValueError("no_p3_opportunity cannot contain an admitted or selected candidate")
            return self
        if self.outcome == "no_touchdown_solution":
            if self.p3_admissible_candidate_count == 0 or self.p5_touchdown_candidate_count or candidate is not None:
                raise ValueError("no_touchdown_solution requires P3 access but no touchdown candidate")
            return self
        if candidate is None or candidate.touchdown_target_miss_m is None:
            raise ValueError("landing campaign target outcomes require a propagated touchdown candidate")
        if self.outcome == "within_200_km_screening_gate" and candidate.touchdown_target_miss_m > 200_000.0:
            raise ValueError("within_200_km_screening_gate requires a touchdown miss no greater than 200 km")
        if self.outcome == "inside_preliminary_polygon" and not candidate.touchdown_inside_permitted_area:
            raise ValueError("inside_preliminary_polygon requires an in-area nominal touchdown")
        if self.outcome == "target_miss" and candidate.touchdown_inside_permitted_area:
            raise ValueError("an inside touchdown must not be classified as target_miss")
        return self


class SyntheticTargetingCampaignResult(_FrozenOedModel):
    """One deterministic, source-labelled run across synthetic campaign cells."""

    campaign_version: str = Field(min_length=1)
    cells: tuple[SyntheticTargetingCampaignCell, ...] = Field(min_length=1)
    elapsed_ms: int = Field(ge=0)
    cache_status: Literal["disabled", "immutable_input_cache"]
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_matching_campaign_version(self) -> SyntheticTargetingCampaignResult:
        if any(cell.campaign_version != self.campaign_version for cell in self.cells):
            raise ValueError("campaign result cells must share the declared campaign_version")
        keys = [
            (
                cell.recovery_site_id,
                cell.launch_envelope.vehicle_tag,
                cell.altitude_axis,
                cell.inclination_axis,
                cell.synthetic_raan_deg,
            )
            for cell in self.cells
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("campaign cells must not share a site/product/axis/phasing key")
        return self


class InsertionAcceptanceCell(_FrozenOedModel):
    """One labelled min/nominal/max P3 cell in the selected launch envelope."""

    altitude_axis: Literal["minimum", "nominal", "maximum"]
    inclination_axis: Literal["minimum", "nominal", "maximum"]
    altitude_km: float = Field(gt=0.0)
    inclination_deg: float = Field(ge=0.0, le=180.0)
    injection_case_id: str = Field(min_length=1)
    attempted_opportunity_count: int = Field(gt=0)
    reachable_opportunity_count: int = Field(ge=0)
    rejected_opportunity_count: int = Field(ge=0)
    status: Literal["reachable", "disqualified"]

    @model_validator(mode="after")
    def _require_complete_accounting(self) -> InsertionAcceptanceCell:
        if self.attempted_opportunity_count != self.reachable_opportunity_count + self.rejected_opportunity_count:
            raise ValueError("acceptance-cell opportunity counts must account for every P3 attempt")
        if (self.reachable_opportunity_count > 0) != (self.status == "reachable"):
            raise ValueError("acceptance-cell status must reflect P3 reachability")
        return self


class InsertionAcceptanceGrid(_FrozenOedModel):
    """P2/P3-only launch-envelope reachability result for one recovery site."""

    body_id: str = Field(min_length=1)
    recovery_site_id: str = Field(min_length=1)
    launch_envelope: LaunchInsertionEnvelope
    reference_radius_m: float = Field(gt=0.0)
    model_version: str = Field(min_length=1)
    cells: tuple[InsertionAcceptanceCell, ...]
    reachable_cell_count: int = Field(ge=0)
    whole_envelope_disqualified: bool
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_grid_accounting(self) -> InsertionAcceptanceGrid:
        if len(self.cells) != 9:
            raise ValueError("insertion acceptance requires a labelled 3 by 3 grid")
        if self.reachable_cell_count != sum(cell.status == "reachable" for cell in self.cells):
            raise ValueError("reachable_cell_count must match grid cells")
        if self.whole_envelope_disqualified != (self.reachable_cell_count == 0):
            raise ValueError("whole-envelope status must match grid reachability")
        return self
