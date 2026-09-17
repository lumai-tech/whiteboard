"""Phase 30 / Plan 01 — Regulatory Posture schema test coverage (D-04..D-07, D-12, D-23).

Covers the Pydantic models in schema.regulatory_posture_schema:
    Verbatim, OperatorPosture, LicensingQuestion, OutcomeOption,
    OsaApplicability, OpenItem, RegulatoryPosture (container),
    + Safety Case spectrum models (Wave R6a refactor):
      SpectrumBand, SpectrumRfPhase, SpectrumInterferenceBasis,
      SpectrumHostDependencyFlag, SpectrumPosture.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schema.regulatory_posture_schema import (
    LicensingQuestion,
    OperatorPosture,
    OpenItem,
    OsaApplicability,
    OutcomeOption,
    RegulatoryPosture,
    SpectrumBand,
    SpectrumHostDependencyFlag,
    SpectrumInterferenceBasis,
    SpectrumPosture,
    SpectrumRfPhase,
    Verbatim,
)


# ── shared fixtures ────────────────────────────────────────────────

def _verbatim(text: str = "Sample verbatim text.") -> Verbatim:
    return Verbatim(text=text, source_sha="abc12345")  # 8 lowercase hex chars


def _operator_posture() -> OperatorPosture:
    return OperatorPosture(
        operator_class="payload_customer",
        space_object_owner="third_party_host",
        deorbit_authority="host_bus",
        recovery_authority=None,
        recovery_mode="ocean_splashdown_non_required",
        description="M1 operator posture.",
        cite="CAA §2.6 + §3.1",
    )


def _licensing_question(status: str = "open") -> LicensingQuestion:
    return LicensingQuestion(
        id="Q1",
        source_section="CAA §3.1",
        cite="CAA §3.1 Q1",
        question="Is Lumai the operator of a space object for M1?",
        context="The host bus is the space object.",
        lumai_position=None,
        position_date=None,
        status=status,  # type: ignore[arg-type]
        caa_response=None,
        verbatim=_verbatim(),
    )


def _outcome(id_: str = "A") -> OutcomeOption:
    return OutcomeOption(
        id=id_,
        label="Full licensing",
        orbital_licence="yes_ch6",
        return_licence="yes_ch8",
        rationale="Conservative posture.",
        cite="CAA §3.1 outcomes table",
        verbatim=_verbatim("Outcome A row text."),
    )


def _osa() -> OsaApplicability:
    return OsaApplicability(
        trigger_conditions=["UK entity procures launch from foreign site."],
        m1_assessment="Likely applicable.",
        status="open",
        linked_questions=["Q5"],
        cite="CAA §5.7",
        verbatim=_verbatim("OSA 1986 trigger conditions."),
    )


def _open_item(category: str = "licensing", blocking: bool = True) -> OpenItem:
    return OpenItem(
        id="OI-M1-01",
        title="Hosted-payload licensing framework",
        category=category,  # type: ignore[arg-type]
        description="Top-level open item.",
        blocking=blocking,
        next_action="Engage CAA in pre-application meeting.",
        mission_links=[],
        system_links=[],
        cite="CAA §5.1",
    )


# ── tests ───────────────────────────────────────────────────────────


class TestVerbatim:
    """D-06 — Verbatim block + source_sha hex validation."""

    def test_happy_path(self) -> None:
        v = _verbatim()
        assert v.text == "Sample verbatim text."
        assert v.source_sha == "abc12345"

    def test_empty_text_raises(self) -> None:
        with pytest.raises(ValidationError):
            Verbatim(text="", source_sha="abc12345")

    def test_short_sha_raises(self) -> None:
        with pytest.raises(ValidationError):
            Verbatim(text="x", source_sha="abc")  # 3 chars < 8

    def test_uppercase_sha_raises(self) -> None:
        with pytest.raises(ValidationError):
            Verbatim(text="x", source_sha="ABC12345")

    def test_non_hex_sha_raises(self) -> None:
        with pytest.raises(ValidationError):
            Verbatim(text="x", source_sha="zzzzzzzz")  # z not hex

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Verbatim(text="x", source_sha="abc12345", extra_unknown="boom")  # type: ignore[call-arg]


class TestOperatorPosture:
    """D-04, D-05 — OperatorPosture happy path + enums + extra=forbid."""

    def test_happy_path(self) -> None:
        op = _operator_posture()
        assert op.operator_class == "payload_customer"
        assert op.recovery_authority is None

    @pytest.mark.parametrize("op_class", ["payload_customer", "capsule_operator", "spacecraft_operator"])
    def test_operator_class_enum_allowed(self, op_class: str) -> None:
        op = _operator_posture().model_copy(update={"operator_class": op_class})
        assert op.operator_class == op_class

    def test_operator_class_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            OperatorPosture(
                operator_class="not_a_class",  # type: ignore[arg-type]
                space_object_owner="third_party_host",
                deorbit_authority="host_bus",
                recovery_authority=None,
                recovery_mode="ocean_splashdown_non_required",
                description="d",
                cite="c",
            )

    @pytest.mark.parametrize("owner", ["third_party_host", "lumai", "lvo"])
    def test_space_object_owner_enum_allowed(self, owner: str) -> None:
        op = _operator_posture().model_copy(update={"space_object_owner": owner})
        assert op.space_object_owner == owner

    def test_space_object_owner_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            OperatorPosture(
                operator_class="payload_customer",
                space_object_owner="boom",  # type: ignore[arg-type]
                deorbit_authority="host_bus",
                recovery_authority=None,
                recovery_mode="ocean_splashdown_non_required",
                description="d",
                cite="c",
            )

    def test_recovery_authority_nullable(self) -> None:
        op = _operator_posture().model_copy(update={"recovery_authority": "lvo_upper_stage"})
        assert op.recovery_authority == "lvo_upper_stage"

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            OperatorPosture(
                operator_class="payload_customer",
                space_object_owner="third_party_host",
                deorbit_authority="host_bus",
                recovery_authority=None,
                recovery_mode="ocean_splashdown_non_required",
                description="d",
                cite="c",
                extra="boom",  # type: ignore[call-arg]
            )


class TestLicensingQuestion:
    """D-04, D-05, D-07 — LicensingQuestion + position_date co-binding."""

    def test_happy_path_null_position(self) -> None:
        q = _licensing_question()
        assert q.id == "Q1"
        assert q.lumai_position is None
        assert q.position_date is None
        assert q.status == "open"

    def test_happy_path_dated_position(self) -> None:
        q = _licensing_question().model_copy(update={
            "lumai_position": "Outcome A is conservative.",
            "position_date": date(2026, 6, 6),
        })
        assert q.lumai_position is not None
        assert q.position_date == date(2026, 6, 6)

    def test_position_without_date_raises(self) -> None:
        # Must construct via __init__ to trigger model_validator (model_copy bypasses validation by default).
        with pytest.raises(ValidationError):
            LicensingQuestion(
                id="Q1",
                source_section="CAA §3.1",
                cite="CAA §3.1 Q1",
                question="x",
                context="x",
                lumai_position="Outcome A.",
                position_date=None,
                status="open",
                caa_response=None,
                verbatim=_verbatim(),
            )

    def test_date_without_position_raises(self) -> None:
        with pytest.raises(ValidationError):
            LicensingQuestion(
                id="Q1",
                source_section="CAA §3.1",
                cite="CAA §3.1 Q1",
                question="x",
                context="x",
                lumai_position=None,
                position_date=date(2026, 6, 6),
                status="open",
                caa_response=None,
                verbatim=_verbatim(),
            )

    @pytest.mark.parametrize("s", ["open", "provisional", "resolved"])
    def test_status_enum_allowed(self, s: str) -> None:
        q = _licensing_question(status=s)
        assert q.status == s

    def test_status_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            _licensing_question(status="invalid")

    def test_verbatim_required(self) -> None:
        with pytest.raises(ValidationError):
            LicensingQuestion(
                id="Q1",
                source_section="CAA §3.1",
                cite="CAA §3.1 Q1",
                question="x",
                context="x",
                status="open",
            )  # type: ignore[call-arg]

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            LicensingQuestion(
                id="Q1",
                source_section="CAA §3.1",
                cite="CAA §3.1 Q1",
                question="x",
                context="x",
                lumai_position=None,
                position_date=None,
                status="open",
                caa_response=None,
                verbatim=_verbatim(),
                extra_field="boom",  # type: ignore[call-arg]
            )


class TestOutcomeOption:
    """D-04, D-05, D-09, D-21 — OutcomeOption + Offcanvas side-panel fields."""

    def test_happy_path(self) -> None:
        o = _outcome()
        assert o.id == "A"
        assert o.orbital_licence == "yes_ch6"
        assert o.implications == []
        assert o.evidence_required == []
        assert o.gated_questions == []

    @pytest.mark.parametrize("ol", ["yes_ch6", "no", "osa_overseas"])
    def test_orbital_licence_enum(self, ol: str) -> None:
        o = _outcome().model_copy(update={"orbital_licence": ol})
        assert o.orbital_licence == ol

    def test_orbital_licence_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            OutcomeOption(
                id="A",
                label="L",
                orbital_licence="ch6",  # type: ignore[arg-type]
                return_licence="yes_ch8",
                rationale="r",
                cite="c",
                verbatim=_verbatim(),
            )

    @pytest.mark.parametrize("rl", ["yes_ch8", "no"])
    def test_return_licence_enum(self, rl: str) -> None:
        o = _outcome().model_copy(update={"return_licence": rl})
        assert o.return_licence == rl

    def test_return_licence_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            OutcomeOption(
                id="A",
                label="L",
                orbital_licence="yes_ch6",
                return_licence="ch8",  # type: ignore[arg-type]
                rationale="r",
                cite="c",
                verbatim=_verbatim(),
            )

    def test_side_panel_fields_populated(self) -> None:
        o = _outcome().model_copy(update={
            "implications": ["Higher legal cost."],
            "evidence_required": ["Lumai operator claim evidence."],
            "gated_questions": ["Q1", "Q3"],
        })
        assert o.gated_questions == ["Q1", "Q3"]
        assert o.implications == ["Higher legal cost."]
        assert o.evidence_required == ["Lumai operator claim evidence."]

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            OutcomeOption(
                id="A",
                label="L",
                orbital_licence="yes_ch6",
                return_licence="yes_ch8",
                rationale="r",
                cite="c",
                verbatim=_verbatim(),
                extra="boom",  # type: ignore[call-arg]
            )


class TestOsaApplicability:
    """D-04, D-05, D-10 — OsaApplicability + linked_questions cross-ref shape."""

    def test_happy_path(self) -> None:
        o = _osa()
        assert o.linked_questions == ["Q5"]
        assert o.status == "open"

    def test_empty_trigger_conditions_raises(self) -> None:
        with pytest.raises(ValidationError):
            OsaApplicability(
                trigger_conditions=[],
                m1_assessment="x",
                status="open",
                linked_questions=["Q5"],
                cite="CAA §5.7",
                verbatim=_verbatim(),
            )

    @pytest.mark.parametrize("s", ["open", "provisional", "resolved"])
    def test_status_enum_allowed(self, s: str) -> None:
        o = _osa().model_copy(update={"status": s})
        assert o.status == s

    def test_status_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            OsaApplicability(
                trigger_conditions=["x"],
                m1_assessment="x",
                status="boom",  # type: ignore[arg-type]
                linked_questions=[],
                cite="c",
                verbatim=_verbatim(),
            )

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            OsaApplicability(
                trigger_conditions=["x"],
                m1_assessment="x",
                status="open",
                linked_questions=[],
                cite="c",
                verbatim=_verbatim(),
                extra="boom",  # type: ignore[call-arg]
            )


class TestOpenItem:
    """D-04, D-05, D-11, D-12 — OpenItem categories + link list shape."""

    @pytest.mark.parametrize("cat", ["licensing", "jurisdiction", "export_control", "biological", "safety_case"])
    def test_category_enum_allowed(self, cat: str) -> None:
        oi = _open_item(category=cat)
        assert oi.category == cat

    def test_category_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            _open_item(category="not_a_category")

    def test_links_default_empty(self) -> None:
        oi = _open_item()
        assert oi.mission_links == []
        assert oi.system_links == []

    def test_links_populated(self) -> None:
        oi = _open_item().model_copy(update={
            "mission_links": ["regulatory_pathway"],
            "system_links": ["DJ-03"],
        })
        assert oi.system_links == ["DJ-03"]
        assert oi.mission_links == ["regulatory_pathway"]

    def test_blocking_bool_required(self) -> None:
        with pytest.raises(ValidationError):
            OpenItem(
                id="OI-M1-01",
                title="t",
                category="licensing",
                description="d",
                next_action="n",
                cite="c",
            )  # type: ignore[call-arg]

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            OpenItem(
                id="OI-M1-01",
                title="t",
                category="licensing",
                description="d",
                blocking=True,
                next_action="n",
                cite="c",
                extra="boom",  # type: ignore[call-arg]
            )


class TestRegulatoryPostureContainer:
    """D-04 — full container round-trip."""

    def test_happy_path_full(self) -> None:
        r = RegulatoryPosture(
            mission_id="M1",
            operator_posture=_operator_posture(),
            licensing_questions=[_licensing_question()],
            osa_applicability=_osa(),
            outcomes=[_outcome()],
            open_items=[_open_item()],
        )
        assert r.mission_id == "M1"
        assert len(r.licensing_questions) == 1
        assert r.osa_applicability is not None
        assert len(r.outcomes) == 1
        assert len(r.open_items) == 1

    @pytest.mark.parametrize("mid", ["M1", "M2", "M3"])
    def test_mission_id_enum_allowed(self, mid: str) -> None:
        r = RegulatoryPosture(
            mission_id=mid,  # type: ignore[arg-type]
            operator_posture=_operator_posture(),
        )
        assert r.mission_id == mid

    def test_mission_id_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            RegulatoryPosture(
                mission_id="M4",  # type: ignore[arg-type]
                operator_posture=_operator_posture(),
            )

    def test_osa_optional(self) -> None:
        r = RegulatoryPosture(
            mission_id="M1",
            operator_posture=_operator_posture(),
        )
        assert r.osa_applicability is None
        assert r.licensing_questions == []
        assert r.outcomes == []
        assert r.open_items == []

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            RegulatoryPosture(
                mission_id="M1",
                operator_posture=_operator_posture(),
                extra="boom",  # type: ignore[call-arg]
            )

    def test_outcomes_top_callout(self) -> None:
        """D-09 — outcomes_top_callout: Verbatim | None field accepts both populated and None."""
        # None default
        r_none = RegulatoryPosture(
            mission_id="M1",
            operator_posture=_operator_posture(),
        )
        assert r_none.outcomes_top_callout is None

        # Populated Verbatim
        callout = Verbatim(
            text="Lumai does not have a working hypothesis on which outcome is correct.",
            source_sha="abc12345",
        )
        r_set = RegulatoryPosture(
            mission_id="M1",
            operator_posture=_operator_posture(),
            outcomes_top_callout=callout,
        )
        assert r_set.outcomes_top_callout is not None
        assert "working hypothesis" in r_set.outcomes_top_callout.text
        assert r_set.outcomes_top_callout.source_sha == "abc12345"


# ── Safety Case refactor (Wave R6a) — Spectrum models ─────────────────


def _spectrum_band() -> SpectrumBand:
    return SpectrumBand(
        direction="uplink",
        freq_mhz=1621.35,
        allocation="ITU Region 1/2/3 — Mobile-Satellite (Earth-to-Space)",
        filing_admin="Iridium (US filing via FCC, ITU Notice 2571)",
        lumai_role="subscriber",
    )


def _on_orbit_phase() -> SpectrumRfPhase:
    return SpectrumRfPhase(
        phase="on_orbit",
        label="On-Orbit",
        description="Lumai operates no radio during the orbital phase.",
        lumai_rf_obligation="none",
        host_managed=True,
        bands=[],
    )


def _post_reentry_phase() -> SpectrumRfPhase:
    return SpectrumRfPhase(
        phase="post_reentry",
        label="Post-Re-Entry (Iridium SBD)",
        description="Iridium SBD transmits science data after splashdown.",
        lumai_rf_obligation="iridium_sbd_subscriber",
        host_managed=False,
        bands=[_spectrum_band()],
    )


def _spectrum_posture() -> SpectrumPosture:
    return SpectrumPosture(
        mission_id="M1",
        rf_phases=[_on_orbit_phase(), _post_reentry_phase()],
        interference_basis=SpectrumInterferenceBasis(
            on_orbit="Lumai does not operate any transmitter during the orbital phase.",
            post_reentry="Iridium SBD operates under Iridium's existing spectrum authorisation.",
        ),
        host_dependency_flags=[
            SpectrumHostDependencyFlag(
                item="Host TT&C frequency band",
                status="tbd",
                required_from="Host operator at commitment",
            ),
        ],
    )


class TestSpectrumBand:
    """Wave R6a — SpectrumBand: direction enum, positive freq, lumai_role enum, extra=forbid."""

    def test_happy_path(self) -> None:
        b = _spectrum_band()
        assert b.direction == "uplink"
        assert b.freq_mhz == 1621.35
        assert b.lumai_role == "subscriber"

    @pytest.mark.parametrize("direction", ["uplink", "downlink", "bidirectional"])
    def test_direction_enum_allowed(self, direction: str) -> None:
        b = SpectrumBand(
            direction=direction,  # type: ignore[arg-type]
            freq_mhz=1.0,
            allocation="x",
            filing_admin="x",
            lumai_role="none",
        )
        assert b.direction == direction

    def test_direction_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumBand(
                direction="sideways",  # type: ignore[arg-type]
                freq_mhz=1.0,
                allocation="x",
                filing_admin="x",
                lumai_role="none",
            )

    def test_negative_freq_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumBand(
                direction="uplink",
                freq_mhz=-1.0,
                allocation="x",
                filing_admin="x",
                lumai_role="subscriber",
            )

    def test_zero_freq_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumBand(
                direction="uplink",
                freq_mhz=0.0,
                allocation="x",
                filing_admin="x",
                lumai_role="subscriber",
            )

    @pytest.mark.parametrize("role", ["subscriber", "operator", "none"])
    def test_lumai_role_enum_allowed(self, role: str) -> None:
        b = SpectrumBand(
            direction="uplink",
            freq_mhz=1.0,
            allocation="x",
            filing_admin="x",
            lumai_role=role,  # type: ignore[arg-type]
        )
        assert b.lumai_role == role

    def test_lumai_role_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumBand(
                direction="uplink",
                freq_mhz=1.0,
                allocation="x",
                filing_admin="x",
                lumai_role="reseller",  # type: ignore[arg-type]
            )

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumBand(
                direction="uplink",
                freq_mhz=1.0,
                allocation="x",
                filing_admin="x",
                lumai_role="none",
                extra="boom",  # type: ignore[call-arg]
            )


class TestSpectrumRfPhase:
    """Wave R6a — SpectrumRfPhase: phase enum + obligation enum + bands default."""

    def test_on_orbit_no_bands(self) -> None:
        p = _on_orbit_phase()
        assert p.phase == "on_orbit"
        assert p.host_managed is True
        assert p.bands == []

    def test_post_reentry_one_band(self) -> None:
        p = _post_reentry_phase()
        assert p.phase == "post_reentry"
        assert p.host_managed is False
        assert len(p.bands) == 1
        assert p.bands[0].freq_mhz == 1621.35

    @pytest.mark.parametrize("phase", ["on_orbit", "post_reentry"])
    def test_phase_enum_allowed(self, phase: str) -> None:
        p = SpectrumRfPhase(
            phase=phase,  # type: ignore[arg-type]
            label="x",
            description="x",
            lumai_rf_obligation="none",
            host_managed=False,
        )
        assert p.phase == phase

    def test_phase_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumRfPhase(
                phase="ascent",  # type: ignore[arg-type]
                label="x",
                description="x",
                lumai_rf_obligation="none",
                host_managed=False,
            )

    @pytest.mark.parametrize(
        "obligation",
        ["none", "iridium_sbd_subscriber", "primary_operator", "secondary_operator"],
    )
    def test_obligation_enum_allowed(self, obligation: str) -> None:
        p = SpectrumRfPhase(
            phase="on_orbit",
            label="x",
            description="x",
            lumai_rf_obligation=obligation,  # type: ignore[arg-type]
            host_managed=False,
        )
        assert p.lumai_rf_obligation == obligation

    def test_obligation_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumRfPhase(
                phase="on_orbit",
                label="x",
                description="x",
                lumai_rf_obligation="freeloader",  # type: ignore[arg-type]
                host_managed=False,
            )

    def test_empty_label_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumRfPhase(
                phase="on_orbit",
                label="",
                description="x",
                lumai_rf_obligation="none",
                host_managed=False,
            )

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumRfPhase(
                phase="on_orbit",
                label="x",
                description="x",
                lumai_rf_obligation="none",
                host_managed=False,
                extra="boom",  # type: ignore[call-arg]
            )


class TestSpectrumInterferenceBasis:
    """Wave R6a — SpectrumInterferenceBasis: both phase narratives required, extra=forbid."""

    def test_happy_path(self) -> None:
        ib = SpectrumInterferenceBasis(
            on_orbit="Host owns coordination.",
            post_reentry="Iridium owns coordination.",
        )
        assert "Host" in ib.on_orbit
        assert "Iridium" in ib.post_reentry

    def test_empty_on_orbit_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumInterferenceBasis(on_orbit="", post_reentry="x")

    def test_empty_post_reentry_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumInterferenceBasis(on_orbit="x", post_reentry="")

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumInterferenceBasis(
                on_orbit="x",
                post_reentry="x",
                extra="boom",  # type: ignore[call-arg]
            )


class TestSpectrumHostDependencyFlag:
    """Wave R6a — SpectrumHostDependencyFlag: status enum, optional required_from/note."""

    @pytest.mark.parametrize("status", ["tbd", "provisional", "confirmed"])
    def test_status_enum_allowed(self, status: str) -> None:
        f = SpectrumHostDependencyFlag(
            item="x",
            status=status,  # type: ignore[arg-type]
        )
        assert f.status == status

    def test_status_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumHostDependencyFlag(
                item="x",
                status="not_a_status",  # type: ignore[arg-type]
            )

    def test_optional_fields_nullable(self) -> None:
        f = SpectrumHostDependencyFlag(item="x", status="tbd")
        assert f.required_from is None
        assert f.note is None

    def test_required_from_populated(self) -> None:
        f = SpectrumHostDependencyFlag(
            item="x",
            status="tbd",
            required_from="Host operator at commitment",
        )
        assert f.required_from == "Host operator at commitment"

    def test_empty_item_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumHostDependencyFlag(item="", status="tbd")


class TestSpectrumPosture:
    """Wave R6a — SpectrumPosture container + spectrum.yaml round-trip."""

    def test_happy_path(self) -> None:
        sp = _spectrum_posture()
        assert sp.mission_id == "M1"
        assert len(sp.rf_phases) == 2
        assert sp.rf_phases[0].phase == "on_orbit"
        assert sp.rf_phases[1].phase == "post_reentry"

    @pytest.mark.parametrize("mid", ["M1", "M2", "M3"])
    def test_mission_id_enum_allowed(self, mid: str) -> None:
        sp = _spectrum_posture().model_copy(update={"mission_id": mid})
        assert sp.mission_id == mid

    def test_mission_id_invalid_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumPosture(
                mission_id="M4",  # type: ignore[arg-type]
                rf_phases=[_on_orbit_phase()],
                interference_basis=SpectrumInterferenceBasis(on_orbit="x", post_reentry="x"),
            )

    def test_empty_rf_phases_raises(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumPosture(
                mission_id="M1",
                rf_phases=[],
                interference_basis=SpectrumInterferenceBasis(on_orbit="x", post_reentry="x"),
            )

    def test_extra_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            SpectrumPosture(
                mission_id="M1",
                rf_phases=[_on_orbit_phase()],
                interference_basis=SpectrumInterferenceBasis(on_orbit="x", post_reentry="x"),
                extra="boom",  # type: ignore[call-arg]
            )

    def test_host_dependency_flags_optional(self) -> None:
        sp = SpectrumPosture(
            mission_id="M1",
            rf_phases=[_on_orbit_phase()],
            interference_basis=SpectrumInterferenceBasis(on_orbit="x", post_reentry="x"),
        )
        assert sp.host_dependency_flags == []

    def test_m1_spectrum_yaml_round_trip(self) -> None:
        yaml_path = (
            Path(__file__).resolve().parents[2]
            / "data" / "catalogue" / "safety_case" / "hosted_demonstrator" / "spectrum.yaml"
        )
        assert yaml_path.exists()
        with yaml_path.open() as f:
            raw = yaml.safe_load(f)
        sp = SpectrumPosture(**raw)
        assert sp.mission_id == "M1"
        assert len(sp.rf_phases) == 2
        # on_orbit: host-managed, no bands
        assert sp.rf_phases[0].phase == "on_orbit"
        assert sp.rf_phases[0].host_managed is True
        assert sp.rf_phases[0].bands == []
        assert sp.rf_phases[0].lumai_rf_obligation == "none"
        # post_reentry: Iridium subscriber, one L-band band
        assert sp.rf_phases[1].phase == "post_reentry"
        assert sp.rf_phases[1].host_managed is False
        assert sp.rf_phases[1].lumai_rf_obligation == "iridium_sbd_subscriber"
        assert len(sp.rf_phases[1].bands) == 1
        assert sp.rf_phases[1].bands[0].freq_mhz == 1621.35
        assert sp.rf_phases[1].bands[0].lumai_role == "subscriber"
        # Both interference-basis phases populated
        assert "host" in sp.interference_basis.on_orbit.lower()
        assert "iridium" in sp.interference_basis.post_reentry.lower()
        # At least 3 host-dependency flags
        assert len(sp.host_dependency_flags) >= 3
