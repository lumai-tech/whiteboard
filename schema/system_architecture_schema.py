"""Phase 28 / Plan 01 — System Architecture Pydantic schema (CONTEXT D-01..D-07).

Validates data/catalogue/system/<mission>/*.yaml files for the SysML-style
System Design track. Mirrors SysML v2 metaclasses (Function, LogicalElement,
PhysicalElement, Allocation, Interface, OperationalMode, Boundary, Decision)
per v6/DATA-MODEL.md §4.1.

Cite block (CONTEXT D-03):
    Every entry carries cite: {source, source_sha, verbatim} for CRIT-7
    transcription-drift mitigation.

Position-hint reconciliation (CONTEXT D-05):
    LogicalElement and PhysicalElement carry an optional position_hint: int
    field for BDD layout ordering. v6/SYSML-RENDERING.md §4.2 references this
    field; Phase 28 records the addition in v6/DATA-MODEL.md §4.1.

Cross-reference validation (CONTEXT D-06, D-07):
    SystemArchitecture runs a post-construction model validator that walks
    every reference (manages, instantiates, predecessors, successors,
    contains, mission_links) and raises ValueError on dangling IDs.
    Decision.mission_links accepts TODO_xref:<placeholder> entries per
    CONTEXT D-22 + D-39.

Inherited_from enum (CONTEXT D-04, D-32):
    Accepts "_common" or "mission_specific". Phase 28 defaults all M1
    elements to "mission_specific" — no _common exists yet (lands in
    Phase 31).
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

# ── ID-prefix regex constants per v6/DATA-MODEL.md §8 ────────────────
_FUNCTION_ID_RE     = re.compile(r"^F-\d{2}$")
_LOGICAL_ID_RE      = re.compile(r"^logical\.[a-z_]+$")
_PHYSICAL_ID_RE     = re.compile(r"^physical\.[a-z_]+$")
_INTERFACE_ID_RE    = re.compile(r"^intf\.[a-z_]+$")
_MODE_ID_RE         = re.compile(r"^mode\.[a-z_]+$")
_BOUNDARY_ID_RE     = re.compile(r"^boundary\.[a-z_]+$")
_DECISION_ID_RE     = re.compile(r"^DJ-\d{2}$")

_TODO_XREF_PREFIX   = "TODO_xref:"   # CONTEXT D-22 + D-39

# Minimum length of a Cite.source_sha hex prefix.
# 8 hex chars = 32 bits = effectively unique for our small source-file set.
_MIN_SHA_PREFIX_LEN = 8

# Allowed values for the `inherited_from` field (CONTEXT D-04, D-32).
InheritanceMode = Literal["mission_specific", "_common"]

# Allowed values for PhysicalElement.ownership_class.
OwnershipClassPhysical = Literal["lumai_owned", "bought_in", "partner_provided"]

# Allowed values for Boundary.ownership.
OwnershipClassBoundary = Literal["lumai_owned", "host_owned", "shared"]

# Allowed values for Interface.interface_class.
InterfaceClass = Literal["mechanical", "thermal", "electrical", "data", "operational", "rf"]

# Allowed values for Interface.icd_status.
IcdStatus = Literal["draft", "signed", "open"]

# Allowed values for Decision.status.
DecisionStatus = Literal["frozen", "open", "superseded"]


# ── Cite block (CONTEXT D-03) ────────────────────────────────────────
class Cite(BaseModel):
    """Citation block per CONTEXT D-03 (CRIT-7 mitigation).

    Every YAML entry's cite: field uses this structure so the source-of-truth
    chain from DDD/DJF text -> YAML -> rendered UI is auditable. The
    source_sha is computed at authoring time and checked at load time;
    drift (source file edited without re-authoring) is flagged.
    """
    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, description="Human-readable section, e.g. 'DDD §5.2'")
    source_sha: str = Field(min_length=_MIN_SHA_PREFIX_LEN, description="SHA-256 hex prefix of the source file (>=8 chars)")
    verbatim: str = Field(min_length=1, description="Exact text being cited (transcription-drift mitigation)")

    @field_validator("source_sha")
    @classmethod
    def _validate_sha_hex(cls, v: str) -> str:
        if not re.match(r"^[0-9a-f]+$", v):
            raise ValueError(f"source_sha must be lowercase hex; got {v!r}")
        return v


class RejectedAlternative(BaseModel):
    """Sub-model used by Decision.rejected_alternatives."""
    model_config = ConfigDict(extra="forbid")
    description: str = Field(min_length=1)
    why_rejected: str = Field(min_length=1)


# ── 8 element types ──────────────────────────────────────────────────
class Function(BaseModel):
    """SysML action def — top-level mission function (DDD §5)."""
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    decomposition: list[str] = Field(default_factory=list)
    cite: Cite | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        if not _FUNCTION_ID_RE.match(v):
            raise ValueError(f"Function id must match {_FUNCTION_ID_RE.pattern}; got {v!r}")
        return v


class LogicalElement(BaseModel):
    """SysML part def, logical (DDD §6)."""
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    manages: list[str] = Field(default_factory=list)
    receives: list[str] = Field(default_factory=list)
    sends: list[str] = Field(default_factory=list)
    inherited_from: InheritanceMode = "mission_specific"
    # position_hint (CONTEXT D-05): optional BDD layout ordering hint.
    # Bounded 0..999 so _POSITION_HINT_SENTINEL=10_000 in _layout.py is
    # safely above any legitimate position_hint value (ISSUE-11).
    position_hint: int | None = Field(default=None, ge=0, lt=1000)
    cite: Cite | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        if not _LOGICAL_ID_RE.match(v):
            raise ValueError(f"LogicalElement id must match {_LOGICAL_ID_RE.pattern}; got {v!r}")
        return v


class PhysicalElement(BaseModel):
    """SysML part def, physical (DDD §7.3)."""
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    instantiates: list[str] = Field(default_factory=list)
    ownership_class: OwnershipClassPhysical
    notes: str | None = None
    inherited_from: InheritanceMode = "mission_specific"
    # position_hint (CONTEXT D-05): optional BDD layout ordering hint,
    # bounded 0..999 (ISSUE-11) — see LogicalElement.position_hint docstring.
    position_hint: int | None = Field(default=None, ge=0, lt=1000)
    cite: Cite | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        if not _PHYSICAL_ID_RE.match(v):
            raise ValueError(f"PhysicalElement id must match {_PHYSICAL_ID_RE.pattern}; got {v!r}")
        return v


class Allocation(BaseModel):
    """SysML allocation def (DDD §8)."""
    model_config = ConfigDict(extra="forbid")
    function_id: str
    logical_ids: list[str] = Field(default_factory=list)
    physical_ids: list[str] = Field(default_factory=list)
    notes: str | None = None
    cite: Cite | None = None


class Interface(BaseModel):
    """SysML interface def (DDD §9)."""
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    id: str
    # Python reserved-word workaround: YAML uses `class:`, model uses `interface_class`.
    # AliasChoices accepts both keys on input; model attribute is `interface_class`.
    interface_class: InterfaceClass = Field(
        validation_alias=AliasChoices("class", "interface_class"),
    )
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    lumai_side_owner: str
    host_side_owner: str
    icd_status: IcdStatus
    cite: Cite | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        if not _INTERFACE_ID_RE.match(v):
            raise ValueError(f"Interface id must match {_INTERFACE_ID_RE.pattern}; got {v!r}")
        return v


class OperationalMode(BaseModel):
    """SysML state def (DDD §10.2)."""
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    predecessors: list[str] = Field(default_factory=list)
    successors: list[str] = Field(default_factory=list)
    trigger: str = Field(min_length=1)
    active_elements: list[str] = Field(default_factory=list)
    # P54.1 Bundle F2 — wireframes §4.1 mission timeline × mode strip.
    # Per-mode phase occupancy. Phase ids reference MISSION.yaml
    # mission_phases[].id. Empty list = mode is not active in any
    # cataloged mission phase (renders as a row with no shaded
    # segments, signalling the spec's `— undefined / ○` convention).
    active_in_phases: list[str] = Field(default_factory=list)
    cite: Cite | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        if not _MODE_ID_RE.match(v):
            raise ValueError(f"OperationalMode id must match {_MODE_ID_RE.pattern}; got {v!r}")
        return v


class Boundary(BaseModel):
    """SysML composition with ownership styling (DDD §4)."""
    model_config = ConfigDict(extra="forbid")
    id: str
    ownership: OwnershipClassBoundary
    contains: list[str] = Field(default_factory=list)
    description: str = Field(min_length=1)
    cite: Cite | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        if not _BOUNDARY_ID_RE.match(v):
            raise ValueError(f"Boundary id must match {_BOUNDARY_ID_RE.pattern}; got {v!r}")
        return v


class Decision(BaseModel):
    """DJF entry (DJF §4.1–§4.12)."""
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str = Field(min_length=1)
    decision: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    rejected_alternatives: list[RejectedAlternative] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    status: DecisionStatus
    category: Literal["functional", "logical", "physical"] = Field(
        description=(
            "The architectural viewpoint this decision belongs to. "
            "Drives which System Design v2 tab surfaces this card "
            "(Phase 29 / D-11)."
        )
    )
    mission_links: list[str] = Field(default_factory=list)
    cite: Cite | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        if not _DECISION_ID_RE.match(v):
            raise ValueError(f"Decision id must match {_DECISION_ID_RE.pattern}; got {v!r}")
        return v


# ── Aggregator + cross-reference validator ──────────────────────────
class SystemArchitecture(BaseModel):
    """Aggregator: all 8 element collections for one mission, with cross-ref validation.

    Constructed from the merged dict of <mission>/*.yaml files by
    app/views/_loaders.py:load_system_architecture(). The model_validator runs
    AFTER all fields populate so it sees the full reference graph.
    """
    model_config = ConfigDict(extra="forbid")

    functions:          list[Function]         = Field(default_factory=list)
    logical_elements:   list[LogicalElement]   = Field(default_factory=list)
    physical_elements:  list[PhysicalElement]  = Field(default_factory=list)
    allocations:        list[Allocation]       = Field(default_factory=list)
    interfaces:         list[Interface]        = Field(default_factory=list)
    modes:              list[OperationalMode]  = Field(default_factory=list)
    boundaries:         list[Boundary]         = Field(default_factory=list)
    decisions:          list[Decision]         = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_cross_references(self) -> "SystemArchitecture":
        """Walk every cross-reference field; raise on dangling IDs.

        Per CONTEXT D-06, D-07: errors must be descriptive (offending element
        ID + field name + missing reference + collection it was expected in).
        Per CONTEXT D-22, D-39: Decision.mission_links accepts 'TODO_xref:...'
        placeholders without raising.
        """
        # Collect IDs per collection (used for membership checks). Detect
        # duplicates as a precondition — duplicates would mask cross-ref bugs.
        function_ids = self._collect_unique_ids("functions", self.functions)
        logical_ids = self._collect_unique_ids("logical_elements", self.logical_elements)
        physical_ids = self._collect_unique_ids("physical_elements", self.physical_elements)
        mode_ids = self._collect_unique_ids("modes", self.modes)
        self._collect_unique_ids("boundaries", self.boundaries)
        self._collect_unique_ids("decisions", self.decisions)
        # Interface IDs are validated for uniqueness too, though no other type
        # references them.
        self._collect_unique_ids("interfaces", self.interfaces)

        element_ids_union = logical_ids | physical_ids   # for Boundary.contains

        # LogicalElement: manages -> Function, receives/sends -> LogicalElement
        for le in self.logical_elements:
            self._check_refs(le.id, "manages", le.manages, function_ids, "functions")
            self._check_refs(le.id, "receives", le.receives, logical_ids, "logical_elements")
            self._check_refs(le.id, "sends", le.sends, logical_ids, "logical_elements")

        # PhysicalElement: instantiates -> LogicalElement
        for pe in self.physical_elements:
            self._check_refs(pe.id, "instantiates", pe.instantiates, logical_ids, "logical_elements")

        # Allocation: function_id -> Function, logical_ids -> LogicalElement, physical_ids -> PhysicalElement
        for alloc in self.allocations:
            self._check_refs(
                f"allocation[{alloc.function_id}]", "function_id",
                [alloc.function_id], function_ids, "functions",
            )
            self._check_refs(
                f"allocation[{alloc.function_id}]", "logical_ids",
                alloc.logical_ids, logical_ids, "logical_elements",
            )
            self._check_refs(
                f"allocation[{alloc.function_id}]", "physical_ids",
                alloc.physical_ids, physical_ids, "physical_elements",
            )

        # Interface: lumai_side_owner / host_side_owner -> LogicalElement
        for intf in self.interfaces:
            self._check_refs(intf.id, "lumai_side_owner", [intf.lumai_side_owner], logical_ids, "logical_elements")
            self._check_refs(intf.id, "host_side_owner", [intf.host_side_owner], logical_ids, "logical_elements")

        # OperationalMode: predecessors / successors -> OperationalMode, active_elements -> LogicalElement
        for mode in self.modes:
            self._check_refs(mode.id, "predecessors", mode.predecessors, mode_ids, "modes")
            self._check_refs(mode.id, "successors", mode.successors, mode_ids, "modes")
            self._check_refs(mode.id, "active_elements", mode.active_elements, logical_ids, "logical_elements")

        # Boundary: contains -> LogicalElement OR PhysicalElement
        for b in self.boundaries:
            self._check_refs(b.id, "contains", b.contains, element_ids_union, "logical_elements")

        # Decision: mission_links — special-case TODO_xref tolerance (CONTEXT D-22, D-39).
        # Non-TODO_xref entries pass through unvalidated against schema (no Mission
        # Design catalogue here); Plan 28-08 layers a loader-level deferred check.
        # TODO_xref:... entries are intentionally accepted as opaque placeholders.
        for d in self.decisions:
            for link in d.mission_links:
                if not isinstance(link, str) or not link.strip():
                    raise ValueError(
                        f"Decision {d.id}.mission_links contains an empty or non-string entry: {link!r}"
                    )

        return self

    @staticmethod
    def _collect_unique_ids(collection_name: str, items: list[Any]) -> set[str]:
        """Build the set of IDs in a collection; raise on duplicates."""
        seen: set[str] = set()
        for item in items:
            if item.id in seen:
                raise ValueError(
                    f"Duplicate id {item.id!r} in collection {collection_name!r}"
                )
            seen.add(item.id)
        return seen

    @staticmethod
    def _check_refs(
        owner_id: str,
        field_name: str,
        references: list[str],
        valid_ids: set[str],
        collection_name: str,
    ) -> None:
        """Raise ValueError on any dangling reference in `references`.

        Decision.mission_links uses a separate path (TODO_xref tolerance),
        so it is NOT routed through this helper.
        """
        for ref in references:
            if ref not in valid_ids:
                raise ValueError(
                    f"Dangling reference in {owner_id}.{field_name}: {ref!r} not found in {collection_name}"
                )
