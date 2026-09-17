"""Pure validation boundary for an orbit-to-entry Cartesian handoff."""
from __future__ import annotations

from schema.oed import CartesianCovariance, CartesianState, EipHandoff


def validate_eip_handoff(
    nominal_state: CartesianState,
    covariance: CartesianCovariance,
) -> EipHandoff:
    """Return the validated immutable handoff without performing I/O."""
    return EipHandoff(nominal_state=nominal_state, covariance=covariance)
