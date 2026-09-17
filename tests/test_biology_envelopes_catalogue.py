from __future__ import annotations

import pytest

from process.biology.envelopes import (
    MISSION_ENVELOPE_DISPLAY_NAME,
    MISSION_ENVELOPE_SENTINEL,
    EnvelopeProvenance,
    load_requirement_envelope_catalogue,
    resolve_effective_envelope,
    selectable_envelope_names,
)


def test_requirement_envelope_catalogue_loads_all_phase1_presets() -> None:
    catalogue = load_requirement_envelope_catalogue()

    assert "strict_37±1" in catalogue
    assert "nominal_37±2" in catalogue
    assert "relaxed_survival_72h" in catalogue


def test_requirement_envelope_catalogue_tiers_are_fully_sourced() -> None:
    catalogue = load_requirement_envelope_catalogue()

    for envelope in catalogue.values():
        assert envelope.science_quality.source.strip()
        assert envelope.survival.source.strip()
        assert envelope.storage.source.strip()


def test_selectable_envelope_names_match_catalogue_keys() -> None:
    assert selectable_envelope_names() == list(load_requirement_envelope_catalogue().keys())


def test_selectable_envelope_names_exclude_deprecated_name_tokens() -> None:
    deprecated_tokens = {"legacy_synthesized", "mission_derived"}
    selectable = set(selectable_envelope_names())
    assert selectable.isdisjoint(deprecated_tokens)


@pytest.mark.parametrize(
    "override, expected_provenance",
    [
        ("strict_37±1", EnvelopeProvenance.catalogue_preset),
        ("unknown-envelope", EnvelopeProvenance.mission_derived),
        ("", EnvelopeProvenance.mission_derived),
        (None, EnvelopeProvenance.mission_derived),
        (MISSION_ENVELOPE_SENTINEL, EnvelopeProvenance.mission_derived),
    ],
)
def test_resolve_effective_envelope_is_total_and_token_free(
    override: str | None,
    expected_provenance: EnvelopeProvenance,
) -> None:
    mission_payload = {
        "temperature_limits_K": [274.0, 310.0],
        "biological_requirements": {
            "temperature_setpoint_K": 310.15,
            "temperature_tolerance_K": 2.0,
        },
    }

    resolved = resolve_effective_envelope(mission_payload, override)

    assert resolved.provenance == expected_provenance
    assert resolved.display_name not in {"legacy_synthesized", "mission_derived"}
    assert resolved.envelope.name not in {"legacy_synthesized", "mission_derived"}
    if expected_provenance == EnvelopeProvenance.catalogue_preset:
        assert resolved.display_name == "strict_37±1"
    else:
        assert resolved.display_name == MISSION_ENVELOPE_DISPLAY_NAME


def test_resolve_effective_envelope_preserves_mission_derived_declared_provenance() -> None:
    mission_payload = {
        "temperature_limits_K": [274.0, 310.0],
        "biological_requirements": {
            "temperature_setpoint_K": 310.15,
            "temperature_tolerance_K": 2.0,
        },
        "requirement_envelope": {
            "name": None,
            "provenance": "mission_derived",
            "science_quality": {
                "min_K": 299.0,
                "max_K": 301.0,
                "source": "precomputed derived envelope",
            },
            "survival": {
                "min_K": 295.0,
                "max_K": 305.0,
                "source": "precomputed derived envelope",
            },
            "storage": {
                "min_K": 290.0,
                "max_K": 315.0,
                "source": "precomputed derived envelope",
            },
        },
    }

    resolved = resolve_effective_envelope(mission_payload, None)

    assert resolved.provenance == EnvelopeProvenance.mission_derived
    assert resolved.envelope.provenance == "mission_derived"
    assert resolved.display_name == MISSION_ENVELOPE_DISPLAY_NAME
    assert resolved.envelope.science_quality.min_K == 299.0
    assert resolved.envelope.science_quality.max_K == 301.0
    assert resolved.envelope.science_quality.source == "precomputed derived envelope"


def test_resolve_effective_envelope_normalizes_legacy_name_token_to_derived() -> None:
    mission_payload = {
        "temperature_limits_K": [274.0, 310.0],
        "requirement_envelope": {
            "name": "legacy_synthesized",
            "science_quality": {
                "min_K": 307.0,
                "max_K": 313.0,
                "source": "legacy token payload",
            },
            "survival": {
                "min_K": 303.0,
                "max_K": 317.0,
                "source": "legacy token payload",
            },
            "storage": {
                "min_K": 293.0,
                "max_K": 323.0,
                "source": "legacy token payload",
            },
        },
    }

    resolved = resolve_effective_envelope(mission_payload, None)

    assert resolved.provenance == EnvelopeProvenance.mission_derived
    assert resolved.envelope.provenance == "mission_derived"
    assert resolved.envelope.name is None
    assert resolved.envelope.science_quality.min_K == 307.0
    assert resolved.envelope.science_quality.max_K == 313.0
