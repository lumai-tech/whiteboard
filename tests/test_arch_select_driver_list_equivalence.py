"""P35.Bundle-B entry gate — applies_to_architectures ⇄ _NA_RULES equivalence.

The Driver Closure Table's "which architecture cells get N/A or INFEASIBLE"
behaviour is encoded in two places after P35.Bundle-A:

  1. `process.arch_select._NA_RULES` — per-(arch, driver) override map
     carrying a reason string + a Literal status (INFEASIBLE | N/A).
     STAYS in code per the §14.9.1 algorithmic-dispatch carve-out.

  2. `Driver.applies_to_architectures` field in
     `data/regulatory/checklist.yaml` — list of architectures where the
     driver IS meaningful (i.e. NOT excluded by _NA_RULES).

These two must agree bidirectionally:

  - Every (arch, driver) pair in _NA_RULES must be EXCLUDED from that
    driver's applies_to_architectures.
  - Every (arch, driver) pair NOT in _NA_RULES (for the 5 canonical
    architectures × 15 drivers) must be INCLUDED in that driver's
    applies_to_architectures.

This test is the BUNDLE B ENTRY GATE. If it fails, the bug is in
Bundle A's YAML content, NOT in the (not yet written) Bundle B
migration. Run-and-fix before touching any callsite — keeps signal
clean per §14.9.2 tiered validation.

Companion to:
  - docs/reference/archive/implementation_plan.md §5 / Phase 35
  - docs/reference/archive/EXECUTION.md P35.Bundle-B
"""
from __future__ import annotations

from itertools import product

from analyses.regulatory.driver_list import (
    clear_driver_list_cache,
    load_driver_list,
)
from process.arch_select import _NA_RULES, DRIVER_GROUPS

# The canonical 5-architecture set (matches the regulatory loader's
# canonical set in analyses/regulatory/driver_list.py).
_CANONICAL_ARCHS: frozenset[str] = frozenset({
    "stage_ride",
    "hosted_cubelab_iod",
    "free_flyer_tug",
    "free_flyer_bus",
    "free_flyer_inhouse",
})


def _all_drivers_from_groups() -> frozenset[str]:
    """Flatten DRIVER_GROUPS to the 15-driver set."""
    return frozenset(d for drivers in DRIVER_GROUPS.values() for d in drivers)


class TestAppliesToVsNaRulesEquivalence:
    """Bidirectional equivalence between Driver.applies_to_architectures
    (catalogue truth post-P35.Bundle-A) and _NA_RULES (algorithmic truth
    in arch_select.py, untouched by P35).

    Run-and-green this test BEFORE any callsite migration. A failure
    here indicates a Bundle A YAML content bug, not a Bundle B
    migration bug — keeps debug signal clean.
    """

    def setup_method(self) -> None:
        clear_driver_list_cache()

    def test_na_rules_excluded_from_applies_to(self) -> None:
        """Every (arch, driver) in _NA_RULES must be EXCLUDED from that
        driver's applies_to_architectures.

        Direction: _NA_RULES → applies_to_architectures.
        """
        drivers_by_id = {d.id: d for d in load_driver_list()}
        for (arch, driver_id), (reason, status) in _NA_RULES.items():
            driver = drivers_by_id.get(driver_id)
            assert driver is not None, (
                f"_NA_RULES references unknown driver '{driver_id}' "
                f"(arch={arch!r}, status={status!r}). Bundle A coverage "
                f"gap — every driver in _NA_RULES must be in the "
                f"catalogue's 15-driver set."
            )
            assert arch not in driver.applies_to_architectures, (
                f"Driver '{driver_id}': _NA_RULES says arch '{arch}' is "
                f"{status} ({reason!r}) — but applies_to_architectures "
                f"includes '{arch}'. Bundle A catalogue bug: remove "
                f"'{arch}' from this driver's applies_to_architectures."
            )

    def test_applies_to_complete_against_5x15_minus_na_rules(self) -> None:
        """Every (arch, driver) pair NOT in _NA_RULES must be INCLUDED in
        that driver's applies_to_architectures.

        Direction: 5×15 grid − _NA_RULES → applies_to_architectures.
        """
        drivers = load_driver_list()
        drivers_by_id = {d.id: d for d in drivers}
        all_driver_ids = _all_drivers_from_groups()

        # Every driver in DRIVER_GROUPS must be in the catalogue.
        catalogue_ids = set(drivers_by_id)
        assert all_driver_ids == catalogue_ids, (
            f"DRIVER_GROUPS ⇄ catalogue driver-ID set mismatch.\n"
            f"  In DRIVER_GROUPS but not catalogue: "
            f"{sorted(all_driver_ids - catalogue_ids)}\n"
            f"  In catalogue but not DRIVER_GROUPS: "
            f"{sorted(catalogue_ids - all_driver_ids)}"
        )

        na_pairs = set(_NA_RULES.keys())
        for arch, driver_id in product(_CANONICAL_ARCHS, all_driver_ids):
            if (arch, driver_id) in na_pairs:
                continue  # _NA_RULES exclusion — covered by the reverse test
            driver = drivers_by_id[driver_id]
            assert arch in driver.applies_to_architectures, (
                f"Driver '{driver_id}': arch '{arch}' is NOT in "
                f"_NA_RULES (so it should be a meaningful cell) — but "
                f"applies_to_architectures does NOT include '{arch}'. "
                f"Bundle A catalogue bug: add '{arch}' to this driver's "
                f"applies_to_architectures."
            )

    def test_applies_to_archs_are_canonical(self) -> None:
        """Catalogue's applies_to_architectures lists only contain
        architectures from the canonical 5-set. Defends against typo
        regressions in checklist.yaml (the schema validator catches
        this at load time, but the test pins the invariant explicitly).
        """
        for d in load_driver_list():
            invalid = set(d.applies_to_architectures) - _CANONICAL_ARCHS
            assert not invalid, (
                f"Driver '{d.id}' applies_to_architectures contains "
                f"non-canonical entries: {sorted(invalid)}. Valid set: "
                f"{sorted(_CANONICAL_ARCHS)}."
            )

    def test_na_rules_only_covers_canonical_archs(self) -> None:
        """Sanity — _NA_RULES doesn't reference architectures outside
        the canonical 5-set either. Defends against an arch_select.py
        regression that would shadow the catalogue truth.
        """
        for (arch, driver_id), _ in _NA_RULES.items():
            assert arch in _CANONICAL_ARCHS, (
                f"_NA_RULES has entry for non-canonical arch '{arch}' "
                f"(driver={driver_id!r}). Valid set: "
                f"{sorted(_CANONICAL_ARCHS)}."
            )
