"""supply/base.py — Phase 19 SUPPLY-01, SUPPLY-03.

Frozen Product/InterfaceSpec dataclasses, mutable Supplier with computed health,
and string-Enums for ProcurementStatus + ExportClassification. ARCHITECTURE.md §7.1.

Imports: stdlib only. supply/ must not import from analyses/, missions/, process/, or core/.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ProcurementStatus(str, Enum):
    IDENTIFIED = "identified"
    ENGAGED = "engaged"
    QUOTED = "quoted"
    CONTRACTED = "contracted"
    DELIVERED = "delivered"


class ExportClassification(str, Enum):
    EAR99 = "EAR99"
    ECCN_5E002 = "ECCN_5E002"
    ITAR_USML = "ITAR_USML"
    UK_ML = "UK_ML"
    DUAL_USE = "dual_use"


@dataclass(frozen=True)
class InterfaceSpec:
    mechanical: str
    electrical: str
    data: str
    thermal: str | None = None


@dataclass(frozen=True)
class Product:
    tag: str
    supplier_tag: str
    model: str
    mass_kg: float
    volume_m3: float
    cost_gbp: float
    lead_time_weeks: int
    trl: int
    export_classification: ExportClassification
    interface: InterfaceSpec
    performance: dict[str, Any]
    heritage: str | None = None
    notes: str | None = None


@dataclass
class Supplier:
    tag: str
    entity: str
    country: str
    status: ProcurementStatus
    products: list[Product] = field(default_factory=list)
    contact: str | None = None
    last_contact_date: str | None = None
    next_action: str | None = None

    @property
    def health(self) -> str:
        if self.status in (ProcurementStatus.CONTRACTED, ProcurementStatus.DELIVERED):
            return "GREEN"
        if self.status in (ProcurementStatus.ENGAGED, ProcurementStatus.QUOTED):
            return "AMBER"
        return "RED"
