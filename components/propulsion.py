"""components/propulsion.py — ColdGasThruster, MonopropThruster, IonThruster typed components (SUPPLY-01)."""
from __future__ import annotations

from components.base import Component, UnboundComponentError


class ColdGasThruster(Component):
    """Cold gas thruster — typed properties over product.performance.

    Performance keys: thrust_N, isp_s.
    Keys match data/catalogue/propulsion/cold_gas.yaml (Plan 19-03).
    """

    @property
    def thrust_N(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["thrust_N"])

    @property
    def isp_s(self) -> float:
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["isp_s"])


class MonopropThruster(Component):
    """Monopropellant thruster — typed properties over product.performance.

    Performance keys: thrust_N, isp_s.
    Keys match data/catalogue/propulsion/monoprop.yaml (Plan 19-03).
    """

    @property
    def thrust_N(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["thrust_N"])

    @property
    def isp_s(self) -> float:
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["isp_s"])


class IonThruster(Component):
    """Ion thruster — typed properties over product.performance.

    Performance keys: thrust_N, isp_s.
    Deferred to Phase 19b — no catalogue data in Phase 19 scope.
    """

    @property
    def thrust_N(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["thrust_N"])

    @property
    def isp_s(self) -> float:
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["isp_s"])
