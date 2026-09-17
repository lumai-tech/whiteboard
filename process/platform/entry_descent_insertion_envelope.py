"""T4 selected-launch insertion-envelope compilation for Hosted Demonstrator Return.

This adapter deliberately joins only reviewed launch delivery, declared mission
tolerance cases and the accepted T3 recovery-interface geometry.  It invokes
the pure ideal-impulse P2 access kernel and neither reads nor accepts a
thruster/candidate finite-burn capability.  The later Q3 requirement remains
the only owner of finite-burn performance sizing.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256

from analyses.astrodynamics.oed_access import (
    apply_tangential_separation_delta_v,
    mean_anomaly_from_true_anomaly_deg,
    orbital_period_s,
    screen_impulsive_orbital_access,
)
from process.platform.entry_descent_context import ResolvedEntryDescentContext, ReviewedLaunchProduct
from process.platform.entry_descent_recovery_requirements import CompiledRecoveryRequirements
from schema.entry_descent import (
    DurationOpportunityEvidence,
    InsertionAcceptanceRule,
    InsertionAccessAtlas,
    InsertionAccessAtlasCell,
    InsertionDecisionEvidence,
    InsertionOrbitEnvelopeResult,
    LaunchDeliveryEnvelope,
    NearCircularPhaseEnvelope,
    NumericInterval,
    OrbitStateEnvelope,
    UncertaintyDistribution,
    UtcWindow,
)
from schema.oed import CoarseEntryCorridor, InsertionOrbit, OrbitalAccessMap

_WGS84_SEMI_MAJOR_AXIS_M = 6_378_137.0
_MODEL_LIMITATIONS = (
    "T4 is an ideal-impulse, two-body access envelope; finite-burn execution and propulsion sizing are deferred to T7.",
    "Launch bounds are catalogue-quoted architecture-screening inputs, not a provider mission commitment.",
    "The permitted interface corridor is conservatively projected to P2 latitude/longitude bounds; "
    "exact T3 boundary vertices remain retained.",
    "Each accepted cell has at least one sampled candidate opportunity; the declared 10-minute "
    "insertion-tolerance cadence is a search grid, not an opportunity-rate claim.",
)


@dataclass(frozen=True)
class InsertionEnvelopeCell:
    """One retained launch-delivery × mission-tolerance access screen."""

    lineage_id: str
    atlas_cell_id: str
    launch_altitude_state: str
    launch_inclination_state: str
    tolerance_case_id: str
    insertion_orbit: InsertionOrbit
    access: OrbitalAccessMap


@dataclass(frozen=True)
class CompiledInsertionEnvelope:
    """The frozen Q1 record plus every retained joint screening cell."""

    result: InsertionOrbitEnvelopeResult
    cells: tuple[InsertionEnvelopeCell, ...]
    corridor: CoarseEntryCorridor | None


@dataclass(frozen=True)
class _ScreenedInsertionAtlas:
    """One shared population for Q1 acceptance, Figure 1 and Q2 parents."""

    cells: tuple[InsertionEnvelopeCell, ...]
    atlas: InsertionAccessAtlas


def compile_insertion_envelope(
    context: ResolvedEntryDescentContext,
    requirements: CompiledRecoveryRequirements,
) -> CompiledInsertionEnvelope:
    """Compile selected delivery ∩ tolerance ∩ recovery access without Q3 inputs."""

    identity = context.context.identity
    if requirements.result.identity != identity:
        raise ValueError("recovery requirements must have the same immutable identity as the insertion analysis")
    if requirements.recovery_area.area_id != identity.recovery_package_id:
        raise ValueError("recovery requirements do not match the selected recovery package")
    acceptance_rule = _acceptance_rule(context)
    launch_delivery = _launch_delivery(context.launch_product, context)
    if launch_delivery.bound_basis == "unavailable":
        return CompiledInsertionEnvelope(
            result=InsertionOrbitEnvelopeResult(
                identity=identity,
                state="blocked",
                launch_delivery=launch_delivery,
                acceptance_rule=acceptance_rule,
                attempted_case_count=0,
                accepted_case_count=0,
                blocked_reason="Selected launch product lacks reviewed altitude or inclination delivery bounds.",
                limitations=_MODEL_LIMITATIONS,
            ),
            cells=(),
            corridor=None,
        )
    if requirements.interface_boundary_domain.status != "derived":
        return CompiledInsertionEnvelope(
            result=InsertionOrbitEnvelopeResult(
                identity=identity,
                state="blocked",
                launch_delivery=launch_delivery,
                acceptance_rule=acceptance_rule,
                attempted_case_count=0,
                accepted_case_count=0,
                blocked_reason="Selected recovery package has no derived permitted atmospheric-interface boundary.",
                limitations=_MODEL_LIMITATIONS,
            ),
            cells=(),
            corridor=None,
        )

    corridor = _coarse_corridor(requirements)
    screened = _screen_joint_atlas(context, corridor)
    cells = screened.cells
    accepted = tuple(
        cell
        for cell in cells
        if cell.access.reachable_opportunity_count > 0 and _inside_launch_delivery(cell, launch_delivery)
    )
    if not accepted:
        return CompiledInsertionEnvelope(
            result=InsertionOrbitEnvelopeResult(
                identity=identity,
                state="no_solution",
                launch_delivery=launch_delivery,
                acceptance_rule=acceptance_rule,
                decision_evidence=_decision_evidence(context, launch_delivery, cells, screened.atlas),
                attempted_case_count=len(cells),
                accepted_case_count=0,
                blocked_reason=(
                    "No retained launch-delivery and mission-tolerance case reaches the permitted interface corridor."
                ),
                limitations=_MODEL_LIMITATIONS,
            ),
            cells=cells,
            corridor=corridor,
        )
    return CompiledInsertionEnvelope(
        result=InsertionOrbitEnvelopeResult(
            identity=identity,
            state="preliminary",
            launch_delivery=launch_delivery,
            acceptance_rule=acceptance_rule,
            accepted_orbit=_accepted_orbit(accepted),
            near_circular_phase=_near_circular_phase(accepted),
            decision_evidence=_decision_evidence(context, launch_delivery, cells, screened.atlas),
            attempted_case_count=len(cells),
            accepted_case_count=len(accepted),
            limitations=_MODEL_LIMITATIONS,
        ),
        cells=cells,
        corridor=corridor,
    )


def _decision_evidence(
    context: ResolvedEntryDescentContext,
    delivery: LaunchDeliveryEnvelope,
    cells: tuple[InsertionEnvelopeCell, ...],
    atlas: InsertionAccessAtlas,
) -> InsertionDecisionEvidence:
    """Project reviewed Q1 inputs; atlas stays fail-closed until its population exists."""

    if delivery.altitude_m is None or delivery.inclination_deg is None:
        raise ValueError("Q1 decision evidence requires reviewed launch delivery bounds")
    plan = context.recovery_package.q1_access_atlas_screening
    duration_windows = tuple(float(value) for value in plan["mission_duration_windows_s"])
    source = "data/catalogue/recovery/entry_descent_packages.yaml#q1_access_atlas_screening"
    tolerances = tuple(case.insertion_orbit for case in context.recovery_inputs.insertion_tolerance.cases)
    mass = context.recovery_inputs.entry_vehicle.mass_kg
    mass_fraction = float(plan["wet_mass_fraction"])
    propellant = tuple(float(value) for value in plan["available_propellant_kg"])

    def distribution(identifier: str, quantity: str, lower: float, upper: float, unit: str) -> UncertaintyDistribution:
        return UncertaintyDistribution(
            distribution_id=identifier,
            quantity=quantity,
            interval=NumericInterval(lower=lower, upper=upper, unit=unit),
            distribution_family="bounded_range",
            correlation_basis="declared F0 screening bound",
            source_reference=source,
        )

    duration_opportunities = tuple(
        DurationOpportunityEvidence(
            duration_s=duration,
            attempted_opportunity_count=sum(
                opportunity.burn_epoch_utc <= cell.insertion_orbit.epoch_utc + timedelta(seconds=duration)
                for cell in cells
                for opportunity in cell.access.opportunities
            ),
            viable_opportunity_count=sum(
                opportunity.status == "reachable"
                and opportunity.burn_epoch_utc <= cell.insertion_orbit.epoch_utc + timedelta(seconds=duration)
                for cell in cells
                for opportunity in cell.access.opportunities
            ),
        )
        for duration in duration_windows
    )
    return InsertionDecisionEvidence(
        deployment_uncertainties=(
            distribution("altitude", "insertion altitude", delivery.altitude_m.lower, delivery.altitude_m.upper, "m"),
            distribution(
                "inclination",
                "insertion inclination",
                delivery.inclination_deg.lower,
                delivery.inclination_deg.upper,
                "deg",
            ),
            distribution(
                "eccentricity",
                "insertion eccentricity",
                min(item.eccentricity for item in tolerances),
                max(item.eccentricity for item in tolerances),
                "1",
            ),
            distribution(
                "epoch",
                "deployment epoch offset",
                -float(plan["deployment_epoch_uncertainty_s"]),
                float(plan["deployment_epoch_uncertainty_s"]),
                "s",
            ),
            distribution(
                "attitude_tumble",
                "separation tumble rate",
                *tuple(float(value) for value in plan["attitude_tumble_rate_deg_s"]),
                "deg/s",
            ),
            distribution(
                "separation_delta_v",
                "tangential separation delta-v",
                *tuple(float(value) for value in plan["separation_delta_v_m_s"]),
                "m/s",
            ),
        ),
        mass_uncertainties=(
            distribution(
                "wet_mass", "initial wet mass", mass * (1.0 - mass_fraction), mass * (1.0 + mass_fraction), "kg"
            ),
            distribution("available_propellant", "available propellant", propellant[0], propellant[1], "kg"),
        ),
        duration_opportunities=duration_opportunities,
        access_atlas=atlas,
    )


def _screen_joint_atlas(
    context: ResolvedEntryDescentContext,
    corridor: CoarseEntryCorridor,
) -> _ScreenedInsertionAtlas:
    """Build the single RAAN/epoch population consumed by Q1 and Q2.

    The previous implementation derived the headline envelope from fixed
    scenario RAAN cases while Figure 1 independently screened a wider atlas.
    That allowed the atlas to retain access while the same run reported no Q1
    solution.  The declared nominal state and four bounding corners now own
    both products.
    """

    product = context.launch_product
    access = context.recovery_inputs.orbital_access
    plan = context.recovery_package.q1_access_atlas_screening
    if any(
        value is None
        for value in (
            product.minimum_altitude_km,
            product.maximum_altitude_km,
            product.minimum_inclination_deg,
            product.maximum_inclination_deg,
        )
    ):
        return _ScreenedInsertionAtlas(
            cells=(),
            atlas=InsertionAccessAtlas(
                state="not_derived",
                blocked_reason="Selected launch delivery bounds are unavailable.",
            ),
        )
    assert product.minimum_altitude_km is not None and product.maximum_altitude_km is not None
    assert product.minimum_inclination_deg is not None and product.maximum_inclination_deg is not None

    nominal_altitude_km = (
        product.nominal_altitude_km
        if product.nominal_altitude_km is not None
        else (product.minimum_altitude_km + product.maximum_altitude_km) / 2.0
    )
    nominal_inclination_deg = (
        product.nominal_inclination_deg
        if product.nominal_inclination_deg is not None
        else (product.minimum_inclination_deg + product.maximum_inclination_deg) / 2.0
    )

    tolerance_orbits = tuple(case.insertion_orbit for case in context.recovery_inputs.insertion_tolerance.cases)
    eccentricity_min = min(orbit.eccentricity for orbit in tolerance_orbits)
    eccentricity_max = max(orbit.eccentricity for orbit in tolerance_orbits)
    epoch_uncertainty_s = float(plan["deployment_epoch_uncertainty_s"])
    separation_min, separation_max = (float(value) for value in plan["separation_delta_v_m_s"])
    corners = (
        (
            "nominal",
            "nominal",
            nominal_altitude_km,
            "nominal",
            nominal_inclination_deg,
            access.insertion_orbit.eccentricity,
            0.0,
            0.0,
        ),
        (
            "corner-01",
            "minimum",
            product.minimum_altitude_km,
            "minimum",
            product.minimum_inclination_deg,
            eccentricity_min,
            -epoch_uncertainty_s,
            separation_min,
        ),
        (
            "corner-02",
            "minimum",
            product.minimum_altitude_km,
            "maximum",
            product.maximum_inclination_deg,
            eccentricity_max,
            epoch_uncertainty_s,
            separation_max,
        ),
        (
            "corner-03",
            "maximum",
            product.maximum_altitude_km,
            "minimum",
            product.minimum_inclination_deg,
            eccentricity_max,
            -epoch_uncertainty_s,
            separation_max,
        ),
        (
            "corner-04",
            "maximum",
            product.maximum_altitude_km,
            "maximum",
            product.maximum_inclination_deg,
            eccentricity_min,
            epoch_uncertainty_s,
            separation_min,
        ),
    )
    durations = tuple(float(value) for value in plan["mission_duration_windows_s"])
    screened_cells: list[InsertionEnvelopeCell] = []
    atlas_cells: list[InsertionAccessAtlasCell] = []
    selected_raan = float(access.insertion_orbit.raan_deg)
    raan_values = (
        selected_raan,
        *sorted(
            {
                float(value) % 360.0
                for value in plan["raan_grid_deg"]
                if not math.isclose(float(value) % 360.0, selected_raan % 360.0, abs_tol=1e-9)
            }
        ),
    )
    for raan in raan_values:
        for offset in (float(value) for value in plan["deployment_epoch_offsets_s"]):
            atlas_cell_id = f"raan-{int(raan):03d}-epoch-{int(offset):05d}"
            maps: list[tuple[InsertionOrbit, InsertionEnvelopeCell]] = []
            for (
                corner_id,
                altitude_label,
                altitude_km,
                inclination_label,
                inclination_deg,
                eccentricity,
                epoch_perturbation_s,
                separation_delta_v,
            ) in corners:
                insertion_orbit = access.insertion_orbit.model_copy(
                    update={
                        "epoch_utc": access.insertion_orbit.epoch_utc
                        + timedelta(seconds=offset + epoch_perturbation_s),
                        "semi_major_axis_m": _WGS84_SEMI_MAJOR_AXIS_M + altitude_km * 1_000.0,
                        "eccentricity": eccentricity,
                        "inclination_deg": inclination_deg,
                        "raan_deg": raan,
                    }
                )
                perturbed_orbit = apply_tangential_separation_delta_v(
                    insertion_orbit,
                    separation_delta_v,
                )
                access_map = screen_impulsive_orbital_access(
                    access.model_copy(
                        update={
                            "insertion_orbit": perturbed_orbit,
                            "corridor": corridor,
                            "retrograde_delta_v_m_s": None,
                            "target_perigee_altitude_m": float(plan["target_perigee_altitude_m"]),
                            "maximum_committed_perigee_altitude_m": float(plan["maximum_committed_perigee_altitude_m"]),
                            "candidate_spacing_s": (context.recovery_inputs.insertion_tolerance.candidate_spacing_s),
                        }
                    )
                )
                cell = InsertionEnvelopeCell(
                    lineage_id=(
                        f"q1:{product.product_id}:{atlas_cell_id}:"
                        f"{altitude_label}-altitude:{inclination_label}-inclination:{corner_id}"
                    ),
                    atlas_cell_id=atlas_cell_id,
                    launch_altitude_state=altitude_label,
                    launch_inclination_state=inclination_label,
                    tolerance_case_id=corner_id,
                    # The accepted envelope records the launch-delivered state.
                    # Its access map separately applies the declared separation
                    # delta-v perturbation.
                    insertion_orbit=insertion_orbit,
                    access=access_map,
                )
                screened_cells.append(cell)
                maps.append((perturbed_orbit, cell))

            retained = [(orbit, cell) for orbit, cell in maps if cell.access.reachable_opportunity_count >= 1]
            retained_delta_v_m_s = tuple(
                opportunity.applied_retrograde_delta_v_m_s
                for _, cell in retained
                for opportunity in cell.access.opportunities
                if opportunity.status == "reachable" and opportunity.applied_retrograde_delta_v_m_s is not None
            )
            counts: dict[str, int] = {}
            for _, cell in maps:
                item = cell.access
                key = (
                    "accepted"
                    if item.reachable_opportunity_count >= 1
                    else next(
                        (
                            str(op.rejection_reason or op.status)
                            for op in item.opportunities
                            if op.status != "reachable"
                        ),
                        "no_orbital_access",
                    )
                )
                counts[key] = counts.get(key, 0) + 1
            window_start = access.insertion_orbit.epoch_utc + timedelta(seconds=offset)
            atlas_cells.append(
                InsertionAccessAtlasCell(
                    cell_id=atlas_cell_id,
                    raan_deg=raan,
                    deployment_window=UtcWindow(start_utc=window_start, end_utc=window_start),
                    accepted_phase_arcs_deg=(
                        _circular_intervals(
                            tuple(
                                (
                                    orbit.argument_of_perigee_deg
                                    + mean_anomaly_from_true_anomaly_deg(
                                        true_anomaly_deg=orbit.true_anomaly_deg,
                                        eccentricity=orbit.eccentricity,
                                    )
                                    + 360
                                    * (op.burn_epoch_utc - orbit.epoch_utc).total_seconds()
                                    / orbital_period_s(orbit.semi_major_axis_m)
                                )
                                % 360
                                for orbit, cell in retained
                                for op in cell.access.opportunities
                                if op.status == "reachable"
                            )
                        )
                        if retained
                        else ()
                    ),
                    required_ideal_delta_v_m_s=(
                        NumericInterval(
                            lower=min(retained_delta_v_m_s),
                            upper=max(retained_delta_v_m_s),
                            unit="m/s",
                        )
                        if retained_delta_v_m_s
                        else None
                    ),
                    attempted_sample_count=len(maps),
                    retained_sample_count=len(retained),
                    retained_fraction_confidence_interval=NumericInterval(
                        lower=len(retained) / len(maps),
                        upper=len(retained) / len(maps),
                        unit="1",
                    ),
                    confidence_method=str(plan["retained_fraction_method"]),
                    minimum_viable_opportunity_count=1,
                    duration_opportunities=tuple(
                        DurationOpportunityEvidence(
                            duration_s=duration,
                            attempted_opportunity_count=sum(len(cell.access.opportunities) for _, cell in maps),
                            viable_opportunity_count=sum(
                                sum(
                                    op.status == "reachable"
                                    and op.burn_epoch_utc <= window_start + timedelta(seconds=duration)
                                    for op in cell.access.opportunities
                                )
                                for _, cell in maps
                            ),
                        )
                        for duration in durations
                    ),
                    terminal_counts=counts,
                    governing_rejection_reason=None if retained else max(counts, key=counts.get),
                )
            )
    digest = sha256(
        json.dumps(
            [cell.model_dump(mode="json") for cell in atlas_cells],
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return _ScreenedInsertionAtlas(
        cells=tuple(screened_cells),
        atlas=InsertionAccessAtlas(
            state="available",
            coordinate_treatment="eccentricity_vector_and_mean_argument_of_latitude",
            singularity_threshold_e=0.01,
            cells=tuple(atlas_cells),
            payload_sha256=digest,
        ),
    )


def _launch_delivery(product: ReviewedLaunchProduct, context: ResolvedEntryDescentContext) -> LaunchDeliveryEnvelope:
    nominal_epoch = context.recovery_inputs.orbital_access.insertion_orbit.epoch_utc
    duration_s = context.recovery_inputs.orbital_access.mission_duration_s
    source = f"{product.source_path}#{product.product_id}"
    required = (
        product.minimum_altitude_km,
        product.maximum_altitude_km,
        product.minimum_inclination_deg,
        product.maximum_inclination_deg,
    )
    if any(value is None for value in required):
        return LaunchDeliveryEnvelope(
            quoted_nominal_altitude_m=_kilometres_to_metres(product.nominal_altitude_km),
            quoted_nominal_inclination_deg=product.nominal_inclination_deg,
            bound_basis="unavailable",
            source=source,
        )
    assert product.minimum_altitude_km is not None
    assert product.maximum_altitude_km is not None
    assert product.minimum_inclination_deg is not None
    assert product.maximum_inclination_deg is not None
    return LaunchDeliveryEnvelope(
        quoted_nominal_altitude_m=_kilometres_to_metres(product.nominal_altitude_km),
        quoted_nominal_inclination_deg=product.nominal_inclination_deg,
        altitude_m=NumericInterval(
            lower=product.minimum_altitude_km * 1_000.0,
            upper=product.maximum_altitude_km * 1_000.0,
            unit="m above WGS-84 semi-major axis",
        ),
        inclination_deg=NumericInterval(
            lower=product.minimum_inclination_deg,
            upper=product.maximum_inclination_deg,
            unit="deg",
        ),
        deployment_windows=(UtcWindow(start_utc=nominal_epoch, end_utc=nominal_epoch + timedelta(seconds=duration_s)),),
        bound_basis="catalogue_quoted",
        source=source,
    )


def _acceptance_rule(context: ResolvedEntryDescentContext) -> InsertionAcceptanceRule:
    duration_s = context.recovery_inputs.orbital_access.mission_duration_s
    plan = context.recovery_package.q1_access_atlas_screening
    return InsertionAcceptanceRule(
        permitted_interface_corridor_record_id=(
            f"recovery_requirements:{context.context.identity.recovery_package_id}:level-5"
        ),
        target_perigee_altitude_m=float(plan["target_perigee_altitude_m"]),
        maximum_committed_perigee_altitude_m=float(plan["maximum_committed_perigee_altitude_m"]),
        minimum_viable_opportunity_count=1,
        nominal_duration_s=duration_s,
        minimum_duration_s=duration_s,
        maximum_duration_s=duration_s,
    )


def _coarse_corridor(requirements: CompiledRecoveryRequirements) -> CoarseEntryCorridor:
    vertices = requirements.interface_boundary_domain.vertices
    longitudes = tuple(vertex.longitude_deg for vertex in vertices)
    central_longitude_deg, longitude_half_width_deg = _minimum_longitude_arc(longitudes)
    return CoarseEntryCorridor(
        minimum_latitude_deg=min(vertex.latitude_deg for vertex in vertices),
        maximum_latitude_deg=max(vertex.latitude_deg for vertex in vertices),
        central_longitude_deg=central_longitude_deg,
        longitude_half_width_deg=longitude_half_width_deg,
    )


def _inside_launch_delivery(
    cell: InsertionEnvelopeCell,
    delivery: LaunchDeliveryEnvelope,
) -> bool:
    """Keep accepted injected states inside the selected product's reviewed bounds."""

    if delivery.altitude_m is None or delivery.inclination_deg is None:
        return False
    altitude_m = cell.insertion_orbit.semi_major_axis_m - _WGS84_SEMI_MAJOR_AXIS_M
    return (
        delivery.altitude_m.lower <= altitude_m <= delivery.altitude_m.upper
        and delivery.inclination_deg.lower <= cell.insertion_orbit.inclination_deg <= delivery.inclination_deg.upper
    )


def _accepted_orbit(cells: tuple[InsertionEnvelopeCell, ...]) -> OrbitStateEnvelope:
    orbits = tuple(cell.insertion_orbit for cell in cells)
    reachable_epochs = tuple(
        opportunity.burn_epoch_utc
        for cell in cells
        for opportunity in cell.access.opportunities
        if opportunity.status == "reachable"
    )
    return OrbitStateEnvelope(
        altitude_m=(
            _linear_interval(tuple(orbit.semi_major_axis_m - _WGS84_SEMI_MAJOR_AXIS_M for orbit in orbits), "m"),
        ),
        inclination_deg=(_linear_interval(tuple(orbit.inclination_deg for orbit in orbits), "deg"),),
        raan_deg=_circular_intervals(tuple(orbit.raan_deg for orbit in orbits)),
        eccentricity=(_linear_interval(tuple(orbit.eccentricity for orbit in orbits), "1"),),
        argument_of_perigee_deg=_circular_intervals(tuple(orbit.argument_of_perigee_deg for orbit in orbits)),
        mean_anomaly_deg=_circular_intervals(
            tuple(
                mean_anomaly_from_true_anomaly_deg(
                    true_anomaly_deg=orbit.true_anomaly_deg, eccentricity=orbit.eccentricity
                )
                for orbit in orbits
            )
        ),
        deployment_windows=(UtcWindow(start_utc=min(reachable_epochs), end_utc=max(reachable_epochs)),),
        joint_region_digest=_cells_digest(cells),
    )


def _near_circular_phase(cells: tuple[InsertionEnvelopeCell, ...]) -> NearCircularPhaseEnvelope:
    """Record a non-singular phase envelope for the retained near-circular cases."""
    orbits = tuple(cell.insertion_orbit for cell in cells)
    mean_anomalies = tuple(
        mean_anomaly_from_true_anomaly_deg(true_anomaly_deg=orbit.true_anomaly_deg, eccentricity=orbit.eccentricity)
        for orbit in orbits
    )
    return NearCircularPhaseEnvelope(
        singularity_threshold_e=0.01,
        representation="eccentricity_vector_and_mean_argument_of_latitude",
        eccentricity_cos_argument_of_perigee=(
            _linear_interval(
                tuple(orbit.eccentricity * math.cos(math.radians(orbit.argument_of_perigee_deg)) for orbit in orbits),
                "1",
            ),
        ),
        eccentricity_sin_argument_of_perigee=(
            _linear_interval(
                tuple(orbit.eccentricity * math.sin(math.radians(orbit.argument_of_perigee_deg)) for orbit in orbits),
                "1",
            ),
        ),
        mean_argument_of_latitude_deg=_circular_intervals(
            tuple(
                (orbit.argument_of_perigee_deg + mean_anomaly) % 360.0
                for orbit, mean_anomaly in zip(orbits, mean_anomalies, strict=True)
            )
        ),
    )


def _linear_interval(values: tuple[float, ...], unit: str) -> NumericInterval:
    return NumericInterval(lower=min(values), upper=max(values), unit=unit)


def _circular_intervals(values: tuple[float, ...]) -> tuple[NumericInterval, ...]:
    """Return the shortest 0–360° arc, splitting it only at the wrap boundary."""
    normalised = sorted({value % 360.0 for value in values})
    if len(normalised) == 1:
        return (NumericInterval(lower=normalised[0], upper=normalised[0], unit="deg"),)
    gaps = tuple((normalised[(index + 1) % len(normalised)] - value) % 360.0 for index, value in enumerate(normalised))
    gap_index = max(range(len(gaps)), key=lambda index: gaps[index])
    start = normalised[(gap_index + 1) % len(normalised)]
    end = normalised[gap_index]
    if start <= end:
        return (NumericInterval(lower=start, upper=end, unit="deg"),)
    return (
        NumericInterval(lower=0.0, upper=end, unit="deg"),
        NumericInterval(lower=start, upper=360.0, unit="deg"),
    )


def _minimum_longitude_arc(longitudes: tuple[float, ...]) -> tuple[float, float]:
    intervals = _circular_intervals(longitudes)
    if len(intervals) == 1:
        lower = intervals[0].lower
        upper = intervals[0].upper
        return ((lower + upper) / 2.0 + 180.0) % 360.0 - 180.0, (upper - lower) / 2.0
    lower = intervals[1].lower
    upper = intervals[0].upper + 360.0
    return ((lower + upper) / 2.0 + 180.0) % 360.0 - 180.0, (upper - lower) / 2.0


def _cells_digest(cells: tuple[InsertionEnvelopeCell, ...]) -> str:
    return sha256(
        json.dumps(
            [
                {
                    "lineage_id": cell.lineage_id,
                    "insertion_orbit": cell.insertion_orbit.model_dump(mode="json"),
                    "access": cell.access.model_dump(mode="json"),
                }
                for cell in cells
            ],
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _kilometres_to_metres(value: float | None) -> float | None:
    return None if value is None else value * 1_000.0
