"""Phase 30 / Plan 01 — Regulatory Posture Pydantic schema (CONTEXT D-04..D-07, D-12).

Validates data/catalogue/regulatory/<mission>/*.yaml files. Five entry types
+ one container per v6/DATA-MODEL.md §5.1.

CRIT-7 mitigation (D-06):
    Every verbatim-transcribed entry (Q1–Q5, outcomes A/B/C/D, OSA §5.7)
    carries a `verbatim: Verbatim` block with `text: str` + `source_sha: str`.
    The loader (app/views/_loaders.py — Plan 30-03) recomputes
    SHA-256(verbatim.text) and fails-load on mismatch. Schema-level
    validation here only enforces the hex format of source_sha.

lumai_position contract (D-07):
    The CAA pack explicitly records "no working hypothesis" for M1
    outcomes. lumai_position is nullable; when non-null, sibling
    position_date must also be set (model-level validator).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

# Minimum length of a Verbatim.source_sha hex prefix.
# 8 hex chars = 32 bits = effectively unique for our small source-pack set.
# Mirrors schema/system_architecture_schema.py._MIN_SHA_PREFIX_LEN.
_MIN_SHA_PREFIX_LEN = 8
_HEX_RE = re.compile(r"^[0-9a-f]+$")


# ── Verbatim block (CRIT-7 sub-model, D-06) ──────────────────────────
class Verbatim(BaseModel):
    """Verbatim transcription block — text + SHA-256 hex prefix (D-06).

    The loader (Plan 30-03) recomputes SHA-256(text) and fails-load on
    mismatch. Schema-level validation here only enforces the hex format
    of source_sha; loader-level recompute is the real CRIT-7 gate.
    """
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, description="Exact pack text being transcribed.")
    source_sha: str = Field(
        min_length=_MIN_SHA_PREFIX_LEN,
        description="SHA-256 hex prefix of `text` (>=8 lowercase hex chars). Loader recomputes and fails-load on mismatch.",
    )

    @field_validator("source_sha")
    @classmethod
    def _validate_sha_hex(cls, v: str) -> str:
        if not _HEX_RE.match(v):
            raise ValueError(f"source_sha must be lowercase hex; got {v!r}")
        return v


# ── OperatorPosture (D-04, D-05) ─────────────────────────────────────
class OperatorPosture(BaseModel):
    """M1 operator-posture singleton (D-04, D-05). Sourced from CAA §2.6 + §3.1."""
    model_config = ConfigDict(extra="forbid")

    operator_class: Literal["payload_customer", "capsule_operator", "spacecraft_operator"]
    space_object_owner: Literal["third_party_host", "lumai", "lvo"]
    deorbit_authority: str = Field(min_length=1, description="e.g. 'host_bus' or 'lvo_upper_stage'.")
    recovery_authority: str | None = Field(
        default=None,
        description="Null when recovery is not pursued (M1 ocean splashdown).",
    )
    recovery_mode: str = Field(min_length=1, description="e.g. 'ocean_splashdown_non_required'.")
    description: str = Field(min_length=1, description="Narrative description of the posture.")
    cite: str = Field(min_length=1, description="Short citation marker, e.g. 'CAA §2.6 + §3.1'.")


# ── LicensingQuestion (D-04, D-05, D-07, D-08) ───────────────────────
class LicensingQuestion(BaseModel):
    """One CAA pack licensing question (D-04, D-05, D-07, D-08).

    D-07: lumai_position is nullable; when non-null, sibling
    position_date must also be set. Both-null or both-non-null only.
    """
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, description="Pack-numbering ID, e.g. 'Q1'.")
    source_section: str = Field(min_length=1, description="e.g. 'CAA §3.1'.")
    cite: str = Field(min_length=1, description="Short citation marker, e.g. 'CAA §3.1 Q1'.")
    question: str = Field(min_length=1, description="The question (plain-text rendering of the verbatim block).")
    context: str = Field(min_length=1, description="Background paragraph from the pack.")
    lumai_position: str | None = Field(default=None, description="Working hypothesis if any; null when none.")
    position_date: date | None = Field(default=None, description="Date the lumai_position was recorded; null when lumai_position is null.")
    status: Literal["open", "provisional", "resolved"]
    caa_response: str | None = Field(default=None, description="CAA response captured post-meeting; null pre-meeting.")
    verbatim: Verbatim

    @model_validator(mode="after")
    def _lumai_position_dated(self) -> "LicensingQuestion":
        """D-07: lumai_position and position_date must be both null OR both non-null."""
        has_pos = self.lumai_position is not None
        has_date = self.position_date is not None
        if has_pos != has_date:
            raise ValueError(
                f"LicensingQuestion {self.id}: lumai_position and position_date "
                f"must be both set or both null (got lumai_position={self.lumai_position!r}, "
                f"position_date={self.position_date!r})"
            )
        return self


# ── OutcomeOption (D-04, D-05, D-09, D-21) ───────────────────────────
class OutcomeOption(BaseModel):
    """One CAA pack §3.1 outcome option (A/B/C/D for M1) (D-04, D-05, D-09, D-21).

    D-21: Offcanvas side-panel content (implications, evidence_required,
    gated_questions) is optional — empty defaults render an
    'implications under review' empty-state.
    """
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, description="Outcome letter, e.g. 'A'.")
    label: str = Field(min_length=1, description="Short label, e.g. 'Full licensing'.")
    orbital_licence: Literal["yes_ch6", "no", "osa_overseas"]
    return_licence: Literal["yes_ch8", "no"]
    rationale: str = Field(min_length=1, description="One-sentence rationale (verbatim from pack table).")
    cite: str = Field(min_length=1, description="Short citation marker, e.g. 'CAA §3.1 outcomes table'.")
    verbatim: Verbatim
    implications: list[str] = Field(default_factory=list)
    evidence_required: list[str] = Field(default_factory=list)
    gated_questions: list[str] = Field(
        default_factory=list,
        description="Question IDs gated by this outcome, e.g. ['Q1','Q3'].",
    )


# ── OsaApplicability (D-04, D-05, D-10) ──────────────────────────────
class OsaApplicability(BaseModel):
    """OSA 1986 applicability analysis for the mission (D-04, D-10).

    M1 sources from CAA §5.7. Cross-references licensing question Q5
    via linked_questions=["Q5"]. The schema does NOT resolve the
    reference — that is the loader's responsibility (Plan 30-03).
    """
    model_config = ConfigDict(extra="forbid")

    trigger_conditions: list[str] = Field(min_length=1, description="Conditions under which OSA may apply.")
    m1_assessment: str = Field(min_length=1, description="Mission-specific applicability assessment.")
    status: Literal["open", "provisional", "resolved"]
    linked_questions: list[str] = Field(default_factory=list, description="Cross-reference, e.g. ['Q5'].")
    cite: str = Field(min_length=1, description="Short citation marker, e.g. 'CAA §5.7'.")
    verbatim: Verbatim


# ── OpenItem (D-04, D-05, D-11, D-12) ────────────────────────────────
class OpenItem(BaseModel):
    """One blocking or non-blocking open item from CAA §5 (D-04, D-05, D-11, D-12).

    D-12: mission_links / system_links are cross-track references resolved
    by the loader (Plan 30-03) — the schema only validates the list shape.
    """
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, description="e.g. 'OI-M1-01'.")
    title: str = Field(min_length=1)
    category: Literal["licensing", "jurisdiction", "export_control", "biological", "safety_case"]
    description: str = Field(min_length=1)
    blocking: bool = Field(description="True if must be resolved before M1 licence application can be filed.")
    next_action: str = Field(min_length=1)
    mission_links: list[str] = Field(default_factory=list, description="Mission Design IDs.")
    system_links: list[str] = Field(default_factory=list, description="System Design IDs (e.g. DJ-03).")
    cite: str = Field(min_length=1, description="Short citation marker, e.g. 'CAA §5.3'.")


# ── Spectrum models (Phase 30 Safety Case refactor — Wave R6a) ────────
#
# The Spectrum & Frequency tab needs two kinds of RF data:
#   1. STATIC RF posture per phase (on_orbit / post_reentry): what spectrum
#      Lumai uses, who owns it, what the non-interference argument is.
#      → sourced from data/catalogue/regulatory/<mission>/spectrum.yaml
#   2. DYNAMIC analysis (ground-station visibility, link budget, descent
#      telemetry window): orbit-dependent, recomputed reactively.
#      → delivered via SPECTRUM_COMMS_DATA_STORE (NOT in this schema)
#
# These models cover (1) only. The Store payload schema lives in
# app/callbacks/step1_conops.py::_build_spectrum_store_payload — kept
# Python-side because it's a transport layer, not a catalogue contract.
class SpectrumBand(BaseModel):
    """One frequency band within a SpectrumRfPhase (typically post-re-entry)."""
    model_config = ConfigDict(extra="forbid")

    direction: Literal["uplink", "downlink", "bidirectional"]
    freq_mhz: float = Field(gt=0, description="Representative centre frequency in MHz.")
    allocation: str = Field(
        min_length=1,
        description="ITU allocation context, e.g. 'ITU Region 1/2/3 — Mobile-Satellite (Earth-to-Space)'.",
    )
    filing_admin: str = Field(
        min_length=1,
        description="Administration / operator responsible for the filing.",
    )
    lumai_role: Literal["subscriber", "operator", "none"] = Field(
        description="Lumai's relationship to this band: subscriber (commercial), operator (own filing), or none.",
    )


class SpectrumRfPhase(BaseModel):
    """One RF operational phase of the mission (on_orbit, post_reentry).

    Each phase carries the qualitative narrative for that phase plus an
    optional list of explicit bands. The host-managed on-orbit phase typically
    has no bands (Lumai operates none); the Iridium SBD post-re-entry phase
    has one band.
    """
    model_config = ConfigDict(extra="forbid")

    phase: Literal["on_orbit", "post_reentry"]
    label: str = Field(min_length=1)
    description: str = Field(min_length=1)
    lumai_rf_obligation: Literal[
        "none", "iridium_sbd_subscriber", "primary_operator", "secondary_operator"
    ]
    host_managed: bool
    bands: list[SpectrumBand] = Field(default_factory=list)


class SpectrumInterferenceBasis(BaseModel):
    """Per-phase analytical argument for non-interference (OfCom Q5)."""
    model_config = ConfigDict(extra="forbid")

    on_orbit: str = Field(min_length=1)
    post_reentry: str = Field(min_length=1)


class SpectrumHostDependencyFlag(BaseModel):
    """One TBD-pending-host item with provenance and current status."""
    model_config = ConfigDict(extra="forbid")

    item: str = Field(min_length=1, description="What is TBD, e.g. 'Host TT&C frequency band'.")
    status: Literal["tbd", "provisional", "confirmed"]
    required_from: str | None = Field(
        default=None,
        description="Who must provide the answer, e.g. 'Host operator at commitment'.",
    )
    note: str | None = Field(
        default=None,
        description="Optional clarification, e.g. provisional assumption being used.",
    )


class SpectrumPosture(BaseModel):
    """Top-level RF/spectrum static catalogue for one mission.

    Sourced from data/catalogue/regulatory/<mission>/spectrum.yaml.
    Consumed by build_spectrum_view() to render the static parts of
    the Safety Case → Spectrum & Frequency tab. Dynamic analysis
    (contact windows, link budget, descent telemetry window) is delivered
    separately via SPECTRUM_COMMS_DATA_STORE.
    """
    model_config = ConfigDict(extra="forbid")

    mission_id: Literal["M1", "M2", "M3"]
    rf_phases: list[SpectrumRfPhase] = Field(
        min_length=1,
        description="At least one phase — Hosted IOD has two (on_orbit + post_reentry).",
    )
    interference_basis: SpectrumInterferenceBasis
    host_dependency_flags: list[SpectrumHostDependencyFlag] = Field(default_factory=list)


# ── RegulatoryPosture container (D-04) ───────────────────────────────
class RegulatoryPosture(BaseModel):
    """Top-level container for one mission's regulatory posture catalogue (D-04).

    No cross-reference model_validator at this layer — D-13 places that gate
    at the loader level (Plan 30-03) where the live System / Mission Design
    catalogues are available.
    """
    model_config = ConfigDict(extra="forbid")

    mission_id: Literal["M1", "M2", "M3"]
    operator_posture: OperatorPosture
    licensing_questions: list[LicensingQuestion] = Field(default_factory=list)
    osa_applicability: OsaApplicability | None = None
    outcomes: list[OutcomeOption] = Field(default_factory=list)
    outcomes_top_callout: Verbatim | None = Field(
        default=None,
        description="Top-of-page outcomes callout (D-09). e.g. CAA pack §3.1 'Lumai does not have a working hypothesis...'.",
    )
    open_items: list[OpenItem] = Field(default_factory=list)
