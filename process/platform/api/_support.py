"""Cross-cutting primitives for the evidence-projection layer.

Loading, coercion, status ranking and the projection caches: the helpers used by
five or more boards. No board owns them, and nothing here builds evidence — it is
the substrate the board projections sit on."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException

from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ASSERTED_PROFILE,
)
from analyses.thermal_orbital import (
    load_coupling_params,
    load_node_params,
)
from process.biology.envelopes import (
    MISSION_ENVELOPE_SENTINEL,
)
from process.platform.api._constants import (
    _SENSITIVITY_CACHE_MAX_ENTRIES,
    _SENSITIVITY_CACHE_TTL_SECONDS,
)
from process.platform.api.plots import (
    concept_from_candidates,
)
from process.platform.api.uq import (
    normalize_uq_mode as normalize_uq_mode_shared,
)
from process.platform.api.uq import (
    resolve_uq_mode as resolve_uq_mode_shared,
)
from process.platform.result_store import ResultStore
from process.platform.scenario_compiler import compile_legacy_scenarios
from schema.analysis_contracts import ResultStorePayload
from schema.scenario_model import ScenarioFeature, ScenarioKey, derive_features

_sensitivity_cache_lock = threading.Lock()
_sensitivity_cache: dict[str, dict[str, Any]] = {}


def _load_store(path: Path) -> ResultStore:
    if not path.exists():
        raise HTTPException(
            status_code=503,
            detail=(
                f"result store not found at '{path}'. "
                "Run `make run-platform` to generate outputs/platform_result_store.json."
            ),
        )
    store = ResultStore.load_json(path)
    metadata = store.run_metadata
    if "selected_architecture" not in metadata and isinstance(metadata.get("selected_scenario"), dict):
        try:
            from process.platform.scenario_compiler import compile_legacy_scenarios

            selected = metadata["selected_scenario"]
            mission_path = metadata.get("mission_path") or "MISSION.yaml"
            for scenario in compile_legacy_scenarios(mission_path):
                if scenario.resolved.key.model_dump(mode="json") == selected:
                    metadata = dict(metadata)
                    metadata["selected_architecture"] = scenario.legacy_architecture
                    store.run_metadata = metadata
                    break
        except Exception:  # noqa: BLE001
            pass
    return store


def _store_from_payload(payload: dict[str, Any]) -> ResultStore:
    validated = ResultStorePayload.model_validate(payload)
    store = ResultStore(
        run_metadata=validated.run_metadata,
        stack_metadata=validated.stack_metadata,
    )
    store.warnings.extend(validated.warnings)
    store.errors.extend(validated.errors)
    for record in validated.results:
        store.add(record)
    return store


def _selected_scenario_definition(
    *,
    mission_path: Path,
    run_metadata: dict[str, Any],
) -> Any | None:
    """Resolve the selected canonical definition for API projections."""

    selected = run_metadata.get("selected_scenario")
    if not isinstance(selected, dict):
        return None
    slug = selected.get("slug")
    configuration = selected.get("configuration")
    if not isinstance(slug, str) or not isinstance(configuration, str):
        return None
    selected_key = ScenarioKey(slug=slug, configuration=configuration)
    try:
        compiled_scenarios = compile_legacy_scenarios(mission_path)
    except (OSError, ValueError):
        return None
    compiled = next(
        (item for item in compiled_scenarios if item.resolved.key == selected_key),
        None,
    )
    return compiled.resolved.definition if compiled is not None else None


def _selected_scenario_projection_definition(
    *,
    mission_path: Path,
    run_metadata: dict[str, Any],
) -> Any | None:
    """Resolve a declared selection or fail instead of using an unscoped fallback."""

    definition = _selected_scenario_definition(
        mission_path=mission_path,
        run_metadata=run_metadata,
    )
    if isinstance(run_metadata.get("selected_scenario"), dict) and definition is None:
        raise ValueError(
            "selected scenario definition is unavailable; projection cannot choose an authority"
        )
    return definition


def _selection_cache_key(
    *,
    selection: dict[str, Any],
    mission_path: Path,
    stack_path: Path,
    scenario_content_hash: str,
) -> str:
    mission_mtime_ns = mission_path.stat().st_mtime_ns if mission_path.exists() else 0
    stack_mtime_ns = stack_path.stat().st_mtime_ns if stack_path.exists() else 0
    payload = {
        "selection": selection,
        "mission_path": str(mission_path),
        "mission_mtime_ns": mission_mtime_ns,
        "stack_path": str(stack_path),
        "stack_mtime_ns": stack_mtime_ns,
        "scenario_content_hash": scenario_content_hash,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return digest


def _scenario_switch_cache_get(app: FastAPI, cache_key: str) -> dict[str, Any] | None:
    cache: dict[str, dict[str, Any]] = app.state.scenario_switch_cache
    entry = cache.get(cache_key)
    if entry is None:
        return None
    expires_at = entry.get("expires_at")
    now = datetime.now(UTC)
    if not isinstance(expires_at, datetime) or expires_at <= now:
        cache.pop(cache_key, None)
        return None
    # Refresh insertion ordering for simple LRU-like eviction.
    cache.pop(cache_key, None)
    cache[cache_key] = entry
    return entry


def _scenario_switch_cache_put(
    app: FastAPI,
    *,
    cache_key: str,
    payload: dict[str, Any],
) -> None:
    cache: dict[str, dict[str, Any]] = app.state.scenario_switch_cache
    now = datetime.now(UTC)
    ttl_seconds = int(app.state.scenario_switch_cache_ttl_seconds)
    max_entries = int(app.state.scenario_switch_cache_max_entries)
    cache[cache_key] = {
        "cached_at": now,
        "expires_at": now + timedelta(seconds=max(ttl_seconds, 1)),
        "payload": payload,
    }
    while len(cache) > max_entries:
        oldest_key = next(iter(cache))
        cache.pop(oldest_key, None)


@lru_cache(maxsize=8)


def _load_node_params_cached(path: str) -> Any:
    return load_node_params(path)


@lru_cache(maxsize=8)


def _load_coupling_params_cached(path: str) -> Any:
    return load_coupling_params(path)


def _sensitivity_cache_get(cache_key: str) -> dict[str, Any] | None:
    with _sensitivity_cache_lock:
        entry = _sensitivity_cache.get(cache_key)
        if entry is None:
            return None
        expires_at = entry.get("expires_at")
        now = datetime.now(UTC)
        if not isinstance(expires_at, datetime) or expires_at <= now:
            _sensitivity_cache.pop(cache_key, None)
            return None
        _sensitivity_cache.pop(cache_key, None)
        _sensitivity_cache[cache_key] = entry
        return entry


def _sensitivity_cache_put(cache_key: str, payload: dict[str, Any]) -> None:
    with _sensitivity_cache_lock:
        now = datetime.now(UTC)
        _sensitivity_cache[cache_key] = {
            "cached_at": now,
            "expires_at": now + timedelta(seconds=max(_SENSITIVITY_CACHE_TTL_SECONDS, 1)),
            "payload": payload,
        }
        while len(_sensitivity_cache) > _SENSITIVITY_CACHE_MAX_ENTRIES:
            oldest_key = next(iter(_sensitivity_cache))
            _sensitivity_cache.pop(oldest_key, None)


def _selection_cache_dimensions(
    *,
    selected_architecture: str,
    selected_concept: str,
    selected_requirement_envelope: str | None,
    thermal_fidelity_method: str | None,
) -> dict[str, str]:
    return {
        "architecture": selected_architecture,
        "scenario": selected_concept,
        "requirement_envelope": selected_requirement_envelope or MISSION_ENVELOPE_SENTINEL,
        "thermal_fidelity": thermal_fidelity_method or THERMAL_FIDELITY_ASSERTED_PROFILE,
    }


def _hash_json_payload(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _sensitivity_cache_key(
    *,
    kind: str,
    selection: dict[str, str],
    sweep_inputs: dict[str, Any],
) -> str:
    return _hash_json_payload(
        {
            "kind": kind,
            "selection": selection,
            "inputs_hash": _hash_json_payload(sweep_inputs),
        }
    )


def _scenario_features_from_inputs(raw: Any) -> frozenset[ScenarioFeature]:
    if not isinstance(raw, list):
        return frozenset()
    features: set[ScenarioFeature] = set()
    for value in raw:
        try:
            features.add(ScenarioFeature(str(value)))
        except ValueError:
            continue
    return frozenset(features)


def _selected_scenario_features(run_metadata: dict[str, Any]) -> frozenset[ScenarioFeature]:
    """Read typed features from current metadata or resolve an older scenario key."""
    declared = _scenario_features_from_inputs(run_metadata.get("selected_scenario_features"))
    if declared:
        return declared
    raw_key = run_metadata.get("selected_scenario")
    if not isinstance(raw_key, dict):
        return frozenset()
    try:
        selected_key = ScenarioKey.model_validate(raw_key)
    except ValueError:
        return frozenset()
    for compiled in compile_legacy_scenarios():
        if compiled.resolved.key == selected_key:
            return derive_features(compiled.resolved.definition)
    return frozenset()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def _load_optional_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        payload = _load_json(path)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _load_yaml(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        payload = yaml.safe_load(path.read_text())
    except yaml.YAMLError:
        return None
    return payload if isinstance(payload, dict) else None


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_uq_mode(raw: str | None) -> str:
    return normalize_uq_mode_shared(raw)


def _resolve_uq_mode(
    *,
    raw_uq_mode: str | None,
    stack_metadata: dict[str, Any],
) -> str:
    return resolve_uq_mode_shared(
        raw_uq_mode=raw_uq_mode,
        stack_metadata=stack_metadata,
    )


def _closure_status_rank(status: str) -> int:
    rank = {
        "failed": 6,
        "blocked": 5,
        "warning": 4,
        "unsupported": 3,
        "not_run": 2,
        "not_applicable": 1,
        "valid": 0,
    }
    return rank.get(status, 2)


def _normalize_status(status: str) -> str:
    value = status.strip().lower()
    if value in {
        "valid",
        "warning",
        "failed",
        "blocked",
        "unsupported",
        "not_run",
        "not_applicable",
    }:
        return value
    return "not_run"


def _ordered_concepts(
    *,
    mission: dict[str, Any],
    run_metadata: dict[str, Any],
    architecture_budgets: dict[str, dict[str, Any]],
) -> list[str]:
    ordered: list[str] = []

    def add(value: Any) -> None:
        if not isinstance(value, str):
            return
        normalized = value.strip()
        if not normalized or normalized in ordered:
            return
        ordered.append(normalized)

    for concept in run_metadata.get("available_concepts") or []:
        add(concept)

    missions = mission.get("missions")
    if isinstance(missions, list):
        for item in missions:
            if not isinstance(item, dict):
                continue
            add(item.get("name"))

    for concept in architecture_budgets.keys():
        add(concept)
    return ordered


def _triad_state_rank(state: str) -> int:
    # Screening triad ranking: return the more constraining state.
    # NA is intentionally non-closing and handled explicitly by callers.
    if state == "INFEASIBLE":
        return 3
    if state == "OPEN":
        return 2
    if state == "CLOSED":
        return 1
    return 0


def _status_rank(status: str) -> int:
    order = {
        "failed": 0,
        "blocked": 1,
        "warning": 2,
        "valid": 3,
        "not_applicable": 4,
        "not_run": 5,
        "unsupported": 6,
    }
    return order.get(status, 99)


def _arch_to_concept(architecture: str) -> str | None:
    mapping = {
        "stage_ride": "Stage_Ride",
        "hosted_cubelab_iod": "Hosted_IOD",
        "free_flyer_tug": "Free_Flyer_Tug",
        "free_flyer_bus": "Free_Flyer_Bus",
        "free_flyer_inhouse": "Free_Flyer_Inhouse",
    }
    return mapping.get(architecture)


def _as_nonempty_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized if normalized else None


def _to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "yes", "1"}:
            return True
        if normalized in {"false", "no", "0"}:
            return False
    return None


def _platform_candidate_blocks(
    features: frozenset[ScenarioFeature],
) -> tuple[str, ...]:
    if ScenarioFeature.uses_host_regulated_thermal in features:
        return ("cubesat_platforms",)
    if {
        ScenarioFeature.uses_free_surface_thermal,
        ScenarioFeature.uses_onboard_power,
    } <= features:
        return ("spacecraft_bus_options",)
    return ("cubesat_platforms", "spacecraft_bus_options")


def _platform_option_key(
    candidate: dict[str, Any],
    index: int,
    block_name: str,
    seen_keys: set[str],
) -> str:
    vendor = str(candidate.get("vendor") or "").strip()
    model = str(candidate.get("model") or "").strip()
    if vendor or model:
        key = f"{vendor}::{model}".strip(":")
    else:
        key = f"{block_name}::{index}"
    key = re.sub(r"\s+", " ", key).strip()
    if not key:
        key = f"{block_name}::{index}"
    if key in seen_keys:
        key = f"{key}#{index}"
    seen_keys.add(key)
    return key


def _resolve_concept_from_mission(
    mission: dict[str, Any],
    selected_architecture: str,
    selected_concept: str,
    requested_concept: str | None,
) -> str:
    mission_names = [
        str(item.get("name"))
        for item in mission.get("missions", [])
        if isinstance(item, dict) and item.get("name")
    ]
    preferred = [
        requested_concept,
        selected_concept,
        _arch_to_concept(selected_architecture),
    ]
    if mission_names:
        return concept_from_candidates(preferred, mission_names)
    for candidate in preferred:
        if candidate:
            return candidate
    return "unknown"


def _find_mission_entry(
    mission: dict[str, Any],
    selected_architecture: str,
    selected_concept: str,
) -> dict[str, Any] | None:
    missions = mission.get("missions")
    if not isinstance(missions, list):
        return None
    for item in missions:
        if not isinstance(item, dict):
            continue
        if str(item.get("name")) == selected_concept:
            return item
    for item in missions:
        if not isinstance(item, dict):
            continue
        if str(item.get("architecture")) == selected_architecture:
            return item
    return None


def _k_to_c(value: float | None) -> float | None:
    if value is None:
        return None
    return value - 273.15
