"""Frozen, analysis-neutral contracts for the Hosted Demonstrator Return end state.

These records deliberately contain neither catalogue resolution nor numerical
physics.  They make the identities, dependency digests, explicit blocked states
and all-case accounting required before the platform can implement T2–T8.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
StableId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:._-]*$")]
_ProductState = Literal["available", "preliminary", "blocked", "not_derived", "no_solution"]
_SectionState = Literal["available", "preliminary", "blocked", "not_derived"]


class _FrozenEntryDescentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _finite(value: float, field_name: str) -> float:
    if not math.isfinite(value):
        raise ValueError(f"{field_name} must be finite")
    return value


class InputDigest(_FrozenEntryDescentModel):
    """One named, content-addressed input or model dependency."""

    name: str = Field(min_length=1)
    digest: Digest


class EntryDescentRunSelection(_FrozenEntryDescentModel):
    """Stable selection IDs only; display labels and defaults are not inputs."""

    scenario_key: StableId
    body_id: StableId
    launch_product_id: StableId
    recovery_package_id: StableId
    propulsion_candidate_id: StableId | None = None


class EntryDescentIdentity(_FrozenEntryDescentModel):
    """Indivisible identity shared by every stored end-state record."""

    run_id: StableId
    scenario_key: StableId
    body_id: StableId
    launch_product_id: StableId
    recovery_package_id: StableId
    model_versions: tuple[str, ...] = Field(min_length=1)
    dependency_digests: tuple[InputDigest, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _require_unique_sorted_digests(self) -> EntryDescentIdentity:
        names = tuple(item.name for item in self.dependency_digests)
        if len(set(names)) != len(names):
            raise ValueError("dependency digest names must be unique")
        if names != tuple(sorted(names)):
            raise ValueError("dependency digests must use stable name ordering")
        return self


class EntryDescentAnalysisContext(_FrozenEntryDescentModel):
    """T2 resolver output. It is complete before numerical execution begins."""

    identity: EntryDescentIdentity
    mission_tolerance_digest: Digest
    deployment_mass_digest: Digest
    environment_digest: Digest
    tps_input_digest: Digest


class NumericInterval(_FrozenEntryDescentModel):
    lower: float
    upper: float
    unit: str = Field(min_length=1)

    @model_validator(mode="after")
    def _require_ordered_finite_bounds(self) -> NumericInterval:
        _finite(self.lower, "lower")
        _finite(self.upper, "upper")
        if self.lower > self.upper:
            raise ValueError("interval lower bound must not exceed upper bound")
        return self


class UtcWindow(_FrozenEntryDescentModel):
    start_utc: datetime
    end_utc: datetime

    @field_validator("start_utc", "end_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("UTC windows require timezone-aware UTC datetimes")
        return value

    @model_validator(mode="after")
    def _require_ordered_window(self) -> UtcWindow:
        if self.start_utc > self.end_utc:
            raise ValueError("UTC window start must not exceed end")
        return self


class LaunchDeliveryEnvelope(_FrozenEntryDescentModel):
    """Provider/catalogue delivery bounds or explicit declared screening bounds."""

    quoted_nominal_altitude_m: float | None = Field(default=None, gt=0.0)
    quoted_nominal_inclination_deg: float | None = Field(default=None, ge=0.0, le=180.0)
    altitude_m: NumericInterval | None = None
    inclination_deg: NumericInterval | None = None
    deployment_windows: tuple[UtcWindow, ...] = ()
    raan_deg: tuple[NumericInterval, ...] = ()
    bound_basis: Literal["provider_quoted", "catalogue_quoted", "declared_nominal_centred_screening", "unavailable"]
    screening_altitude_tolerance_m: float | None = Field(default=None, gt=0.0)
    screening_inclination_tolerance_deg: float | None = Field(default=None, gt=0.0)
    source: str = Field(min_length=1)

    @model_validator(mode="after")
    def _require_honest_bound_basis(self) -> LaunchDeliveryEnvelope:
        has_bounds = self.altitude_m is not None and self.inclination_deg is not None
        has_tolerances = (
            self.screening_altitude_tolerance_m is not None and self.screening_inclination_tolerance_deg is not None
        )
        if self.bound_basis == "unavailable":
            if has_bounds or has_tolerances:
                raise ValueError("unavailable launch delivery must not publish derived bounds or tolerances")
            return self
        if not has_bounds:
            raise ValueError("available launch delivery requires altitude and inclination intervals")
        if self.bound_basis == "declared_nominal_centred_screening":
            if (
                self.quoted_nominal_altitude_m is None
                or self.quoted_nominal_inclination_deg is None
                or not has_tolerances
            ):
                raise ValueError("nominal-centred screening requires nominal values and explicit tolerances")
        elif has_tolerances:
            raise ValueError("screening tolerances are valid only for declared nominal-centred screening")
        return self


class OrbitStateEnvelope(_FrozenEntryDescentModel):
    """Jointly-screened envelope; marginals do not assert a Cartesian product."""

    altitude_m: tuple[NumericInterval, ...] = Field(min_length=1)
    inclination_deg: tuple[NumericInterval, ...] = Field(min_length=1)
    raan_deg: tuple[NumericInterval, ...] = Field(min_length=1)
    eccentricity: tuple[NumericInterval, ...] = Field(min_length=1)
    argument_of_perigee_deg: tuple[NumericInterval, ...] = Field(min_length=1)
    mean_anomaly_deg: tuple[NumericInterval, ...] = Field(min_length=1)
    deployment_windows: tuple[UtcWindow, ...] = Field(min_length=1)
    joint_region_digest: Digest


class InsertionAcceptanceRule(_FrozenEntryDescentModel):
    no_plane_change: Literal[True] = True
    permitted_interface_corridor_record_id: str = Field(min_length=1)
    target_perigee_altitude_m: float = Field(ge=-100_000.0, le=120_000.0)
    maximum_committed_perigee_altitude_m: float = Field(ge=-100_000.0, le=120_000.0)
    minimum_viable_opportunity_count: int = Field(ge=1)
    nominal_duration_s: float = Field(gt=0.0)
    minimum_duration_s: float = Field(gt=0.0)
    maximum_duration_s: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _require_ordered_duration(self) -> InsertionAcceptanceRule:
        if self.target_perigee_altitude_m > self.maximum_committed_perigee_altitude_m:
            raise ValueError("target perigee must satisfy the atmospheric-commitment threshold")
        if not self.minimum_duration_s <= self.nominal_duration_s <= self.maximum_duration_s:
            raise ValueError("mission duration bounds must contain the nominal duration")
        return self


class NearCircularPhaseEnvelope(_FrozenEntryDescentModel):
    """Non-singular phase representation retained beside classical elements."""

    singularity_threshold_e: float = Field(gt=0.0, lt=1.0)
    representation: Literal["eccentricity_vector_and_mean_argument_of_latitude"]
    eccentricity_cos_argument_of_perigee: tuple[NumericInterval, ...] = Field(min_length=1)
    eccentricity_sin_argument_of_perigee: tuple[NumericInterval, ...] = Field(min_length=1)
    mean_argument_of_latitude_deg: tuple[NumericInterval, ...] = Field(min_length=1)


class InsertionOrbitEnvelopeResult(_FrozenEntryDescentModel):
    identity: EntryDescentIdentity
    state: _ProductState
    launch_delivery: LaunchDeliveryEnvelope
    acceptance_rule: InsertionAcceptanceRule
    accepted_orbit: OrbitStateEnvelope | None = None
    near_circular_phase: NearCircularPhaseEnvelope | None = None
    decision_evidence: InsertionDecisionEvidence | None = None
    attempted_case_count: int = Field(ge=0)
    accepted_case_count: int = Field(ge=0)
    blocked_reason: str | None = None
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_explicit_solution_state(self) -> InsertionOrbitEnvelopeResult:
        if self.accepted_case_count > self.attempted_case_count:
            raise ValueError("accepted insertion cases cannot exceed attempted cases")
        if self.state in {"available", "preliminary"}:
            if (
                self.accepted_orbit is None
                or self.near_circular_phase is None
                or self.accepted_case_count == 0
                or self.blocked_reason is not None
            ):
                raise ValueError(
                    "available insertion result requires an accepted envelope, non-singular phase and no blocked reason"
                )
        elif self.state == "no_solution":
            if (
                self.accepted_orbit is not None
                or self.near_circular_phase is not None
                or self.attempted_case_count == 0
                or self.accepted_case_count != 0
            ):
                raise ValueError("no-solution insertion result must retain attempts but no accepted envelope")
            if not self.blocked_reason:
                raise ValueError("no-solution insertion result requires an explicit reason")
        else:
            if (
                self.accepted_orbit is not None
                or self.near_circular_phase is not None
                or self.accepted_case_count != 0
                or not self.blocked_reason
            ):
                raise ValueError("blocked or not-derived insertion result must not publish an envelope")
        return self


class RequirementQuantity(_FrozenEntryDescentModel):
    label: str = Field(min_length=1)
    requirement_kind: Literal["required", "achieved"]
    interval: NumericInterval
    confidence_basis: str = Field(min_length=1)


class RecoveryRequirementLevel(_FrozenEntryDescentModel):
    level: Literal[1, 2, 3, 4, 5, 6]
    name: str = Field(min_length=1)
    state: Literal["available", "blocked", "not_derived"]
    source_ids: tuple[str, ...] = ()
    quantities: tuple[RequirementQuantity, ...] = ()
    blocked_reason: str | None = None
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _require_blocked_semantics(self) -> RecoveryRequirementLevel:
        if self.state == "available":
            if not self.source_ids or not self.quantities or self.blocked_reason is not None:
                raise ValueError(
                    "available recovery requirement levels require sources, quantities and no blocked reason"
                )
        elif self.quantities or not self.blocked_reason:
            raise ValueError("blocked recovery requirement levels require no quantities and an explicit reason")
        return self


class RecoveryRequirementResult(_FrozenEntryDescentModel):
    identity: EntryDescentIdentity
    levels: tuple[RecoveryRequirementLevel, ...] = Field(min_length=6, max_length=6)

    @model_validator(mode="after")
    def _require_six_ordered_levels(self) -> RecoveryRequirementResult:
        if tuple(item.level for item in self.levels) != (1, 2, 3, 4, 5, 6):
            raise ValueError("recovery requirements must retain all six levels in causal order")
        return self


class AtmosphericInterfaceState(_FrozenEntryDescentModel):
    epoch_utc: datetime
    latitude_deg: float = Field(ge=-90.0, le=90.0)
    longitude_deg: float = Field(ge=-180.0, le=180.0)
    altitude_m: float = Field(gt=0.0)
    velocity_m_s: float = Field(gt=0.0)
    flight_path_angle_deg: float = Field(gt=-90.0, lt=0.0)
    heading_deg: float = Field(ge=0.0, le=360.0)
    reference_frame: str = Field(min_length=1)

    @field_validator("epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("atmospheric interface epoch must be UTC")
        return value


class AerothermalHistory(_FrozenEntryDescentModel):
    """Lossless TPS handoff, never a decimated plotting trace."""

    lineage_id: StableId
    storage: Literal["inline", "content_addressed"]
    time_s: tuple[float, ...] = ()
    heating_rate_w_m2: tuple[float, ...] = ()
    altitude_m: tuple[float, ...] = ()
    speed_m_s: tuple[float, ...] = ()
    density_kg_m3: tuple[float, ...] = ()
    peak_heat_flux_w_m2: float = Field(gt=0.0)
    integrated_heat_load_j_m2: float = Field(gt=0.0)
    integration_grid_version: str = Field(min_length=1)
    payload_ref: str | None = None
    payload_sha256: Digest
    is_lossless: Literal[True] = True

    @model_validator(mode="after")
    def _require_lossless_aligned_history(self) -> AerothermalHistory:
        arrays = (self.time_s, self.heating_rate_w_m2, self.altitude_m, self.speed_m_s, self.density_kg_m3)
        if self.storage == "content_addressed":
            if any(arrays) or not self.payload_ref:
                raise ValueError("content-addressed histories require a payload reference and no partial trace arrays")
            return self
        if self.payload_ref or len(self.time_s) < 2 or len({len(item) for item in arrays}) != 1:
            raise ValueError("inline lossless histories require aligned arrays and no payload reference")
        if any(not math.isfinite(value) for array in arrays for value in array):
            raise ValueError("lossless aerothermal history values must be finite")
        if any(b <= a for a, b in zip(self.time_s, self.time_s[1:])):
            raise ValueError("lossless aerothermal time grid must be strictly increasing")
        if any(value < 0.0 for value in self.heating_rate_w_m2 + self.altitude_m + self.speed_m_s + self.density_kg_m3):
            raise ValueError("lossless aerothermal physical values must be non-negative")
        if not math.isclose(self.peak_heat_flux_w_m2, max(self.heating_rate_w_m2), rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError("stored peak heat flux must match the lossless history")
        integral = sum(
            0.5 * (left + right) * (next_time - time)
            for time, next_time, left, right in zip(
                self.time_s, self.time_s[1:], self.heating_rate_w_m2, self.heating_rate_w_m2[1:]
            )
        )
        if not math.isclose(self.integrated_heat_load_j_m2, integral, rel_tol=1e-8, abs_tol=1e-6):
            raise ValueError("stored heat load must match lossless-history integration")
        return self


class EntryResponse(_FrozenEntryDescentModel):
    peak_heating_proxy_w_m2: float = Field(gt=0.0)
    peak_deceleration_m_s2: float = Field(gt=0.0)
    integrated_heat_load_proxy_j_m2: float = Field(gt=0.0)
    time_to_subsonic_s: float = Field(gt=0.0)


class LandingResult(_FrozenEntryDescentModel):
    epoch_utc: datetime
    latitude_deg: float = Field(ge=-90.0, le=90.0)
    longitude_deg: float = Field(ge=-180.0, le=180.0)
    speed_m_s: float = Field(gt=0.0)
    elapsed_time_s: float = Field(gt=0.0)

    @field_validator("epoch_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("landing epoch must be UTC")
        return value


_LandingOutcome = Literal["preferred_target_zone", "recovery_polygon", "outside_range", "keep_out_area"]
_TerminalOutcome = Literal[
    "entry_failure",
    "stability_rejected",
    "deployment_missed",
    "preferred_target_zone",
    "recovery_polygon",
    "outside_range",
    "keep_out_area",
    "solver_failure",
]


class EntryDescentDispersion(_FrozenEntryDescentModel):
    """One auditable T5 draw, conditional on a retained Q1 opportunity."""

    source_insertion_lineage_id: StableId
    density_log_scale: float
    canopy_cda_fraction: float
    wind_north_m_s: float
    wind_east_m_s: float

    @field_validator("density_log_scale", "canopy_cda_fraction", "wind_north_m_s", "wind_east_m_s")
    @classmethod
    def _require_finite_perturbation(cls, value: float) -> float:
        return _finite(value, "entry/descent perturbation")


class EntryDescentDispersedCase(_FrozenEntryDescentModel):
    case_id: StableId
    sample_weight: float = Field(gt=0.0)
    dispersion: EntryDescentDispersion
    terminal_outcome: _TerminalOutcome
    terminal_reason: str = Field(min_length=1)
    atmospheric_interface: AtmosphericInterfaceState | None = None
    entry_response: EntryResponse | None = None
    stability_accepted: bool | None = None
    parachute_deployed: bool | None = None
    parachute_deployment: ParachuteDeploymentState | None = None
    parachute_drift: ParachuteDriftState | None = None
    landing: LandingResult | None = None
    containment: _LandingOutcome | None = None
    aerothermal_history: AerothermalHistory | None = None

    @model_validator(mode="after")
    def _require_terminal_stage_consistency(self) -> EntryDescentDispersedCase:
        if self.parachute_deployment is not None and self.parachute_deployed is not True:
            raise ValueError("parachute deployment state requires a deployed parachute")
        if self.parachute_drift is not None and self.parachute_deployed is not True:
            raise ValueError("parachute drift state requires a deployed parachute")
        landed = self.terminal_outcome in {
            "preferred_target_zone",
            "recovery_polygon",
            "outside_range",
            "keep_out_area",
        }
        if landed:
            if (
                self.atmospheric_interface is None
                or self.entry_response is None
                or self.stability_accepted is not True
                or self.parachute_deployed is not True
                or self.landing is None
                or self.containment != self.terminal_outcome
                or self.aerothermal_history is None
                or self.aerothermal_history.lineage_id != self.case_id
            ):
                raise ValueError("landed cases require every reached stage and a classified containment outcome")
        elif self.terminal_outcome == "stability_rejected":
            if self.atmospheric_interface is None or self.stability_accepted is not False:
                raise ValueError("stability rejection requires an interface state and explicit rejected stability")
            if any(
                value is not None
                for value in (
                    self.entry_response,
                    self.parachute_deployed,
                    self.landing,
                    self.containment,
                    self.aerothermal_history,
                )
            ):
                raise ValueError("stability rejection cannot publish unreached parachute or landing fields")
        elif self.terminal_outcome == "entry_failure":
            if self.atmospheric_interface is None or self.stability_accepted is not True:
                raise ValueError("entry failure requires reached interface and accepted stability")
            if any(value is not None for value in (self.parachute_deployed, self.landing, self.containment)):
                raise ValueError("entry failure cannot publish unreached descent or landing fields")
            if (self.entry_response is None) != (self.aerothermal_history is None):
                raise ValueError(
                    "entry failure must retain both response and lossless history, or neither after failure"
                )
        elif self.terminal_outcome == "solver_failure":
            if any(
                value is not None
                for value in (
                    self.entry_response,
                    self.stability_accepted,
                    self.parachute_deployed,
                    self.landing,
                    self.containment,
                    self.aerothermal_history,
                )
            ):
                raise ValueError("entry/solver failure cannot fabricate downstream stage values")
        elif self.terminal_outcome == "deployment_missed":
            if self.atmospheric_interface is None or self.entry_response is None or self.stability_accepted is not True:
                raise ValueError("deployment miss requires the preceding entry and stability stages")
            if self.parachute_deployed is not False or self.landing is not None or self.containment is not None:
                raise ValueError("deployment miss must not publish landing values")
        return self


class DispersedCasePayload(_FrozenEntryDescentModel):
    storage: Literal["inline", "content_addressed"]
    cases: tuple[EntryDescentDispersedCase, ...] = ()
    payload_ref: str | None = None
    payload_sha256: Digest

    @model_validator(mode="after")
    def _require_complete_case_storage(self) -> DispersedCasePayload:
        if self.storage == "inline":
            if not self.cases or self.payload_ref is not None:
                raise ValueError("inline populations require cases and no external payload reference")
        elif self.cases or not self.payload_ref:
            raise ValueError("content-addressed populations require a payload reference and no partial cases")
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("dispersed case IDs must be unique")
        return self


class SampledLandingStatistics(_FrozenEntryDescentModel):
    """Achieved screened-sample footprint statistics, not a requirement ellipse."""

    touchdown_case_count: int = Field(ge=0)
    preferred_target_zone_count: int = Field(ge=0)
    recovery_polygon_count: int = Field(ge=0)
    outside_range_count: int = Field(ge=0)
    keep_out_area_count: int = Field(ge=0)
    target_distance_m: NumericInterval | None = None
    basis: str = Field(min_length=1)

    @model_validator(mode="after")
    def _require_touchdown_accounting(self) -> SampledLandingStatistics:
        if (
            self.preferred_target_zone_count
            + self.recovery_polygon_count
            + self.outside_range_count
            + self.keep_out_area_count
            != self.touchdown_case_count
        ):
            raise ValueError("sampled landing statistics must reconcile to touchdown cases")
        if self.touchdown_case_count == 0 and self.target_distance_m is not None:
            raise ValueError("a touchdown-distance envelope requires retained touchdown cases")
        if self.touchdown_case_count > 0 and self.target_distance_m is None:
            raise ValueError("retained touchdown cases require an achieved sampled-distance envelope")
        return self


class EntryAngleSensitivity(_FrozenEntryDescentModel):
    """Declared screening regression over the retained interface/thermal population."""

    state: Literal["available", "not_derived"]
    sample_count: int = Field(ge=0)
    heat_flux_gradient_w_m2_per_deg: float | None = None
    blocked_reason: str | None = None

    @model_validator(mode="after")
    def _require_explicit_sensitivity_state(self) -> EntryAngleSensitivity:
        if self.state == "available":
            if self.sample_count < 2 or self.heat_flux_gradient_w_m2_per_deg is None or self.blocked_reason is not None:
                raise ValueError("available entry-angle sensitivity requires at least two cases and a gradient")
        elif self.heat_flux_gradient_w_m2_per_deg is not None or not self.blocked_reason:
            raise ValueError("unavailable entry-angle sensitivity requires an explicit reason and no gradient")
        return self


class UncertaintyDistribution(_FrozenEntryDescentModel):
    """A reviewed uncertain input; its interval is never a browser default."""

    distribution_id: StableId
    quantity: str = Field(min_length=1)
    interval: NumericInterval
    distribution_family: Literal["bounded_range", "normal", "empirical"]
    correlation_basis: str = Field(min_length=1)
    source_reference: str = Field(min_length=1)


class DurationOpportunityEvidence(_FrozenEntryDescentModel):
    duration_s: float = Field(gt=0.0)
    attempted_opportunity_count: int = Field(ge=0)
    viable_opportunity_count: int = Field(ge=0)

    @model_validator(mode="after")
    def _require_ordered_opportunity_counts(self) -> DurationOpportunityEvidence:
        if self.viable_opportunity_count > self.attempted_opportunity_count:
            raise ValueError("viable opportunities cannot exceed attempted opportunities")
        return self


class InsertionAccessAtlasCell(_FrozenEntryDescentModel):
    """One retained RAAN/deployment/phase cell for the Figure 1 source payload."""

    cell_id: StableId
    raan_deg: float = Field(ge=0.0, le=360.0)
    deployment_window: UtcWindow
    accepted_phase_arcs_deg: tuple[NumericInterval, ...] = ()
    required_ideal_delta_v_m_s: NumericInterval | None = None
    attempted_sample_count: int = Field(ge=1)
    retained_sample_count: int = Field(ge=0)
    retained_fraction_confidence_interval: NumericInterval
    confidence_method: str = Field(min_length=1)
    minimum_viable_opportunity_count: int = Field(ge=1)
    duration_opportunities: tuple[DurationOpportunityEvidence, ...] = Field(min_length=1)
    terminal_counts: dict[str, int] = Field(min_length=1)
    governing_rejection_reason: str | None = None

    @model_validator(mode="after")
    def _require_reconciled_atlas_cell(self) -> InsertionAccessAtlasCell:
        if self.retained_sample_count > self.attempted_sample_count:
            raise ValueError("retained atlas samples cannot exceed attempted samples")
        if self.retained_fraction_confidence_interval.unit != "1":
            raise ValueError("atlas retention confidence interval must use unit 1")
        if not (
            0.0
            <= self.retained_fraction_confidence_interval.lower
            <= self.retained_fraction_confidence_interval.upper
            <= 1.0
        ):
            raise ValueError("atlas retention confidence interval must lie within zero to one")
        if sum(self.terminal_counts.values()) != self.attempted_sample_count:
            raise ValueError("atlas terminal counts must reconcile to attempted samples")
        if any(value < 0 for value in self.terminal_counts.values()):
            raise ValueError("atlas terminal counts must be non-negative")
        if len({item.duration_s for item in self.duration_opportunities}) != len(self.duration_opportunities):
            raise ValueError("atlas duration opportunities must have unique duration values")
        if self.retained_sample_count > 0:
            if self.required_ideal_delta_v_m_s is None:
                raise ValueError("retained atlas cells require an ideal de-orbit delta-v interval")
            if self.required_ideal_delta_v_m_s.unit != "m/s":
                raise ValueError("atlas ideal de-orbit delta-v must use unit m/s")
            if self.required_ideal_delta_v_m_s.lower <= 0.0:
                raise ValueError("atlas ideal de-orbit delta-v must be positive")
        elif self.required_ideal_delta_v_m_s is not None:
            raise ValueError("unretained atlas cells cannot claim an ideal de-orbit delta-v interval")
        return self


class InsertionAccessAtlas(_FrozenEntryDescentModel):
    """Stored Figure 1 source; the API may project it but cannot reconstruct it."""

    state: Literal["available", "not_derived"]
    coordinate_treatment: (
        Literal["eccentricity_vector_and_mean_argument_of_latitude", "classical_elements"] | None
    ) = None
    singularity_threshold_e: float | None = Field(default=None, gt=0.0, lt=1.0)
    cells: tuple[InsertionAccessAtlasCell, ...] = ()
    payload_sha256: Digest | None = None
    blocked_reason: str | None = None

    @model_validator(mode="after")
    def _require_explicit_atlas_state(self) -> InsertionAccessAtlas:
        if self.state == "available":
            if not self.cells or self.payload_sha256 is None or self.blocked_reason is not None:
                raise ValueError("available insertion atlas requires cells, digest and no blocked reason")
            if (
                self.coordinate_treatment == "eccentricity_vector_and_mean_argument_of_latitude"
                and self.singularity_threshold_e is None
            ):
                raise ValueError("near-circular atlas treatment requires a singularity threshold")
            if len({cell.cell_id for cell in self.cells}) != len(self.cells):
                raise ValueError("insertion atlas cell IDs must be unique")
        elif self.cells or self.payload_sha256 is not None or not self.blocked_reason:
            raise ValueError("not-derived insertion atlas requires an explicit reason and no payload")
        return self


class InsertionDecisionEvidence(_FrozenEntryDescentModel):
    """Complete, stored source for the six-decision Q1 presentation."""

    deployment_uncertainties: tuple[UncertaintyDistribution, ...] = Field(min_length=6, max_length=6)
    mass_uncertainties: tuple[UncertaintyDistribution, ...] = Field(min_length=2, max_length=2)
    duration_opportunities: tuple[DurationOpportunityEvidence, ...] = Field(min_length=3)
    access_atlas: InsertionAccessAtlas

    @model_validator(mode="after")
    def _require_six_q1_decision_inputs(self) -> InsertionDecisionEvidence:
        if {item.distribution_id for item in self.deployment_uncertainties} != {
            "altitude", "inclination", "eccentricity", "epoch", "attitude_tumble", "separation_delta_v"
        }:
            raise ValueError("Q1 deployment uncertainty evidence must retain the six reviewed dimensions")
        if {item.distribution_id for item in self.mass_uncertainties} != {"wet_mass", "available_propellant"}:
            raise ValueError("Q1 mass evidence must retain wet mass and available propellant")
        if len({item.duration_s for item in self.duration_opportunities}) != len(self.duration_opportunities):
            raise ValueError("Q1 duration evidence must retain unique duration values")
        return self


class ParachuteDeploymentState(_FrozenEntryDescentModel):
    mach: float = Field(gt=0.0)
    dynamic_pressure_pa: float = Field(gt=0.0)
    altitude_m: float = Field(gt=0.0)
    vertical_rate_m_s: float = Field(gt=0.0)


class ParachuteDriftState(_FrozenEntryDescentModel):
    distance_m: float = Field(ge=0.0)
    direction_deg: float = Field(ge=0.0, le=360.0)


class GeodeticPoint(_FrozenEntryDescentModel):
    latitude_deg: float = Field(ge=-90.0, le=90.0)
    longitude_deg: float = Field(ge=-180.0, le=180.0)


class GeodeticPolygon(_FrozenEntryDescentModel):
    polygon_id: StableId
    vertices: tuple[GeodeticPoint, ...] = Field(min_length=3)
    source_reference: str = Field(min_length=1)


class LandingEllipse(_FrozenEntryDescentModel):
    kind: Literal["required", "achieved"]
    centre: GeodeticPoint
    semi_major_m: float = Field(gt=0.0)
    semi_minor_m: float = Field(gt=0.0)
    bearing_deg: float = Field(ge=0.0, le=360.0)
    confidence_level: float = Field(gt=0.0, le=1.0)
    method: str = Field(min_length=1)


class EntryAngleSensitivityCase(_FrozenEntryDescentModel):
    """One retained case in a controlled entry-angle sensitivity population."""

    case_id: StableId
    flight_path_angle_deg: float = Field(gt=-90.0, lt=0.0)
    flight_path_angle_perturbation_deg: float
    terminal_outcome: _TerminalOutcome
    downrange_m: float | None = None
    crossrange_m: float | None = None

    @field_validator("flight_path_angle_perturbation_deg", "downrange_m", "crossrange_m")
    @classmethod
    def _require_finite_sensitivity_value(cls, value: float | None) -> float | None:
        if value is not None:
            return _finite(value, "entry-angle sensitivity value")
        return value

    @model_validator(mode="after")
    def _require_landing_response_for_landed_case(self) -> EntryAngleSensitivityCase:
        landed = self.terminal_outcome in {
            "preferred_target_zone",
            "recovery_polygon",
            "outside_range",
            "keep_out_area",
        }
        if landed != (self.downrange_m is not None and self.crossrange_m is not None):
            raise ValueError("entry-angle landing cases require downrange and crossrange together")
        return self


class EntryAngleSensitivityPopulation(_FrozenEntryDescentModel):
    population_id: StableId
    flight_path_angle_uncertainty_deg: NumericInterval
    case_count: int = Field(ge=2)
    downrange_m: NumericInterval
    footprint_width_m: NumericInterval
    terminal_outcome_counts: dict[str, int] = Field(min_length=1)
    cases: tuple[EntryAngleSensitivityCase, ...] = Field(min_length=2)
    footprint_width_basis: str = Field(min_length=1)

    @model_validator(mode="after")
    def _require_sensitivity_population_accounting(self) -> EntryAngleSensitivityPopulation:
        if self.flight_path_angle_uncertainty_deg.unit != "deg":
            raise ValueError("entry-angle uncertainty must use degrees")
        if sum(self.terminal_outcome_counts.values()) != self.case_count:
            raise ValueError("entry-angle population outcomes must reconcile to its case count")
        if len(self.cases) != self.case_count or len({case.case_id for case in self.cases}) != self.case_count:
            raise ValueError("entry-angle population must retain every uniquely identified case")
        observed = {
            outcome: sum(case.terminal_outcome == outcome for case in self.cases)
            for outcome in self.terminal_outcome_counts
        }
        if observed != self.terminal_outcome_counts:
            raise ValueError("entry-angle population outcomes must match its retained cases")
        if self.downrange_m.unit != "m" or self.footprint_width_m.unit != "m":
            raise ValueError("entry-angle response quantities must use metres")
        return self


class EntryAngleSensitivityStudy(_FrozenEntryDescentModel):
    state: Literal["available", "not_derived"]
    source_case_id: StableId | None = None
    populations: tuple[EntryAngleSensitivityPopulation, ...] = ()
    payload_sha256: Digest | None = None
    blocked_reason: str | None = None

    @model_validator(mode="after")
    def _require_sensitivity_study_state(self) -> EntryAngleSensitivityStudy:
        if self.state == "available":
            if (
                len(self.populations) < 2
                or self.source_case_id is None
                or self.payload_sha256 is None
                or self.blocked_reason is not None
            ):
                raise ValueError("available entry-angle study requires compared populations and a digest")
            widths = tuple(
                max(
                    abs(population.flight_path_angle_uncertainty_deg.lower),
                    abs(population.flight_path_angle_uncertainty_deg.upper),
                )
                for population in self.populations
            )
            if tuple(sorted(widths)) != widths or len(set(widths)) != len(widths):
                raise ValueError("entry-angle populations must use unique ascending uncertainty widths")
        elif (
            self.source_case_id is not None
            or self.populations
            or self.payload_sha256 is not None
            or not self.blocked_reason
        ):
            raise ValueError("not-derived entry-angle study requires an explicit reason and no population")
        return self


class EntryLandingDecisionEvidence(_FrozenEntryDescentModel):
    """Stored geometry and sensitivity payloads needed for Figures 2 and 3."""

    recovery_boundary: GeodeticPolygon
    permitted_landing_polygon: GeodeticPolygon
    exclusion_zones: tuple[GeodeticPolygon, ...]
    preferred_target: GeodeticPoint
    required_landing_ellipse: LandingEllipse
    achieved_landing_ellipse: LandingEllipse
    entry_angle_sensitivity: EntryAngleSensitivityStudy

    @model_validator(mode="after")
    def _require_distinct_requirement_and_achievement(self) -> EntryLandingDecisionEvidence:
        if self.required_landing_ellipse.kind != "required" or self.achieved_landing_ellipse.kind != "achieved":
            raise ValueError("landing evidence must retain distinct required and achieved ellipses")
        return self


class EntryDescentPopulationResult(_FrozenEntryDescentModel):
    identity: EntryDescentIdentity
    state: _ProductState
    sampling_seed: int = Field(ge=0)
    attempted_case_count: int = Field(ge=0)
    terminal_outcome_counts: dict[_TerminalOutcome, int] = Field(default_factory=dict)
    cases: DispersedCasePayload | None = None
    sampled_landing_statistics: SampledLandingStatistics | None = None
    entry_angle_sensitivity: EntryAngleSensitivity | None = None
    decision_evidence: EntryLandingDecisionEvidence | None = None
    selected_reference_case_id: StableId | None = None
    blocked_reason: str | None = None

    @model_validator(mode="after")
    def _require_population_reconciliation(self) -> EntryDescentPopulationResult:
        if sum(self.terminal_outcome_counts.values()) != self.attempted_case_count:
            raise ValueError("terminal outcomes must reconcile exactly to attempted dispersed cases")
        if self.cases is not None and self.cases.storage == "inline":
            if len(self.cases.cases) != self.attempted_case_count:
                raise ValueError("inline case payload must retain every attempted dispersed case")
            observed = {
                outcome: sum(case.terminal_outcome == outcome for case in self.cases.cases)
                for outcome in self.terminal_outcome_counts
            }
            if observed != self.terminal_outcome_counts:
                raise ValueError("terminal outcome counts must match retained dispersed cases")
            if self.selected_reference_case_id is not None and self.selected_reference_case_id not in {
                case.case_id for case in self.cases.cases
            }:
                raise ValueError("selected reference case must belong to the complete dispersed population")
        if self.state in {"available", "preliminary"} and (self.cases is None or self.attempted_case_count == 0):
            raise ValueError("available dispersed populations require a complete case payload")
        if self.state in {"blocked", "not_derived"} and not self.blocked_reason:
            raise ValueError("blocked dispersed populations require an explicit reason")
        if self.decision_evidence is not None and self.cases is not None and self.cases.storage == "inline":
            landed_cases = [
                case
                for case in self.cases.cases
                if case.terminal_outcome
                in {"preferred_target_zone", "recovery_polygon", "outside_range", "keep_out_area"}
            ]
            if any(
                case.parachute_deployment is None or case.parachute_drift is None
                for case in landed_cases
            ):
                raise ValueError(
                    "decision-grade landing evidence requires parachute deployment and drift for every landed case"
                )
        return self


class EntryTPSCaseResult(_FrozenEntryDescentModel):
    lineage_id: StableId
    state: Literal["evaluated", "ineligible", "failed"]
    peak_heat_flux_w_m2: float | None = Field(default=None, gt=0.0)
    integrated_heat_load_j_m2: float | None = Field(default=None, gt=0.0)
    required_total_thickness_m: float | None = Field(default=None, gt=0.0)
    estimated_mass_kg: float | None = Field(default=None, gt=0.0)
    blocked_or_failure_reason: str | None = None

    @model_validator(mode="after")
    def _require_tps_case_state(self) -> EntryTPSCaseResult:
        if self.state == "evaluated":
            if (
                self.peak_heat_flux_w_m2 is None
                or self.integrated_heat_load_j_m2 is None
                or self.required_total_thickness_m is None
                or self.estimated_mass_kg is None
                or self.blocked_or_failure_reason
            ):
                raise ValueError("evaluated TPS cases require positive sizing values and no failure reason")
        elif (
            self.peak_heat_flux_w_m2 is not None
            or self.integrated_heat_load_j_m2 is not None
            or self.required_total_thickness_m is not None
            or self.estimated_mass_kg is not None
            or not self.blocked_or_failure_reason
        ):
            raise ValueError("ineligible or failed TPS cases require null sizing values and an explicit reason")
        return self


class TPSEnvelope(_FrozenEntryDescentModel):
    thickness_m: float = Field(gt=0.0)
    protected_area_m2: float = Field(gt=0.0)
    mass_kg: float = Field(gt=0.0)
    allocated_tps_mass_kg: float = Field(ge=0.0)
    allocation_state: Literal["within_allocation", "mass_envelope_reanalysis_required"]

    @model_validator(mode="after")
    def _require_honest_allocation_state(self) -> TPSEnvelope:
        if self.allocation_state == "within_allocation" and self.mass_kg > self.allocated_tps_mass_kg:
            raise ValueError("TPS mass outside allocation requires explicit mass-envelope reanalysis")
        if self.allocation_state == "mass_envelope_reanalysis_required" and self.mass_kg <= self.allocated_tps_mass_kg:
            raise ValueError("TPS mass reanalysis state requires mass outside the declared allocation")
        return self


class TPSLineageEvidence(_FrozenEntryDescentModel):
    """Run-bound opt-in thermal response reference for one dispersed lineage."""

    lineage_id: StableId
    aerothermal_history_ref: str = Field(min_length=1)
    aerothermal_history_digest: Digest
    response_ref: str = Field(min_length=1)
    response_digest: Digest
    response_state: Literal["evaluated", "ineligible", "failed"]


class TPSPopulationDecisionEvidence(_FrozenEntryDescentModel):
    peak_heat_flux_w_m2: NumericInterval
    integrated_heat_load_j_m2: NumericInterval
    lineage_responses: tuple[TPSLineageEvidence, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _require_unique_tps_lineages(self) -> TPSPopulationDecisionEvidence:
        if len({item.lineage_id for item in self.lineage_responses}) != len(self.lineage_responses):
            raise ValueError("TPS decision evidence must retain unique lineage responses")
        return self


class EntryTPSResult(_FrozenEntryDescentModel):
    identity: EntryDescentIdentity
    state: _ProductState
    source_entry_record_id: str = Field(min_length=1)
    source_entry_digest: Digest
    aerothermal_history_digest: Digest
    requested_method: str = Field(min_length=1)
    effective_method: str = Field(min_length=1)
    fidelity_rung: Literal["L0", "L1", "L2", "L3"]
    selected_material_id: StableId
    material_catalogue_digest: Digest
    attempted_history_count: int = Field(ge=0)
    evaluated_count: int = Field(ge=0)
    ineligible_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    per_case: tuple[EntryTPSCaseResult, ...] = ()
    governing_case_ids: dict[Literal["peak_flux", "heat_load", "thickness", "mass"], StableId] = Field(
        default_factory=dict
    )
    required_tps_envelope: TPSEnvelope | None = None
    decision_evidence: TPSPopulationDecisionEvidence | None = None
    blocked_reason: str | None = None

    @model_validator(mode="after")
    def _require_tps_reconciliation(self) -> EntryTPSResult:
        if self.evaluated_count + self.ineligible_count + self.failed_count != self.attempted_history_count:
            raise ValueError("TPS case states must reconcile to attempted histories")
        if self.per_case and len(self.per_case) != self.attempted_history_count:
            raise ValueError("retained TPS cases must reconcile to attempted histories")
        if self.state in {"available", "preliminary"}:
            if (
                self.failed_count
                or self.required_tps_envelope is None
                or self.blocked_reason
                or set(self.governing_case_ids) != {"peak_flux", "heat_load", "thickness", "mass"}
            ):
                raise ValueError("available TPS result requires all valid histories sized and an envelope")
        elif self.required_tps_envelope is not None or self.governing_case_ids or not self.blocked_reason:
            raise ValueError("blocked TPS result must not publish a population requirement")
        return self


class DeltaVAllocation(_FrozenEntryDescentModel):
    nominal_m_s: float = Field(ge=0.0)
    insertion_dispersion_m_s: float = Field(ge=0.0)
    execution_m_s: float = Field(ge=0.0)
    state_knowledge_m_s: float = Field(ge=0.0)
    reserve_m_s: float = Field(ge=0.0)
    total_required_m_s: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _require_exact_five_term_sum(self) -> DeltaVAllocation:
        total = (
            self.nominal_m_s
            + self.insertion_dispersion_m_s
            + self.execution_m_s
            + self.state_knowledge_m_s
            + self.reserve_m_s
        )
        if not math.isclose(self.total_required_m_s, total, rel_tol=0.0, abs_tol=1e-9):
            raise ValueError("total required delta-v must equal the five disclosed allocation terms")
        return self


class RequiredPerformanceEnvelope(_FrozenEntryDescentModel):
    thrust_min_n: float = Field(gt=0.0)
    thrust_max_n: float = Field(gt=0.0)
    burn_duration_min_s: float = Field(gt=0.0)
    burn_duration_max_s: float = Field(gt=0.0)
    required_usable_propellant_kg: float = Field(gt=0.0)
    timing_error_s: float = Field(gt=0.0)
    pointing_error_deg: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _require_feasible_bounds(self) -> RequiredPerformanceEnvelope:
        if self.thrust_min_n > self.thrust_max_n or self.burn_duration_min_s > self.burn_duration_max_s:
            raise ValueError("required performance bounds must be ordered")
        return self


class InterfaceStateErrorContribution(_FrozenEntryDescentModel):
    epoch_s: float = Field(ge=0.0)
    along_track_m: float = Field(ge=0.0)
    cross_track_m: float = Field(ge=0.0)
    altitude_m: float = Field(ge=0.0)
    speed_m_s: float = Field(ge=0.0)
    flight_path_angle_deg: float = Field(ge=0.0)
    heading_deg: float = Field(ge=0.0)
    covariance_contribution_basis: str = Field(min_length=1)


class EntryStateErrorAllocation(_FrozenEntryDescentModel):
    source: Literal[
        "burn_magnitude",
        "burn_timing",
        "burn_pointing",
        "state_vector",
        "vehicle_mass",
        "thruster_transient",
    ]
    allocated_source_bound: NumericInterval
    propagation_method: str = Field(min_length=1)
    interface_contribution: InterfaceStateErrorContribution
    architecture_response: str = Field(min_length=1)
    verification_method: str = Field(min_length=1)


class ReconstructedInterfaceRequirement(_FrozenEntryDescentModel):
    pre_burn_covariance_reference: str = Field(min_length=1)
    manoeuvre_set_reference: str = Field(min_length=1)
    corridor_reference: str = Field(min_length=1)
    corridor_version: str = Field(min_length=1)
    required_confidence_level: float = Field(gt=0.0, le=1.0)
    confidence_method: str = Field(min_length=1)
    reconstruction_deadline_s: float = Field(gt=0.0)
    irrevocable_entry_condition: str = Field(min_length=1)
    reconstructed_interface_covariance_digest: Digest


class PropulsionDesignRegionBoundary(_FrozenEntryDescentModel):
    boundary_id: StableId
    kind: Literal[
        "insufficient_impulse",
        "maximum_duration",
        "attitude_disturbance",
        "transient_minimum_impulse",
        "interface_accuracy",
        "propellant_mass",
    ]
    governing_case_id: StableId
    description: str = Field(min_length=1)


class PropulsionDesignRegionCell(_FrozenEntryDescentModel):
    """One stored evaluation in the candidate-independent thrust-duration map."""

    thrust_n: float = Field(gt=0.0)
    burn_duration_s: float = Field(gt=0.0)
    state: Literal["feasible", "infeasible"]
    governing_boundary_ids: tuple[StableId, ...] = ()


class PropulsionDesignRegionCurve(_FrozenEntryDescentModel):
    """A stored governing curve; it is a display payload, not API-time maths."""

    curve_id: StableId
    label: str = Field(min_length=1)
    thrust_n: tuple[float, ...] = Field(min_length=2)
    burn_duration_s: tuple[float, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def _require_aligned_finite_points(self) -> PropulsionDesignRegionCurve:
        if len(self.thrust_n) != len(self.burn_duration_s):
            raise ValueError("propulsion design-region curves require aligned coordinates")
        if any(not math.isfinite(value) or value <= 0.0 for value in self.thrust_n + self.burn_duration_s):
            raise ValueError("propulsion design-region curve coordinates must be finite and positive")
        return self


class PropulsionDesignRegion(_FrozenEntryDescentModel):
    """Content-addressed thrust × duration feasible-region source for Figure 4."""

    state: Literal["available", "not_derived"]
    thrust_n: NumericInterval | None = None
    burn_duration_s: NumericInterval | None = None
    payload_ref: str | None = None
    payload_sha256: Digest | None = None
    cells: tuple[PropulsionDesignRegionCell, ...] = ()
    curves: tuple[PropulsionDesignRegionCurve, ...] = ()
    boundaries: tuple[PropulsionDesignRegionBoundary, ...] = ()
    blocked_reason: str | None = None

    @model_validator(mode="after")
    def _require_complete_design_region(self) -> PropulsionDesignRegion:
        if self.state == "available":
            if (
                self.thrust_n is None
                or self.burn_duration_s is None
                or not self.payload_ref
                or self.payload_sha256 is None
                or not self.cells
                or not self.curves
                or not self.boundaries
                or self.blocked_reason is not None
            ):
                raise ValueError("available propulsion design region requires axes, payload and boundaries")
            if len({boundary.boundary_id for boundary in self.boundaries}) != len(self.boundaries):
                raise ValueError("propulsion design-region boundary IDs must be unique")
            payload = {
                "cells": [cell.model_dump(mode="json") for cell in self.cells],
                "curves": [curve.model_dump(mode="json") for curve in self.curves],
            }
            digest = hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            if digest != self.payload_sha256:
                raise ValueError("propulsion design-region payload digest must match its stored cells and curves")
        elif (
            any(
                (
                    self.thrust_n,
                    self.burn_duration_s,
                    self.payload_ref,
                    self.payload_sha256,
                    self.cells,
                    self.curves,
                    self.boundaries,
                )
            )
            or not self.blocked_reason
        ):
            raise ValueError("not-derived propulsion design region requires an explicit reason and no payload")
        return self


class PropulsionDecisionEvidence(_FrozenEntryDescentModel):
    """Complete stored execution allocation and non-candidate Figure 4 source."""

    entry_state_error_allocations: tuple[EntryStateErrorAllocation, ...] = Field(min_length=6, max_length=6)
    reconstructed_interface_requirement: ReconstructedInterfaceRequirement
    design_region: PropulsionDesignRegion

    @model_validator(mode="after")
    def _require_six_entry_state_error_sources(self) -> PropulsionDecisionEvidence:
        if {item.source for item in self.entry_state_error_allocations} != {
            "burn_magnitude", "burn_timing", "burn_pointing", "state_vector", "vehicle_mass", "thruster_transient"
        }:
            raise ValueError("Q3 error allocation must retain all six entry-state error sources")
        return self


class PropulsionRequirementResult(_FrozenEntryDescentModel):
    """Candidate-independent Q3 requirement. Extra candidate fields are forbidden."""

    identity: EntryDescentIdentity
    state: _ProductState
    insertion_envelope_record_id: str = Field(min_length=1)
    recovery_requirement_record_id: str = Field(min_length=1)
    entry_population_record_id: str = Field(min_length=1)
    delta_v: DeltaVAllocation | None = None
    required_performance: RequiredPerformanceEnvelope | None = None
    decision_evidence: PropulsionDecisionEvidence | None = None
    blocked_reason: str | None = None

    @model_validator(mode="after")
    def _require_requirement_state(self) -> PropulsionRequirementResult:
        if self.state in {"available", "preliminary"}:
            if self.delta_v is None or self.required_performance is None or self.blocked_reason:
                raise ValueError("available propulsion requirement requires derived allocation and performance")
        elif (self.delta_v is not None or self.required_performance is not None) or not self.blocked_reason:
            raise ValueError("blocked propulsion requirement must not publish surrogate performance")
        return self


class PropulsionCandidateCompliance(_FrozenEntryDescentModel):
    identity: EntryDescentIdentity
    propulsion_candidate_id: StableId
    requirement_record_id: str = Field(min_length=1)
    candidate_digest: Digest
    status_by_dimension: dict[str, Literal["met", "not_met", "not_evidenced"]] = Field(min_length=1)


class RecordReference(_FrozenEntryDescentModel):
    role: Literal[
        "recovery_requirements",
        "insertion_orbit_envelope",
        "entry_descent",
        "entry_tps",
        "propulsion_requirement",
    ]
    record_id: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    content_digest: Digest
    identity: EntryDescentIdentity


class EntryDescentAnalysisSummary(_FrozenEntryDescentModel):
    identity: EntryDescentIdentity
    created_utc: datetime
    purpose_statement: str = Field(min_length=1)
    insertion_orbit_envelope: _SectionState
    entry_landing_response: _SectionState
    entry_tps_response: _SectionState
    propulsion_requirement: _SectionState
    dependencies: tuple[RecordReference, ...] = Field(min_length=5, max_length=5)

    @field_validator("created_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise ValueError("summary creation time must be UTC")
        return value

    @model_validator(mode="after")
    def _require_same_run_complete_dependencies(self) -> EntryDescentAnalysisSummary:
        expected_roles = {
            "recovery_requirements",
            "insertion_orbit_envelope",
            "entry_descent",
            "entry_tps",
            "propulsion_requirement",
        }
        if {item.role for item in self.dependencies} != expected_roles:
            raise ValueError("summary must reference each primary end-state record exactly once")
        if any(item.identity != self.identity for item in self.dependencies):
            raise ValueError("summary dependencies must share the exact selection, run ID and digests")
        return self
