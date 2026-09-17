"""Safety-board projections: re-entry evidence, recovery targeting, ground track.

Fail-closed posture lives here: a non-controlled-recovery path publishes a
non-localised band, never the Azores marker (ADR-0003)."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from process.platform.api._selection import (
    _has_external_platform_control,
    _resolve_orbit_access_context,
)
from process.platform.api._support import (
    _find_mission_entry,
    _load_yaml,
    _resolve_concept_from_mission,
    _selected_scenario_definition,
    _to_float,
)
from process.platform.api.models import (
    RecoveryTargetingEvidence,
    SafetyDecisionDriverRow,
    SafetyPopulationZoneRow,
    SafetyReentryEvidenceResponse,
    SafetyReentryEvidenceV2Response,
)
from process.platform.result_store import ResultStore
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.controlled_return import ControlledReturnDecisionEvidence


def _build_legacy_safety_reentry_evidence(
    *,
    store: ResultStore,
    mission: dict[str, Any],
    requested_concept: str | None,
    mission_path: Path | None = None,
    legacy_adapter_id: str,
) -> SafetyReentryEvidenceResponse:
    if legacy_adapter_id not in {"controlled_return_v1", "unscoped_reentry_v1"}:
        raise ValueError(
            f"unsupported Re-entry Safety legacy adapter: {legacy_adapter_id}"
        )
    run_metadata = store.run_metadata or {}
    selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
    selected_concept = _resolve_concept_from_mission(
        mission=mission,
        selected_architecture=selected_architecture,
        selected_concept=str(run_metadata.get("selected_concept") or ""),
        requested_concept=requested_concept,
    )
    mission_entry = _find_mission_entry(mission, selected_architecture, selected_concept) or {}
    records = {record.id: record for record in store.records}
    deorbit = records.get("mission.deorbit_disposal")
    entry_corridor = records.get("mission.entry_corridor")
    dispersion = records.get("safety.reentry_dispersion")
    expected_casualty = records.get("safety.expected_casualty_ec")
    visibility = records.get("mission.visibility_contact_windows")
    orbital_lifetime = records.get("mission.orbital_lifetime")
    recovery_targeting_record = records.get("mission.recovery_targeting")
    return_vehicle_guidance_targeting = records.get(
        "safety.return_vehicle_guidance_targeting"
    )
    recovery_targeting = _build_recovery_targeting_evidence(
        recovery_targeting_record
    )

    deorbit_values = deorbit.values if deorbit is not None else {}
    entry_corridor_values = entry_corridor.values if entry_corridor is not None else {}
    dispersion_values = dispersion.values if dispersion is not None else {}
    orbital_lifetime_values = (
        orbital_lifetime.values if orbital_lifetime is not None else {}
    )
    orbit_context = _resolve_orbit_access_context(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=run_metadata,
    )
    decay_plot_context = _build_decay_plot_context(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=run_metadata,
    )

    terminal_disposition_kind = _scenario_terminal_disposition_kind(
        records,
        mission_path=mission_path,
        run_metadata=run_metadata,
    )
    controlled_recovery = terminal_disposition_kind == "controlled_recovery"
    dynamic_groundtrack = _build_selected_groundtrack(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=run_metadata,
        deorbit_values=deorbit_values,
        entry_corridor_values=entry_corridor_values,
        targeting_values=(
            recovery_targeting_record.values
            if recovery_targeting_record is not None
            else None
        ),
        terminal_disposition_kind=terminal_disposition_kind,
    )
    eip_lat = (
        _to_float((dynamic_groundtrack or {}).get("eip_lat_deg"))
        if dynamic_groundtrack is not None
        else None
    )
    eip_lon = (
        _to_float((dynamic_groundtrack or {}).get("eip_lon_deg"))
        if dynamic_groundtrack is not None
        else None
    )
    recovery_lat = (
        _to_float((dynamic_groundtrack or {}).get("recovery_lat_deg"))
        if dynamic_groundtrack is not None
        else None
    )
    recovery_lon = (
        _to_float((dynamic_groundtrack or {}).get("recovery_lon_deg"))
        if dynamic_groundtrack is not None
        else None
    )
    recovery_distance_km = _great_circle_distance_km(
        eip_lat_deg=eip_lat,
        eip_lon_deg=eip_lon,
        recovery_lat_deg=recovery_lat,
        recovery_lon_deg=recovery_lon,
    )

    north_offsets = _float_sequence(dispersion_values.get("north_offsets_m"))
    east_offsets = _float_sequence(dispersion_values.get("east_offsets_m"))
    if not north_offsets:
        north_offsets = _float_sequence(dispersion_values.get("lat_offsets_m"))
    if not east_offsets:
        east_offsets = _float_sequence(dispersion_values.get("lon_offsets_m"))
    alongtrack_offsets = _float_sequence(dispersion_values.get("alongtrack_offsets_m"))
    crosstrack_offsets = _float_sequence(dispersion_values.get("crosstrack_offsets_m"))

    sigma_north_m = _to_float(dispersion_values.get("sigma_north_m")) or _sample_std(north_offsets)
    sigma_east_m = _to_float(dispersion_values.get("sigma_east_m")) or _sample_std(east_offsets)
    sigma_alongtrack_m = (
        _to_float(dispersion_values.get("sigma_alongtrack_m")) or _sample_std(alongtrack_offsets)
    )
    sigma_crosstrack_m = (
        _to_float(dispersion_values.get("sigma_crosstrack_m")) or _sample_std(crosstrack_offsets)
    )
    sigma_lat_m = sigma_north_m
    sigma_lon_m = sigma_east_m

    ellipse_major_sigma_m = _to_float(dispersion_values.get("ellipse_major_sigma_m"))
    ellipse_minor_sigma_m = _to_float(dispersion_values.get("ellipse_minor_sigma_m"))
    ellipse_azimuth_deg = _to_float(dispersion_values.get("ellipse_azimuth_deg"))
    ellipse_major_sigma_source = str(
        dispersion_values.get("ellipse_major_sigma_source") or ""
    ) or None
    ellipse_minor_sigma_source = str(
        dispersion_values.get("ellipse_minor_sigma_source") or ""
    ) or None
    ellipse_major_assumption_fraction = _to_float(
        dispersion_values.get("ellipse_major_assumption_fraction")
    )
    ellipse_minor_assumption_fraction = _to_float(
        dispersion_values.get("ellipse_minor_assumption_fraction")
    )
    if ellipse_major_sigma_m is None or ellipse_minor_sigma_m is None:
        if sigma_north_m is not None and sigma_east_m is not None:
            ellipse_major_sigma_m = max(sigma_north_m, sigma_east_m)
            ellipse_minor_sigma_m = min(sigma_north_m, sigma_east_m)

    # Represent a 2σ ellipse around EIP. Semi-axes are 2σ; axis length is 4σ.
    ellipse_major_axis_m = (4.0 * ellipse_major_sigma_m) if ellipse_major_sigma_m is not None else None
    ellipse_minor_axis_m = (4.0 * ellipse_minor_sigma_m) if ellipse_minor_sigma_m is not None else None
    ellipse_area_km2 = (
        (math.pi * (2.0 * ellipse_major_sigma_m) * (2.0 * ellipse_minor_sigma_m)) / 1_000_000.0
        if ellipse_major_sigma_m is not None and ellipse_minor_sigma_m is not None
        else None
    )
    sample_count = (
        int(_to_float(dispersion_values.get("sample_count")))
        if _to_float(dispersion_values.get("sample_count")) is not None
        else len(north_offsets) if north_offsets else None
    )
    feasible_count = (
        int(_to_float(dispersion_values.get("feasible_count")))
        if _to_float(dispersion_values.get("feasible_count")) is not None
        else sample_count
    )
    entry_interface_altitude_km = (
        _to_float(entry_corridor_values.get("entry_interface_altitude_km")) or 120.0
    )
    eip_sigma_level = (
        _to_float(dispersion_values.get("sigma_level"))
        or _to_float(dispersion_values.get("sigma"))
        or (2.0 if ellipse_major_sigma_m is not None and ellipse_minor_sigma_m is not None else None)
    )
    nominal_fpa_deg = _to_float(entry_corridor_values.get("nominal_fpa_deg"))
    nominal_velocity_ms = _to_float(entry_corridor_values.get("nominal_velocity_ms"))
    ballistic_coefficient_kg_m2 = _to_float(
        orbital_lifetime_values.get("ballistic_coefficient_kg_m2")
    )
    entry_mass_kg = (
        _to_float(entry_corridor_values.get("entry_mass_kg"))
        or _to_float(deorbit_values.get("entry_mass_kg"))
        or _to_float(decay_plot_context.get("payload_mass_kg"))
    )
    drag_coefficient_cd = (
        _to_float(entry_corridor_values.get("cd"))
        or _to_float(deorbit_values.get("entry_cd"))
        or _to_float(decay_plot_context.get("cd"))
    )
    reference_diameter_m = (
        _to_float(entry_corridor_values.get("reference_diameter_m"))
        or _to_float(deorbit_values.get("entry_diameter_m"))
        or _to_float(decay_plot_context.get("diameter_m"))
    )
    eip_source_result_ids = [
        result_id
        for result_id in [
            deorbit.id if deorbit else None,
            entry_corridor.id if entry_corridor else None,
            dispersion.id if dispersion else None,
            recovery_targeting_record.id if recovery_targeting_record else None,
            orbital_lifetime.id if orbital_lifetime else None,
        ]
        if isinstance(result_id, str)
    ]
    if controlled_recovery:
        eip_definition = (
            f"Entry Interface Point is the Earth-relative state at {entry_interface_altitude_km:.0f} km altitude used to seed ground-track and landing dispersion propagation."
        )
    else:
        eip_definition = (
            "Terminal disposition is non-localised: no Entry Interface Point coordinate "
            "or recovery aim point is published. The inclination-bounded band is "
            "screening evidence, not a landing or casualty-localisation result."
        )
    if controlled_recovery and eip_sigma_level is not None:
        confidence_basis = (
            f"Landing confidence basis uses a {eip_sigma_level:.1f} sigma ellipse derived from safety.reentry_dispersion around the controlled recovery aim point."
        )
    elif not controlled_recovery:
        confidence_basis = (
            "Non-localised screening evidence: dispersion parameters are not "
            "localised to an Entry Interface Point or recovery aim point."
        )
    else:
        confidence_basis = (
            "Landing confidence basis is range/nominal only; sigma-based dispersion envelope is not available for this case."
        )

    expected_casualty_ec = (
        _to_float(expected_casualty.values.get("expected_casualty_ec"))
        if expected_casualty is not None
        else None
    )
    expected_casualty_entry_downrange_km = (
        _to_float(expected_casualty.values.get("entry_downrange_km"))
        if expected_casualty is not None
        else None
    )
    expected_casualty_threshold = 1.0e-4
    expected_casualty_margin = (
        expected_casualty_threshold - expected_casualty_ec
        if expected_casualty_ec is not None
        else None
    )

    population_rows, selected_population_row = _load_population_rows(
        eip_lat_deg=recovery_lat,
        eip_lon_deg=recovery_lon,
        ellipse_area_km2=ellipse_area_km2,
    )

    selected_launch_vehicle = str(
        (dynamic_groundtrack or {}).get("selected_launch_vehicle")
        or orbit_context.get("selected_launch_vehicle")
        or ""
    ) or None
    selected_host_platform_key = (
        str(
            deorbit_values.get("selected_host_platform_key")
            or orbit_context.get("selected_host_platform_key")
            or ""
        )
        or None
        if _has_external_platform_control(run_metadata)
        else None
    )
    ground_track_azimuth_deg = _to_float(dispersion_values.get("ground_track_azimuth_deg"))
    assumed_crosstrack_sigma_m = _to_float(dispersion_values.get("assumed_crosstrack_sigma_m"))
    trajectory_propagation_model = str(
        dispersion_values.get("trajectory_propagation_model") or ""
    ) or None
    crosstrack_source = str(dispersion_values.get("crosstrack_source") or "") or None
    dispersion_tail_handling_policy = str(
        dispersion_values.get("tail_handling_policy") or ""
    ) or None
    dispersion_attempted_sample_count = (
        int(_to_float(dispersion_values.get("attempted_sample_count")))
        if _to_float(dispersion_values.get("attempted_sample_count")) is not None
        else None
    )
    dispersion_excluded_sample_count = (
        int(_to_float(dispersion_values.get("excluded_sample_count")))
        if _to_float(dispersion_values.get("excluded_sample_count")) is not None
        else None
    )

    if controlled_recovery:
        notes = [
            "Landing-footprint coupling derived from mission recovery targeting + safety re-entry dispersion records.",
            "Ellipse metrics represent the configured sigma-level touchdown dispersion around the recovery aim point.",
        ]
    else:
        notes = [
            "Non-localised terminal-disposition screening: no recovery target or "
            "location-weighted casualty claim is published.",
            "Dispersion metrics remain engineering inputs and do not establish a "
            "localised landing footprint for this disposition.",
        ]
    if trajectory_propagation_model is not None:
        notes.append(f"Dispersion propagation model: {trajectory_propagation_model}.")
    if crosstrack_source is not None:
        notes.append(f"Cross-track basis: {crosstrack_source}.")
    if ellipse_major_sigma_source is not None or ellipse_minor_sigma_source is not None:
        notes.append(
            "Ellipse axis basis: "
            f"major={ellipse_major_sigma_source or 'unknown'}, "
            f"minor={ellipse_minor_sigma_source or 'unknown'}."
        )
    if dispersion_tail_handling_policy is not None:
        notes.append(f"Dispersion tail handling: {dispersion_tail_handling_policy}.")
    if selected_population_row is None:
        notes.append(
            "No population zone basis could be matched; regulator pack must provide explicit population coupling source."
        )
    elif not selected_population_row.matched:
        notes.append(
            "Nearest population zone used as a proxy because EIP lies outside defined zone radii."
        )
    if expected_casualty is None:
        notes.append(
            "Expected casualty record unavailable; Ec threshold posture remains open."
        )

    return SafetyReentryEvidenceResponse(
        legacy_adapter_id=legacy_adapter_id,
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        selected_launch_vehicle=selected_launch_vehicle,
        selected_host_platform_key=selected_host_platform_key,
        mission_handoff_result_id=(visibility.id if visibility else None),
        dispersion_result_id=(dispersion.id if dispersion else None),
        eip_source_result_ids=eip_source_result_ids,
        eip_definition=eip_definition,
        eip_confidence_basis=confidence_basis,
        eip_sigma_level=eip_sigma_level,
        entry_interface_altitude_km=entry_interface_altitude_km,
        eip_lat_deg=eip_lat,
        eip_lon_deg=eip_lon,
        nominal_fpa_deg=nominal_fpa_deg,
        nominal_velocity_ms=nominal_velocity_ms,
        ballistic_coefficient_kg_m2=ballistic_coefficient_kg_m2,
        entry_mass_kg=entry_mass_kg,
        drag_coefficient_cd=drag_coefficient_cd,
        reference_diameter_m=reference_diameter_m,
        recovery_lat_deg=recovery_lat,
        recovery_lon_deg=recovery_lon,
        entry_downrange_km=(
            _to_float((dynamic_groundtrack or {}).get("entry_downrange_km"))
            if dynamic_groundtrack is not None
            else None
        ),
        recovery_distance_km=recovery_distance_km,
        sigma_alongtrack_m=sigma_alongtrack_m,
        sigma_crosstrack_m=sigma_crosstrack_m,
        sigma_north_m=sigma_north_m,
        sigma_east_m=sigma_east_m,
        sigma_lat_m=sigma_lat_m,
        sigma_lon_m=sigma_lon_m,
        ellipse_major_sigma_m=ellipse_major_sigma_m,
        ellipse_minor_sigma_m=ellipse_minor_sigma_m,
        ellipse_azimuth_deg=ellipse_azimuth_deg,
        ellipse_major_sigma_source=ellipse_major_sigma_source,
        ellipse_minor_sigma_source=ellipse_minor_sigma_source,
        ellipse_major_assumption_fraction=ellipse_major_assumption_fraction,
        ellipse_minor_assumption_fraction=ellipse_minor_assumption_fraction,
        ellipse_major_axis_m=ellipse_major_axis_m,
        ellipse_minor_axis_m=ellipse_minor_axis_m,
        ellipse_area_km2=ellipse_area_km2,
        ground_track_azimuth_deg=ground_track_azimuth_deg,
        assumed_crosstrack_sigma_m=assumed_crosstrack_sigma_m,
        trajectory_propagation_model=trajectory_propagation_model,
        crosstrack_source=crosstrack_source,
        dispersion_tail_handling_policy=dispersion_tail_handling_policy,
        dispersion_attempted_sample_count=dispersion_attempted_sample_count,
        dispersion_excluded_sample_count=dispersion_excluded_sample_count,
        sample_count=sample_count,
        feasible_count=feasible_count,
        expected_casualty_ec=expected_casualty_ec,
        expected_casualty_threshold=expected_casualty_threshold,
        expected_casualty_margin=expected_casualty_margin,
        expected_casualty_entry_downrange_km=expected_casualty_entry_downrange_km,
        population_zone=(selected_population_row.name if selected_population_row else None),
        population_density_per_km2=(
            selected_population_row.population_density_per_km2
            if selected_population_row
            else None
        ),
        estimated_population_in_ellipse=(
            selected_population_row.estimated_population_in_ellipse
            if selected_population_row
            else None
        ),
        population_zones=population_rows,
        recovery_targeting=recovery_targeting,
        return_vehicle_guidance_targeting=return_vehicle_guidance_targeting,
        notes=notes,
    )


def _build_native_safety_reentry_evidence(
    *,
    store: ResultStore,
    controlled_return: ControlledReturnDecisionEvidence,
    selected_concept: str,
) -> SafetyReentryEvidenceV2Response:
    """Project Re-entry Safety from the same active P2–P6 evidence group."""

    references = {
        reference.logical_output_id: reference.record_ids[0]
        for reference in controlled_return.evidence
    }
    burn = store.require(references["mission.burn_execution"])
    entry_interface = store.require(references["mission.entry_interface"])
    entry = store.require(references["mission.entry_descent"])
    descent = store.require(references["safety.landing_containment"])
    dispersion = store.require(references["mission.coupled_dispersion"])
    recovery = controlled_return.recovery
    populations = controlled_return.populations
    geometry_blocked = recovery.geometry_status == "open"
    containment_blocked = recovery.containment_status.startswith("blocked_")
    decision_drivers = [
        SafetyDecisionDriverRow(
            key="trajectory_population",
            label="Entry/descent trajectory population",
            status=entry.status,
            value=f"{populations.entry_descent_lineage_count} retained parent lineages",
            detail="The same body-owned lineage population is used by entry, descent and Safety.",
            evidence=f"{entry_interface.id} + {entry.id} + {descent.id}",
            action_to_close="Replace screening entry inputs with provider state and covariance evidence.",
        ),
        SafetyDecisionDriverRow(
            key="coupled_dispersion_population",
            label="Coupled dispersion population",
            status=dispersion.status,
            value=f"{populations.coupled_sample_count} correlated samples",
            detail=(
                f"Samples are drawn from {populations.coupled_parent_lineage_count} parent lineages; "
                "the denominators are intentionally distinct."
            ),
            evidence=dispersion.id,
            action_to_close="Replace declared screening distributions with calibrated uncertainty inputs.",
        ),
        SafetyDecisionDriverRow(
            key="recovery_geometry",
            label="Recovery geometry authority",
            status=AnalysisStatus.blocked if geometry_blocked else descent.status,
            value=f"{recovery.area_id} | {recovery.geometry_status}",
            detail=(
                "No landing ellipse or population coupling is authorised while geometry is OPEN."
                if geometry_blocked
                else "Descent classification uses this exact recovery package."
            ),
            evidence=descent.id,
            action_to_close=(
                "Supply an approved, source-controlled recovery polygon and target."
                if geometry_blocked
                else "Maintain recovery-package authority through the safety review."
            ),
        ),
        SafetyDecisionDriverRow(
            key="landing_containment",
            label="Landing containment",
            status=AnalysisStatus.blocked if containment_blocked else dispersion.status,
            value=recovery.containment_status,
            detail=f"Containment interval basis: {100.0 * recovery.confidence_level:.0f}% confidence.",
            evidence=dispersion.id,
            action_to_close=(
                "Close authorised recovery geometry before publishing containment."
                if containment_blocked
                else "Maintain the shared containment evidence through review."
            ),
        ),
        SafetyDecisionDriverRow(
            key="expected_casualty",
            label="Expected casualty posture",
            status=AnalysisStatus.blocked,
            value="Not derived from active localised evidence",
            detail=(
                "The descriptor-inactive singleton casualty result is not reused; an authorised "
                "footprint and population source are required."
            ),
            evidence="not_available.native_controlled_return",
            action_to_close="Provide authorised footprint and population evidence, then execute Ec analysis.",
        ),
        SafetyDecisionDriverRow(
            key="evidence_group_identity",
            label="Evidence-group identity",
            status=AnalysisStatus.valid,
            value=controlled_return.group_digest[:16],
            detail=f"Active workspace run {controlled_return.run_context.run_id}.",
            evidence="scenario.native_output_contract",
            action_to_close="Maintain exact run, body and dependency identity.",
        ),
    ]
    blockers = [
        row for row in decision_drivers if row.status in {AnalysisStatus.blocked, AnalysisStatus.failed}
    ]
    unresolved = [
        row
        for row in decision_drivers
        if row.status
        in {
            AnalysisStatus.warning,
            AnalysisStatus.blocked,
            AnalysisStatus.failed,
            AnalysisStatus.not_run,
            AnalysisStatus.unsupported,
        }
    ]
    verdict = "HOLD" if blockers else "OPEN" if unresolved else "CLOSED"
    critical_blocker = blockers[0].label if blockers else unresolved[0].label if unresolved else None
    entry_altitude_km = _native_entry_interface_altitude_km(burn.values)
    opportunity_count = _int_or_none(dispersion.values.get("opportunity_count"))
    return SafetyReentryEvidenceV2Response(
        evidence_authority="native",
        verdict=verdict,
        confidence="low" if unresolved else "high",
        critical_blocker=critical_blocker,
        decision_drivers=decision_drivers,
        controlled_return=controlled_return,
        selected_scenario={
            "slug": controlled_return.run_context.scenario_key,
            "configuration": controlled_return.run_context.scenario_configuration,
        },
        selected_concept=selected_concept,
        selected_launch_vehicle=_string_or_none(store.run_metadata.get("selected_launch_vehicle")),
        selected_host_platform_key=_string_or_none(
            store.run_metadata.get("selected_host_platform_key")
        ),
        mission_handoff_result_id=entry_interface.id,
        dispersion_result_id=dispersion.id,
        eip_source_result_ids=[
            record_id
            for reference in controlled_return.evidence
            for record_id in reference.record_ids
        ],
        eip_definition=(
            f"Body-scoped entry-interface population at {entry_altitude_km:.0f} km altitude; "
            f"{populations.entry_descent_lineage_count} accepted states retain exact lineage "
            "through entry and descent."
            if entry_altitude_km is not None
            else "Body-scoped entry-interface population with exact entry/descent lineage."
        ),
        eip_confidence_basis=(
            f"P6 correlated architecture screening uses {populations.coupled_sample_count} samples "
            f"at {100.0 * recovery.confidence_level:.0f}% interval confidence; "
            f"containment is {recovery.containment_status}."
        ),
        entry_interface_altitude_km=entry_altitude_km,
        sample_count=populations.coupled_sample_count,
        feasible_count=opportunity_count,
        expected_casualty_ec=None,
        expected_casualty_margin=None,
        population_zones=[],
        recovery_targeting=None,
        return_vehicle_guidance_targeting=None,
        notes=[
            *controlled_return.limitations,
            "No landing ellipse, population coupling or Ec result is published without authorised geometry.",
        ],
    )


def _native_entry_interface_altitude_km(values: dict[str, Any]) -> float | None:
    screening_input = values.get("screening_input")
    if not isinstance(screening_input, dict):
        return None
    entry_interface = screening_input.get("entry_interface")
    if not isinstance(entry_interface, dict):
        return None
    altitude_m = _to_float(entry_interface.get("altitude_m"))
    return altitude_m / 1000.0 if altitude_m is not None else None


def _int_or_none(value: object) -> int | None:
    number = _to_float(value)
    return int(number) if number is not None else None


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _load_population_rows(
    *,
    eip_lat_deg: float | None,
    eip_lon_deg: float | None,
    ellipse_area_km2: float | None,
) -> tuple[list[SafetyPopulationZoneRow], SafetyPopulationZoneRow | None]:
    if eip_lat_deg is None or eip_lon_deg is None or ellipse_area_km2 is None:
        return [], None
    path = Path("data/environments/population.yaml")
    if not path.exists():
        return [], None
    payload = _load_yaml(path)
    if not isinstance(payload, dict):
        return [], None
    zones = payload.get("zones")
    if not isinstance(zones, list):
        return [], None

    rows: list[SafetyPopulationZoneRow] = []
    for item in zones:
        if not isinstance(item, dict):
            continue
        density = _to_float(item.get("population_density_per_km2"))
        radius_km = _to_float(item.get("radius_km"))
        distance = _great_circle_distance_km(
            eip_lat_deg=eip_lat_deg,
            eip_lon_deg=eip_lon_deg,
            recovery_lat_deg=_to_float(item.get("centre_lat_deg")),
            recovery_lon_deg=_to_float(item.get("centre_lon_deg")),
        )
        matched = (
            distance is not None
            and radius_km is not None
            and distance <= radius_km
        )
        rows.append(
            SafetyPopulationZoneRow(
                zone_id=str(item.get("id") or "zone"),
                name=str(item.get("name") or "Unnamed zone"),
                radius_km=radius_km,
                distance_to_eip_km=distance,
                population_density_per_km2=density,
                estimated_population_in_ellipse=(
                    (density * ellipse_area_km2)
                    if density is not None and ellipse_area_km2 is not None
                    else None
                ),
                source=(
                    str(item.get("source"))
                    if isinstance(item.get("source"), str)
                    else None
                ),
                confidence=(
                    str(item.get("confidence"))
                    if isinstance(item.get("confidence"), str)
                    else None
                ),
                matched=matched,
            )
        )

    matched_rows = [row for row in rows if row.matched]
    selected_row: SafetyPopulationZoneRow | None = None
    if matched_rows:
        selected_row = min(
            matched_rows,
            key=lambda row: row.distance_to_eip_km or float("inf"),
        )
    elif rows:
        selected_row = min(
            rows,
            key=lambda row: row.distance_to_eip_km or float("inf"),
        )

    rows.sort(
        key=lambda row: (
            0 if row.matched else 1,
            row.distance_to_eip_km if row.distance_to_eip_km is not None else float("inf"),
            row.name,
        )
    )
    return rows, selected_row


def _float_sequence(value: Any) -> list[float]:
    if not isinstance(value, list):
        return []
    out: list[float] = []
    for item in value:
        numeric = _to_float(item)
        if numeric is None:
            continue
        out.append(numeric)
    return out


def _sample_std(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    variance = sum((item - mean) ** 2 for item in values) / (len(values) - 1)
    return math.sqrt(max(variance, 0.0))


def _build_recovery_targeting_evidence(
    record: AnalysisResultRecord | None,
) -> RecoveryTargetingEvidence | None:
    if record is None:
        return None
    fields = RecoveryTargetingEvidence.model_fields
    payload = {
        name: record.values.get(name)
        for name in fields
        if name not in {"status", "result_id", "warnings"}
    }
    payload.update(
        {
            "status": record.status.value,
            "result_id": record.id,
            "warnings": list(record.warnings or []),
        }
    )
    try:
        return RecoveryTargetingEvidence.model_validate(payload)
    except ValueError:
        return None


def _great_circle_distance_km(
    *,
    eip_lat_deg: float | None,
    eip_lon_deg: float | None,
    recovery_lat_deg: float | None,
    recovery_lon_deg: float | None,
) -> float | None:
    if (
        eip_lat_deg is None
        or eip_lon_deg is None
        or recovery_lat_deg is None
        or recovery_lon_deg is None
    ):
        return None
    lat1 = math.radians(eip_lat_deg)
    lon1 = math.radians(eip_lon_deg)
    lat2 = math.radians(recovery_lat_deg)
    lon2 = math.radians(recovery_lon_deg)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(1.0 - a, 0.0)))
    return 6371.0 * c


def _build_decay_plot_context(
    *,
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
    run_metadata: dict[str, Any],
) -> dict[str, Any]:
    orbit_context = _resolve_orbit_access_context(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=run_metadata,
    )
    selected = orbit_context["selected_platform"] or {}
    launch_alt_km = _to_float(orbit_context.get("selected_launch_nominal_altitude_km"))
    platform_alt_km = _to_float(selected.get("orbit_alt_km"))
    orbit_alt_km = platform_alt_km or launch_alt_km or orbit_context["orbit_target_km"]
    return {
        "orbit_alt_km": orbit_alt_km,
        "launch_vehicle": orbit_context.get("selected_launch_vehicle"),
        "launch_provider": orbit_context.get("selected_launch_provider"),
        "launch_nominal_inclination_deg": _to_float(
            orbit_context.get("selected_launch_nominal_inclination_deg")
        ),
        "launch_nominal_altitude_km": launch_alt_km,
        "payload_mass_kg": orbit_context["required_mass_kg"],
        "diameter_m": _to_float(mission_entry.get("diameter_m")),
        "cd": _to_float(mission_entry.get("cd")),
        "platform_dry_mass_kg": _to_float(selected.get("dry_mass_kg")),
        "platform_prop_system": (
            str(selected.get("prop_system"))
            if isinstance(selected.get("prop_system"), str)
            else None
        ),
        "platform_isp_s": _to_float(selected.get("isp_s")),
        "platform_max_prop_kg": _to_float(selected.get("max_prop_kg")),
        "platform_thrust_n": _to_float(selected.get("thrust_N")),
        "selected_platform_vendor": selected.get("vendor"),
        "selected_platform_model": selected.get("model"),
    }


def _build_selected_groundtrack(
    *,
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
    run_metadata: dict[str, Any],
    deorbit_values: dict[str, Any],
    entry_corridor_values: dict[str, Any],
    targeting_values: dict[str, Any] | None = None,
    terminal_disposition_kind: str | None = None,
) -> dict[str, Any] | None:
    try:
        from analyses.astrodynamics.visibility import (  # noqa: PLC0415
            back_calculate_eip,
            ground_track_arc,
        )
    except Exception:
        return None

    orbit_context = _resolve_orbit_access_context(
        mission=mission,
        mission_entry=mission_entry,
        run_metadata=run_metadata,
    )
    shared = mission.get("shared")
    shared = shared if isinstance(shared, dict) else {}
    shared_inc = _to_float(shared.get("inclination_deg"))
    shared_orbit_alt = _to_float(
        (shared.get("orbit_alt_km") or {}).get("value")
        if isinstance(shared.get("orbit_alt_km"), dict)
        else shared.get("orbit_alt_km")
    )
    selected_platform = orbit_context.get("selected_platform") or {}
    targeting_values = targeting_values or {}
    orbit_alt_km = (
        _to_float(targeting_values.get("selected_orbit_altitude_km"))
        or
        _to_float(selected_platform.get("orbit_alt_km"))
        or _to_float(orbit_context.get("selected_launch_nominal_altitude_km"))
        or shared_orbit_alt
        or 550.0
    )
    inclination_deg = (
        _to_float(targeting_values.get("selected_orbit_inclination_deg"))
        or
        _to_float(orbit_context.get("selected_launch_nominal_inclination_deg"))
        or shared_inc
        or 97.5
    )
    if terminal_disposition_kind and terminal_disposition_kind != "controlled_recovery":
        return {
            "non_localised_band_latitude_deg": abs(inclination_deg),
            "terminal_disposition_kind": terminal_disposition_kind,
            "selected_launch_vehicle": orbit_context.get("selected_launch_vehicle"),
            "selected_launch_provider": orbit_context.get("selected_launch_provider"),
            "selected_launch_nominal_inclination_deg": inclination_deg,
            "selected_host_platform_key": orbit_context.get("selected_host_platform_key"),
        }

    recovery = mission.get("recovery_zone")
    recovery = recovery if isinstance(recovery, dict) else {}
    recovery_lat = (
        _to_float(targeting_values.get("recovery_lat_deg"))
        or _to_float(recovery.get("centre_lat_deg"))
        or 51.5
    )
    recovery_lon = (
        _to_float(targeting_values.get("recovery_lon_deg"))
        or _to_float(recovery.get("centre_lon_deg"))
        or -1.8
    )

    entry_downrange_km = (
        _to_float(targeting_values.get("entry_downrange_km"))
        or _to_float(entry_corridor_values.get("entry_downrange_km"))
    )
    if entry_downrange_km is None or entry_downrange_km <= 0.0:
        entry_downrange_km = _to_float(mission_entry.get("entry_downrange_km"))
    if entry_downrange_km is None or entry_downrange_km <= 0.0:
        entry_downrange_km = 1050.0

    required_delta_v_ms = _to_float(deorbit_values.get("delta_v_total_ms"))
    host_delta_v_capacity_ms = _to_float(
        deorbit_values.get("propulsion_delta_v_capacity_ms")
        or deorbit_values.get("host_platform_delta_v_capacity_ms")
    )
    execution_model = str(
        deorbit_values.get("deorbit_execution_model") or "impulsive_burn"
    )
    spiral_duration_days = _to_float(deorbit_values.get("spiral_duration_days"))
    authority_ratio: float | None = None
    downrange_adjustment_factor = 1.0
    if (
        required_delta_v_ms is not None
        and required_delta_v_ms > 0.0
        and host_delta_v_capacity_ms is not None
        and host_delta_v_capacity_ms > 0.0
    ):
        authority_ratio = host_delta_v_capacity_ms / required_delta_v_ms
        if authority_ratio < 1.0:
            # Under-capable propulsion raises uncertainty and pushes the effective
            # EIP projection further downrange for closure evidence visualisation.
            downrange_adjustment_factor += min(0.7, (1.0 - authority_ratio) * 0.8)
    burn_duration_per_maneuver_s = _to_float(
        deorbit_values.get("burn_duration_per_maneuver_s")
    )
    if (
        burn_duration_per_maneuver_s is not None
        and burn_duration_per_maneuver_s > 900.0
    ):
        burn_penalty = min(0.25, (burn_duration_per_maneuver_s - 900.0) / 3600.0)
        downrange_adjustment_factor += burn_penalty
    if (
        execution_model == "continuous_low_thrust_spiral"
        and spiral_duration_days is not None
        and spiral_duration_days > 0.0
    ):
        spiral_penalty = min(0.45, spiral_duration_days / 3650.0)
        downrange_adjustment_factor += spiral_penalty

    if not targeting_values:
        entry_downrange_km *= downrange_adjustment_factor

    eip_lat = _to_float(targeting_values.get("eip_lat_deg"))
    eip_lon = _to_float(targeting_values.get("eip_lon_deg"))
    if eip_lat is None or eip_lon is None:
        eip_lat, eip_lon = back_calculate_eip(
            recovery_lat_deg=recovery_lat,
            recovery_lon_deg=recovery_lon,
            incl_deg=inclination_deg,
            entry_downrange_km=entry_downrange_km,
        )

    coast_duration_min = _to_float(deorbit_values.get("coast_duration_min")) or 47.0
    burn_epoch_s = -coast_duration_min * 60.0
    deorbit_points = ground_track_arc(
        eip_lat_deg=eip_lat,
        eip_lon_deg=eip_lon,
        incl_deg=inclination_deg,
        orbit_alt_km=orbit_alt_km,
        t_start_s=burn_epoch_s,
        t_end_s=0.0,
        n_points=200,
    )
    for point in deorbit_points:
        point["phase"] = "deorbit"

    entry_points: list[dict[str, Any]] = []
    entry_end_s = 530.0
    point_count = 100
    for idx in range(point_count):
        frac = idx / (point_count - 1)
        time_s = frac * entry_end_s
        phase = "entry" if time_s <= 210.0 else "descent"
        entry_points.append(
            {
                "lat_deg": eip_lat + frac * (recovery_lat - eip_lat),
                "lon_deg": eip_lon + frac * (recovery_lon - eip_lon),
                "t_s": time_s,
                "phase": phase,
            }
        )

    arc_points = deorbit_points + entry_points
    burn_point = arc_points[0] if arc_points else {"lat_deg": eip_lat, "lon_deg": eip_lon}
    return {
        "eip_lat_deg": round(eip_lat, 4),
        "eip_lon_deg": round(eip_lon, 4),
        "burn_lat_deg": round(float(burn_point.get("lat_deg", eip_lat)), 4),
        "burn_lon_deg": round(float(burn_point.get("lon_deg", eip_lon)), 4),
        "recovery_lat_deg": recovery_lat,
        "recovery_lon_deg": recovery_lon,
        "entry_downrange_km": round(entry_downrange_km, 1),
        "arc": arc_points,
        "selected_launch_vehicle": orbit_context.get("selected_launch_vehicle"),
        "selected_launch_provider": orbit_context.get("selected_launch_provider"),
        "selected_launch_nominal_inclination_deg": inclination_deg,
        "selected_orbit_alt_km": orbit_alt_km,
        "selected_host_platform_key": orbit_context.get("selected_host_platform_key"),
        "deorbit_execution_model": execution_model,
        "spiral_duration_days": spiral_duration_days,
        "authority_ratio": round(authority_ratio, 3) if authority_ratio is not None else None,
        "downrange_adjustment_factor": round(downrange_adjustment_factor, 3),
        "zone_id": targeting_values.get("zone_id") or recovery.get("id"),
        "zone_label": targeting_values.get("zone_label") or recovery.get("label"),
        "zone_boundary": targeting_values.get("zone_boundary") or recovery.get("boundary") or [],
        "zone_radius_km": (
            _to_float(targeting_values.get("zone_radius_km"))
            or _to_float(recovery.get("max_radius_km"))
        ),
        "containment_probability": _to_float(
            targeting_values.get("containment_probability")
        ),
        "containment_threshold": _to_float(
            targeting_values.get("containment_threshold")
        ),
        "targeting_status": targeting_values.get("targeting_closed"),
    }


def _scenario_terminal_disposition_kind(
    records: dict[str, AnalysisResultRecord],
    *,
    mission_path: Path | None = None,
    run_metadata: dict[str, Any] | None = None,
) -> str:
    """Return controlled recovery only on positive terminal-disposition evidence.

    Native terminal records document the executed scenario path. A selected
    canonical scenario declaration is an equivalent fallback when a store
    predates native records. An otherwise unqualified store must not inherit the
    global recovery-zone geometry merely because its evidence is absent.
    """
    kinds = {
        str(record.values.get("disposition_kind"))
        for record in records.values()
        if record.module_id == "scenario.terminal_disposition.execution"
        and isinstance(record.values.get("disposition_kind"), str)
    }
    if not kinds and mission_path is not None and run_metadata is not None:
        definition = _selected_scenario_definition(
            mission_path=mission_path,
            run_metadata=run_metadata,
        )
        if definition is not None:
            kinds = {
                profile.kind.value
                for profile in definition.terminal_dispositions
            }
    if not kinds:
        return "unverified_terminal_disposition"
    if kinds == {"controlled_recovery"}:
        return "controlled_recovery"
    return "mixed_terminal_dispositions" if len(kinds) > 1 else next(iter(kinds))
