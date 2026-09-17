"""components/adcs.py — ReactionWheel and other ADCS subsystem typed components (SUPPLY-01)."""
from __future__ import annotations

from components.base import Component, UnboundComponentError


class ReactionWheel(Component):
    """Reaction wheel — typed properties over product.performance.

    Performance keys read: avg_power_W, peak_power_W, momentum_capacity_mNms, max_torque_mNm.
    Keys match data/catalogue/adcs/reaction_wheels.yaml (Plan 19-03).
    """

    @property
    def avg_power_W(self) -> float:  # noqa: N802  # SI symbol — Watts
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["avg_power_W"])

    @property
    def peak_power_W(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["peak_power_W"])

    @property
    def momentum_capacity_mNms(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["momentum_capacity_mNms"])

    @property
    def max_torque_mNm(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["max_torque_mNm"])
