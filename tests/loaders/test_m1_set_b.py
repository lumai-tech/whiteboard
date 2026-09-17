"""Phase 28 / Plan 06 — M1 Set B (physical + allocations + interfaces + modes + boundaries) loader tests.

Verifies the five YAML files transcribed verbatim from DDD §4 (boundaries),
§7.3 (physical), §8.1 (allocations), §9.2 (interfaces), §10.2 (modes) parse
cleanly through schema/system_architecture_schema.py — both individually and
in the merged Set A + Set B SystemArchitecture which exercises every
cross-reference field (instantiates, function_id, logical_ids, physical_ids,
lumai_side_owner, host_side_owner, predecessors, successors, active_elements,
contains).

Mode-chain (CONTEXT D-21): mode.integration is the only root; mode.post_impact_survival
and mode.degraded_power_survival are terminal; mode.degraded_power_survival is an
off-nominal branch from mode.bio_ops.

Boundary structure (CONTEXT D-23): three boundaries — boundary.lumai_owned,
boundary.host_owned, boundary.shared.

Interface classes (DDD §9.2): six classes — mechanical, thermal, electrical,
data, operational, rf.

Cite drift gate (CONTEXT D-03 / CRIT-7): every entry's cite.source_sha is
re-checked against the live SHA-256 prefix of lumai-m1-design-description.md
at every pytest invocation; transcription drift fails CI.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from schema.system_architecture_schema import SystemArchitecture


_M1_DIR = Path("data/catalogue/system/M1")
_DDD_PATH = Path("lumai-m1-design-description.md")

_EXPECTED_PHYSICAL_IDS = {
    "physical.organoid_cartridge",
    "physical.wet_path_hardware",
    "physical.clm_electronics",
    "physical.local_sensors",
    "physical.imaging_hardware",
    "physical.power_chain",
    "physical.compute_storage",
    "physical.safe_state_logic",
    "physical.su_enclosure",
    "physical.su_insulation_tps",
    "physical.host_bus_combined",
}

_EXPECTED_INTERFACE_CLASSES = {"mechanical", "thermal", "electrical", "data", "operational", "rf"}

_EXPECTED_MODE_IDS = {
    "mode.integration",
    "mode.transit",
    "mode.bio_ops",
    "mode.pre_burn_safe_state",
    "mode.passive_edl_survival",
    "mode.post_impact_survival",
    "mode.degraded_power_survival",
}

_EXPECTED_BOUNDARY_IDS = {"boundary.lumai_owned", "boundary.host_owned", "boundary.shared"}


def _live_sha() -> str:
    if not _DDD_PATH.is_file():
        pytest.skip(
            "Missing lumai-m1-design-description.md; "
            "skipping live DDD cite-sha drift checks."
        )
    return hashlib.sha256(_DDD_PATH.read_bytes()).hexdigest()[:16]


@pytest.fixture(scope="module")
def all_yaml() -> dict:
    files = {
        "functions": _M1_DIR / "functions.yaml",
        "logical_elements": _M1_DIR / "logical_elements.yaml",
        "physical_elements": _M1_DIR / "physical_elements.yaml",
        "allocations": _M1_DIR / "allocations.yaml",
        "interfaces": _M1_DIR / "interfaces.yaml",
        "modes": _M1_DIR / "modes.yaml",
        "boundaries": _M1_DIR / "boundaries.yaml",
    }
    return {k: yaml.safe_load(p.read_text()) for k, p in files.items()}


class TestFilesExist:
    @pytest.mark.parametrize(
        "name", ["physical_elements", "allocations", "interfaces", "modes", "boundaries"]
    )
    def test_file_exists(self, name: str) -> None:
        assert (_M1_DIR / f"{name}.yaml").is_file(), (
            f"data/catalogue/system/M1/{name}.yaml is missing"
        )


class TestPhysicalElements:
    def test_eleven_entries(self, all_yaml: dict) -> None:
        assert len(all_yaml["physical_elements"]["physical_elements"]) == 11

    def test_ids_match_expected(self, all_yaml: dict) -> None:
        ids = {pe["id"] for pe in all_yaml["physical_elements"]["physical_elements"]}
        assert ids == _EXPECTED_PHYSICAL_IDS

    def test_every_instantiates_resolves(self, all_yaml: dict) -> None:
        logical_ids = {le["id"] for le in all_yaml["logical_elements"]["logical_elements"]}
        for pe in all_yaml["physical_elements"]["physical_elements"]:
            assert pe.get("instantiates"), f"{pe['id']} has empty instantiates"
            for ref in pe["instantiates"]:
                assert ref in logical_ids, (
                    f"{pe['id']}.instantiates references unknown logical id {ref!r}"
                )

    def test_ownership_class_values(self, all_yaml: dict) -> None:
        allowed = {"lumai_owned", "bought_in", "partner_provided"}
        for pe in all_yaml["physical_elements"]["physical_elements"]:
            assert pe["ownership_class"] in allowed, (
                f"{pe['id']} has invalid ownership_class={pe['ownership_class']!r}"
            )


class TestAllocations:
    def test_at_least_eight_entries(self, all_yaml: dict) -> None:
        # DDD §8.1 has 8 rows; allow more if a row covers multiple functions.
        assert len(all_yaml["allocations"]["allocations"]) >= 8

    def test_every_function_id_resolves(self, all_yaml: dict) -> None:
        function_ids = {f["id"] for f in all_yaml["functions"]["functions"]}
        for alloc in all_yaml["allocations"]["allocations"]:
            assert alloc["function_id"] in function_ids, (
                f"allocation references unknown function {alloc['function_id']!r}"
            )

    def test_every_logical_id_resolves(self, all_yaml: dict) -> None:
        logical_ids = {le["id"] for le in all_yaml["logical_elements"]["logical_elements"]}
        for alloc in all_yaml["allocations"]["allocations"]:
            for ref in alloc.get("logical_ids", []):
                assert ref in logical_ids, (
                    f"allocation[{alloc['function_id']}].logical_ids references "
                    f"unknown logical id {ref!r}"
                )

    def test_every_physical_id_resolves(self, all_yaml: dict) -> None:
        physical_ids = {pe["id"] for pe in all_yaml["physical_elements"]["physical_elements"]}
        for alloc in all_yaml["allocations"]["allocations"]:
            for ref in alloc.get("physical_ids", []):
                assert ref in physical_ids, (
                    f"allocation[{alloc['function_id']}].physical_ids references "
                    f"unknown physical id {ref!r}"
                )


class TestInterfaces:
    def test_six_entries_one_per_class(self, all_yaml: dict) -> None:
        classes = {i["class"] for i in all_yaml["interfaces"]["interfaces"]}
        assert classes == _EXPECTED_INTERFACE_CLASSES

    def test_every_owner_resolves(self, all_yaml: dict) -> None:
        logical_ids = {le["id"] for le in all_yaml["logical_elements"]["logical_elements"]}
        for intf in all_yaml["interfaces"]["interfaces"]:
            assert intf["lumai_side_owner"] in logical_ids, (
                f"{intf['id']}.lumai_side_owner={intf['lumai_side_owner']!r} not in logical_elements"
            )
            assert intf["host_side_owner"] in logical_ids, (
                f"{intf['id']}.host_side_owner={intf['host_side_owner']!r} not in logical_elements"
            )

    def test_icd_status_open_for_phase_28(self, all_yaml: dict) -> None:
        # CONTEXT default for Phase 28 — the host modification ICD is the closure item.
        for intf in all_yaml["interfaces"]["interfaces"]:
            assert intf["icd_status"] == "open", (
                f"{intf['id']}.icd_status={intf['icd_status']!r}; Phase 28 expects 'open'"
            )


class TestModes:
    def test_seven_entries(self, all_yaml: dict) -> None:
        ids = {m["id"] for m in all_yaml["modes"]["modes"]}
        assert ids == _EXPECTED_MODE_IDS

    def test_integration_is_root(self, all_yaml: dict) -> None:
        integration = next(
            m for m in all_yaml["modes"]["modes"] if m["id"] == "mode.integration"
        )
        assert integration["predecessors"] == []

    def test_only_integration_is_root(self, all_yaml: dict) -> None:
        roots = [m["id"] for m in all_yaml["modes"]["modes"] if not m["predecessors"]]
        assert roots == ["mode.integration"], (
            f"Exactly one root expected (mode.integration); got {roots}"
        )

    def test_post_impact_and_degraded_are_terminal(self, all_yaml: dict) -> None:
        for terminal_id in ("mode.post_impact_survival", "mode.degraded_power_survival"):
            m = next(m for m in all_yaml["modes"]["modes"] if m["id"] == terminal_id)
            assert m["successors"] == [], (
                f"{terminal_id} expected to be terminal but has successors={m['successors']!r}"
            )

    def test_degraded_branches_from_bio_ops(self, all_yaml: dict) -> None:
        # CONTEXT D-21: Degraded-Power Survival is an off-nominal branch from Biology Operations.
        degraded = next(
            m for m in all_yaml["modes"]["modes"] if m["id"] == "mode.degraded_power_survival"
        )
        assert "mode.bio_ops" in degraded["predecessors"], (
            "mode.degraded_power_survival.predecessors must contain mode.bio_ops (CONTEXT D-21)"
        )

    def test_active_elements_resolve(self, all_yaml: dict) -> None:
        logical_ids = {le["id"] for le in all_yaml["logical_elements"]["logical_elements"]}
        for m in all_yaml["modes"]["modes"]:
            for ref in m.get("active_elements", []):
                assert ref in logical_ids, (
                    f"{m['id']}.active_elements references unknown logical id {ref!r}"
                )


class TestBoundaries:
    def test_three_entries(self, all_yaml: dict) -> None:
        ids = {b["id"] for b in all_yaml["boundaries"]["boundaries"]}
        assert ids == _EXPECTED_BOUNDARY_IDS

    def test_contains_resolves_to_logical_or_physical(self, all_yaml: dict) -> None:
        logical_ids = {le["id"] for le in all_yaml["logical_elements"]["logical_elements"]}
        physical_ids = {pe["id"] for pe in all_yaml["physical_elements"]["physical_elements"]}
        union = logical_ids | physical_ids
        for b in all_yaml["boundaries"]["boundaries"]:
            for ref in b.get("contains", []):
                assert ref in union, (
                    f"{b['id']}.contains references unknown element id {ref!r}"
                )


class TestMergedSystemArchitectureCrossRefs:
    """The critical integration test — every cross-ref resolves through Pydantic."""

    def test_full_architecture_constructs(self, all_yaml: dict) -> None:
        arch = SystemArchitecture(
            functions=all_yaml["functions"]["functions"],
            logical_elements=all_yaml["logical_elements"]["logical_elements"],
            physical_elements=all_yaml["physical_elements"]["physical_elements"],
            allocations=all_yaml["allocations"]["allocations"],
            interfaces=all_yaml["interfaces"]["interfaces"],
            modes=all_yaml["modes"]["modes"],
            boundaries=all_yaml["boundaries"]["boundaries"],
        )
        assert len(arch.functions) == 11
        assert len(arch.logical_elements) == 11
        assert len(arch.physical_elements) == 11
        assert len(arch.modes) == 7
        assert len(arch.interfaces) == 6
        assert len(arch.boundaries) == 3
        assert len(arch.allocations) >= 8


class TestCiteShaMatchesLive:
    @pytest.mark.parametrize(
        "collection",
        ["physical_elements", "allocations", "interfaces", "modes", "boundaries"],
    )
    def test_cite_sha_matches_live(self, all_yaml: dict, collection: str) -> None:
        live = _live_sha()
        for entry in all_yaml[collection][collection]:
            assert entry["cite"]["source_sha"] == live, (
                f"{collection} entry has cite.source_sha "
                f"{entry['cite']['source_sha']!r} != live DDD prefix {live!r}; "
                "transcription drift detected (CONTEXT D-03 CRIT-7 mitigation)"
            )
