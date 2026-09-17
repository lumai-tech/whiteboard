"""Stable-ID workspace selector catalogue derived from the scenario registry."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkspaceSelectionCandidate:
    """One reviewed configuration available beneath a scenario family."""

    family: str
    scenario_slug: str
    scenario_configuration: str
    display_name: str
    family_default: bool


@dataclass(frozen=True)
class WorkspaceSelectionFamily:
    """One family and its unambiguous reviewed configuration choices."""

    family: str
    default_scenario_slug: str
    default_scenario_configuration: str
    configurations: tuple[WorkspaceSelectionCandidate, ...]


def build_workspace_selection_catalogue(
    candidates: Iterable[WorkspaceSelectionCandidate],
) -> tuple[WorkspaceSelectionFamily, ...]:
    """Group reviewed stable IDs, rejecting incomplete or ambiguous families.

    The catalogue intentionally carries presentation names as explicit values,
    but its identity and membership are defined only by reviewed stable IDs.
    """

    grouped: dict[str, list[WorkspaceSelectionCandidate]] = defaultdict(list)
    seen_keys: set[tuple[str, str]] = set()
    for candidate in candidates:
        family = candidate.family.strip()
        if not family:
            raise ValueError("workspace selection candidate has no scenario family")
        key = (candidate.scenario_slug, candidate.scenario_configuration)
        if key in seen_keys:
            raise ValueError(f"workspace selection catalogue duplicates scenario key {key!r}")
        seen_keys.add(key)
        grouped[family].append(candidate)
    if not grouped:
        raise ValueError("workspace selection catalogue has no scenario families")

    catalogue: list[WorkspaceSelectionFamily] = []
    for family, members in grouped.items():
        defaults = [member for member in members if member.family_default]
        if len(defaults) != 1:
            raise ValueError(
                "workspace selection family "
                f"{family!r} is ambiguous: expected exactly one default configuration, "
                f"got {len(defaults)}"
            )
        ordered = tuple(
            sorted(
                members,
                key=lambda member: (
                    member.display_name.casefold(),
                    member.scenario_slug,
                    member.scenario_configuration,
                ),
            )
        )
        default = defaults[0]
        catalogue.append(
            WorkspaceSelectionFamily(
                family=family,
                default_scenario_slug=default.scenario_slug,
                default_scenario_configuration=default.scenario_configuration,
                configurations=ordered,
            )
        )
    return tuple(sorted(catalogue, key=lambda item: item.family.casefold()))
