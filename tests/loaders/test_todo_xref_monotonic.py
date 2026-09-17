"""Phase 28 / Plan 09 — TODO_xref baseline + monotonic-decrease invariant (CONTEXT D-39).

CONTEXT D-22 + D-39 invariant:
  Every DJF decision (DJ-01..DJ-12) carries at least one TODO_xref placeholder
  in its ``mission_links`` list when the cross-referenced Mission Design driver
  ID does not yet exist in ``data/catalogue/mission/M*/``. The TODO_xref placeholder
  unblocks DJF authoring (Phase 28 doesn't depend on Mission Design driver IDs
  being complete) while leaving a structured trail that the loader logs as
  warnings and that future phases can retire.

This file is the contract for the monotonic-decrease invariant:
  - ``PHASE_28_TODO_XREF_BASELINE`` records the live count at Phase 28 close.
  - Phase 29+ test files import this constant and assert their measured count
    ``<= PHASE_28_TODO_XREF_BASELINE`` — proving each phase retires at least as
    many TODO_xref placeholders as it adds.
  - If ANY later phase legitimately edits Phase 28's decisions.yaml (e.g. to add
    or retire a TODO_xref), the test ``test_baseline_records_at_module_top``
    fires and forces the contributor to update the constant explicitly — making
    the baseline change an audit event, not a silent drift.

CI fails loudly on any TODO_xref leak across phase boundaries; this is the
structural defence against a class of bug that human review tends to miss
(an extra placeholder slipping into a later phase's decisions.yaml is invisible
in diff).
"""
from __future__ import annotations

from pathlib import Path

import yaml


_DECISIONS_YAML = Path(__file__).resolve().parents[2] / "data/catalogue/system/M1/decisions.yaml"
_TODO_XREF_PREFIX = "TODO_xref:"


# ── Phase 28 baseline count ──────────────────────────────────────────────
# Live count at Phase 28 close (2026-06-04). Computed via _count_todo_xrefs().
# Phase 29+ tests MUST import this constant and assert their measured count is
# less than or equal to it. CI fails on any monotonic-decrease violation.
#
# If a later phase LEGITIMATELY edits this file's count (i.e. Phase 28's
# decisions.yaml is re-authored), update this constant in the same commit; the
# ``test_baseline_records_at_module_top`` test below fires otherwise.
PHASE_28_TODO_XREF_BASELINE: int = 22


# ── Phase 29 baseline count ──────────────────────────────────────────────
# Phase 29 added Decision.category as a required enum field (Plan 29-01) and
# backfilled the existing 12 M1 decisions with categories. It did NOT author
# new decisions, so the live TODO_xref count must equal the Phase 28 baseline.
#
# Per CONTEXT D-39 monotonic-decrease invariant: each subsequent phase's
# count must be ``<= PHASE_28_TODO_XREF_BASELINE``. Phase 30+ may retire
# TODO_xref placeholders (count goes DOWN); never up.
#
# Pinned by Plan 29-10 executor via _count_todo_xrefs() at close time.
PHASE_29_TODO_XREF_BASELINE: int = 22


def _count_todo_xrefs() -> int:
    """Count every ``TODO_xref:`` placeholder in M1's decisions.yaml mission_links."""
    data = yaml.safe_load(_DECISIONS_YAML.read_text())
    return sum(
        1
        for d in data["decisions"]
        for link in d["mission_links"]
        if link.startswith(_TODO_XREF_PREFIX)
    )


class TestPhase28TodoXrefBaseline:
    def test_baseline_count_at_least_twelve(self) -> None:
        """CONTEXT D-22 invariant: every DJ-XX has >= 1 TODO_xref in Phase 28.

        Twelve is the floor (12 decisions x 1 link each minimum); the actual
        baseline can be higher when decisions link to multiple drivers.
        """
        cnt = _count_todo_xrefs()
        assert cnt >= 12, (
            f"TODO_xref count {cnt} below Phase 28 floor (12). At least one "
            f"DJ-XX decision is missing its TODO_xref placeholder — see CONTEXT D-22."
        )

    def test_baseline_records_at_module_top(self) -> None:
        """The PHASE_28_TODO_XREF_BASELINE module constant must equal the live count.

        Drift here is an audit signal: either Phase 28's decisions.yaml was
        legitimately edited (update the constant in the same commit) or an
        unrelated change accidentally touched it (revert).
        """
        live = _count_todo_xrefs()
        assert PHASE_28_TODO_XREF_BASELINE == live, (
            f"PHASE_28_TODO_XREF_BASELINE = {PHASE_28_TODO_XREF_BASELINE} "
            f"!= live count {live}. If Phase 28's decisions.yaml was "
            f"legitimately edited, update the constant in this file to {live}."
        )

    def test_baseline_is_positive(self) -> None:
        """The baseline constant must be > 0 — a zero count means TODO_xref tracking
        was lost (the loader / catalogue / both were rewritten without updating
        this test). A zero baseline would silently permit any Phase 29+ to add
        arbitrary TODO_xrefs since ``cnt <= 0`` is vacuous for cnt >= 0.
        """
        assert PHASE_28_TODO_XREF_BASELINE > 0, (
            "PHASE_28_TODO_XREF_BASELINE must be strictly positive to be a "
            "meaningful upper bound for Phase 29+ monotonic-decrease assertions."
        )


class TestPhase29TodoXrefBaseline:
    """Phase 29 monotonic-decrease gate (CONTEXT D-39).

    Phase 29 did not author new decisions; it only added the Decision.category
    field. The live TODO_xref count must equal the Phase 28 baseline. Any
    drift (count went up) is a regression; any drift (count went down) means
    a later phase retired some placeholders and PHASE_29_TODO_XREF_BASELINE
    must be updated to match.
    """

    def test_phase_29_baseline_monotonic_decrease(self) -> None:
        """Phase 29 live count must be <= the Phase 28 baseline AND must equal
        the pinned PHASE_29_TODO_XREF_BASELINE constant. Strict-equality with
        Phase 28 baseline is expected since Phase 29 did not author decisions.
        """
        live = _count_todo_xrefs()
        assert live <= PHASE_28_TODO_XREF_BASELINE, (
            f"Phase 29 TODO_xref count {live} > Phase 28 baseline "
            f"{PHASE_28_TODO_XREF_BASELINE} — monotonic-decrease invariant "
            f"violated (CONTEXT D-39)."
        )
        assert PHASE_29_TODO_XREF_BASELINE == live, (
            f"PHASE_29_TODO_XREF_BASELINE constant ({PHASE_29_TODO_XREF_BASELINE}) "
            f"!= live count ({live}); update the constant in the same commit."
        )

    def test_phase_29_baseline_equals_phase_28(self) -> None:
        """Sanity check — Phase 29 added no decisions, so the baselines match."""
        assert PHASE_29_TODO_XREF_BASELINE == PHASE_28_TODO_XREF_BASELINE, (
            f"Phase 29 baseline ({PHASE_29_TODO_XREF_BASELINE}) should equal "
            f"Phase 28 baseline ({PHASE_28_TODO_XREF_BASELINE}) — Plan 29-01 "
            f"only added the category field, no new decisions were authored."
        )
