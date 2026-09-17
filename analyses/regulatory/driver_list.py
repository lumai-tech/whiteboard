"""P35.Bundle-A — Pydantic schema + loader for the canonical driver list.

Schema for the `drivers:` section of `data/regulatory/checklist.yaml`,
which was extended in P35.Bundle-A to carry the canonical list of 15
Driver Closure Table drivers across 5 groups per
docs/reference/archive/evolution_plan.md §10.8.

Replaces the implicit driver definitions in:
  - process/arch_select.py (DRIVER_GROUPS, _DRIVER_THRESHOLDS, applies_to
    derivation from _NA_RULES). To be migrated in P35.Bundle-B.
  - app/views/driver_closure_table.py (_DRIVER_LABELS). To be migrated
    in P35.Bundle-B.

This file is **additive in Bundle A**: load_driver_list() works in
isolation. Callsite migration (the destructive refactor) is P35.Bundle-B.

Companion to:
    - docs/reference/archive/evolution_plan.md §9.2, §10.8
    - docs/reference/archive/implementation_plan.md §5 / Phase 35
    - docs/reference/archive/EXECUTION.md P35.Bundle-A
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


# ── Type aliases ──────────────────────────────────────────────────────


DriverGroup = Literal[
    "MISSION", "ENTRY_TPS", "REGULATORY", "INSURANCE", "PROGRAMMATIC", "COMMS"
]
"""6 driver groups per docs/reference/archive/evolution_plan.md §10.8. COMMS added
at P48 closer for the daily-downlink-sufficiency driver."""


DriverTrack = Literal["mission", "system", "safety"]
"""Closure-table track per evo §10.8 (Mission/System/Safety design tracks)."""


# Architecture tags per the 5-architecture set
# (wiring spec §0.4). Validated at load time via applies_to_architectures.
_VALID_ARCHITECTURES: frozenset[str] = frozenset({
    "stage_ride",
    "hosted_cubelab_iod",
    "free_flyer_tug",
    "free_flyer_bus",
    "free_flyer_inhouse",
})


# ── Driver schema ─────────────────────────────────────────────────────


class Driver(BaseModel):
    """A single Driver Closure Table driver with provenance + closure gate.

    Catalogue-OPEN pattern (per P32 precedent):
      - When `gate_threshold` is None AND `pending` is set → catalogue-
        OPEN entry (gate genuinely TBD pending external action).
      - When `gate_threshold` is None AND `pending` is None → categorical
        gate (closure determined by `gate_text` interpretation, not a
        numeric comparison). E.g. operator_licence: "filed or not required".
      - When `gate_threshold` is non-None → numeric gate with `gate_units`.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(
        min_length=1,
        description=(
            "Driver key — matches arch_select.py dict keys "
            "(biology_minimum, peak_decel, etc.). Stable identifier "
            "consumed by physics-output lookup."
        ),
    )
    group: DriverGroup = Field(
        description="One of 5 driver groups per evo §10.8.",
    )
    track: DriverTrack = Field(
        description=(
            "Closure-table track (mission/system/safety) per evo §10.8 — "
            "drives the per-track Mission/System/Safety Closure summary "
            "views (§2.7, §3.4, §4.4 in wiring spec)."
        ),
    )
    title: str = Field(
        min_length=1,
        description=(
            "Human-readable label rendered in the DCT view "
            "(replaces _DRIVER_LABELS in app/views/driver_closure_table.py)."
        ),
    )
    applies_to_architectures: list[str] = Field(
        min_length=1,
        description=(
            "Architecture tags where this driver is meaningful (not "
            "INFEASIBLE/N/A by design). Derived from _NA_RULES in "
            "process/arch_select.py. Validator checks every entry is "
            "in the canonical 5-architecture set."
        ),
    )
    closure_predicate: str | None = Field(
        default=None,
        description=(
            "String reference to the physics-output-key in "
            "MissionResults.segments (e.g. 'biology_duration_days_achieved'). "
            "None for regulatory/programmatic drivers whose closure reads "
            "from the architectures: block of checklist.yaml instead."
        ),
    )
    gate_threshold: float | None = Field(
        default=None,
        description=(
            "Numeric threshold for closure. None for categorical gates "
            "(closure determined by gate_text interpretation) or for "
            "catalogue-OPEN entries (closure threshold TBD)."
        ),
    )
    gate_units: str | None = Field(
        default=None,
        description=(
            "Units for gate_threshold (e.g. 'days', 'g', 'fraction', "
            "'GBP_M'). None for categorical gates."
        ),
    )
    gate_text: str = Field(
        min_length=1,
        description=(
            "Human-readable rendering of the closure gate (e.g. '≥28 days', "
            "'filed or not required'). Always populated, even for "
            "categorical or catalogue-OPEN entries."
        ),
    )
    pending: str | None = Field(
        default=None,
        description=(
            "Catalogue-OPEN closing action — set only when gate_threshold "
            "is null AND the gate is genuinely TBD (not categorical). "
            "Reuses the catalogue-OPEN pattern from P32 dispersions."
        ),
    )

    @model_validator(mode="after")
    def _applies_to_architectures_valid(self) -> Driver:
        """Every architecture tag in applies_to_architectures must be in
        the canonical 5-architecture set.
        """
        invalid = set(self.applies_to_architectures) - _VALID_ARCHITECTURES
        if invalid:
            raise ValueError(
                f"Driver '{self.id}' references unknown architectures: "
                f"{sorted(invalid)}. Valid set: {sorted(_VALID_ARCHITECTURES)}"
            )
        return self

    @model_validator(mode="after")
    def _gate_threshold_units_consistency(self) -> Driver:
        """gate_threshold without gate_units is invalid (the number would
        have no meaning). gate_units without gate_threshold IS valid —
        covers range gates (e.g. mission_orbit_alt: 400-550 km) and
        descriptive gates (e.g. operator_licence: weeks until filed)
        where the units anchor the gate_text rendering even without a
        single numeric threshold.
        """
        if self.gate_threshold is not None and self.gate_units is None:
            raise ValueError(
                f"Driver '{self.id}': gate_threshold={self.gate_threshold} "
                f"set but gate_units is null. Numeric thresholds require "
                f"units to be meaningful."
            )
        return self


# ── Loader ────────────────────────────────────────────────────────────


# checklist.yaml lives at the project root under data/regulatory/.
# analyses/ is one level below the project root, so parent.parent gets
# us to the project root regardless of cwd.
_DEFAULT_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "data" / "regulatory" / "checklist.yaml"
)


@lru_cache(maxsize=4)
def _load_drivers_cached(path_str: str) -> tuple[Driver, ...]:
    """Cached driver-list loader keyed on the resolved absolute path.

    Uses functools.lru_cache (not app.cache.memoize) because analyses/
    must not import from app/ per import-linter contracts. Same in-
    process-singleton pattern as P32's load_uncertainty_models().

    Returns a tuple (immutable) rather than a list so the cached value
    cannot be mutated by callers.
    """
    raw = yaml.safe_load(Path(path_str).read_text())
    if not isinstance(raw, dict):
        raise ValueError(
            f"checklist.yaml root must be a mapping; got {type(raw).__name__}"
        )
    drivers_raw = raw.get("drivers")
    if drivers_raw is None:
        raise ValueError(
            "checklist.yaml is missing the 'drivers:' section. P35.Bundle-A "
            "extended the schema to require this section."
        )
    if not isinstance(drivers_raw, list):
        raise ValueError(
            f"checklist.yaml 'drivers:' section must be a list; got "
            f"{type(drivers_raw).__name__}"
        )
    drivers = tuple(Driver.model_validate(entry) for entry in drivers_raw)
    return drivers


def load_driver_list(path: Path | None = None) -> list[Driver]:
    """Load the canonical Driver Closure Table driver list.

    Returns a fresh list (mutable) of Driver instances on each call,
    backed by an immutable cached tuple keyed on the resolved path.
    Tests override `path` to inject fixture data; production callers
    use the default (which resolves to data/regulatory/checklist.yaml).

    Cache invalidation: tests call the module-level
    ``clear_driver_list_cache()`` function (forwards to the underlying
    lru_cache). Production has no need to invalidate because the YAML
    doesn't change at runtime; manifest_hash propagation at the
    app.domain layer covers the cache-invalidation discipline upstream.
    """
    resolved = (path or _DEFAULT_PATH).resolve()
    return list(_load_drivers_cached(str(resolved)))


def clear_driver_list_cache() -> None:
    """Clear the lru_cache backing load_driver_list. Test-only utility.

    Module-level function (not an attribute on load_driver_list) for
    type-checker visibility — Pyright/mypy strict don't see attributes
    assigned to functions post-definition.
    """
    _load_drivers_cached.cache_clear()
