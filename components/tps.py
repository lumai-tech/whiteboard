"""components/tps.py — AblativeTPS typed component (SUPPLY-01)."""
from __future__ import annotations

from components.base import Component, UnboundComponentError


class AblativeTPS(Component):
    """Ablative thermal protection system — typed properties over product.performance.

    Performance keys: density_kg_m3, k_W_mK, cp_J_kgK, H_abl_J_kg, emissivity,
    surface_T_K, min_gauge_m, bondline_m.
    Keys match data/catalogue/tps/ablative_materials.yaml (Plan 19-03).
    """

    @property
    def density_kg_m3(self) -> float:
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["density_kg_m3"])

    @property
    def k_W_mK(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["k_W_mK"])

    @property
    def cp_J_kgK(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["cp_J_kgK"])

    @property
    def H_abl_J_kg(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["H_abl_J_kg"])

    @property
    def emissivity(self) -> float:
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["emissivity"])

    @property
    def surface_T_K(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["surface_T_K"])

    @property
    def min_gauge_m(self) -> float:
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["min_gauge_m"])

    @property
    def bondline_m(self) -> float:
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["bondline_m"])
