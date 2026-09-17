"""Phase 28 / Plan 01 — System architecture schema tests."""
from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from schema.system_architecture_schema import (
    Allocation,
    Boundary,
    Cite,
    Decision,
    Function,
    Interface,
    LogicalElement,
    OperationalMode,
    PhysicalElement,
    RejectedAlternative,
    SystemArchitecture,
)


def _cite() -> Cite:
    """Minimal valid Cite block."""
    return Cite(
        source="DDD §5.2",
        source_sha="e9980f17",   # 8 hex chars (min)
        verbatim="The M1 Lumai payload shall provide the following top-level functions",
    )


def _minimal_architecture() -> dict:
    """Minimum valid SystemArchitecture-shaped dict for happy-path tests.

    One of each type, all cross-refs resolve, no TODO_xref.
    """
    return {
        "functions": [
            {"id": "F-01", "name": "Contain biological payload", "purpose": "Maintain biosafety boundary.", "decomposition": [], "cite": _cite().model_dump()},
        ],
        "logical_elements": [
            {"id": "logical.sample_zone", "name": "Sample Zone", "description": "Locus of biological viability.",
             "manages": ["F-01"], "receives": [], "sends": [], "inherited_from": "mission_specific",
             "cite": _cite().model_dump()},
        ],
        "physical_elements": [
            {"id": "physical.organoid_cartridge", "name": "Neural organoid cartridge", "description": "Biology article.",
             "instantiates": ["logical.sample_zone"], "ownership_class": "lumai_owned", "notes": None,
             "cite": _cite().model_dump()},
        ],
        "allocations": [
            {"function_id": "F-01", "logical_ids": ["logical.sample_zone"], "physical_ids": ["physical.organoid_cartridge"], "notes": None, "cite": _cite().model_dump()},
        ],
        "interfaces": [],
        "modes": [
            {"id": "mode.integration", "name": "Integration Mode", "description": "Ground integration.", "predecessors": [], "successors": [],
             "trigger": "Power-on at integration facility", "active_elements": ["logical.sample_zone"], "cite": _cite().model_dump()},
        ],
        "boundaries": [
            {"id": "boundary.lumai_owned", "ownership": "lumai_owned", "contains": ["logical.sample_zone", "physical.organoid_cartridge"], "description": "Lumai-owned Survival Unit boundary.", "cite": _cite().model_dump()},
        ],
        "decisions": [
            {"id": "DJ-01", "title": "Hosted-Payload Mission Form", "decision": "M1 shall be a hosted payload.",
             "rationale": "Reduces scope.", "rejected_alternatives": [{"description": "Lumai-owned spacecraft", "why_rejected": "Scope dilution"}],
             "required_evidence": ["Signed ICD"], "status": "frozen", "category": "functional",
             "mission_links": ["TODO_xref:dv-budget"],
             "cite": _cite().model_dump()},
        ],
    }


class TestCite:
    def test_happy_path(self) -> None:
        c = _cite()
        assert c.source == "DDD §5.2"
        assert c.source_sha == "e9980f17"

    def test_short_sha_raises(self) -> None:
        with pytest.raises(ValidationError):
            Cite(source="DDD §5", source_sha="abc", verbatim="x")

    def test_non_hex_sha_raises(self) -> None:
        with pytest.raises(ValidationError, match="lowercase hex"):
            Cite(source="DDD §5", source_sha="ZZZZ1234", verbatim="x")


class TestElementTypes:
    def test_function_id_pattern(self) -> None:
        Function(id="F-01", name="x", purpose="x")
        with pytest.raises(ValidationError, match="Function id"):
            Function(id="F1", name="x", purpose="x")

    def test_logical_inherited_from_default(self) -> None:
        le = LogicalElement(id="logical.x", name="X", description="x")
        assert le.inherited_from == "mission_specific"

    def test_logical_inherited_from_bogus_raises(self) -> None:
        with pytest.raises(ValidationError):
            LogicalElement(id="logical.x", name="X", description="x", inherited_from="bogus")

    def test_logical_position_hint_default_and_override(self) -> None:
        assert LogicalElement(id="logical.x", name="X", description="x").position_hint is None
        assert LogicalElement(id="logical.x", name="X", description="x", position_hint=2).position_hint == 2

    def test_physical_ownership_class_enum(self) -> None:
        PhysicalElement(id="physical.x", name="X", description="x", ownership_class="lumai_owned")
        PhysicalElement(id="physical.x", name="X", description="x", ownership_class="bought_in")
        PhysicalElement(id="physical.x", name="X", description="x", ownership_class="partner_provided")
        with pytest.raises(ValidationError):
            PhysicalElement(id="physical.x", name="X", description="x", ownership_class="host_owned")

    def test_interface_class_alias_and_enum(self) -> None:
        # `class:` alias accepted from YAML-shape dict
        intf = Interface(
            id="intf.host_power",
            **{"class": "electrical"},
            name="Host Power Ingress", description="Host-provided regulated bus voltage",
            lumai_side_owner="logical.power_manager",
            host_side_owner="logical.host_interface_manager",
            icd_status="draft",
        )
        assert intf.interface_class == "electrical"
        with pytest.raises(ValidationError):
            Interface(id="intf.x", **{"class": "RF"}, name="x", description="x",
                      lumai_side_owner="logical.a", host_side_owner="logical.b", icd_status="draft")

    def test_mode_id_pattern(self) -> None:
        OperationalMode(id="mode.bio_ops", name="X", description="x", trigger="x")
        with pytest.raises(ValidationError):
            OperationalMode(id="Mode.bio_ops", name="X", description="x", trigger="x")

    def test_boundary_ownership_enum(self) -> None:
        Boundary(id="boundary.shared", ownership="shared", contains=[], description="x")
        with pytest.raises(ValidationError):
            Boundary(id="boundary.x", ownership="bought_in", contains=[], description="x")

    def test_decision_status_enum(self) -> None:
        Decision(id="DJ-01", title="X", decision="x", rationale="x", rejected_alternatives=[], required_evidence=[], status="frozen", category="functional")
        with pytest.raises(ValidationError):
            Decision(id="DJ-01", title="X", decision="x", rationale="x", rejected_alternatives=[], required_evidence=[], status="bogus", category="functional")

    def test_cite_on_every_type(self) -> None:
        """Test 22 — Cite block accepted on every element type."""
        c = _cite()
        Function(id="F-01", name="x", purpose="x", cite=c)
        LogicalElement(id="logical.x", name="X", description="x", cite=c)
        PhysicalElement(id="physical.x", name="X", description="x", ownership_class="lumai_owned", cite=c)
        Allocation(function_id="F-01", cite=c)
        Interface(id="intf.x", **{"class": "data"}, name="x", description="x",
                  lumai_side_owner="logical.a", host_side_owner="logical.b", icd_status="draft", cite=c)
        OperationalMode(id="mode.x", name="X", description="x", trigger="x", cite=c)
        Boundary(id="boundary.x", ownership="shared", contains=[], description="x", cite=c)
        Decision(id="DJ-01", title="X", decision="x", rationale="x", rejected_alternatives=[],
                 required_evidence=[], status="frozen", category="functional", cite=c)


class TestSystemArchitectureHappyPath:
    def test_minimal_constructs(self) -> None:
        arch = SystemArchitecture(**_minimal_architecture())
        assert len(arch.functions) == 1
        assert len(arch.decisions) == 1

    def test_empty_collections_construct(self) -> None:
        arch = SystemArchitecture()
        assert arch.functions == []
        assert arch.decisions == []

    def test_from_dict_yaml_shape(self) -> None:
        """Test 23 — Construction from yaml.safe_load output shape."""
        d = _minimal_architecture()
        arch = SystemArchitecture(**d)
        assert arch.functions[0].id == "F-01"
        assert arch.logical_elements[0].id == "logical.sample_zone"
        assert arch.physical_elements[0].id == "physical.organoid_cartridge"


class TestSystemArchitectureDanglingRefs:
    def test_dangling_manages(self) -> None:
        d = _minimal_architecture()
        d["logical_elements"][0]["manages"] = ["F-99"]
        with pytest.raises(ValidationError, match=r"F-99.*functions"):
            SystemArchitecture(**d)

    def test_dangling_instantiates(self) -> None:
        d = _minimal_architecture()
        d["physical_elements"][0]["instantiates"] = ["logical.bogus"]
        with pytest.raises(ValidationError, match=r"logical\.bogus.*logical_elements"):
            SystemArchitecture(**d)

    def test_dangling_allocation_function(self) -> None:
        d = _minimal_architecture()
        d["allocations"][0]["function_id"] = "F-99"
        with pytest.raises(ValidationError, match=r"F-99"):
            SystemArchitecture(**d)

    def test_dangling_boundary_contains(self) -> None:
        d = _minimal_architecture()
        d["boundaries"][0]["contains"] = ["logical.bogus"]
        with pytest.raises(ValidationError, match=r"logical\.bogus"):
            SystemArchitecture(**d)

    def test_dangling_mode_predecessor(self) -> None:
        d = _minimal_architecture()
        d["modes"].append({"id": "mode.bio_ops", "name": "Bio Ops", "description": "x",
                            "predecessors": ["mode.bogus"], "successors": [], "trigger": "x", "active_elements": []})
        with pytest.raises(ValidationError, match=r"mode\.bogus"):
            SystemArchitecture(**d)

    def test_dangling_interface_owner(self) -> None:
        d = _minimal_architecture()
        d["interfaces"].append({"id": "intf.host_power", "class": "electrical", "name": "Host Power",
                                 "description": "x", "lumai_side_owner": "logical.bogus",
                                 "host_side_owner": "logical.sample_zone", "icd_status": "draft"})
        with pytest.raises(ValidationError, match=r"logical\.bogus"):
            SystemArchitecture(**d)

    def test_duplicate_logical_ids(self) -> None:
        d = _minimal_architecture()
        d["logical_elements"].append(dict(d["logical_elements"][0]))   # duplicate
        with pytest.raises(ValidationError, match=r"Duplicate id"):
            SystemArchitecture(**d)


class TestMissionLinksTodoXref:
    def test_todo_xref_accepted(self) -> None:
        """CONTEXT D-22 + D-39: TODO_xref: placeholder passes."""
        d = _minimal_architecture()
        d["decisions"][0]["mission_links"] = ["TODO_xref:dv-budget"]
        SystemArchitecture(**d)   # MUST NOT raise

    def test_mixed_todo_xref_and_real_id(self) -> None:
        d = _minimal_architecture()
        d["decisions"][0]["mission_links"] = ["TODO_xref:dv-budget", "actual.driver.id"]
        SystemArchitecture(**d)   # MUST NOT raise — schema doesn't validate Mission Design IDs

    def test_empty_string_raises(self) -> None:
        d = _minimal_architecture()
        d["decisions"][0]["mission_links"] = [""]
        with pytest.raises(ValidationError, match=r"empty"):
            SystemArchitecture(**d)


class TestBoundaryContainsCrossesTypes:
    def test_boundary_contains_logical_and_physical(self) -> None:
        d = _minimal_architecture()
        # Default minimal already mixes logical+physical; restate explicitly.
        d["boundaries"][0]["contains"] = ["logical.sample_zone", "physical.organoid_cartridge"]
        SystemArchitecture(**d)   # MUST NOT raise


class TestPositionHintBounds:
    """ISSUE-11 — position_hint bounded ge=0, lt=1000 so _POSITION_HINT_SENTINEL=10_000 is safely above."""

    def test_lower_bound_zero_accepted(self) -> None:
        LogicalElement(id="logical.x", name="X", description="x", position_hint=0)
        PhysicalElement(id="physical.x", name="X", description="x", ownership_class="lumai_owned", position_hint=0)

    def test_negative_raises(self) -> None:
        with pytest.raises(ValidationError):
            LogicalElement(id="logical.x", name="X", description="x", position_hint=-1)
        with pytest.raises(ValidationError):
            PhysicalElement(id="physical.x", name="X", description="x", ownership_class="lumai_owned", position_hint=-1)

    def test_upper_bound_999_accepted(self) -> None:
        LogicalElement(id="logical.x", name="X", description="x", position_hint=999)
        PhysicalElement(id="physical.x", name="X", description="x", ownership_class="lumai_owned", position_hint=999)

    def test_at_sentinel_threshold_1000_raises(self) -> None:
        with pytest.raises(ValidationError):
            LogicalElement(id="logical.x", name="X", description="x", position_hint=1000)

    def test_at_sentinel_value_10000_raises(self) -> None:
        with pytest.raises(ValidationError):
            LogicalElement(id="logical.x", name="X", description="x", position_hint=10_000)


class TestDecisionCategory:
    """Phase 29 / Plan 01 — Decision.category required enum (D-11)."""

    def _base_kwargs(self) -> dict[str, Any]:
        return dict(
            id="DJ-01",
            title="Test Decision",
            decision="Test decision statement.",
            rationale="Test rationale.",
            status="frozen",
        )

    def test_functional_parses(self) -> None:
        d = Decision(category="functional", **self._base_kwargs())
        assert d.category == "functional"

    def test_logical_parses(self) -> None:
        d = Decision(category="logical", **self._base_kwargs())
        assert d.category == "logical"

    def test_physical_parses(self) -> None:
        d = Decision(category="physical", **self._base_kwargs())
        assert d.category == "physical"

    def test_omitted_raises(self) -> None:
        with pytest.raises(ValidationError):
            Decision(**self._base_kwargs())   # no category

    def test_invalid_enum_raises(self) -> None:
        with pytest.raises(ValidationError):
            Decision(category="invalid", **self._base_kwargs())   # type: ignore[arg-type]

    def test_none_raises(self) -> None:
        with pytest.raises(ValidationError):
            Decision(category=None, **self._base_kwargs())   # type: ignore[arg-type]
