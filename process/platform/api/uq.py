from __future__ import annotations

from typing import Any

_VALID_UQ_MODES = {"nominal", "range", "distribution", "sensitivity"}


def normalize_uq_mode(raw: str | None, *, default: str = "distribution") -> str:
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in _VALID_UQ_MODES:
            return normalized
    return default


def resolve_uq_mode(
    *,
    raw_uq_mode: str | None,
    stack_metadata: dict[str, Any] | None,
) -> str:
    if isinstance(raw_uq_mode, str) and raw_uq_mode.strip():
        return normalize_uq_mode(raw_uq_mode)
    defaults = _stack_selection_defaults(stack_metadata or {})
    return normalize_uq_mode(_string_or_none(defaults.get("uq_mode")))


def _stack_selection_defaults(stack_metadata: dict[str, Any]) -> dict[str, Any]:
    raw = stack_metadata.get("selection_defaults")
    if isinstance(raw, dict):
        return raw
    return {}


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return None
