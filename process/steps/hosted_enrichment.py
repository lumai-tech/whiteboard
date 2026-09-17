"""Step 7.05 — apply HARLEM TPS sizing to the hosted sweep rows.

The sweep (Step 5) produces a base frame in which the hosted rows' TPS-dependent
fields are unsized, because the entry-corridor artefact it needs does not exist
until Step 7. This step runs after the corridor and sizes those rows from the real
heat load, so the trade engine ranks sized rows.

It neither reads nor writes `outputs/solution_space.parquet`: the frame arrives as
a value and leaves as a return value, and
`process.steps.solution_space_publication` performs the single write once the chain
completes (TD-055).

It calls `process.steps.hosted_tps.hosted_row_fields` — the same function the
sweep calls. There is no second sizing implementation here, deliberately: two
implementations could let `tps_mass_kg` disagree with the `feasible` flag derived
from it, and a design point whose mass and feasibility come from different
arithmetic is worse than one that is honestly unsized.

## The name join

The corridor artefact is keyed by *active-concept* name ("Hosted Demonstrator")
because `_canonical_batch_scenarios` rebinds `.name` via
`concept.model_copy(update={"name": active_concept})`. The parquet's `scenario`
column carries the *mission-concept* name ("Hosted_IOD"), because the sweep grid
iterates `mission.missions` directly. The two are the same underlying concept
under two names, which is the first half of TD-054: no spelling of a single key
could have matched both.

The join is on `architecture`, which both objects retain and which is unique per
concept in `MISSION.yaml` (verified and enforced at runtime). That is the same
stable key the sweep's own hosted dispatch now uses, rather than either display
string.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from process.steps.concept_naming import (
    ConceptNamingError,
    pair_concepts_by_architecture,
)
from process.steps.hosted_tps import (
    DEFAULT_HOSTED_NOMINAL_ALT_KM,
    CorridorHeatLoad,
    HostedScenarioInputs,
    hosted_row_fields,
    is_hosted_cubelab_iod,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

    from process.steps.entry_corridor import EntryCorridorArtefact
    from process.steps.state import StepStatus


class HostedTpsEnrichmentError(RuntimeError):
    """The hosted evidence cannot be safely passed to the trade engine."""


def _nominal_alt_km(mission: Any) -> float:
    """Nominal orbit altitude for the §3.3 altitude scaling law.

    Resolved from the mission rather than from `outputs/`, which is the whole
    point of the migration: this used to arrive via a pre-loaded `data` key
    alongside a disk read of a not-yet-written artefact.
    """
    shared = getattr(mission, "shared", None)
    orbit_alt = getattr(shared, "orbit_alt_km", None) if shared else None
    if orbit_alt is None:
        return DEFAULT_HOSTED_NOMINAL_ALT_KM
    value = orbit_alt.value if hasattr(orbit_alt, "value") else orbit_alt
    return float(value or DEFAULT_HOSTED_NOMINAL_ALT_KM)


def _hosted_heat_loads(
    mission: Any,
    scenarios_to_run: list[Any],
    entry_corridor: EntryCorridorArtefact,
) -> dict[str, CorridorHeatLoad]:
    """Map parquet `scenario` value -> corridor heat load, joined on architecture.

    Only hosted-architecture scenarios are included; every other row is left
    exactly as the sweep produced it.
    """
    # The concept/active-name join lives in `process.steps.concept_naming` — one
    # implementation, because the same mismatch caused TD-054 here and TD-058 in
    # requirements generation. Its ambiguity failures are re-raised as this step's
    # error type so callers keep a single exception to handle.
    try:
        pairings = pair_concepts_by_architecture(
            mission, scenarios_to_run, predicate=is_hosted_cubelab_iod
        )
    except ConceptNamingError as exc:
        raise HostedTpsEnrichmentError(str(exc)) from exc
    if not pairings:
        return {}

    heat_loads: dict[str, CorridorHeatLoad] = {}
    nominal_alt_km = _nominal_alt_km(mission)
    for pairing in pairings.values():
        concept, scenario = pairing.concept, pairing.scenario
        record = entry_corridor.record_for(pairing.active_name)
        if not record:
            raise HostedTpsEnrichmentError(
                f"hosted scenario {scenario.name!r} has no entry-corridor record"
            )
        heat_load = CorridorHeatLoad(
            Q_total_J_m2=float(record.get("Q_total_J_m2") or 0.0),
            q_peak_W_m2=float(record.get("q_peak_W_m2") or 0.0),
            t_eip_to_80km_s=float(record.get("t_eip_to_80km_s") or 0.0),
            nominal_alt_km=nominal_alt_km,
        )
        if not heat_load.is_usable:
            raise HostedTpsEnrichmentError(
                f"hosted scenario {scenario.name!r} has an unusable entry-corridor heat load"
            )
        heat_loads[concept.name] = heat_load
    return heat_loads


def run_hosted_tps_enrichment_step(
    df_sweep: pd.DataFrame | None,
    mission: Any,
    scenarios_to_run: list[Any],
    entry_corridor: EntryCorridorArtefact,
    status: StepStatus,
) -> pd.DataFrame | None:
    """Size the hosted rows from the corridor artefact; return the enriched frame.

    Does not write the parquet (TD-055). This is one producer in the sweep chain;
    `process.steps.solution_space_publication` performs the single write.

    Returns the enriched frame so the trade-engine gate tests *post*-enrichment
    feasibility rather than the sweep's provisional flags. A hosted row without
    usable same-run corridor evidence is an error: returning the base sweep
    would let the trade engine rank an unsized row.
    """
    if df_sweep is None or df_sweep.empty:
        status.report("hosted_tps_enrichment", "skipped")
        print("[hosted_tps] skipped: no sweep rows")
        return df_sweep

    print("\n--- Hosted TPS Sizing (post-corridor) ---")
    try:
        heat_loads = _hosted_heat_loads(mission, scenarios_to_run, entry_corridor)
        if not heat_loads:
            status.report("hosted_tps_enrichment", "skipped")
            print("[hosted_tps] skipped: no hosted scenario requires TPS sizing")
            return df_sweep

        scenario_inputs = {
            concept.name: HostedScenarioInputs.from_scenario(concept)
            for concept in getattr(mission, "missions", []) or []
            if is_hosted_cubelab_iod(concept) and concept.name in heat_loads
        }

        enriched = df_sweep.copy()
        hosted_rows = enriched["scenario"].isin(scenario_inputs)
        if not hosted_rows.any():
            raise HostedTpsEnrichmentError(
                "hosted corridor evidence was produced but the sweep has no matching hosted rows"
            )
        updated = 0
        for index in enriched.index:
            scenario_name = enriched.at[index, "scenario"]
            corridor = heat_loads.get(scenario_name)
            inputs = scenario_inputs.get(scenario_name)
            if corridor is None or inputs is None:
                continue
            fields = hosted_row_fields(
                scenario=inputs,
                corridor=corridor,
                orbit_alt_km=float(enriched.at[index, "orbit_alt_km"]),
                host_duration_days=_row_host_duration(enriched, index, inputs),
                row_subsystem_mass_kg=_row_float(enriched, index, "subsystem_mass_kg"),
                row_entry_mass_kg=_row_float(enriched, index, "entry_mass_kg"),
                row_tps_mass_kg=_row_float(enriched, index, "tps_mass_kg"),
            )
            for column, value in fields.items():
                if column in enriched.columns:
                    enriched.at[index, column] = value
            updated += 1

        expected = int(hosted_rows.sum())
        if updated != expected:
            raise HostedTpsEnrichmentError(
                f"sized {updated} of {expected} hosted sweep rows; refusing partial evidence"
            )

        feasible_count = int(enriched["feasible"].sum())
        print(
            f"[hosted_tps] sized {updated} hosted rows from the corridor artefact "
            f"({len(enriched)} rows, {feasible_count} feasible)"
        )
        status.report("hosted_tps_enrichment", "pass")
        return enriched
    except Exception as exc:
        print(f"Hosted TPS enrichment error: {exc}")
        status.report("hosted_tps_enrichment", "error")
        if isinstance(exc, HostedTpsEnrichmentError):
            raise
        raise HostedTpsEnrichmentError("hosted TPS enrichment failed") from exc


def _row_float(frame: pd.DataFrame, index: Any, column: str) -> float:
    """Read a row value as a float, treating absent/NaN as 0.0."""
    if column not in frame.columns:
        return 0.0
    value = frame.at[index, column]
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if result != result else result  # NaN check without importing math


def _row_host_duration(
    frame: pd.DataFrame, index: Any, inputs: HostedScenarioInputs
) -> float:
    """Host mission duration for this row, falling back to the scenario default.

    Mirrors the sweep, which prefers the grid point's swept
    `mission_duration_days` over the scenario-declared value.
    """
    swept = _row_float(frame, index, "mission_duration_days")
    return swept if swept > 0 else inputs.mission_duration_days
