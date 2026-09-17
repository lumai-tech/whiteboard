"""Unit tests for knowledge/requirements.py."""
from __future__ import annotations

import pytest

from analyses.requirements_risk.requirements import generate_requirement


class TestGenerateRequirement:
    def test_valid_l1_requirement(self) -> None:
        r = generate_requirement(
            req_type="Performance",
            text="The system SHALL survive re-entry.",
            priority="SHALL",
            parent_id=None,
            verification_method="Test",
            owner="SE",
            req_id="L1-001",
            level=1,
        )
        assert r.req_id == "L1-001"
        assert r.level == 1
        assert r.parent_id is None

    def test_valid_l2_requirement(self) -> None:
        r = generate_requirement(
            req_type="Functional",
            text="The capsule WILL deploy chute at 5 km.",
            priority="WILL",
            parent_id="CTQ-01",
            verification_method="Analysis",
            owner="SE",
            req_id="L2-CTQ-01-001",
            level=2,
        )
        assert r.parent_id == "CTQ-01"
        assert r.level == 2

    def test_invalid_req_type_raises(self) -> None:
        with pytest.raises(ValueError, match="req_type"):
            generate_requirement(
                req_type="Compliance",  # not in _VALID_REQ_TYPES
                text="text",
                priority="SHALL",
                parent_id=None,
                verification_method="Test",
                owner="SE",
                req_id="L1-002",
            )

    def test_invalid_priority_raises(self) -> None:
        with pytest.raises(ValueError, match="priority"):
            generate_requirement(
                req_type="Performance",
                text="text",
                priority="MUST",  # not in _VALID_PRIORITIES
                parent_id=None,
                verification_method="Test",
                owner="SE",
                req_id="L1-003",
            )

    def test_invalid_verification_method_raises(self) -> None:
        with pytest.raises(ValueError, match="verification_method"):
            generate_requirement(
                req_type="Safety",
                text="text",
                priority="SHALL",
                parent_id=None,
                verification_method="Review",  # not in _VALID_VERIFICATION_METHODS
                owner="SE",
                req_id="L1-004",
            )

    def test_all_valid_req_types_accepted(self) -> None:
        valid_types = [
            "Performance", "Functional", "Interface",
            "Environmental", "Operational", "Safety", "Power",
        ]
        for rt in valid_types:
            r = generate_requirement(rt, "text", "SHALL", None, "Test", "SE", f"L1-{rt[:3]}")
            assert r.req_type == rt

    def test_all_valid_priorities_accepted(self) -> None:
        for p in ["SHALL", "WILL", "SHOULD"]:
            r = generate_requirement("Performance", "text", p, None, "Test", "SE", f"L1-{p}")
            assert r.priority == p

    def test_all_valid_verification_methods_accepted(self) -> None:
        for vm in ["Test", "Analysis", "Inspection", "Demonstration"]:
            r = generate_requirement("Performance", "text", "SHALL", None, vm, "SE", f"L1-{vm}")
            assert r.verification_method == vm
