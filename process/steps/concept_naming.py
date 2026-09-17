"""The one place that reconciles a concept's two names.

A scenario has two names in this pipeline and they are not interchangeable:

* the **mission-concept** name (`"Hosted_IOD"`) — what `mission.missions` carries,
  what the sweep grid iterates, and therefore what lands in the `scenario` column
  of `solution_space.parquet`;
* the **active-concept** name (`"Hosted Demonstrator"`) — what
  `_canonical_batch_scenarios` rebinds `.name` to via
  `concept.model_copy(update={"name": active_concept})`, and therefore the key of
  every artefact built from `scenarios_to_run`, including
  `outputs/entry_corridor.json`.

Two defects have come from that split, and neither announced itself:

* **TD-054** — the hosted TPS sizing looked up corridor heat loads by concept name
  in a dict keyed by active-concept name, so the lookup never hit and
  `tps_mass_kg` published as 0.
* **TD-058** — `requirements_gen` did the same, so *all ten* corridor-derived
  requirement stubs recorded `not_computed` for every concept while the corridor
  artefact held the values they needed.

Both were silent because a missing key is indistinguishable from absent data at the
read site. So the reconciliation lives here once, joined on `architecture` — the
stable internal key both objects retain, and the same key the hosted dispatch uses
rather than either display string.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from process.steps.entry_corridor import EntryCorridorArtefact


class ConceptNamingError(RuntimeError):
    """A concept's two names cannot be reconciled unambiguously."""


@dataclass(frozen=True)
class ConceptPairing:
    """One concept under both of its names, plus the architecture that joins them."""

    architecture: str
    concept: Any
    scenario: Any

    @property
    def concept_name(self) -> str:
        """The mission-concept name — how sweep rows are keyed."""
        return str(self.concept.name)

    @property
    def active_name(self) -> str:
        """The active-concept name — how run artefacts are keyed."""
        return str(self.scenario.name)


def pair_concepts_by_architecture(
    mission: Any,
    scenarios_to_run: list[Any],
    *,
    predicate: Any = None,
) -> dict[str, ConceptPairing]:
    """Pair each active scenario with its mission concept, keyed by architecture.

    Fails closed on ambiguity rather than picking a winner: a duplicate
    architecture means the join is not a function, and silently choosing one side
    is how a scenario ends up sized from another scenario's evidence.

    `predicate` optionally restricts which scenarios participate (the hosted TPS
    chain passes its architecture test).
    """
    selected = [
        scenario
        for scenario in scenarios_to_run
        if predicate is None or predicate(scenario)
    ]
    if not selected:
        return {}

    scenarios_by_architecture: dict[str, Any] = {}
    for scenario in selected:
        architecture = getattr(scenario, "architecture", None)
        if not architecture:
            raise ConceptNamingError(
                f"scenario {getattr(scenario, 'name', '?')!r} has no architecture key"
            )
        if architecture in scenarios_by_architecture:
            raise ConceptNamingError(
                f"multiple active scenarios share architecture {architecture!r}"
            )
        scenarios_by_architecture[architecture] = scenario

    pairings: dict[str, ConceptPairing] = {}
    for concept in getattr(mission, "missions", []) or []:
        architecture = getattr(concept, "architecture", None)
        if architecture not in scenarios_by_architecture:
            continue
        if architecture in pairings:
            raise ConceptNamingError(
                f"multiple mission concepts share architecture {architecture!r}"
            )
        pairings[architecture] = ConceptPairing(
            architecture=str(architecture),
            concept=concept,
            scenario=scenarios_by_architecture[architecture],
        )

    missing = sorted(set(scenarios_by_architecture) - set(pairings))
    if missing:
        raise ConceptNamingError(
            f"no mission concept matches architecture(s) {missing}"
        )
    return pairings


def corridor_records_by_concept(
    entry_corridor: EntryCorridorArtefact,
    mission: Any,
    scenarios_to_run: list[Any],
) -> dict[str, Mapping[str, Any]]:
    """Re-key the corridor artefact by **mission-concept** name.

    Consumers that iterate sweep rows hold concept names, so handing them an
    artefact keyed by active-concept name guarantees a silent miss. This returns
    the records under the keys such a consumer actually has.

    Scenarios with no corridor record are omitted rather than mapped to `{}`: a
    consumer must be able to tell "no corridor produced" from "corridor produced
    and empty".
    """
    records: dict[str, Mapping[str, Any]] = {}
    for pairing in pair_concepts_by_architecture(mission, scenarios_to_run).values():
        record = entry_corridor.record_for(pairing.active_name)
        if record:
            records[pairing.concept_name] = record
    return records
