"""Structural invariants for the evidence-projection layer (Arc A2).

`docs/ARCHITECTURE.md` states two boundaries for
`process/platform/api/**` that nothing enforced:

  1. "projections are read-only over evidence; no projection re-derives physics"
  2. system.md cross-cutting principle 6: "Catalogue-first data model. Catalogue
     files are typed computation inputs" — a number a reviewer may cite belongs
     in a sourced, hash-anchored catalogue entry, not in a module constant.

Both had drifted, because a boundary asserted only in prose cannot fail. These
tests are the repo's "invariants are tests, not comments" rule applied to them.

They are deliberately **ratchets, not clean-ups**. Each freezes the violations
that exist today in an explicit, justified inventory. Adding a new one fails;
removing one requires updating the inventory in the same change.

**Arc B2 emptied `_EVIDENCE_INPUTS`.** Five of the eight values moved into
`data/catalogue/**` (see `_RELOCATED_TO_CATALOGUE`); the other three were not
evidence at all and are quarantined in `_MODELLING_ARTEFACTS`. The assertion is now
that the set stays empty — a new uncited number in the projection layer is a
regression, not a backlog item.
"""

from __future__ import annotations

import ast
import pathlib

API_DIR = pathlib.Path(__file__).resolve().parents[2] / "process" / "platform" / "api"

# ── Inventory 1: module-level constants ───────────────────────────────────────
#
# Values a technical review board could be asked to defend, sitting in code with
# no provenance. Empty since Arc B2, and intended to stay that way: an entry here
# is a regression to fix, not a backlog to work through.
_EVIDENCE_INPUTS: set[str] = set()

# Not evidence, and not infrastructure either: fixed multipliers keyed on which UQ
# *display mode* the user selected, so the same scenario renders a different cost,
# schedule or margin depending on a view setting.
#
# Arc B2 deliberately did NOT catalogue these. No primary source could exist for an
# invented multiplier, and putting one in sourced-shaped fields would make it read
# as defensible. They are named for what they are and quarantined here instead.
#
# Tracked as TD-053: a display mode should not silently rescale an evidence figure.
# Wave 3's two-edge cost band is the replacement — it derives a band from inputs
# rather than scaling an output. This category should end up empty.
_MODELLING_ARTEFACTS = {
    "_UQ_MODE_COST_DISPLAY_SCALARS",
    "_UQ_MODE_SCHEDULE_DISPLAY_SCALARS",
    "_UQ_MODE_MARGIN_DISPLAY_SCALARS",
}

# Relocated by Arc B2. Kept as the audit trail for what the inventory used to hold:
# each entry names where the value went, so a reader can find what now carries its
# provenance.
_RELOCATED_TO_CATALOGUE = {
    # Was the literal ("HARLEM", "ZURAM", "ASTERM", "P50") — a four-item subset of
    # the nine materials in the TPS catalogue, with no recorded criterion for why
    # those four. Now derived from the `l1_available: true` flag the catalogue
    # already carries, which reproduces the same four in the same order. Adding an
    # L1 material to the catalogue now surfaces it as a candidate, rather than
    # requiring a matching code edit that nothing would have prompted.
    "_TPS_MATERIAL_CANDIDATES": "data/catalogue/tps/ablative_materials.yaml",
    # Launch economics and the hosted all-up anchor. Values are unchanged — the
    # Programme board renders what it rendered before — but each figure now carries
    # a `source` and `is_placeholder: true`, so the absence of a citation is
    # recorded in the data rather than being invisible in code. Loading is strict:
    # a missing anchor raises rather than defaulting, because a silent fallback is
    # how an uncited number became indistinguishable from a sourced one.
    "_LAUNCH_COST_PER_KG_LOW_GBP": "data/catalogue/programme/cost_anchors.yaml",
    "_LAUNCH_COST_PER_KG_HIGH_GBP": "data/catalogue/programme/cost_anchors.yaml",
    "_HOSTED_ALL_UP_ANCHOR_GBP": "data/catalogue/programme/cost_anchors.yaml",
    "_HOSTED_ALL_UP_ANCHOR_HALF_RANGE_GBP": "data/catalogue/programme/cost_anchors.yaml",
}

# Genuinely code-level: runtime tuning and contract vocabulary. These are not
# evidence and do not belong in a catalogue.
_INFRASTRUCTURE = {
    # Filesystem location used only to resolve the bundled campaign artifact. It
    # is deployment wiring, never an engineering input or projection value.
    "_PROJECT_ROOT",
    "_SCENARIO_SWITCH_CACHE_TTL_SECONDS",
    "_SCENARIO_SWITCH_CACHE_MAX_ENTRIES",
    "_SENSITIVITY_CACHE_TTL_SECONDS",
    "_SENSITIVITY_CACHE_MAX_ENTRIES",
    # Enum vocabularies mirroring the typed v2 contract.
    "_VALID_COMPATIBILITY_STATES",
    "_VALID_TIMING_BASIS",
    "_VALID_UQ_MODES",
    # Presentation only.
    "_STATION_COLORS",
    # The reach below which a P5 deployment gate is reported as carrying unused
    # margin (OED evidence UX U1, plan §4). Presentation, not evidence: it never
    # enters a computed figure and no reviewer would cite it as a mission input.
    # It decides only whether a derived caveat *sentence* is worth showing, and
    # the percentages inside that sentence are computed from the record either
    # way. Kept module-level and named rather than inlined as a local, so the
    # editorial choice stays visible to this gate instead of hiding from it.
    "_DEPLOYMENT_SLACK_THRESHOLD",
}

# ── Inventory 2: kernel imports from the projection layer ─────────────────────
#
# Split by whether the import re-derives physics at projection time (a boundary
# violation) or reads declared metadata/catalogue accessors (defensible).
# Keyed by imported module, NOT by the file doing the importing. The invariant is
# a property of the *layer* ("no projection re-derives physics"); which module
# inside the layer holds the import is an implementation detail, and Arc B1
# deliberately churns that. Filename keys made this test fail on pure code moves
# that could not possibly affect the invariant.
_PHYSICS_AT_PROJECTION_TIME = {
    "analyses.astrodynamics.orbit",
    "analyses.comms.data_budget",
    "analyses.astrodynamics.visibility",
    "analyses.astrodynamics.orbital_decay",
}

_METADATA_ACCESSORS = {
    "analyses.structures.entry_tps_fidelity",
    "analyses.thermal.thermal_fidelity",
    "analyses.thermal_orbital",
}


def _api_modules() -> list[pathlib.Path]:
    mods = sorted(p for p in API_DIR.rglob("*.py") if "__pycache__" not in str(p))
    assert mods, f"no API modules found under {API_DIR}"
    return mods


def _is_constant_name(name: str) -> bool:
    return name.lstrip("_").isupper()


def _holds_literal_data(node: ast.expr | None) -> bool:
    """True if the value embeds numeric literals or is a collection of strings."""
    if node is None:
        return False
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, (int, float)) and not isinstance(sub.value, bool):
            return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and node.elts:
        return all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts)
    return False


def _declared_constants() -> dict[str, str]:
    """Module-level data constants in the API layer, mapped to their file."""
    found: dict[str, str] = {}
    for path in _api_modules():
        tree = ast.parse(path.read_text())
        for node in tree.body:
            targets: list[str] = []
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
                value = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target.id]
                value = node.value
            else:
                continue
            for name in targets:
                if _is_constant_name(name) and _holds_literal_data(value):
                    found[name] = path.name
    return found


def _analyses_imports() -> set[str]:
    """Every `analyses.*` module the projection layer imports, layer-wide."""
    modules: set[str] = set()
    for path in _api_modules():
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("analyses"):
                modules.add(node.module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("analyses"):
                        modules.add(alias.name)
    return modules


def test_no_unclassified_data_constants_in_api_layer() -> None:
    """Every data constant in the projection layer is explicitly classified.

    This is the gate that stops the drift recurring: a new hardcoded number in
    `process/platform/api/**` cannot land without a deliberate decision about
    whether it is evidence (catalogue) or infrastructure (code).
    """
    found = _declared_constants()
    classified = _EVIDENCE_INPUTS | _INFRASTRUCTURE | _MODELLING_ARTEFACTS
    unclassified = {name: mod for name, mod in found.items() if name not in classified}
    assert not unclassified, (
        "Unclassified module-level data constants in the evidence-projection layer: "
        f"{unclassified}. Either relocate the value to data/catalogue/** with "
        "source/version/hash provenance (if a reviewer could be asked to defend it), "
        "or add it to _INFRASTRUCTURE (runtime tuning or contract vocabulary) or "
        "_MODELLING_ARTEFACTS (a value no source could ever justify) with a reason. "
        "See docs/ARCHITECTURE.md principle 6."
    )


def test_evidence_input_constants_do_not_grow() -> None:
    """The uncited-evidence backlog may shrink, never grow.

    Arc B2 relocates these to the catalogue. Until then this pins the count so
    the layer cannot accumulate more uncited numbers.
    """
    found = set(_declared_constants())
    still_present = _EVIDENCE_INPUTS & found
    unexpected = found - _EVIDENCE_INPUTS - _INFRASTRUCTURE - _MODELLING_ARTEFACTS
    assert not unexpected, f"new unclassified constants: {sorted(unexpected)}"
    assert still_present <= _EVIDENCE_INPUTS, "inventory drifted"
    assert still_present == set(), (
        f"uncited evidence constants are back in the projection layer: "
        f"{sorted(still_present)}. Arc B2 emptied this set; a value a review board "
        "could be asked to defend belongs in data/catalogue/** with provenance."
    )


def test_relocated_constants_have_not_come_back() -> None:
    """A value moved to the catalogue must not reappear as a code literal.

    Without this, an Arc B2 relocation could be silently undone by a later change
    reintroducing the constant. The shrinking inventory above would not notice: it
    only counts what is still listed as uncited.
    """
    found = set(_declared_constants())
    returned = sorted(name for name in _RELOCATED_TO_CATALOGUE if name in found)
    assert not returned, (
        "these were relocated to the catalogue by Arc B2 and have reappeared as code "
        f"literals: {returned}. Their provenance now lives in "
        f"{ {name: _RELOCATED_TO_CATALOGUE[name] for name in returned} } - read the "
        "value from there instead of restating it."
    )


def test_projection_layer_does_not_add_physics_derivation() -> None:
    """No new physics is computed at projection time.

    domains.md: "no projection re-derives physics". Four such imports predate
    this test and are frozen in `_PHYSICS_AT_PROJECTION_TIME`; the metadata and
    catalogue accessors in `_METADATA_ACCESSORS` are defensible reads. Anything
    else is a new violation.

    Scope is the whole projection layer, not a single file — see the note on the
    inventories above.
    """
    imported = _analyses_imports()
    allowed = _PHYSICS_AT_PROJECTION_TIME | _METADATA_ACCESSORS
    added = imported - allowed
    assert not added, (
        f"new analyses imports in the projection layer: {sorted(added)}. A projection "
        "must read evidence from the result store, not recompute it. If this is a "
        "declared-metadata accessor rather than a computation, add it to "
        "_METADATA_ACCESSORS with a one-line justification."
    )
    stale = _PHYSICS_AT_PROJECTION_TIME - imported
    assert not stale, (
        f"these physics-at-projection-time imports are gone: {sorted(stale)} — "
        "remove them from _PHYSICS_AT_PROJECTION_TIME to lock in the improvement."
    )


# ── Arc B1: guard against duplicate module-level definitions ──────────────────


def test_no_duplicate_module_level_definitions() -> None:
    """No name is defined twice at module level in the projection layer.

    Arc B1 found `_closure_status_rank` defined **twice** in `api/app.py` with
    *different* semantics: a 4-level ranking (0-3, keyed on `AnalysisStatus`) that
    was silently dead, and a 7-level ranking (0-6, including `unsupported`,
    `not_run`, `not_applicable`) that won because it came later in the file.

    Anyone reading the first definition would have drawn the wrong conclusion about
    how closure statuses order, and moving either one changes which is live — the
    decomposition nearly flipped it. Python accepts the shadowing silently, so this
    is the only thing that would catch a recurrence.
    """
    duplicates: dict[str, list[str]] = {}
    for path in _api_modules():
        seen: dict[str, int] = {}
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                seen[node.name] = seen.get(node.name, 0) + 1
        repeated = sorted(name for name, count in seen.items() if count > 1)
        if repeated:
            duplicates[path.name] = repeated
    assert not duplicates, (
        f"module-level names defined more than once: {duplicates}. Python silently "
        "keeps the last definition, so the earlier one is dead code that reads as "
        "live. Delete the dead definition rather than leaving both."
    )


def test_closure_status_rank_is_the_seven_level_ordering() -> None:
    """Pin the ranking that was ambiguous, so a future move cannot flip it.

    These are the values of the definition that was actually live before Arc B1.
    """
    from process.platform.api._support import _closure_status_rank

    assert _closure_status_rank("failed") == 6
    assert _closure_status_rank("blocked") == 5
    assert _closure_status_rank("warning") == 4
    assert _closure_status_rank("unsupported") == 3
    assert _closure_status_rank("not_run") == 2
    assert _closure_status_rank("not_applicable") == 1
    assert _closure_status_rank("valid") == 0
    # Unknown statuses rank as not_run, not as valid: an unrecognised state must
    # never sort as though it were clean evidence.
    assert _closure_status_rank("something_unrecognised") == 2


# ── Arc B1: one definition per name across the projection layer ───────────────


def _module_level_bindings(path: pathlib.Path) -> list[str]:
    """Names bound at module level: functions, classes and assignments."""
    names: list[str] = []
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names.extend(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return names


def test_no_duplicate_definitions_within_a_module() -> None:
    """Python keeps the last definition silently, so the earlier one is dead code.

    Arc B1 found `_closure_status_rank` defined twice in api/app.py with
    *different* semantics — a 4-level ranking that was dead and a 7-level ranking
    that won because it came later. Anyone reading the first would have drawn the
    wrong conclusion, and moving either one flips which is live.
    """
    duplicates: dict[str, list[str]] = {}
    for path in _api_modules():
        counts: dict[str, int] = {}
        for name in _module_level_bindings(path):
            counts[name] = counts.get(name, 0) + 1
        repeated = sorted(n for n, c in counts.items() if c > 1)
        if repeated:
            duplicates[path.name] = repeated
    assert not duplicates, (
        f"module-level names defined more than once: {duplicates}. Delete the dead "
        "definition rather than leaving both."
    )


def test_no_constant_is_defined_in_two_modules() -> None:
    """A constant belongs to exactly one module in the layer.

    This guard exists because the Arc B1 decomposition *introduced* the very
    problem it now prevents: the extraction copied api/app.py's header into every
    new module, duplicating all fourteen module-level constants into nine files —
    including two pieces of mutable cache state, where divergent copies would mean
    silently separate caches.

    The earlier version of this test could not see it: it compared the *set* of
    constant names against an inventory, so nine copies of a name looked exactly
    like one. Occurrence-aware now.

    It also matters for Arc B2: relocating the uncited economic constants to the
    catalogue is a single-site edit only while there is a single site.
    """
    owners: dict[str, list[str]] = {}
    for path in _api_modules():
        for name in _module_level_bindings(path):
            if name.lstrip("_").isupper() or name.startswith("_sensitivity_cache"):
                owners.setdefault(name, []).append(path.name)
    shared = {name: mods for name, mods in owners.items() if len(mods) > 1}
    assert not shared, (
        f"constants defined in more than one module: {shared}. Move the definition to "
        "api/_constants.py and import it, so there is one source of truth (and one "
        "place for Arc B2 to relocate it from)."
    )
