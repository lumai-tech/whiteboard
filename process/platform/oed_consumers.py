"""Native P7 consumer projections over body-scoped OED evidence."""

from __future__ import annotations

from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus
from schema.oed import GeographicEntryPopulation


def capsule_entry_heat_history_evidence(
    entry_record: AnalysisResultRecord,
) -> AnalysisResultRecord:
    """Project the conservative P4 capsule heat envelope for P7 consumers.

    The function deliberately performs no TPS material response, sizing, or
    qualification calculation. It retains the exact source record and lineage
    that supplied the values consumed by return-subsystem screening.
    """
    source_id = "mission.entry_descent.capsule"
    if entry_record.id != source_id:
        raise ValueError(f"P7 capsule heat-history source must be {source_id}")
    population = GeographicEntryPopulation.model_validate(entry_record.values)
    if population.body_id != "capsule":
        raise ValueError("P7 TPS projection accepts only the declared capsule P4 population")
    heated_samples = [
        sample
        for sample in population.samples
        if sample.peak_heating_rate_w_m2 is not None and sample.heat_load_j_m2 is not None
    ]
    if not heated_samples:
        return AnalysisResultRecord(
            id="mission.entry_tps",
            module_id="mission.oed_entry_heat_history.projection",
            status=AnalysisStatus.blocked,
            warnings=["P4 population contains no propagated heat-history samples"],
            dependencies=[source_id],
        )
    heat_driver = max(heated_samples, key=lambda sample: sample.heat_load_j_m2 or 0.0)
    durations_s = [
        (sample.end_epoch_utc - sample.eip_epoch_utc).total_seconds()
        for sample in heated_samples
        if sample.end_epoch_utc is not None
    ]
    return AnalysisResultRecord(
        id="mission.entry_tps",
        module_id="mission.oed_entry_heat_history.projection",
        status=AnalysisStatus.warning,
        values={
            "screening_only": True,
            "fidelity_method": "p4_geographic_entry_heat_history_envelope",
            "fidelity_method_requested": "p4_geographic_entry_heat_history_envelope",
            "fidelity_rung": "F0",
            "fidelity_label": "P4 trajectory heat-history envelope (no TPS material response)",
            "sizing_criterion": "Maximum per-trajectory P4 heating quantities; no TPS sizing is performed.",
            "physics_claims": [
                "P4 geographic-entry trajectories supply the displayed heat-flux and heat-load envelope."
            ],
            "limitations": [
                "No TPS material-response, thickness, recession, char, or qualification calculation is performed.",
                "This P7 consumer projects P4 trajectory quantities only; it is not a thermal-survival pass.",
            ],
            "transient_thermal_response_available": False,
            "peak_heat_flux_w_m2": max(sample.peak_heating_rate_w_m2 or 0.0 for sample in heated_samples),
            "total_heat_load_j_m2": heat_driver.heat_load_j_m2,
            "reference_diameter_m": population.vehicle.reference_diameter_m,
            "entry_duration_s": max(durations_s) if durations_s else None,
            "selected_trajectory_driver": heat_driver.lineage_id,
            "source_entry_record_id": source_id,
            "source_entry_model_version": population.model_version,
            "source_sample_count": population.attempted_sample_count,
            "source_surface_intercept_count": population.surface_intercept_count,
        },
        units={
            "peak_heat_flux_w_m2": "W/m^2",
            "total_heat_load_j_m2": "J/m^2",
            "reference_diameter_m": "m",
            "entry_duration_s": "s",
        },
        warnings=[
            "P7 consumer evidence is P4 heat-history only; TPS response and payload qualification remain F0/open."
        ],
        assumptions=[
            "Uses the maximum heat flux and heat load from the stored P4 capsule trajectories.",
            "Does not execute a TPS material-response, thickness, recession, or qualification model.",
        ],
        dependencies=[source_id],
        provenance={
            "source_entry_record_id": source_id,
            "source_entry_model_version": population.model_version,
            "source_body_id": population.body_id,
            "authority_scope": "P4 heat-history projection for P7 capsule consumer migration",
        },
    )
