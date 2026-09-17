from __future__ import annotations

from analyses.types import RiskScore, TRLGapResult

AVAILABLE_METHODS: dict[str, list[str]] = {
    "scoring": ["5x5_pi"],
}

# Single source of truth for P×I colour lookup.
# app/views/risk_register.py imports from here (Phase 3 update).
_COLOUR_MAP: dict[tuple[int, int], str] = {
    (5, 5): "red",   (5, 4): "red",   (4, 5): "red",
    (5, 3): "red",   (3, 5): "red",   (4, 4): "red",
    (5, 2): "orange", (2, 5): "orange", (4, 3): "orange", (3, 4): "orange",
    (5, 1): "orange", (1, 5): "orange", (4, 2): "orange", (2, 4): "orange",
    (4, 1): "yellow", (1, 4): "yellow", (3, 3): "orange",
    (3, 2): "yellow", (2, 3): "yellow",
    (3, 1): "yellow", (1, 3): "yellow",
    (2, 2): "yellow",
    (2, 1): "green",  (1, 2): "green",
    (1, 1): "green",
}

_ACTION_MAP: dict[str, str] = {
    "red": "immediate",
    "orange": "monitor",
    "yellow": "monitor",
    "green": "accept",
}

_TRL_THRESHOLDS: dict[str, int] = {"MCR": 2, "CoDR": 3, "SRR": 4, "PDR": 5}


def risk_score(probability: int, impact: int) -> RiskScore:
    """Return P×I RiskScore with colour band and action level (PHYS-26, PHYS-27).

    Args:
        probability: Integer 1–5.
        impact: Integer 1–5.

    Returns:
        RiskScore frozen dataclass.

    Raises:
        ValueError: If probability or impact are outside 1–5.
    """
    if not (1 <= probability <= 5):
        raise ValueError(f"probability must be 1–5, got {probability}")
    if not (1 <= impact <= 5):
        raise ValueError(f"impact must be 1–5, got {impact}")
    colour = _COLOUR_MAP[(probability, impact)]
    return RiskScore(
        probability=probability,
        impact=impact,
        score=probability * impact,
        colour=colour,
        action_level=_ACTION_MAP[colour],
    )


def format_risk_statement(condition: str, consequence: str) -> str:
    """Format a risk as an IF/THEN statement (PHYS-27).

    Args:
        condition: The IF clause (describes the uncertain event).
        consequence: The THEN clause (describes the adverse outcome).

    Returns:
        Formatted string: "IF {condition}, THEN {consequence}."
    """
    return f"IF {condition}, THEN {consequence}."


def trl_gap(current_trl: int, gate: str) -> TRLGapResult:
    """Assess TRL gap against a gate threshold (PHYS-28).

    Gate thresholds: MCR=2, CoDR=3, SRR=4, PDR=5.

    Args:
        current_trl: Current TRL level (integer).
        gate: Gate name — one of "MCR", "CoDR", "SRR", "PDR".

    Returns:
        TRLGapResult frozen dataclass.

    Raises:
        ValueError: If gate is not a recognised gate name.
    """
    if gate not in _TRL_THRESHOLDS:
        raise ValueError(f"gate must be one of {list(_TRL_THRESHOLDS)}, got {gate!r}")
    required = _TRL_THRESHOLDS[gate]
    gap = required - current_trl
    return TRLGapResult(
        current_trl=current_trl,
        gate=gate,
        required_trl=required,
        gap=gap,
        meets_threshold=current_trl >= required,
    )
