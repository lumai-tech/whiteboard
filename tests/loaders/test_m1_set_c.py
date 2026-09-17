"""Phase 28 / Plan 07 — M1 Set C (decisions) loader tests.

Validates DJF §4.1–§4.12 transcription quality + cite.source_sha matches live DJF +
establishes baseline TODO_xref count for Plan 28-09 monotonic gate.

Notes on the Set-B-dependent integration test (CONTEXT D-22 + wave-3 coupling):
    `TestFullM1Architecture` requires all 8 M1 catalogue files on disk (Sets A + B + C).
    Plan 28-07's frontmatter declares depends_on: [28-01, 28-05] but NOT 28-06 — yet the
    integration assertion requires Set B (physical_elements, allocations, interfaces,
    modes, boundaries) authored by Plan 28-06. Wave-3 siblings (28-05, 28-06, 28-07)
    are independent file authors; Plan 28-09 is the explicit integration close-out.
    To avoid blocking Plan 28-07 close on Plan 28-06 not yet being landed, the
    full-architecture integration test is guarded with a file-existence skipif so it
    activates automatically once 28-06's files appear. See 28-07-SUMMARY.md for the
    deviation record (Rule 3 — auto-fix blocking issue).
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
import yaml

from schema.system_architecture_schema import (
    Decision,
    SystemArchitecture,
)


_DECISIONS_YAML = Path("data/catalogue/system/M1/decisions.yaml")
_M1_DIR = Path("data/catalogue/system/M1")
_DJF_PATH = Path("lumai-m1-design-justification-file.md")

_EXPECTED_IDS = [f"DJ-{i:02d}" for i in range(1, 13)]   # DJ-01..DJ-12

_TODO_XREF_PREFIX = "TODO_xref:"

# Set B files authored by Plan 28-06; this plan's integration test only runs
# when they exist on disk (see module docstring for rationale).
_SET_B_FILES = [
    _M1_DIR / "physical_elements.yaml",
    _M1_DIR / "allocations.yaml",
    _M1_DIR / "interfaces.yaml",
    _M1_DIR / "modes.yaml",
    _M1_DIR / "boundaries.yaml",
]
_SET_B_PRESENT = all(p.is_file() for p in _SET_B_FILES)


def _djf_sha_prefix() -> str:
    if not _DJF_PATH.is_file():
        pytest.skip(
            "Missing lumai-m1-design-justification-file.md; "
            "skipping live DJF cite-sha/structure checks."
        )
    return hashlib.sha256(_DJF_PATH.read_bytes()).hexdigest()[:16]


@pytest.fixture(scope="module")
def decisions_data() -> dict:
    return yaml.safe_load(_DECISIONS_YAML.read_text())


@pytest.fixture(scope="module")
def all_m1_yaml() -> dict:
    files = {
        "functions": _M1_DIR / "functions.yaml",
        "logical_elements": _M1_DIR / "logical_elements.yaml",
        "physical_elements": _M1_DIR / "physical_elements.yaml",
        "allocations": _M1_DIR / "allocations.yaml",
        "interfaces": _M1_DIR / "interfaces.yaml",
        "modes": _M1_DIR / "modes.yaml",
        "boundaries": _M1_DIR / "boundaries.yaml",
        "decisions": _M1_DIR / "decisions.yaml",
    }
    return {k: yaml.safe_load(p.read_text())[k] for k, p in files.items()}


class TestFileShape:
    def test_file_exists(self) -> None:
        assert _DECISIONS_YAML.is_file()

    def test_twelve_entries(self, decisions_data: dict) -> None:
        assert len(decisions_data["decisions"]) == 12

    def test_ids_match_dj_01_through_dj_12(self, decisions_data: dict) -> None:
        ids = sorted(d["id"] for d in decisions_data["decisions"])
        assert ids == sorted(_EXPECTED_IDS)


class TestAllFrozen:
    def test_status_frozen_for_all(self, decisions_data: dict) -> None:
        for d in decisions_data["decisions"]:
            assert d["status"] == "frozen", f"{d['id']} status is {d['status']!r}; expected 'frozen'"


class TestRejectedAlternatives:
    def test_every_decision_has_rejected(self, decisions_data: dict) -> None:
        for d in decisions_data["decisions"]:
            assert len(d["rejected_alternatives"]) >= 1, f"{d['id']} has no rejected_alternatives"

    def test_rejected_has_description_and_why(self, decisions_data: dict) -> None:
        for d in decisions_data["decisions"]:
            for ra in d["rejected_alternatives"]:
                assert ra.get("description"), f"{d['id']} rejected_alternative missing description"
                assert ra.get("why_rejected"), f"{d['id']} rejected_alternative missing why_rejected"


class TestRequiredEvidence:
    def test_every_decision_has_evidence(self, decisions_data: dict) -> None:
        for d in decisions_data["decisions"]:
            assert len(d["required_evidence"]) >= 1, f"{d['id']} has no required_evidence"


class TestMissionLinks:
    def test_every_decision_has_mission_links(self, decisions_data: dict) -> None:
        """CONTEXT D-22: every decision MUST have at least one mission_links entry."""
        for d in decisions_data["decisions"]:
            assert len(d["mission_links"]) >= 1, (
                f"{d['id']} has no mission_links entries — CONTEXT D-22 violated"
            )


class TestTodoXrefBaseline:
    def test_todo_xref_count_logged(self, decisions_data: dict) -> None:
        """Baseline TODO_xref count — Plan 28-09 monotonically-decreasing gate keys on this."""
        total = 0
        per_decision: dict[str, int] = {}
        for d in decisions_data["decisions"]:
            cnt = sum(1 for link in d["mission_links"] if link.startswith(_TODO_XREF_PREFIX))
            per_decision[d["id"]] = cnt
            total += cnt
        print(f"\nTODO_xref baseline (Phase 28 / Plan 07): total={total}, per-decision={per_decision}")
        # Floor: at least 12 TODO_xrefs (1 per decision minimum) — pre-Phase-29 baseline.
        assert total >= 12, f"Total TODO_xref count {total} is below the minimum 12 (one per decision)"


class TestCiteShaMatchesLiveDjf:
    def test_cite_sha_matches_djf(self, decisions_data: dict) -> None:
        live = _djf_sha_prefix()
        for d in decisions_data["decisions"]:
            assert d["cite"]["source_sha"] == live, (
                f"{d['id']} cite.source_sha {d['cite']['source_sha']!r} != live DJF prefix {live!r}; "
                "this file cites the DJF, NOT the DDD — verify the prefix source"
            )


class TestDecisionSchema:
    def test_every_entry_parses_through_pydantic(self, decisions_data: dict) -> None:
        for d in decisions_data["decisions"]:
            Decision(**d)   # raises ValidationError on schema mismatch


@pytest.mark.skipif(
    not _SET_B_PRESENT,
    reason=(
        "Set B (Plan 28-06) files not yet on disk — wave-3 sibling plan. "
        "This integration test activates automatically once 28-06 lands. "
        "See 28-07-SUMMARY.md for the wave-coupling deviation record."
    ),
)
class TestFullM1Architecture:
    def test_construct_full_architecture_with_all_collections(self, all_m1_yaml: dict) -> None:
        """The critical Phase 28 integration test — Sets A + B + C compose."""
        arch = SystemArchitecture(**all_m1_yaml)
        assert len(arch.functions) == 11
        assert len(arch.logical_elements) == 11
        assert len(arch.physical_elements) == 11
        assert len(arch.allocations) >= 8
        assert len(arch.interfaces) == 6
        assert len(arch.modes) == 7
        assert len(arch.boundaries) == 3
        assert len(arch.decisions) == 12


class TestSetCOnlyArchitecture:
    """Schema-only integration: construct a SystemArchitecture with just functions +
    logical_elements (Set A) + decisions (Set C). This exercises Plan 28-01's
    Decision.mission_links TODO_xref tolerance branch (CONTEXT D-22 + D-39) without
    requiring Set B to be on disk. Activates immediately, regardless of 28-06 status.
    """

    def test_set_a_plus_c_construct(self, decisions_data: dict) -> None:
        functions = yaml.safe_load((_M1_DIR / "functions.yaml").read_text())["functions"]
        logical = yaml.safe_load((_M1_DIR / "logical_elements.yaml").read_text())["logical_elements"]
        arch = SystemArchitecture(
            functions=functions,
            logical_elements=logical,
            decisions=decisions_data["decisions"],
        )
        assert len(arch.decisions) == 12
        # Every TODO_xref entry survives the schema-layer cross-ref check.
        todo_total = sum(
            1
            for d in arch.decisions
            for link in d.mission_links
            if link.startswith(_TODO_XREF_PREFIX)
        )
        assert todo_total >= 12


class TestLiveDjfStructure:
    """ISSUE-09 — live DJF is the contract; planner snapshot was a hint.

    If the DJF gains or loses a §4.X subsection, the YAML entry count must
    track. This test reads the live DJF and counts §4.X section headers,
    asserting parity with the YAML.
    """

    def test_live_djf_has_twelve_decisions(self, decisions_data: dict) -> None:
        if not _DJF_PATH.is_file():
            pytest.skip(
                "Missing lumai-m1-design-justification-file.md; "
                "skipping live DJF structure parity check."
            )
        djf = _DJF_PATH.read_text()
        # The DJF §4 subsections each open with a markdown header like
        # `### 4.1 Decision DJ-01: ...` — match any heading level (## / ### / ####)
        # then "4.<digit(s)>" on a word boundary.
        section_headers = re.findall(r"\n#{2,4}\s*4\.\d+\b", djf)
        assert len(section_headers) == 12, (
            f"Live DJF has {len(section_headers)} §4.X sections; YAML has "
            f"{len(decisions_data['decisions'])} decisions. If DJF was "
            "edited, update decisions.yaml accordingly (ISSUE-09 contract)."
        )
        # Also assert the YAML count matches.
        assert len(decisions_data["decisions"]) == 12
