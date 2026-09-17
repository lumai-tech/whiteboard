"""Module-level constants for the evidence-projection layer.

Consolidated here in Arc B1: the decomposition initially copied api/app.py's
header into every extracted module, which duplicated all fourteen of these into
nine files — including two pieces of mutable cache state. One definition each,
imported where needed.

ARC B2 TARGET. Eight of these are uncited engineering or economic assumptions
rendered as evidence: launch cost per kg, the hosted all-up anchor and its
half-range, the cost/schedule/margin UQ factors, and the TPS material candidates.
They are inventoried by tests/platform/test_api_layer_boundaries.py and belong in
data/catalogue/** with source/version/hash provenance. This module is the single
place B2 has to work.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from analyses.structures.entry_tps_fidelity import (
    selectable_tps_methods,
)
from analyses.thermal.thermal_fidelity import (
    selectable_thermal_fidelities,
)
from process.platform.api._cost_anchors import load_cost_anchors

# Programme cost anchors, read from data/catalogue/programme/cost_anchors.yaml
# rather than asserted here (Arc B2). The names are unchanged so the twenty
# consumption sites in _programme.py and routers/programme.py are untouched; the
# values are unchanged so the Programme board renders what it rendered before.
# What is new is that each figure now carries a source and a placeholder flag —
# see _cost_anchors.py for why loading is strict rather than defaulted, and
# `_COST_ANCHORS.*_provenance` for the metadata a board can surface.
_COST_ANCHORS = load_cost_anchors()

_LAUNCH_COST_PER_KG_LOW_GBP = _COST_ANCHORS.launch_cost_per_kg_low_gbp

_LAUNCH_COST_PER_KG_HIGH_GBP = _COST_ANCHORS.launch_cost_per_kg_high_gbp

_HOSTED_ALL_UP_ANCHOR_GBP = _COST_ANCHORS.hosted_all_up_anchor_gbp

_HOSTED_ALL_UP_ANCHOR_HALF_RANGE_GBP = _COST_ANCHORS.hosted_all_up_anchor_half_range_gbp

# ── UQ display-mode scalars: a modelling artefact, NOT catalogue data ────────
#
# Arc B2 deliberately did NOT move these to the catalogue. The catalogue holds
# typed computation inputs with provenance; these are neither. They are fixed
# multipliers keyed on which UQ *display mode* the user selected, so the same
# scenario renders a different cost, schedule or margin depending on a view
# setting. No primary source could ever exist for them, and cataloguing them would
# record an invented multiplier in sourced-shaped fields — the opposite of what
# the catalogue is for.
#
# Renamed from _UQ_{COST,SCHEDULE,MARGIN}_FACTORS so the name states what they
# are. "Factor" read like a modelled uncertainty factor; it is a display scalar.
#
# This is tracked as TD-053: a display mode should not silently rescale an
# evidence figure. Wave 3's two-edge cost band
# (docs/WAVE-3-PLAN.md) is the real
# replacement — it derives a band from inputs instead of scaling an output.
# Removing them now was rejected as pre-empting that work and changing rendered
# figures with nothing better to put in their place.
_UQ_MODE_COST_DISPLAY_SCALARS = {
    "nominal": 1.0,
    "range": 1.1,
    "distribution": 1.2,
    "sensitivity": 1.3,
}

_UQ_MODE_SCHEDULE_DISPLAY_SCALARS = {
    "nominal": 1.0,
    "range": 1.15,
    "distribution": 1.25,
    "sensitivity": 1.35,
}

_UQ_MODE_MARGIN_DISPLAY_SCALARS = {
    "nominal": 1.0,
    "range": 1.05,
    "distribution": 1.1,
    "sensitivity": 1.2,
}

_ENTRY_TPS_FIDELITY_METHODS = tuple(selectable_tps_methods())

_THERMAL_FIDELITY_METHODS = tuple(selectable_thermal_fidelities())

def _l1_available_tps_materials() -> tuple[str, ...]:
    """TPS material candidates, derived from the catalogue rather than asserted.

    Arc B2. This was the hardcoded tuple ("HARLEM", "ZURAM", "ASTERM", "P50") — a
    four-item subset of the nine materials in
    `data/catalogue/tps/ablative_materials.yaml`, with no recorded criterion for
    why those four. The catalogue already encodes the rule: those are exactly the
    entries carrying `l1_available: true` (the others are `l1_available: false`,
    `status: alternative` reference materials). Deriving it means adding an L1
    material to the catalogue surfaces it as a candidate, instead of requiring a
    matching code edit that nothing would have prompted.

    Catalogue order is preserved, so the resulting sequence is identical to the
    tuple this replaces.

    Falls back to an empty tuple if the catalogue is unreadable: callers already
    treat an empty candidate list as "no selectable material", which fails closed.
    """
    path = Path("data/catalogue/tps/ablative_materials.yaml")
    if not path.exists():
        return ()
    try:
        payload = yaml.safe_load(path.read_text())
    except yaml.YAMLError:
        return ()
    if not isinstance(payload, dict):
        return ()
    products = payload.get("products")
    if not isinstance(products, list):
        return ()
    materials: list[str] = []
    for product in products:
        if not isinstance(product, dict) or not product.get("l1_available"):
            continue
        material = product.get("material")
        if isinstance(material, str) and material.strip():
            materials.append(material.strip())
    return tuple(materials)


_TPS_MATERIAL_CANDIDATES = _l1_available_tps_materials()

_SCENARIO_SWITCH_CACHE_TTL_SECONDS = 10 * 60

_SCENARIO_SWITCH_CACHE_MAX_ENTRIES = 24

_SENSITIVITY_CACHE_TTL_SECONDS = 10 * 60

_SENSITIVITY_CACHE_MAX_ENTRIES = 96

# Shared status vocabulary for the compatibility and ConOps projections; it was
# defined identically in both before Arc B1.
_VALID_COMPATIBILITY_STATES = {"valid", "warning", "blocked", "failed", "not_run"}
