from __future__ import annotations

from analyses.types import Requirement

AVAILABLE_METHODS: dict[str, list[str]] = {
    "derivation": ["programme_ctq"],
}

_VALID_REQ_TYPES: frozenset[str] = frozenset({
    "Performance", "Functional", "Interface",
    "Environmental", "Operational", "Safety", "Power",
})

_VALID_PRIORITIES: frozenset[str] = frozenset({"SHALL", "WILL", "SHOULD"})

_VALID_VERIFICATION_METHODS: frozenset[str] = frozenset({
    "Test", "Analysis", "Inspection", "Demonstration",
})


def generate_requirement(
    req_type: str,
    text: str,
    priority: str,
    parent_id: str | None,
    verification_method: str,
    owner: str,
    req_id: str,
    level: int = 1,
) -> Requirement:
    """Create a validated Requirement dataclass (PHYS-29).

    Args:
        req_type: Requirement category. Must be one of:
            "Performance", "Functional", "Interface", "Environmental",
            "Operational", "Safety", "Power".
        text: Full requirement statement text.
        priority: Obligation keyword. Must be "SHALL", "WILL", or "SHOULD".
        parent_id: None for L1 requirements. For L2 requirements, the exact
            CTQ id string from MISSION.yaml (e.g. "CTQ-01"). Must match
            the CTQ id format exactly for coverage checks in the app view.
        verification_method: Must be one of:
            "Test", "Analysis", "Inspection", "Demonstration".
        owner: Requirement owner identifier string.
        req_id: Explicit requirement ID (e.g. "L1-001", "L2-CTQ-01-001").
            Must be supplied by caller; deterministic IDs required for
            reproducible SHA-256 stale detection.
        level: 1 for L1 (programme-level), 2 for L2 (CTQ-derived). Default 1.

    Returns:
        Requirement frozen dataclass.

    Raises:
        ValueError: If req_type, priority, or verification_method are not
            valid enum members.
    """
    if req_type not in _VALID_REQ_TYPES:
        raise ValueError(
            f"req_type {req_type!r} is not valid. "
            f"Must be one of: {sorted(_VALID_REQ_TYPES)}"
        )
    if priority not in _VALID_PRIORITIES:
        raise ValueError(
            f"priority {priority!r} is not valid. "
            f"Must be one of: {sorted(_VALID_PRIORITIES)}"
        )
    if verification_method not in _VALID_VERIFICATION_METHODS:
        raise ValueError(
            f"verification_method {verification_method!r} is not valid. "
            f"Must be one of: {sorted(_VALID_VERIFICATION_METHODS)}"
        )
    return Requirement(
        req_id=req_id,
        req_type=req_type,
        text=text,
        priority=priority,
        parent_id=parent_id,
        verification_method=verification_method,
        owner=owner,
        level=level,
    )
