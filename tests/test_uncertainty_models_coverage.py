"""P32.T6 — Section-presence coverage check on data/uncertainty_models.yaml.

Companion to ``tests/test_uncertainty_models_loader.py`` (T2's loader-
behavior tests, which use tmp_path fixtures). These tests run against
the **production** YAML at ``data/uncertainty_models.yaml`` and serve as
a regression gate: if a section is accidentally deleted, an entry's
provenance becomes empty, or an OPEN entry forgets to name its closing
phase, this file fails.

Coverage covers four contracts:

  1. All 8 evo §7.5 sections present.
  2. Each section has at least one entry (no orphaned empty section).
  3. Every entry honours the catalogue-OPEN rule — CLOSED entries
     carry full provenance; OPEN entries carry a `pending` action
     naming a downstream phase by ID.
  4. ``legacy_flat()`` produces exactly the 6 pre-P32 baseline keys
     with the exact pre-migration numerical values (Phase 11/13).

Companion to:
  - docs/reference/archive/evolution_plan.md §7.5
  - docs/reference/archive/implementation_plan.md §5 / Phase 32
  - docs/reference/archive/EXECUTION.md P32.T6
"""
from __future__ import annotations

import re

import pytest

from analyses._uncertainty_models_loader import (
    DispersionsConfig,
    load_uncertainty_models,
)


# Sections required by docs/reference/archive/evolution_plan.md §7.5.
# Lifetime is intentionally NOT a section (it's a cross-reference to
# aerodynamic.cd + atmospheric.density at the consumer layer per P38).
_REQUIRED_SECTIONS: tuple[str, ...] = (
    "eip",
    "aerodynamic",
    "atmospheric",
    "mass_properties",
    "power",
    "thermal",
    "link_budget",
    "cost",
)


# Downstream phases that may legitimately be named in a `pending`
# action. P40 owns Ec pipeline; P47 owns system_design / ICD;
# P48 owns link margin; P49 owns cost UQ.
_DOWNSTREAM_PHASE_RE = re.compile(r"\bP(40|47|48|49)\b")


# Phase 11/13 baseline values preserved through legacy_flat().
_LEGACY_BASELINE: dict[str, float] = {
    "eip_fpa_sigma_deg":     0.3,
    "eip_velocity_sigma_ms": 50.0,
    "eip_altitude_sigma_km": 2.0,
    "mass_sigma_pct":        3.0,
    "cd_sigma_pct":          5.0,
    "density_sigma_pct":     15.0,
}


@pytest.fixture(scope="module")
def cfg() -> DispersionsConfig:
    """Load the production catalogue once per test module."""
    load_uncertainty_models.cache_clear()
    return load_uncertainty_models()


# ── Contract 1: section presence ──────────────────────────────────────


class TestSectionPresence:
    """Every section declared in evo §7.5 must exist on the production catalogue."""

    @pytest.mark.parametrize("section_name", _REQUIRED_SECTIONS)
    def test_section_attribute_exists(
        self, cfg: DispersionsConfig, section_name: str
    ) -> None:
        """The 8 evo §7.5 sections are all attributes on DispersionsConfig."""
        assert hasattr(cfg, section_name), (
            f"production catalogue missing required section '{section_name}' "
            f"declared in docs/reference/archive/evolution_plan.md §7.5"
        )

    @pytest.mark.parametrize("section_name", _REQUIRED_SECTIONS)
    def test_section_has_at_least_one_entry(
        self, cfg: DispersionsConfig, section_name: str
    ) -> None:
        """No section sits orphan-empty post-P32. Each carries at least 1 entry
        (closed or open). An empty section in production indicates either
        (a) a deletion regression or (b) a missing T4/T5 deliverable.
        """
        section = getattr(cfg, section_name)
        assert len(section) >= 1, (
            f"production catalogue section '{section_name}' is empty. "
            f"Every evo §7.5 section must carry at least one entry."
        )


# ── Contract 2: catalogue-OPEN rule on production entries ──────────────


class TestCatalogueOpenContract:
    """Every entry in the production catalogue honours the catalogue-OPEN rule.

    Schema enforces value/pending XOR at construction time (covered by
    T2 tests). These tests check the SEMANTIC rule for production data:
    CLOSED entries must carry non-empty provenance; OPEN entries must
    name a downstream phase by ID in the pending action.
    """

    def test_every_entry_has_nonempty_provenance(
        self, cfg: DispersionsConfig
    ) -> None:
        """Source + rationale are non-empty on every production entry.

        Pydantic's min_length=1 enforces this at parse time; this test
        documents the invariant at the production-data layer for grep-
        ability when a future engineer asks "do all entries carry
        provenance?"
        """
        for section_name in _REQUIRED_SECTIONS:
            section = getattr(cfg, section_name)
            for entry_name, entry in section.items():
                qualified = f"{section_name}.{entry_name}"
                assert entry.source, f"{qualified}: source is empty"
                assert entry.rationale, f"{qualified}: rationale is empty"

    def test_open_entries_pending_names_downstream_phase(
        self, cfg: DispersionsConfig
    ) -> None:
        """Every OPEN entry's `pending` action names a downstream phase
        (P40 / P47 / P48 / P49) by ID so the closure path is unambiguous.
        """
        open_entries: list[tuple[str, str, str]] = []
        for section_name in _REQUIRED_SECTIONS:
            section = getattr(cfg, section_name)
            for entry_name, entry in section.items():
                if entry.value is None:
                    assert entry.pending is not None, (
                        f"{section_name}.{entry_name}: catalogue-OPEN entry "
                        f"missing `pending` (Pydantic XOR should have caught "
                        f"this — investigate loader)."
                    )
                    open_entries.append(
                        (section_name, entry_name, entry.pending)
                    )

        # Every OPEN entry must name a downstream phase.
        for section_name, entry_name, pending in open_entries:
            assert _DOWNSTREAM_PHASE_RE.search(pending), (
                f"{section_name}.{entry_name}: pending action does not name "
                f"a downstream phase (P40 / P47 / P48 / P49). Got: {pending!r}"
            )

        # Sanity check: production catalogue carries OPEN entries (i.e.
        # this test isn't trivially passing because no entries are OPEN).
        assert open_entries, (
            "production catalogue carries no OPEN entries — either P32 has "
            "been over-populated with fabricated values, or the test loader "
            "has been mis-routed."
        )


# ── Contract 3: legacy_flat() preserves Phase 11/13 baseline ───────────


class TestLegacyBaselinePreserved:
    """The 6 Phase 11/13 baseline keys round-trip through legacy_flat()
    with identical numerical values. Gate G2 (existing EIP consumers
    continue to load and run) anchors on this invariant.
    """

    def test_legacy_flat_has_exactly_six_keys(
        self, cfg: DispersionsConfig
    ) -> None:
        """No new entries leak into legacy_flat() projection."""
        flat = cfg.legacy_flat()
        assert set(flat.keys()) == set(_LEGACY_BASELINE.keys()), (
            f"legacy_flat() key set drift detected.\n"
            f"  Expected: {sorted(_LEGACY_BASELINE.keys())}\n"
            f"  Actual:   {sorted(flat.keys())}\n"
            f"If a new entry must project to a legacy key, update "
            f"_LEGACY_PROJECTION in analyses/_uncertainty_models_loader.py "
            f"and this baseline."
        )

    @pytest.mark.parametrize(
        ("legacy_key", "expected_value"),
        sorted(_LEGACY_BASELINE.items()),
    )
    def test_legacy_value_matches_phase_13_baseline(
        self, cfg: DispersionsConfig, legacy_key: str, expected_value: float
    ) -> None:
        """Each of the 6 baseline keys produces its pre-migration value
        with exact equality (float, not approx — these are stored values,
        not computed).
        """
        flat = cfg.legacy_flat()
        assert flat[legacy_key] == expected_value, (
            f"{legacy_key}: legacy_flat() value drifted from Phase 13 "
            f"baseline. Expected {expected_value}, got {flat[legacy_key]}. "
            f"If intentional, update both data/uncertainty_models.yaml AND "
            f"the _LEGACY_BASELINE in this test file."
        )


# ── Contract 4: known-good population counts ──────────────────────────


class TestExpectedPopulation:
    """Post-P32 catalogue carries known-good entry counts per section.

    These counts shift legitimately when new sigmas are added (e.g. a
    P47 follow-up closes mass_properties.cg_offset and adds
    cg_offset_x/y/z entries). When that happens, update the expected
    counts below — the test failure is the change-detector.
    """

    def test_total_entry_count(self, cfg: DispersionsConfig) -> None:
        """Total entry count remains 19 (post-P49)."""
        total = sum(len(getattr(cfg, s)) for s in _REQUIRED_SECTIONS)
        assert total == 19, (
            f"production catalogue entry count drifted from P32.T5 baseline "
            f"(19 entries). Got {total}. If intentional, update this test."
        )

    def test_closed_open_split(self, cfg: DispersionsConfig) -> None:
        """11 closed + 8 open after P48/P49 first-pass population."""
        closed = sum(
            sum(1 for e in getattr(cfg, s).values() if e.value is not None)
            for s in _REQUIRED_SECTIONS
        )
        opened = sum(
            sum(1 for e in getattr(cfg, s).values() if e.value is None)
            for s in _REQUIRED_SECTIONS
        )
        assert closed == 11, f"expected 11 CLOSED entries, got {closed}"
        assert opened == 8, f"expected 8 OPEN entries, got {opened}"
