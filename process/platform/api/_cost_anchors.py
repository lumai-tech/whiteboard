"""Programme cost anchors, read from the catalogue with their provenance.

Arc B2. These four values were module constants in the projection layer
(`_LAUNCH_COST_PER_KG_LOW_GBP`, `_LAUNCH_COST_PER_KG_HIGH_GBP`,
`_HOSTED_ALL_UP_ANCHOR_GBP`, `_HOSTED_ALL_UP_ANCHOR_HALF_RANGE_GBP`) — uncited
economic assumptions rendered as evidence, which
`system.md` principle 6 ("catalogue-first data model") says should not exist.

They now live in `data/catalogue/programme/cost_anchors.yaml`, marked
`is_placeholder: true` because relocating a number does not make it sourced. The
values are unchanged, so the Programme board renders exactly what it rendered
before; what is new is that each figure carries a `source` and a placeholder flag,
so the absence of a citation is recorded in the data instead of being invisible.

**Loading is strict.** A missing file, missing key or non-numeric value raises
rather than falling back to a default. A silent fallback is how the original
problem arose: a number with no provenance, indistinguishable from a sourced one.
Fail closed (`system.md` principle 4) means an absent cost anchor is an error to
fix, not a zero to render.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_CATALOGUE = Path("data/catalogue/programme/cost_anchors.yaml")


class CostAnchorCatalogueError(RuntimeError):
    """Raised when the cost-anchor catalogue is absent or malformed."""


@dataclass(frozen=True)
class CostAnchorProvenance:
    """Where a catalogued figure came from, and whether it is actually sourced."""

    source: str
    is_placeholder: bool

    @property
    def is_sourced(self) -> bool:
        return bool(self.source.strip()) and not self.is_placeholder


def _load() -> dict[str, Any]:
    if not _CATALOGUE.is_file():
        raise CostAnchorCatalogueError(
            f"missing cost-anchor catalogue at {_CATALOGUE}. The Programme board's "
            "launch-cost and hosted-anchor figures are read from it; there is "
            "deliberately no hardcoded fallback, because an uncited default is the "
            "problem Arc B2 removed."
        )
    try:
        payload = yaml.safe_load(_CATALOGUE.read_text())
    except yaml.YAMLError as exc:  # pragma: no cover - malformed checked-in data
        raise CostAnchorCatalogueError(f"{_CATALOGUE} is not valid YAML: {exc}") from exc
    if not isinstance(payload, dict):
        raise CostAnchorCatalogueError(f"{_CATALOGUE} must contain a mapping")
    return payload


def _section(payload: dict[str, Any], key: str) -> dict[str, Any]:
    section = payload.get(key)
    if not isinstance(section, dict):
        raise CostAnchorCatalogueError(f"{_CATALOGUE} is missing the '{key}' mapping")
    return section


def _number(section: dict[str, Any], key: str, *, context: str) -> float:
    raw = section.get(key)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise CostAnchorCatalogueError(
            f"{_CATALOGUE}: {context}.{key} must be a number, got {raw!r}"
        )
    return float(raw)


def _provenance(section: dict[str, Any], *, context: str) -> CostAnchorProvenance:
    source = section.get("source")
    if not isinstance(source, str) or not source.strip():
        raise CostAnchorCatalogueError(
            f"{_CATALOGUE}: {context} must carry a non-empty 'source'. An unsourced "
            "figure is recorded with a '{placeholder} ...' source and "
            "is_placeholder: true, never with no source at all."
        )
    is_placeholder = section.get("is_placeholder")
    if not isinstance(is_placeholder, bool):
        raise CostAnchorCatalogueError(
            f"{_CATALOGUE}: {context} must carry a boolean 'is_placeholder'. "
            "Placeholder provenance must be explicit so an unsourced figure can "
            "never be promoted to sourced by a missing or malformed flag."
        )
    return CostAnchorProvenance(
        source=source.strip(), is_placeholder=is_placeholder
    )


@dataclass(frozen=True)
class CostAnchors:
    launch_cost_per_kg_low_gbp: float
    launch_cost_per_kg_high_gbp: float
    launch_cost_provenance: CostAnchorProvenance
    hosted_all_up_anchor_gbp: float
    hosted_all_up_anchor_half_range_gbp: float
    hosted_anchor_provenance: CostAnchorProvenance


def load_cost_anchors() -> CostAnchors:
    """Read and validate the cost-anchor catalogue. Raises on anything missing."""
    payload = _load()
    launch = _section(payload, "launch_cost_per_kg")
    hosted = _section(payload, "hosted_all_up_anchor")
    anchors = CostAnchors(
        launch_cost_per_kg_low_gbp=_number(launch, "low_gbp", context="launch_cost_per_kg"),
        launch_cost_per_kg_high_gbp=_number(launch, "high_gbp", context="launch_cost_per_kg"),
        launch_cost_provenance=_provenance(launch, context="launch_cost_per_kg"),
        hosted_all_up_anchor_gbp=_number(hosted, "value_gbp", context="hosted_all_up_anchor"),
        hosted_all_up_anchor_half_range_gbp=_number(
            hosted, "half_range_gbp", context="hosted_all_up_anchor"
        ),
        hosted_anchor_provenance=_provenance(hosted, context="hosted_all_up_anchor"),
    )
    if anchors.launch_cost_per_kg_low_gbp > anchors.launch_cost_per_kg_high_gbp:
        raise CostAnchorCatalogueError(
            f"{_CATALOGUE}: launch_cost_per_kg low_gbp "
            f"({anchors.launch_cost_per_kg_low_gbp}) exceeds high_gbp "
            f"({anchors.launch_cost_per_kg_high_gbp}); the band edges are inverted."
        )
    return anchors
