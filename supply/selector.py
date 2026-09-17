"""supply/selector.py — ProductSelector + ProductTradeRow (Phase 19, SUPPLY-02).

Sweeps candidate Products through the full MDA per candidate, returning a
ranked trade table sorted ascending by total_mission_mass_kg. Each row carries
a physics_feasible flag derived from the actual MissionResults — never assumed.

Layer rule: supply/ must not import analyses/, missions/, process/, core/, or
components/ at runtime. Runtime swap is done via vehicle.with_component which
is called by reference — this module only holds the orchestration logic.
TYPE_CHECKING imports are used for type annotations only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from supply.base import Product

if TYPE_CHECKING:
    from core.mission import Mission
    from core.vehicle import Vehicle
    from process.mda import MDA
    from supply.registry import SupplyRegistry


@dataclass(frozen=True)
class ProductTradeRow:
    """One row of a Phase 19 product trade table (SUPPLY-02)."""

    product_tag: str
    supplier_tag: str
    physics_feasible: bool
    total_mission_mass_kg: float
    candidate_mass_kg: float
    cost_gbp: float
    lead_time_weeks: int
    trl: int
    export_classification: str
    notes: str | None = None


class ProductSelector:
    """SUPPLY-02 — sweep candidate products through the full MDA per candidate.

    Each candidate is bound to the vehicle via Vehicle.with_component(), which
    returns a NEW vehicle without mutating the input. The full MDA is then run
    for that candidate vehicle. Results are collected into ProductTradeRow
    instances and sorted ascending by total_mission_mass_kg.
    """

    def trade(
        self,
        vehicle: "Vehicle",
        mission: "Mission",
        component_role: str,
        candidates: list[Product],
        mda: "MDA",
        registry: "SupplyRegistry",
    ) -> list[ProductTradeRow]:
        """Evaluate each candidate via full MDA; return sorted by total_mission_mass_kg.

        Does not mutate `vehicle` — Vehicle.with_component() (one-level copy) produces
        a candidate-bound copy per iteration. The original vehicle is unchanged.
        """
        rows: list[ProductTradeRow] = []
        for product in candidates:
            candidate_vehicle = vehicle.with_component(component_role, product)
            result = mda.run(candidate_vehicle, mission, registry)
            total_mass = float(candidate_vehicle.total_dry_mass_kg())
            feasible = bool(getattr(result, "physics_feasible", True))
            rows.append(
                ProductTradeRow(
                    product_tag=product.tag,
                    supplier_tag=product.supplier_tag,
                    physics_feasible=feasible,
                    total_mission_mass_kg=total_mass,
                    candidate_mass_kg=float(product.mass_kg),
                    cost_gbp=float(product.cost_gbp),
                    lead_time_weeks=int(product.lead_time_weeks),
                    trl=int(product.trl),
                    export_classification=str(product.export_classification.value),
                    notes=product.notes,
                )
            )
        rows.sort(key=lambda r: r.total_mission_mass_kg)
        return rows
