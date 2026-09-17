"""components/base.py — Component base class + UnboundComponentError (SUPPLY-01).

A Component holds a reference to a supply.base.Product. Analysis code reads
physics via typed properties on subclasses (ReactionWheel.avg_power_W etc.)
so dict-key strings never leak into the analysis layer.

Imports: core/ only at runtime; supply/ under TYPE_CHECKING only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from supply.base import Product


class UnboundComponentError(RuntimeError):
    """Raised when analysis accesses a Component that has no Product bound."""


@dataclass
class Component:
    """Base component. Subclasses add typed @property accessors over product.performance."""

    tag: str
    product: "Product | None" = None

    @property
    def performance(self) -> dict[str, Any]:
        if self.product is None:
            raise UnboundComponentError(
                f"Component '{self.tag}' has no product bound. "
                "Bind a product from the supply registry before running analysis."
            )
        return self.product.performance

    @property
    def mass_kg(self) -> float:
        if self.product is None:
            raise UnboundComponentError(
                f"Component '{self.tag}' has no product bound. "
                "Bind a product from the supply registry before running analysis."
            )
        return float(self.product.mass_kg)

    @classmethod
    def from_product(cls, tag: str, product: "Product") -> "Component":
        return cls(tag=tag, product=product)
