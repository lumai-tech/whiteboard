"""Phase 28 / Plan 05 — M1 Set A (functions + logical_elements) loader tests.

Verifies the two YAML files transcribed from DDD §5.2 / §5.3 / §6.2 / §6.3
parse cleanly through schema/system_architecture_schema.py and that the
DDD §6.3 Logical Interaction Narrative is encoded as receives/sends edges
on the LogicalElement entries (ISSUE-04). Also enforces the CRIT-7
transcription-drift gate by re-computing the live SHA-256 prefix of the
source DDD at every pytest invocation and asserting every cite block
carries that exact prefix (CONTEXT D-03).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from schema.system_architecture_schema import SystemArchitecture


_FUNCTIONS_YAML = Path("data/catalogue/system/M1/functions.yaml")
_LOGICAL_YAML = Path("data/catalogue/system/M1/logical_elements.yaml")
_DDD_PATH = Path("lumai-m1-design-description.md")

_EXPECTED_FUNCTION_IDS = [f"F-{i:02d}" for i in range(1, 12)]   # F-01..F-11
_EXPECTED_LOGICAL_IDS = {
    "logical.sample_zone",
    "logical.containment_boundary_manager",
    "logical.wet_path_manager",
    "logical.environmental_control_manager",
    "logical.observability_manager",
    "logical.imaging_manager",
    "logical.power_manager",
    "logical.time_and_evidence_manager",
    "logical.safe_state_manager",
    "logical.host_interface_manager",
    "logical.structure_and_protection_manager",
}


def _ddd_sha_prefix() -> str:
    """Compute first 16 hex chars of SHA-256(lumai-m1-design-description.md)."""
    if not _DDD_PATH.is_file():
        pytest.skip(
            "Missing lumai-m1-design-description.md; "
            "skipping live DDD cite-sha drift checks."
        )
    h = hashlib.sha256(_DDD_PATH.read_bytes()).hexdigest()
    return h[:16]


@pytest.fixture(scope="module")
def functions_data() -> dict:
    return yaml.safe_load(_FUNCTIONS_YAML.read_text())


@pytest.fixture(scope="module")
def logical_data() -> dict:
    return yaml.safe_load(_LOGICAL_YAML.read_text())


class TestFilesExist:
    def test_functions_yaml_exists(self) -> None:
        assert _FUNCTIONS_YAML.is_file()

    def test_logical_elements_yaml_exists(self) -> None:
        assert _LOGICAL_YAML.is_file()


class TestFunctionsContent:
    def test_eleven_entries(self, functions_data: dict) -> None:
        assert len(functions_data["functions"]) == 11

    def test_ids_match_expected(self, functions_data: dict) -> None:
        ids = sorted(f["id"] for f in functions_data["functions"])
        assert ids == sorted(_EXPECTED_FUNCTION_IDS)


class TestLogicalContent:
    def test_eleven_entries(self, logical_data: dict) -> None:
        assert len(logical_data["logical_elements"]) == 11

    def test_ids_match_expected(self, logical_data: dict) -> None:
        ids = {le["id"] for le in logical_data["logical_elements"]}
        assert ids == _EXPECTED_LOGICAL_IDS


class TestSchemaValidation:
    def test_parse_through_pydantic(self, functions_data: dict, logical_data: dict) -> None:
        arch = SystemArchitecture(
            functions=functions_data["functions"],
            logical_elements=logical_data["logical_elements"],
        )
        assert len(arch.functions) == 11
        assert len(arch.logical_elements) == 11

    def test_logical_manages_resolves(self, functions_data: dict, logical_data: dict) -> None:
        """Plan 28-01's SystemArchitecture model_validator walks every
        LogicalElement.manages: entry and asserts it resolves to a real
        Function ID. Construction without raising == every manages: OK.
        """
        SystemArchitecture(
            functions=functions_data["functions"],
            logical_elements=logical_data["logical_elements"],
        )


class TestCiteBlocks:
    def test_functions_cite_sha_matches_live(self, functions_data: dict) -> None:
        live = _ddd_sha_prefix()
        for f in functions_data["functions"]:
            assert f["cite"]["source_sha"] == live, (
                f"{f['id']} cite.source_sha {f['cite']['source_sha']!r} != live DDD prefix {live!r}; "
                "transcription drift detected (CONTEXT D-03 CRIT-7 mitigation triggered)"
            )

    def test_logical_cite_sha_matches_live(self, logical_data: dict) -> None:
        live = _ddd_sha_prefix()
        for le in logical_data["logical_elements"]:
            assert le["cite"]["source_sha"] == live, (
                f"{le['id']} cite.source_sha {le['cite']['source_sha']!r} != live DDD prefix {live!r}"
            )


class TestInheritedFrom:
    def test_all_mission_specific(self, logical_data: dict) -> None:
        for le in logical_data["logical_elements"]:
            assert le["inherited_from"] == "mission_specific", (
                f"{le['id']} inherited_from={le['inherited_from']!r}; Phase 28 has no "
                "_common yet (CONTEXT D-31)"
            )


class TestPositionHints:
    def test_sample_zone_position_zero(self, logical_data: dict) -> None:
        entry = next(le for le in logical_data["logical_elements"] if le["id"] == "logical.sample_zone")
        assert entry["position_hint"] == 0


class TestReceivesSendsPerDdd63:
    """ISSUE-04 — DDD §6.3 narrative explicitly encoded in receives/sends.

    Without these edges the Logical BDD (Plan 28-08) renders as a flat row,
    violating SYS-02 + CONTEXT D-20.
    """

    @staticmethod
    def _by_id(logical_data: dict) -> dict:
        return {le["id"]: le for le in logical_data["logical_elements"]}

    def test_sample_zone_served_by_wet_path(self, logical_data: dict) -> None:
        by_id = self._by_id(logical_data)
        assert "logical.sample_zone" in by_id["logical.wet_path_manager"]["sends"], (
            "DDD §6.3: 'The Sample Zone is served by the Wet-Path Manager' — "
            "wet_path_manager.sends MUST include logical.sample_zone"
        )

    def test_sample_zone_served_by_env_control(self, logical_data: dict) -> None:
        by_id = self._by_id(logical_data)
        assert "logical.sample_zone" in by_id["logical.environmental_control_manager"]["sends"]

    def test_sample_zone_wrapped_by_containment_boundary(self, logical_data: dict) -> None:
        by_id = self._by_id(logical_data)
        assert "logical.sample_zone" in by_id["logical.containment_boundary_manager"]["sends"]

    def test_observability_feeds_time_and_evidence(self, logical_data: dict) -> None:
        by_id = self._by_id(logical_data)
        assert "logical.time_and_evidence_manager" in by_id["logical.observability_manager"]["sends"], (
            "DDD §6.3: 'The Observability Manager and Imaging Manager ... feed data to "
            "the Time and Evidence Manager'"
        )

    def test_imaging_feeds_time_and_evidence(self, logical_data: dict) -> None:
        by_id = self._by_id(logical_data)
        assert "logical.time_and_evidence_manager" in by_id["logical.imaging_manager"]["sends"]

    def test_no_orphan_elements_except_structure(self, logical_data: dict) -> None:
        """Every logical element except structure_and_protection_manager has
        at least one receives OR sends entry (DDD §6.3 explicitly isolates
        Structure and Protection Manager as a constraint envelope, not a
        BDD-edge participant)."""
        INTENTIONAL_ISOLATES = {"logical.structure_and_protection_manager"}
        for le in logical_data["logical_elements"]:
            if le["id"] in INTENTIONAL_ISOLATES:
                continue
            edges = (le.get("receives") or []) + (le.get("sends") or [])
            assert edges, (
                f"{le['id']} has no receives/sends edges — DDD §6.3 narrative "
                "must drive at least one edge per non-isolate element (ISSUE-04)"
            )

    def test_every_receives_sends_resolves_to_real_id(self, logical_data: dict) -> None:
        """SystemArchitecture cross-ref validator (Plan 28-01) enforces this
        at the schema layer; we double-check at the loader layer so a typo
        in a yaml edit is caught with a more localised message."""
        valid_ids = {le["id"] for le in logical_data["logical_elements"]}
        for le in logical_data["logical_elements"]:
            for ref in (le.get("receives") or []) + (le.get("sends") or []):
                assert ref in valid_ids, (
                    f"{le['id']} references unknown logical id {ref!r} — typo in receives/sends"
                )
