from __future__ import annotations

from schema.mission_model import PayloadBlock, RequirementEnvelope


def test_payload_block_synthesises_science_tier_from_biological_requirements() -> None:
    payload = PayloadBlock(
        mass_kg=2.0,
        volume_m3=0.005,
        biology_min_duration_days=90.0,
        temperature_limits_K=(274.0, 310.0),
        biological_requirements={
            "temperature_setpoint_K": 310.15,
            "temperature_tolerance_K": 2.0,
        },
    )

    assert payload.requirement_envelope is not None
    assert payload.science_limits_K == (308.15, 312.15)
    assert payload.requirement_envelope.science_quality.source.startswith(
        "requirement_envelope.science_quality"
    )
    assert payload.requirement_envelope.survival.source == ""
    assert payload.requirement_envelope.survival.is_placeholder is True
    assert payload.requirement_envelope.storage.source == ""
    assert payload.requirement_envelope.storage.is_placeholder is True
    assert payload.requirement_envelope.provenance == "mission_derived"
    assert payload.requirement_envelope.name is None


def test_payload_block_round_trips_declared_requirement_envelope() -> None:
    envelope = RequirementEnvelope.model_validate(
        {
            "name": "nominal_37±2",
            "science_quality": {
                "min_K": 308.15,
                "max_K": 312.15,
                "kind": "hard_stop",
                "source": "science",
            },
            "survival": {
                "min_K": 304.15,
                "max_K": 316.15,
                "max_duration_s": 259200.0,
                "recoverable": True,
                "kind": "hard_stop",
                "source": "survival",
            },
            "storage": {
                "min_K": 291.15,
                "max_K": 323.15,
                "max_duration_s": 604800.0,
                "recoverable": True,
                "kind": "preference",
                "source": "storage",
            },
            "gradient_tolerance_K": 1.5,
            "data_validity": "L0-L2",
        }
    )
    payload = PayloadBlock(
        mass_kg=2.0,
        volume_m3=0.005,
        biology_min_duration_days=90.0,
        temperature_limits_K=(274.0, 310.0),
        requirement_envelope=envelope,
    )

    assert payload.requirement_envelope is not None
    assert payload.requirement_envelope.name == "nominal_37±2"
    assert payload.requirement_envelope.provenance == "mission_declared"
    assert payload.science_limits_K == (308.15, 312.15)
    assert payload.requirement_envelope.survival.is_placeholder is False


def test_payload_block_falls_back_to_tuple_when_bio_requirements_absent() -> None:
    payload = PayloadBlock(
        mass_kg=2.0,
        volume_m3=0.005,
        biology_min_duration_days=90.0,
        temperature_limits_K=(300.0, 311.0),
        biological_requirements=None,
    )

    assert payload.requirement_envelope is not None
    assert payload.science_limits_K == (300.0, 311.0)
    assert payload.requirement_envelope.science_quality.source.endswith(
        "(legacy temperature_limits_K)"
    )
