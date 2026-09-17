from __future__ import annotations

import threading
from pathlib import Path

import yaml

from schema.analysis_contracts import AnalysisStackSpec
from schema.scenario_model import ScenarioStackOverlay

_STACK_CACHE_MAX_ENTRIES = 8
_STACK_CACHE_LOCK = threading.Lock()
_STACK_CACHE: dict[tuple[str, int], AnalysisStackSpec] = {}


def load_stack(path: Path | str) -> AnalysisStackSpec:
    stack_path = Path(path)
    resolved_path = str(stack_path.resolve())
    mtime_ns = stack_path.stat().st_mtime_ns if stack_path.exists() else -1
    cache_key = (resolved_path, mtime_ns)
    with _STACK_CACHE_LOCK:
        cached = _STACK_CACHE.get(cache_key)
        if cached is not None:
            return cached

    raw = yaml.safe_load(stack_path.read_text()) or {}
    stack = AnalysisStackSpec.model_validate(raw)
    with _STACK_CACHE_LOCK:
        for stale_key in [key for key in _STACK_CACHE if key[0] == resolved_path and key != cache_key]:
            _STACK_CACHE.pop(stale_key, None)
        _STACK_CACHE[cache_key] = stack
        while len(_STACK_CACHE) > _STACK_CACHE_MAX_ENTRIES:
            oldest_key = next(iter(_STACK_CACHE))
            _STACK_CACHE.pop(oldest_key, None)
    return stack


def clear_stack_cache() -> None:
    with _STACK_CACHE_LOCK:
        _STACK_CACHE.clear()


def apply_scenario_stack_overlay(
    stack: AnalysisStackSpec,
    overlay: ScenarioStackOverlay,
    *,
    allow_absent_removed: bool = False,
) -> AnalysisStackSpec:
    """Return the effective stack selected for one scenario.

    The base stack remains cached and immutable from the caller's perspective.
    An overlay is resolved only after a scenario instance is selected, allowing a
    native graph to take ownership of evidence that would otherwise be emitted by
    a scenario-wide singleton module.
    """
    removed = set(overlay.removed_module_ids)
    replacements = dict(overlay.replaced_module_ids)
    modules: dict[str, dict[str, str]] = {}
    seen_ids: set[str] = set()
    for domain, disciplines in stack.modules.items():
        effective_domain: dict[str, str] = {}
        for discipline, module_id in disciplines.items():
            seen_ids.add(module_id)
            if module_id in removed:
                continue
            effective_domain[discipline] = replacements.get(module_id, module_id)
        if effective_domain:
            modules[domain] = effective_domain

    unknown_removed = removed - seen_ids
    unknown_replacements = set(replacements) - seen_ids
    unknown = unknown_replacements | (set() if allow_absent_removed else unknown_removed)
    if unknown:
        raise ValueError(f"scenario stack overlay references modules absent from the base stack: {sorted(unknown)}")
    return stack.model_copy(update={"modules": modules})
