"""P32.T1 — Pydantic schema for typed uncertainty dispersion catalogue.

Schema for `data/uncertainty_models.yaml` expanded from EIP-only
(Phase 13 baseline) to the full canonical-input-dispersion catalogue
per [docs/reference/archive/evolution_plan.md §7.5].

Each entry is a `DispersionEntry` carrying value + units + source +
rationale + optional distribution_type + optional pending (the
catalogue-OPEN pattern when value is null).

Sections (8) per evolution plan §7.5:
    eip, aerodynamic, atmospheric, mass_properties,
    power, thermal, link_budget, cost

Lifetime dispersions are NOT a separate section — they are cross-
references to `aerodynamic.cd` + `atmospheric.density` consumed by
`app.domain.orbit_mechanics.compute_decay_distribution` (P38).

Migration note (T3): the legacy YAML had a `uncertainty_models.default`
wrapper. The `default` intermediate level is dropped during T3
migration — sections sit directly under `uncertainty_models`. Backward
compatibility for existing consumers (`analyses/aerodynamics/
entry_cd_band.py`, `analyses/astrodynamics/reentry_ec_mc.py`,
fast_path MC) is provided by `DispersionsConfig.legacy_flat()` (T2),
which projects the typed entries back to the original flat-dict keys
(`eip_fpa_sigma_deg`, `mass_sigma_pct`, etc).

This file is internal (underscore prefix). Consumers should import the
loader function from `analyses` (T2 will re-export); the Pydantic
classes are not part of the public API.

Companion to:
    - docs/reference/archive/evolution_plan.md §7.5, §10.7
    - docs/reference/archive/implementation_plan.md §5 / Phase 32
    - docs/reference/archive/EXECUTION.md P32.T1
"""
from __future__ import annotations

from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


# ── Distribution family ───────────────────────────────────────────────


DistributionType = Literal["gaussian", "uniform", "lognormal", "triangular"]
"""Supported dispersion distribution families.

Most dispersions in the catalogue are Gaussian and use the default.
Declare explicitly when not (e.g. cost lines often log-normal, μg
quality envelopes often triangular).
"""


# ── DispersionEntry — the leaf schema ─────────────────────────────────


class DispersionEntry(BaseModel):
    """A single typed dispersion sigma with provenance.

    Catalogue-OPEN pattern: `value=None` is permitted only when
    `pending` is set to a closing action. The model validator enforces
    this XOR rule — preventing both "silent None" (forgotten value)
    and "pending with value" (stale annotation).

    Example (EIP FPA, CLOSED entry):
        DispersionEntry(
            value=0.3,
            units="deg",
            source="Heritage CubeLab MK-II flight data",
            rationale=(
                "EIP FPA dispersion at re-entry interface, derived "
                "from prior CubeLab MK-II flight reconstruction."
            ),
        )

    Example (cost line, catalogue-OPEN entry):
        DispersionEntry(
            value=None,
            units="GBP",
            source="data/catalogue/programme/wbs_costs.yaml",
            rationale=(
                "Per-WBS-line cost σ pending Q3 BOM finalisation; "
                "current point estimate carries no uncertainty band."
            ),
            pending="Q3 2026 BOM finalisation",
        )
    """

    model_config = ConfigDict(extra="forbid")

    value: float | None = Field(
        description=(
            "Sigma value in the declared `units`. `None` permitted only "
            "when `pending` is set (catalogue-OPEN pattern)."
        ),
    )
    units: str = Field(
        min_length=1,
        description=(
            "Units of `value` (e.g. 'deg', 'm/s', '%', 'kg'). Drives the "
            "`legacy_flat()` key suffix per T2 projection rules."
        ),
    )
    source: str = Field(
        min_length=1,
        description=(
            "Catalogue file or document reference (e.g. "
            "'data/catalogue/launch/falcon9_bandwagon.yaml', "
            "'Heritage CubeLab MK-II flight data')."
        ),
    )
    rationale: str = Field(
        min_length=1,
        description=(
            "1–2 sentence justification linking `value` to the source "
            "evidence. Read by reviewers; should be defensible to a TRB."
        ),
    )
    distribution_type: DistributionType = Field(
        default="gaussian",
        description=(
            "Distribution family. Default Gaussian; declare explicitly "
            "for log-normal (cost), uniform (interval-bounding), or "
            "triangular (expert-elicited)."
        ),
    )
    pending: str | None = Field(
        default=None,
        description=(
            "If `value` is None, names the closing action that will "
            "populate it (catalogue-OPEN pattern, evolution plan §1)."
        ),
    )

    @model_validator(mode="after")
    def _value_xor_pending(self) -> DispersionEntry:
        """Catalogue-OPEN rule: `value=None` iff `pending` is set.

        Prevents two failure modes:
          1. Silent None — forgetting to record either a value or the
             closing action. Reads as "missing data" rather than
             "intentional OPEN" at the cell level.
          2. Pending with value — stale annotation where someone
             populated the value but forgot to remove `pending`.
        """
        if self.value is None and self.pending is None:
            raise ValueError(
                "DispersionEntry: value=None requires `pending` to name "
                "the closing action (catalogue-OPEN pattern per "
                "docs/reference/archive/evolution_plan.md §1)."
            )
        if self.value is not None and self.pending is not None:
            raise ValueError(
                "DispersionEntry: `pending` is for catalogue-OPEN "
                "entries only — remove `pending` when value is set, or "
                "set value=None."
            )
        return self


# ── DispersionsConfig — the 8-section root ────────────────────────────


class DispersionsConfig(BaseModel):
    """Root config matching the content under `uncertainty_models:` in
    `data/uncertainty_models.yaml`.

    Eight sections per docs/reference/archive/evolution_plan.md §7.5. Each section is
    a free-form dict of `DispersionEntry` instances keyed by domain
    vocabulary (e.g. `eip.fpa`, `aerodynamic.cd`, `cost.<wbs_line_id>`).
    The flexible dict shape supports section evolution (e.g.
    atmospheric becoming altitude-dependent) without schema churn.

    Lifetime dispersions are NOT a separate section — they cross-
    reference `aerodynamic.cd` + `atmospheric.density` and are
    composed at the consumer layer (P38 `compute_decay_distribution`).

    Per-section default `dict` allows a partially-populated YAML during
    migration (T3–T5 land sections incrementally); T6 enforces full
    coverage via a section-presence test against evolution plan §7.5.
    """

    model_config = ConfigDict(extra="forbid")

    eip: dict[str, DispersionEntry] = Field(
        default_factory=dict,
        description=(
            "EIP dispersions (FPA, velocity, altitude). Phase 13 "
            "baseline; carried forward into the typed format."
        ),
    )
    aerodynamic: dict[str, DispersionEntry] = Field(
        default_factory=dict,
        description="Aerodynamic dispersions (Cd, lift coefficient).",
    )
    atmospheric: dict[str, DispersionEntry] = Field(
        default_factory=dict,
        description=(
            "Atmospheric dispersions (density σ; altitude-dependent "
            "profile if data available — entry names encode altitude "
            "band, e.g. `density_0_120km`)."
        ),
    )
    mass_properties: dict[str, DispersionEntry] = Field(
        default_factory=dict,
        description=(
            "Mass-property dispersions (mass σ, CG σ, MoI σ — per-axis "
            "where applicable, e.g. `moi_xx`, `moi_yy`, `moi_zz`)."
        ),
    )
    power: dict[str, DispersionEntry] = Field(
        default_factory=dict,
        description=(
            "Power dispersions (peak-draw σ, duty-cycle σ — per-mode "
            "where applicable, entry names encode mode: e.g. "
            "`peak_draw_science`, `duty_cycle_safe`)."
        ),
    )
    thermal: dict[str, DispersionEntry] = Field(
        default_factory=dict,
        description=(
            "Thermal dispersions (host-provision σ, dissipation σ, "
            "conduction-coefficient σ)."
        ),
    )
    link_budget: dict[str, DispersionEntry] = Field(
        default_factory=dict,
        description=(
            "Link-budget dispersions (atmospheric loss σ, pointing σ, "
            "antenna gain σ, polarisation σ). Consumed by P48 link "
            "margin PCE + FORM reliability."
        ),
    )
    cost: dict[str, DispersionEntry] = Field(
        default_factory=dict,
        description=(
            "Cost dispersions (per-WBS-line σ; entries named by "
            "WBS-line ID, coordinated with analyses.cost). Consumed "
            "by P49 cost UQ."
        ),
    )

    # ── legacy_flat() — T2 ────────────────────────────────────────────

    def legacy_flat(self) -> dict[str, float]:
        """Project typed dispersions back to the 6 legacy flat-dict keys.

        Returns a ``dict[str, float]`` compatible with the pre-T3 flat
        ``uncertainty_models.yaml`` shape consumed by:
          - ``analyses/aerodynamics/entry_cd_band.py``
          - ``analyses/astrodynamics/reentry_ec_mc.py``
          - fast-path MC consumers
          - ``analyses.types.UncertaintyModel`` (default values mirror this)

        Projection table (explicit — not a formula):

        ┌─────────────────────────────┬──────────────────────┬─────────┐
        │ Legacy key                  │ Section              │ Entry   │
        ├─────────────────────────────┼──────────────────────┼─────────┤
        │ eip_fpa_sigma_deg           │ eip                  │ fpa     │
        │ eip_velocity_sigma_ms       │ eip                  │ velocity│
        │ eip_altitude_sigma_km       │ eip                  │ altitude│
        │ mass_sigma_pct              │ mass_properties      │ mass    │
        │ cd_sigma_pct                │ aerodynamic          │ cd      │
        │ density_sigma_pct           │ atmospheric          │ density │
        └─────────────────────────────┴──────────────────────┴─────────┘

        The legacy keys are intentionally inconsistent (``eip_*`` is
        section-prefixed; ``mass_sigma_pct`` etc. are not).  This table
        reproduces that inconsistency verbatim so existing consumers
        receive the exact same dict shape as before T3 migration.

        New catalogue entries (e.g. ``power.peak_draw_science``) do NOT
        get a legacy projection — they are consumed via the typed view
        only.  ``legacy_flat()`` will silently omit any key whose entry
        is pending (``value=None``).

        Returns
        -------
        dict[str, float]
            Subset of the 6 legacy keys for which the catalogue entry is
            CLOSED (``value`` is not None).  Callers relying on all 6 keys
            should fall back to ``UncertaintyModel`` defaults for any key
            absent from the returned dict.
        """
        result: dict[str, float] = {}
        for legacy_key, (section_name, entry_name) in _LEGACY_PROJECTION.items():
            section: dict[str, DispersionEntry] = getattr(self, section_name, {})
            entry = section.get(entry_name)
            if entry is not None and entry.value is not None:
                result[legacy_key] = entry.value
        return result


# ── Projection table — explicit, not formula-based ────────────────────
#
# The legacy flat-dict keys are inconsistent: eip_* keys are section-
# prefixed, while mass_sigma_pct / cd_sigma_pct / density_sigma_pct
# are not.  An auto-derivation formula can't reproduce this without
# special-casing, so we use an explicit lookup that is readable and
# auditable.
#
# Tuple layout: (section_attr_on_DispersionsConfig, entry_key_in_section)
#
_LEGACY_PROJECTION: dict[str, tuple[str, str]] = {
    "eip_fpa_sigma_deg":     ("eip",             "fpa"),
    "eip_velocity_sigma_ms": ("eip",             "velocity"),
    "eip_altitude_sigma_km": ("eip",             "altitude"),
    "mass_sigma_pct":        ("mass_properties", "mass"),
    "cd_sigma_pct":          ("aerodynamic",     "cd"),
    "density_sigma_pct":     ("atmospheric",     "density"),
}


# ── Loader ────────────────────────────────────────────────────────────


import functools  # noqa: E402  (import at module level but after model defs)
from pathlib import Path  # noqa: E402

import yaml  # noqa: E402

_DEFAULT_YAML_PATH: Path = (
    Path(__file__).resolve().parent.parent / "data" / "uncertainty_models.yaml"
)

# Synthetic provenance strings used when synthesizing DispersionEntry
# objects from a legacy flat-dict YAML (old format).  These are internal
# to the migration shim and will disappear when T3 migrates the YAML.
_LEGACY_SOURCE = "data/uncertainty_models.yaml (pre-T3 flat format)"
_LEGACY_RATIONALE = (
    "Migrated from flat uncertainty_models.yaml (pre-T3 Phase 13 baseline). "
    "Replace with full provenance during T3 YAML migration."
)

# Reverse-projection for old-format synthesis:
# legacy_key → (section_attr, entry_name)
# Same as _LEGACY_PROJECTION; kept together for readability.
_FLAT_TO_TYPED: dict[str, tuple[str, str]] = {v: k for k, v in {
    ("eip",             "fpa"):      "eip_fpa_sigma_deg",
    ("eip",             "velocity"): "eip_velocity_sigma_ms",
    ("eip",             "altitude"): "eip_altitude_sigma_km",
    ("mass_properties", "mass"):     "mass_sigma_pct",
    ("aerodynamic",     "cd"):       "cd_sigma_pct",
    ("atmospheric",     "density"):  "density_sigma_pct",
}.items()}


def _from_legacy_flat(flat: dict[str, float]) -> DispersionsConfig:
    """Synthesize a DispersionsConfig from the pre-T3 flat dict.

    Used when the YAML still uses the old ``uncertainty_models.default``
    shape.  Creates minimal ``DispersionEntry`` objects for the 6 known
    legacy keys so that ``DispersionsConfig.legacy_flat()`` can round-
    trip them back out cleanly.

    New sections (power, thermal, link_budget, cost) are left empty;
    their T5/T6 migrations will populate them.
    """
    eip: dict[str, DispersionEntry] = {}
    aerodynamic: dict[str, DispersionEntry] = {}
    atmospheric: dict[str, DispersionEntry] = {}
    mass_properties: dict[str, DispersionEntry] = {}

    _section_map: dict[str, dict[str, DispersionEntry]] = {
        "eip": eip,
        "aerodynamic": aerodynamic,
        "atmospheric": atmospheric,
        "mass_properties": mass_properties,
    }

    for legacy_key, (section_name, entry_name) in _LEGACY_PROJECTION.items():
        if legacy_key in flat:
            _section_map[section_name][entry_name] = DispersionEntry(
                value=float(flat[legacy_key]),
                units=_LEGACY_UNITS.get(legacy_key, ""),
                source=_LEGACY_SOURCE,
                rationale=_LEGACY_RATIONALE,
            )

    return DispersionsConfig(
        eip=eip,
        aerodynamic=aerodynamic,
        atmospheric=atmospheric,
        mass_properties=mass_properties,
    )


# Units for legacy entries — needed by DispersionEntry.units (required field).
_LEGACY_UNITS: dict[str, str] = {
    "eip_fpa_sigma_deg":     "deg",
    "eip_velocity_sigma_ms": "m/s",
    "eip_altitude_sigma_km": "km",
    "mass_sigma_pct":        "%",
    "cd_sigma_pct":          "%",
    "density_sigma_pct":     "%",
}


@functools.lru_cache(maxsize=4)
def load_uncertainty_models(
    yaml_path: Path = _DEFAULT_YAML_PATH,
) -> DispersionsConfig:
    """Load and validate ``data/uncertainty_models.yaml``.

    Handles both the legacy flat format (pre-T3) and the new sectioned
    format (post-T3).  In-process memoized via ``functools.lru_cache``
    — same semantics as ``@cache.memoize()`` in ``app/views/_loaders.py``
    but without the ``app.cache`` dependency (``analyses/`` must not
    import from ``app/``).

    Format detection
    ----------------
    Old format (Phase 13 baseline, pre-T3)::

        uncertainty_models:
          default:
            eip_fpa_sigma_deg: 0.3
            eip_velocity_sigma_ms: 50.0
            ...

    New format (post-T3 migration)::

        uncertainty_models:
          eip:
            fpa:
              value: 0.3
              units: deg
              source: ...
              rationale: ...

    Callers that still need the flat dict::

        from analyses import load_uncertainty_models
        cfg = load_uncertainty_models()
        flat = cfg.legacy_flat()   # {"eip_fpa_sigma_deg": 0.3, ...}

    Parameters
    ----------
    yaml_path:
        Path to ``uncertainty_models.yaml``.  Default resolves relative
        to this file's location so it works from any working directory.
        Override in tests::

            tmp = tmp_path / "uncertainty_models.yaml"
            tmp.write_text("uncertainty_models:\\n  eip: {}\\n")
            cfg = load_uncertainty_models(tmp)

    Returns
    -------
    DispersionsConfig
        Validated, typed dispersion catalogue.  Access sections directly
        (``cfg.eip["fpa"].value``) or via the legacy projection
        (``cfg.legacy_flat()``).

    Raises
    ------
    FileNotFoundError
        If ``yaml_path`` does not exist.
    pydantic.ValidationError
        If the new-format YAML content fails schema validation.
    KeyError / TypeError
        If the YAML is malformed (missing ``uncertainty_models`` root key
        or non-dict content).
    """
    raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    content: dict = raw.get("uncertainty_models", {})

    if "default" in content:
        # Old flat format — synthesize typed config for backward compat.
        # The "default" key is dropped in T3; until then, read the flat dict.
        flat: dict[str, float] = content["default"]
        return _from_legacy_flat(flat)

    # New sectioned format — validate with Pydantic.
    return DispersionsConfig.model_validate(content)
