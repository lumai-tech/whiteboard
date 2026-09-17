"""Pure T5 dispersed entry/descent propagation from retained Q1 interface states."""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, cast

from analyses.astrodynamics.oed_descent import propagate_geographic_descent
from analyses.astrodynamics.oed_entry import (
    LosslessAerothermalTrace,
    describe_geographic_interface,
    propagate_geographic_entry_with_lossless_histories,
    with_geographic_interface_flight_path_angle,
)
from schema.entry_descent import (
    AerothermalHistory,
    AtmosphericInterfaceState,
    EntryAngleSensitivity,
    EntryAngleSensitivityCase,
    EntryAngleSensitivityPopulation,
    EntryAngleSensitivityStudy,
    EntryDescentDispersedCase,
    EntryDescentDispersion,
    EntryResponse,
    GeodeticPoint,
    LandingEllipse,
    LandingResult,
    NumericInterval,
    ParachuteDeploymentState,
    ParachuteDriftState,
    SampledLandingStatistics,
)
from schema.oed import (
    CartesianState,
    EntryVehicleModel,
    EnvironmentModel,
    FlatTerrainModel,
    GeographicDescentRequest,
    GeographicDescentSample,
    GeographicEntryCase,
    GeographicEntryRequest,
    GeographicEntrySample,
    ParachuteDescentSystem,
    RecoveryAreaModel,
    WindLayer,
)


@dataclass(frozen=True)
class EntryDescentInterfaceParent:
    """One reachable T4 opportunity retained as a T5 sampling parent."""

    source_insertion_lineage_id: str
    eip_state: CartesianState


@dataclass(frozen=True)
class EntryDescentDispersionPlan:
    """Declared entry/descent subset of the existing P6 screening population."""

    seed: int
    sample_count: int
    standard_deviations: tuple[float, float, float, float]
    correlation_matrix: tuple[
        tuple[float, float, float, float],
        tuple[float, float, float, float],
        tuple[float, float, float, float],
        tuple[float, float, float, float],
    ]
    source: str
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class EntryAngleSensitivityPlan:
    """Controlled FPA-only populations applied after the full Q2 population."""

    half_widths_deg: tuple[float, ...]
    case_count_per_population: int
    basis: str
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class EntryDescentDispersedRequest:
    """All typed inputs needed by the pure T5 population execution."""

    body_id: str
    parents: tuple[EntryDescentInterfaceParent, ...]
    vehicle: EntryVehicleModel
    environment: EnvironmentModel
    descent_system: ParachuteDescentSystem
    wind_mode: Literal["calm", "layered"]
    wind_layers: tuple[WindLayer, ...]
    wind_maturity: Literal["declared_screening", "sourced"]
    wind_source: str
    wind_limitations: tuple[str, ...]
    terrain: FlatTerrainModel
    recovery_area: RecoveryAreaModel
    preferred_target_radius_m: float
    plan: EntryDescentDispersionPlan


@dataclass(frozen=True)
class EntryDescentPopulationOutcome:
    """Complete T5 cases and numerical summaries derived from those same cases."""

    cases: tuple[EntryDescentDispersedCase, ...]
    sampled_landing_statistics: SampledLandingStatistics
    entry_angle_sensitivity: EntryAngleSensitivity


def propagate_dispersed_entry_descent(request: EntryDescentDispersedRequest) -> EntryDescentPopulationOutcome:
    """Propagate every declared T5 draw before selecting any reference case."""
    if not request.parents:
        raise ValueError("T5 requires at least one reachable Q1 interface parent")
    cholesky = _cholesky(request.plan.correlation_matrix)
    generator = random.Random(request.plan.seed)
    parents = tuple(sorted(request.parents, key=lambda parent: parent.source_insertion_lineage_id))
    cases = tuple(
        _propagate_draw(
            request=request,
            parent=parents[index % len(parents)],
            case_id=f"q2-{index:05d}",
            perturbations=_draw(generator, cholesky, request.plan.standard_deviations),
        )
        for index in range(request.plan.sample_count)
    )
    return EntryDescentPopulationOutcome(
        cases=cases,
        sampled_landing_statistics=_landing_statistics(cases, request.recovery_area),
        entry_angle_sensitivity=_entry_angle_sensitivity(cases),
    )


def _propagate_draw(
    *,
    request: EntryDescentDispersedRequest,
    parent: EntryDescentInterfaceParent,
    case_id: str,
    perturbations: tuple[float, float, float, float],
) -> EntryDescentDispersedCase:
    density_log_scale, canopy_cda_fraction, wind_north_m_s, wind_east_m_s = perturbations
    dispersion = EntryDescentDispersion(
        source_insertion_lineage_id=parent.source_insertion_lineage_id,
        density_log_scale=density_log_scale,
        canopy_cda_fraction=canopy_cda_fraction,
        wind_north_m_s=wind_north_m_s,
        wind_east_m_s=wind_east_m_s,
    )
    interface = _interface_state(parent.eip_state, request.environment)
    entry_request = GeographicEntryRequest(
        body_id=request.body_id,
        cases=(GeographicEntryCase(lineage_id=case_id, eip_state=parent.eip_state),),
        vehicle=request.vehicle,
        environment=request.environment.model_copy(
            update={"density_scale": request.environment.density_scale * math.exp(density_log_scale)}
        ),
    )
    try:
        entry_execution = propagate_geographic_entry_with_lossless_histories(entry_request)
    except (ArithmeticError, OverflowError, ValueError) as error:
        return _case(case_id, dispersion, "solver_failure", f"entry propagation failed: {error}")
    entry = entry_execution.population.samples[0]
    if entry.outcome == "stability_outside_envelope":
        return _case(
            case_id,
            dispersion,
            "stability_rejected",
            "declared passive-stability envelope rejected the atmospheric-interface state",
            atmospheric_interface=interface,
            stability_accepted=False,
        )
    if entry.outcome == "solver_failure":
        return _case(case_id, dispersion, "solver_failure", "entry integrator reported solver failure")
    if entry.outcome != "surface_intercept":
        return _case(
            case_id,
            dispersion,
            "entry_failure",
            f"entry terminated as {entry.outcome}",
            atmospheric_interface=interface,
            stability_accepted=True,
        )
    response = _entry_response(entry)
    history = _history(case_id, entry_execution.lossless_histories[0])
    cda_multiplier = 1.0 + canopy_cda_fraction
    if cda_multiplier <= 0.0:
        return _case(
            case_id,
            dispersion,
            "deployment_missed",
            "declared canopy-CdA perturbation leaves no positive canopy area",
            atmospheric_interface=interface,
            entry_response=response,
            stability_accepted=True,
            parachute_deployed=False,
            aerothermal_history=history,
        )
    wind_layers = tuple(
        layer.model_copy(
            update={
                "north_m_s": layer.north_m_s + wind_north_m_s,
                "east_m_s": layer.east_m_s + wind_east_m_s,
            }
        )
        for layer in request.wind_layers
    )
    descent_request = GeographicDescentRequest(
        body_id=request.body_id,
        entry_population=entry_execution.population,
        descent_system=request.descent_system.model_copy(
            update={"canopy_cda_m2": request.descent_system.canopy_cda_m2 * cda_multiplier}
        ),
        environment=entry_request.environment,
        wind_mode="layered" if wind_north_m_s != 0.0 or wind_east_m_s != 0.0 else request.wind_mode,
        wind_layers=wind_layers,
        wind_maturity=request.wind_maturity,
        wind_source=request.wind_source,
        wind_limitations=request.wind_limitations,
        terrain=request.terrain,
        recovery_area=request.recovery_area,
    )
    try:
        descent = propagate_geographic_descent(descent_request).samples[0]
    except (ArithmeticError, OverflowError, ValueError) as error:
        return _case(case_id, dispersion, "solver_failure", f"descent propagation failed: {error}")
    if descent.outcome == "deployment_envelope_missed":
        return _case(
            case_id,
            dispersion,
            "deployment_missed",
            "parachute deployment envelope was not reached",
            atmospheric_interface=interface,
            entry_response=response,
            stability_accepted=True,
            parachute_deployed=False,
            aerothermal_history=history,
        )
    if descent.outcome == "solver_failure":
        return _case(case_id, dispersion, "solver_failure", "descent integrator reported solver failure")
    if descent.outcome == "entry_terminal_non_surface":
        raise ValueError("surface-intercept entry cannot produce entry-terminal descent result")
    if descent.outcome == "recovery_geometry_open":
        raise ValueError("T5 cannot use an open recovery package after accepted T3")
    return _landed_case(
        case_id,
        dispersion,
        interface,
        response,
        history,
        descent,
        parent.eip_state.epoch_utc,
        request.recovery_area,
        request.preferred_target_radius_m,
    )


def _interface_state(state: CartesianState, environment: EnvironmentModel) -> AtmosphericInterfaceState:
    described = describe_geographic_interface(state, environment)
    return AtmosphericInterfaceState(
        epoch_utc=state.epoch_utc,
        latitude_deg=described.latitude_deg,
        longitude_deg=described.longitude_deg,
        altitude_m=described.altitude_m,
        velocity_m_s=described.speed_m_s,
        flight_path_angle_deg=described.flight_path_angle_deg,
        heading_deg=described.heading_deg,
        reference_frame="WGS84_EARTH_FIXED",
    )


def _entry_response(entry: GeographicEntrySample) -> EntryResponse:
    peak_heat = entry.peak_heating_rate_w_m2
    peak_deceleration = entry.peak_deceleration_g
    heat_load = entry.heat_load_j_m2
    time_to_subsonic = entry.time_to_subsonic_s
    if None in (peak_heat, peak_deceleration, heat_load, time_to_subsonic):
        raise ValueError("thermally propagated entry must retain complete response metrics")
    assert peak_heat is not None
    assert peak_deceleration is not None
    assert heat_load is not None
    assert time_to_subsonic is not None
    return EntryResponse(
        peak_heating_proxy_w_m2=peak_heat,
        peak_deceleration_m_s2=peak_deceleration * 9.80665,
        integrated_heat_load_proxy_j_m2=heat_load,
        time_to_subsonic_s=time_to_subsonic,
    )


def _history(case_id: str, trace: LosslessAerothermalTrace) -> AerothermalHistory:
    time_s = trace.time_s
    heating_rate = trace.heating_rate_w_m2
    altitude = trace.altitude_m
    speed = trace.speed_m_s
    density = trace.density_kg_m3
    payload = {
        "time_s": time_s,
        "heating_rate_w_m2": heating_rate,
        "altitude_m": altitude,
        "speed_m_s": speed,
        "density_kg_m3": density,
    }
    return AerothermalHistory(
        lineage_id=case_id,
        storage="inline",
        time_s=time_s,
        heating_rate_w_m2=heating_rate,
        altitude_m=altitude,
        speed_m_s=speed,
        density_kg_m3=density,
        peak_heat_flux_w_m2=max(heating_rate),
        integrated_heat_load_j_m2=sum(
            0.5 * (left + right) * (next_time - current_time)
            for current_time, next_time, left, right in zip(time_s, time_s[1:], heating_rate, heating_rate[1:])
        ),
        integration_grid_version="oed-p4-dop853-full-solver-grid-v1",
        payload_sha256=hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
    )


def _landed_case(
    case_id: str,
    dispersion: EntryDescentDispersion,
    interface: AtmosphericInterfaceState,
    response: EntryResponse,
    history: AerothermalHistory,
    descent: GeographicDescentSample,
    interface_epoch: datetime,
    recovery_area: RecoveryAreaModel,
    preferred_target_radius_m: float,
) -> EntryDescentDispersedCase:
    inside = descent.touchdown_inside_permitted_polygon
    exclusion = descent.touchdown_inside_exclusion
    target = recovery_area.target
    if target is None:
        raise ValueError("landed Q2 cases require a reviewed preferred target")
    target_distance_m = _great_circle_distance_m(
        target.latitude_deg,
        target.longitude_deg,
        _required(descent.touchdown_latitude_deg),
        _required(descent.touchdown_longitude_deg),
    )
    outcome: Literal["preferred_target_zone", "keep_out_area", "recovery_polygon", "outside_range"] = (
        "keep_out_area"
        if exclusion
        else "preferred_target_zone"
        if inside and target_distance_m <= preferred_target_radius_m
        else "recovery_polygon"
        if inside
        else "outside_range"
    )
    return _case(
        case_id,
        dispersion,
        outcome,
        "touchdown classified against the selected reviewed recovery package",
        atmospheric_interface=interface,
        entry_response=response,
        stability_accepted=True,
        parachute_deployed=True,
        parachute_deployment=ParachuteDeploymentState(
            mach=_required(descent.deployment_mach),
            dynamic_pressure_pa=_required(descent.deployment_dynamic_pressure_pa),
            altitude_m=_required(descent.deployment_altitude_m),
            vertical_rate_m_s=_required(descent.deployment_vertical_rate_m_s),
        ),
        parachute_drift=ParachuteDriftState(
            distance_m=math.hypot(_required(descent.wind_drift_north_m), _required(descent.wind_drift_east_m)),
            direction_deg=(
                math.degrees(math.atan2(_required(descent.wind_drift_east_m), _required(descent.wind_drift_north_m)))
                + 360.0
            )
            % 360.0,
        ),
        landing=LandingResult(
            epoch_utc=interface_epoch + timedelta(seconds=_required(descent.touchdown_time_s)),
            latitude_deg=_required(descent.touchdown_latitude_deg),
            longitude_deg=_required(descent.touchdown_longitude_deg),
            speed_m_s=_required(descent.touchdown_speed_m_s),
            elapsed_time_s=_required(descent.touchdown_time_s),
        ),
        containment=outcome,
        aerothermal_history=history,
    )


def _case(
    case_id: str,
    dispersion: EntryDescentDispersion,
    terminal_outcome: Literal[
        "entry_failure",
        "stability_rejected",
        "deployment_missed",
        "preferred_target_zone",
        "recovery_polygon",
        "outside_range",
        "keep_out_area",
        "solver_failure",
    ],
    terminal_reason: str,
    atmospheric_interface: AtmosphericInterfaceState | None = None,
    entry_response: EntryResponse | None = None,
    stability_accepted: bool | None = None,
    parachute_deployed: bool | None = None,
    parachute_deployment: ParachuteDeploymentState | None = None,
    parachute_drift: ParachuteDriftState | None = None,
    landing: LandingResult | None = None,
    containment: Literal["preferred_target_zone", "recovery_polygon", "outside_range", "keep_out_area"] | None = None,
    aerothermal_history: AerothermalHistory | None = None,
) -> EntryDescentDispersedCase:
    return EntryDescentDispersedCase(
        case_id=case_id,
        sample_weight=1.0,
        dispersion=dispersion,
        terminal_outcome=terminal_outcome,
        terminal_reason=terminal_reason,
        atmospheric_interface=atmospheric_interface,
        entry_response=entry_response,
        stability_accepted=stability_accepted,
        parachute_deployed=parachute_deployed,
        parachute_deployment=parachute_deployment,
        parachute_drift=parachute_drift,
        landing=landing,
        containment=containment,
        aerothermal_history=aerothermal_history,
    )


def _required(value: float | None) -> float:
    if value is None:
        raise ValueError("terminal descent outcome lacks a required metric")
    return value


def _landing_statistics(
    cases: tuple[EntryDescentDispersedCase, ...], recovery_area: RecoveryAreaModel
) -> SampledLandingStatistics:
    touchdown_cases = tuple(case for case in cases if case.landing is not None)
    counts = Counter(case.terminal_outcome for case in touchdown_cases)
    if not touchdown_cases:
        return SampledLandingStatistics(
            touchdown_case_count=0,
            preferred_target_zone_count=0,
            recovery_polygon_count=0,
            outside_range_count=0,
            keep_out_area_count=0,
            basis="No touchdown cases were retained; no achieved sampled footprint is published.",
        )
    if recovery_area.target is None:
        raise ValueError("T5 sampled landing statistics require the reviewed recovery target")
    distances = tuple(
        _great_circle_distance_m(
            recovery_area.target.latitude_deg,
            recovery_area.target.longitude_deg,
            case.landing.latitude_deg,
            case.landing.longitude_deg,
        )
        for case in touchdown_cases
        if case.landing is not None
    )
    return SampledLandingStatistics(
        touchdown_case_count=len(touchdown_cases),
        preferred_target_zone_count=counts["preferred_target_zone"],
        recovery_polygon_count=counts["recovery_polygon"],
        outside_range_count=counts["outside_range"],
        keep_out_area_count=counts["keep_out_area"],
        target_distance_m=NumericInterval(lower=min(distances), upper=max(distances), unit="m"),
        basis=(
            "Achieved deterministic-screening touchdown distances from the selected recovery target; "
            "this is not the T3 required containment ellipse or a statistical confidence region."
        ),
    )


def derive_achieved_landing_ellipse(
    cases: tuple[EntryDescentDispersedCase, ...],
    *,
    target: GeodeticPoint,
    confidence_level: float,
) -> LandingEllipse | None:
    """Derive a target-centred local-tangent sample-covariance ellipse."""

    landings = tuple(case.landing for case in cases if case.landing is not None)
    if len(landings) < 3:
        return None
    offsets = tuple(
        _target_relative_east_north_m(
            target.latitude_deg,
            target.longitude_deg,
            landing.latitude_deg,
            landing.longitude_deg,
        )
        for landing in landings
    )
    mean_east = sum(east for east, _north in offsets) / len(offsets)
    mean_north = sum(north for _east, north in offsets) / len(offsets)
    denominator = len(offsets) - 1
    covariance_east = sum((east - mean_east) ** 2 for east, _north in offsets) / denominator
    covariance_north = sum((north - mean_north) ** 2 for _east, north in offsets) / denominator
    covariance_cross = sum(
        (east - mean_east) * (north - mean_north) for east, north in offsets
    ) / denominator
    trace = covariance_east + covariance_north
    discriminant = math.sqrt(
        max(0.0, (covariance_east - covariance_north) ** 2 + 4.0 * covariance_cross**2)
    )
    major_variance = 0.5 * (trace + discriminant)
    minor_variance = 0.5 * (trace - discriminant)
    if minor_variance <= 0.0 or major_variance <= 0.0:
        return None
    if abs(covariance_cross) > 1e-12:
        major_east = covariance_cross
        major_north = major_variance - covariance_east
    elif covariance_east >= covariance_north:
        major_east, major_north = 1.0, 0.0
    else:
        major_east, major_north = 0.0, 1.0
    bearing_deg = math.degrees(math.atan2(major_east, major_north)) % 360.0
    centre_latitude, centre_longitude = _destination_from_offset_m(
        target.latitude_deg,
        target.longitude_deg,
        mean_east,
        mean_north,
    )
    confidence_scale = math.sqrt(-2.0 * math.log(1.0 - confidence_level))
    return LandingEllipse(
        kind="achieved",
        centre=GeodeticPoint(latitude_deg=centre_latitude, longitude_deg=centre_longitude),
        semi_major_m=confidence_scale * math.sqrt(major_variance),
        semi_minor_m=confidence_scale * math.sqrt(minor_variance),
        bearing_deg=bearing_deg,
        confidence_level=confidence_level,
        method=(
            "Deterministic-screening touchdown sample covariance in a target-centred spherical "
            "east/north tangent frame, scaled by the two-dimensional chi-square contour."
        ),
    )


def derive_entry_angle_sensitivity_study(
    request: EntryDescentDispersedRequest,
    *,
    source_case: EntryDescentDispersedCase,
    plan: EntryAngleSensitivityPlan,
) -> EntryAngleSensitivityStudy:
    """Propagate paired FPA-only populations from one post-population lineage."""

    if source_case.landing is None or source_case.atmospheric_interface is None:
        return EntryAngleSensitivityStudy(
            state="not_derived",
            blocked_reason="No landed reference lineage is available after the complete dispersed population.",
        )
    parent = next(
        (
            item
            for item in request.parents
            if item.source_insertion_lineage_id == source_case.dispersion.source_insertion_lineage_id
        ),
        None,
    )
    if parent is None:
        raise ValueError("entry-angle source case does not reconcile to a retained Q1 parent")
    base_angle = describe_geographic_interface(parent.eip_state, request.environment).flight_path_angle_deg
    perturbations = (
        source_case.dispersion.density_log_scale,
        source_case.dispersion.canopy_cda_fraction,
        source_case.dispersion.wind_north_m_s,
        source_case.dispersion.wind_east_m_s,
    )
    populations: list[EntryAngleSensitivityPopulation] = []
    for population_index, half_width in enumerate(plan.half_widths_deg):
        retained_cases: list[EntryAngleSensitivityCase] = []
        for case_index in range(plan.case_count_per_population):
            fraction = case_index / (plan.case_count_per_population - 1)
            angle_delta = -half_width + 2.0 * half_width * fraction
            adjusted_angle = base_angle + angle_delta
            adjusted_parent = EntryDescentInterfaceParent(
                source_insertion_lineage_id=parent.source_insertion_lineage_id,
                eip_state=with_geographic_interface_flight_path_angle(
                    parent.eip_state,
                    request.environment,
                    adjusted_angle,
                ),
            )
            propagated = _propagate_draw(
                request=request,
                parent=adjusted_parent,
                case_id=f"q2-angle-{population_index:02d}-{case_index:03d}",
                perturbations=perturbations,
            )
            downrange: float | None = None
            crossrange: float | None = None
            if propagated.atmospheric_interface is not None and propagated.landing is not None:
                downrange, crossrange = _downrange_crossrange_m(
                    propagated.atmospheric_interface,
                    propagated.landing,
                )
            retained_cases.append(
                EntryAngleSensitivityCase(
                    case_id=propagated.case_id,
                    flight_path_angle_deg=adjusted_angle,
                    flight_path_angle_perturbation_deg=angle_delta,
                    terminal_outcome=propagated.terminal_outcome,
                    downrange_m=downrange,
                    crossrange_m=crossrange,
                )
            )
        landed_downrange = tuple(
            case.downrange_m for case in retained_cases if case.downrange_m is not None
        )
        if len(landed_downrange) < 2:
            return EntryAngleSensitivityStudy(
                state="not_derived",
                blocked_reason=(
                    "An entry-angle comparison population retained fewer than two touchdown responses; "
                    "no footprint width is published."
                ),
            )
        counts: dict[str, int] = {
            str(outcome): count
            for outcome, count in sorted(
                Counter(case.terminal_outcome for case in retained_cases).items()
            )
        }
        width = max(landed_downrange) - min(landed_downrange)
        populations.append(
            EntryAngleSensitivityPopulation(
                population_id=f"entry-angle-{population_index:02d}",
                flight_path_angle_uncertainty_deg=NumericInterval(
                    lower=-half_width,
                    upper=half_width,
                    unit="deg",
                ),
                case_count=len(retained_cases),
                downrange_m=NumericInterval(
                    lower=min(landed_downrange),
                    upper=max(landed_downrange),
                    unit="m",
                ),
                footprint_width_m=NumericInterval(lower=width, upper=width, unit="m"),
                terminal_outcome_counts=counts,
                cases=tuple(retained_cases),
                footprint_width_basis=(
                    f"{plan.basis} Footprint width is the propagated touchdown downrange span; "
                    "non-touchdown cases remain in terminal accounting but are not assigned a surrogate distance."
                ),
            )
        )
    payload = [population.model_dump(mode="json") for population in populations]
    return EntryAngleSensitivityStudy(
        state="available",
        source_case_id=source_case.case_id,
        populations=tuple(populations),
        payload_sha256=hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
    )


def _entry_angle_sensitivity(cases: tuple[EntryDescentDispersedCase, ...]) -> EntryAngleSensitivity:
    paired = tuple(
        (case.atmospheric_interface.flight_path_angle_deg, case.entry_response.peak_heating_proxy_w_m2)
        for case in cases
        if case.atmospheric_interface is not None and case.entry_response is not None
    )
    if len(paired) < 2:
        return EntryAngleSensitivity(
            state="not_derived",
            sample_count=len(paired),
            blocked_reason="Fewer than two thermally valid dispersed cases are available for a screening regression.",
        )
    mean_angle = sum(angle for angle, _heat in paired) / len(paired)
    mean_heat = sum(heat for _angle, heat in paired) / len(paired)
    denominator = sum((angle - mean_angle) ** 2 for angle, _heat in paired)
    if denominator <= 1e-12:
        return EntryAngleSensitivity(
            state="not_derived",
            sample_count=len(paired),
            blocked_reason="Retained thermally valid cases have no resolvable interface flight-path-angle variation.",
        )
    gradient = sum((angle - mean_angle) * (heat - mean_heat) for angle, heat in paired) / denominator
    return EntryAngleSensitivity(
        state="available",
        sample_count=len(paired),
        heat_flux_gradient_w_m2_per_deg=gradient,
    )


def _great_circle_distance_m(
    latitude_a_deg: float,
    longitude_a_deg: float,
    latitude_b_deg: float,
    longitude_b_deg: float,
) -> float:
    latitude_a = math.radians(latitude_a_deg)
    latitude_b = math.radians(latitude_b_deg)
    delta_latitude = latitude_b - latitude_a
    delta_longitude = math.radians((longitude_b_deg - longitude_a_deg + 180.0) % 360.0 - 180.0)
    haversine = (
        math.sin(delta_latitude / 2.0) ** 2
        + math.cos(latitude_a) * math.cos(latitude_b) * math.sin(delta_longitude / 2.0) ** 2
    )
    return 6_378_137.0 * 2.0 * math.asin(min(1.0, math.sqrt(haversine)))


def _initial_bearing_rad(
    latitude_a_deg: float,
    longitude_a_deg: float,
    latitude_b_deg: float,
    longitude_b_deg: float,
) -> float:
    latitude_a = math.radians(latitude_a_deg)
    latitude_b = math.radians(latitude_b_deg)
    delta_longitude = math.radians((longitude_b_deg - longitude_a_deg + 180.0) % 360.0 - 180.0)
    return math.atan2(
        math.sin(delta_longitude) * math.cos(latitude_b),
        math.cos(latitude_a) * math.sin(latitude_b)
        - math.sin(latitude_a) * math.cos(latitude_b) * math.cos(delta_longitude),
    )


def _target_relative_east_north_m(
    target_latitude_deg: float,
    target_longitude_deg: float,
    latitude_deg: float,
    longitude_deg: float,
) -> tuple[float, float]:
    distance = _great_circle_distance_m(
        target_latitude_deg,
        target_longitude_deg,
        latitude_deg,
        longitude_deg,
    )
    bearing = _initial_bearing_rad(
        target_latitude_deg,
        target_longitude_deg,
        latitude_deg,
        longitude_deg,
    )
    return distance * math.sin(bearing), distance * math.cos(bearing)


def _destination_from_offset_m(
    latitude_deg: float,
    longitude_deg: float,
    east_m: float,
    north_m: float,
) -> tuple[float, float]:
    distance = math.hypot(east_m, north_m)
    if distance <= 1e-12:
        return latitude_deg, longitude_deg
    bearing = math.atan2(east_m, north_m)
    angular_distance = distance / 6_378_137.0
    latitude = math.radians(latitude_deg)
    longitude = math.radians(longitude_deg)
    destination_latitude = math.asin(
        math.sin(latitude) * math.cos(angular_distance)
        + math.cos(latitude) * math.sin(angular_distance) * math.cos(bearing)
    )
    destination_longitude = longitude + math.atan2(
        math.sin(bearing) * math.sin(angular_distance) * math.cos(latitude),
        math.cos(angular_distance) - math.sin(latitude) * math.sin(destination_latitude),
    )
    return math.degrees(destination_latitude), (math.degrees(destination_longitude) + 180.0) % 360.0 - 180.0


def _downrange_crossrange_m(
    interface: AtmosphericInterfaceState,
    landing: LandingResult,
) -> tuple[float, float]:
    radius_m = 6_378_137.0
    distance = _great_circle_distance_m(
        interface.latitude_deg,
        interface.longitude_deg,
        landing.latitude_deg,
        landing.longitude_deg,
    )
    central_angle = distance / radius_m
    bearing = _initial_bearing_rad(
        interface.latitude_deg,
        interface.longitude_deg,
        landing.latitude_deg,
        landing.longitude_deg,
    )
    heading_delta = bearing - math.radians(interface.heading_deg)
    crossrange_angle = math.asin(
        max(-1.0, min(1.0, math.sin(central_angle) * math.sin(heading_delta)))
    )
    downrange_angle = math.atan2(
        math.sin(central_angle) * math.cos(heading_delta),
        math.cos(central_angle),
    )
    return radius_m * downrange_angle, radius_m * crossrange_angle


def _draw(
    generator: random.Random,
    cholesky: tuple[tuple[float, ...], ...],
    deviations: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    draws = tuple(generator.gauss(0.0, 1.0) for _ in deviations)
    correlated = tuple(sum(cholesky[row][column] * draws[column] for column in range(row + 1)) for row in range(4))
    values = tuple(value * deviation for value, deviation in zip(correlated, deviations, strict=True))
    return values[0], values[1], values[2], values[3]


def _cholesky(
    matrix: tuple[
        tuple[float, float, float, float],
        tuple[float, float, float, float],
        tuple[float, float, float, float],
        tuple[float, float, float, float],
    ],
) -> tuple[tuple[float, float, float, float], ...]:
    result = [[0.0] * 4 for _ in range(4)]
    for row in range(4):
        for column in range(row + 1):
            value = matrix[row][column] - sum(result[row][index] * result[column][index] for index in range(column))
            if row == column:
                if value <= 1e-12:
                    raise ValueError("T5 correlation matrix must be positive definite")
                result[row][column] = math.sqrt(value)
            else:
                result[row][column] = value / result[column][column]
    return cast(
        tuple[
            tuple[float, float, float, float],
            tuple[float, float, float, float],
            tuple[float, float, float, float],
            tuple[float, float, float, float],
        ],
        tuple(tuple(row) for row in result),
    )
