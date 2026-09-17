from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Mapping

import yaml

from schema.mission_model import RequirementEnvelope

MISSION_ENVELOPE_SENTINEL = "mission-spec"
MISSION_ENVELOPE_DISPLAY_NAME = "Mission spec"
_LEGACY_NAME_TOKENS = {"legacy_synthesized", "mission_derived"}


class EnvelopeProvenance(str, Enum):
    catalogue_preset = "catalogue_preset"
    mission_declared = "mission_declared"
    mission_derived = "mission_derived"


EnvelopeProvenanceLiteral = Literal[
    "catalogue_preset",
    "mission_declared",
    "mission_derived",
]


@dataclass(frozen=True)
class ResolvedEnvelope:
    envelope: RequirementEnvelope
    provenance: EnvelopeProvenance
    display_name: str


def default_requirement_envelope_catalogue_path() -> Path:
    return Path("data/catalogue/biology/envelopes.yaml")


@lru_cache(maxsize=8)
def _load_catalogue_cached(catalogue_path: str) -> dict[str, RequirementEnvelope]:
    path = Path(catalogue_path)
    if not path.exists():
        raise FileNotFoundError(f"requirement-envelope catalogue not found: {path}")

    payload = yaml.safe_load(path.read_text()) or {}
    if not isinstance(payload, dict):
        raise ValueError("requirement-envelope catalogue root must be a mapping")

    presets = payload.get("presets")
    if not isinstance(presets, dict):
        raise ValueError("requirement-envelope catalogue must define presets: mapping")

    envelopes: dict[str, RequirementEnvelope] = {}
    for name, spec in presets.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("requirement-envelope preset names must be non-empty strings")
        if not isinstance(spec, dict):
            raise ValueError(f"requirement-envelope preset {name!r} must be a mapping")
        data = dict(spec)
        data.setdefault("name", name)
        data.setdefault("provenance", EnvelopeProvenance.catalogue_preset.value)
        envelopes[name] = RequirementEnvelope.model_validate(data)
    return envelopes


def load_requirement_envelope_catalogue(
    catalogue_path: Path | str | None = None,
) -> dict[str, RequirementEnvelope]:
    path = Path(catalogue_path) if catalogue_path is not None else default_requirement_envelope_catalogue_path()
    return _load_catalogue_cached(str(path.resolve()))


def selectable_envelope_names(catalogue_path: Path | str | None = None) -> list[str]:
    try:
        catalogue = load_requirement_envelope_catalogue(catalogue_path)
    except (FileNotFoundError, ValueError, yaml.YAMLError):
        return []
    return list(catalogue.keys())


def resolve_effective_envelope(
    mission_payload: Any,
    override_name: str | None = None,
    *,
    catalogue_path: Path | str | None = None,
    catalogue: Mapping[str, RequirementEnvelope] | None = None,
) -> ResolvedEnvelope:
    loaded_catalogue: Mapping[str, RequirementEnvelope]
    if catalogue is not None:
        loaded_catalogue = catalogue
    else:
        try:
            loaded_catalogue = load_requirement_envelope_catalogue(catalogue_path)
        except (FileNotFoundError, ValueError, yaml.YAMLError):
            loaded_catalogue = {}

    selected_name = str(override_name or "").strip()
    if selected_name and selected_name != MISSION_ENVELOPE_SENTINEL:
        selected = loaded_catalogue.get(selected_name)
        if selected is not None:
            envelope = selected.model_copy(
                deep=True,
                update={"provenance": EnvelopeProvenance.catalogue_preset.value},
            )
            return ResolvedEnvelope(
                envelope=envelope,
                provenance=EnvelopeProvenance.catalogue_preset,
                display_name=str(envelope.name or selected_name),
            )

    declared = _declared_envelope(mission_payload)
    if declared is not None:
        declared_provenance = _normalized_provenance(
            declared.provenance,
            fallback=EnvelopeProvenance.mission_declared,
        )
        envelope = declared.model_copy(
            deep=True,
            update={"provenance": declared_provenance.value},
        )
        return ResolvedEnvelope(
            envelope=envelope,
            provenance=declared_provenance,
            display_name=MISSION_ENVELOPE_DISPLAY_NAME,
        )

    derived = _derive_legacy_envelope(mission_payload)
    envelope = derived.model_copy(
        deep=True,
        update={
            "name": None,
            "provenance": EnvelopeProvenance.mission_derived.value,
        },
    )
    return ResolvedEnvelope(
        envelope=envelope,
        provenance=EnvelopeProvenance.mission_derived,
        display_name=MISSION_ENVELOPE_DISPLAY_NAME,
    )


def _declared_envelope(mission_payload: Any) -> RequirementEnvelope | None:
    payload = _payload_dict(mission_payload)
    raw_declared = payload.get("requirement_envelope")
    if isinstance(raw_declared, RequirementEnvelope):
        declared = raw_declared
    elif isinstance(raw_declared, dict):
        try:
            declared = RequirementEnvelope.model_validate(raw_declared)
        except Exception:  # noqa: BLE001
            declared = None
    else:
        declared = None
    if declared is None:
        return None
    if isinstance(declared.name, str) and declared.name.strip() in _LEGACY_NAME_TOKENS:
        return declared.model_copy(
            update={"name": None, "provenance": EnvelopeProvenance.mission_derived.value}
        )
    return declared


def _normalized_provenance(
    value: str | None,
    *,
    fallback: EnvelopeProvenance,
) -> EnvelopeProvenance:
    if value == EnvelopeProvenance.catalogue_preset.value:
        return EnvelopeProvenance.catalogue_preset
    if value == EnvelopeProvenance.mission_declared.value:
        return EnvelopeProvenance.mission_declared
    if value == EnvelopeProvenance.mission_derived.value:
        return EnvelopeProvenance.mission_derived
    return fallback


def _derive_legacy_envelope(mission_payload: Any) -> RequirementEnvelope:
    payload = _payload_dict(mission_payload)
    legacy_limits = _legacy_limits_from_payload(payload)
    biology = payload.get("biological_requirements")
    biology = biology if isinstance(biology, dict) else {}
    setpoint_k = _float_or_none(biology.get("temperature_setpoint_K"))
    tolerance_k = _float_or_none(biology.get("temperature_tolerance_K"))
    if setpoint_k is not None and tolerance_k is not None and tolerance_k >= 0.0:
        science_limits = (setpoint_k - tolerance_k, setpoint_k + tolerance_k)
        science_source = (
            "requirement_envelope.science_quality "
            "(legacy biological_requirements.temperature_setpoint_K +/- temperature_tolerance_K)"
        )
    else:
        science_limits = legacy_limits
        science_source = "requirement_envelope.science_quality (legacy temperature_limits_K)"
    return RequirementEnvelope(
        name=None,
        provenance=EnvelopeProvenance.mission_derived.value,
        science_quality={
            "min_K": float(min(science_limits)),
            "max_K": float(max(science_limits)),
            "max_duration_s": None,
            "recoverable": None,
            "kind": "hard_stop",
            "source": science_source,
            "is_placeholder": False,
        },
        survival={
            "min_K": float(legacy_limits[0]),
            "max_K": float(legacy_limits[1]),
            "max_duration_s": None,
            "recoverable": None,
            "kind": "hard_stop",
            "source": "",
            "is_placeholder": True,
        },
        storage={
            "min_K": float(legacy_limits[0]),
            "max_K": float(legacy_limits[1]),
            "max_duration_s": None,
            "recoverable": None,
            "kind": "hard_stop",
            "source": "",
            "is_placeholder": True,
        },
        gradient_tolerance_K=None,
        data_validity=None,
    )


def _payload_dict(mission_payload: Any) -> dict[str, Any]:
    if isinstance(mission_payload, dict):
        nested = mission_payload.get("payload")
        if isinstance(nested, dict):
            return nested
        return mission_payload
    try:
        dumped = mission_payload.model_dump(mode="json")
    except Exception:  # noqa: BLE001
        dumped = None
    return dumped if isinstance(dumped, dict) else {}


def _legacy_limits_from_payload(payload: dict[str, Any]) -> tuple[float, float]:
    raw_limits = payload.get("temperature_limits_K")
    if isinstance(raw_limits, (list, tuple)) and len(raw_limits) >= 2:
        lo = _float_or_none(raw_limits[0])
        hi = _float_or_none(raw_limits[1])
        if lo is not None and hi is not None:
            return (float(min(lo, hi)), float(max(lo, hi)))
    return (308.15, 312.15)


def _float_or_none(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    return None
