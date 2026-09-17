from __future__ import annotations

import copy
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from process.platform.scenario_compiler import compile_legacy_scenarios
from process.validate import load_validated_mission
from schema.mission_model import MissionModel

_MISSION_CACHE_MAX_ENTRIES = 8
_MISSION_CACHE_LOCK = threading.Lock()
_MISSION_CACHE: dict[tuple[str, int], MissionModel] = {}
_CATALOGUE_CACHE_MAX_ENTRIES = 32


@dataclass(frozen=True)
class CatalogueRecord:
    data: Any
    source_path: str


class CatalogueService:
    def __init__(self, root: Path | str = ".") -> None:
        self.root = Path(root)
        self.catalogue_root = self.root / "data" / "catalogue"
        self._yaml_cache_lock = threading.Lock()
        self._yaml_cache: dict[str, dict[str, Any]] = {}

    def path(self, relative_path: str) -> Path:
        return self.root / relative_path

    def source_ref(self, relative_path: str) -> str:
        return relative_path

    def read_yaml(self, relative_path: str) -> CatalogueRecord:
        path = self.path(relative_path)
        if not path.is_file():
            raise FileNotFoundError(f"catalogue/data file not found: {relative_path}")
        resolved_path = str(path.resolve())
        mtime_ns = path.stat().st_mtime_ns
        with self._yaml_cache_lock:
            cached = self._yaml_cache.get(resolved_path)
            if isinstance(cached, dict) and cached.get("mtime_ns") == mtime_ns:
                cached_data = cached.get("data")
                if isinstance(cached_data, dict | list):
                    return CatalogueRecord(
                        data=copy.deepcopy(cached_data),
                        source_path=relative_path,
                    )
                return CatalogueRecord(data=cached_data, source_path=relative_path)

        parsed = yaml.safe_load(path.read_text()) or {}
        with self._yaml_cache_lock:
            self._yaml_cache[resolved_path] = {
                "mtime_ns": mtime_ns,
                "data": parsed,
            }
            while len(self._yaml_cache) > _CATALOGUE_CACHE_MAX_ENTRIES:
                oldest_key = next(iter(self._yaml_cache))
                self._yaml_cache.pop(oldest_key, None)
        return CatalogueRecord(
            data=copy.deepcopy(parsed) if isinstance(parsed, dict | list) else parsed,
            source_path=relative_path,
        )

    def first_ground_station(self, *, band: str | None = None) -> tuple[dict[str, Any], str]:
        record = self.read_yaml("data/ground_stations.yaml")
        stations = record.data.get("ground_stations", [])
        if not isinstance(stations, list) or not stations:
            raise ValueError("data/ground_stations.yaml contains no ground_stations")
        if band is not None:
            for station in stations:
                bands = station.get("frequency_bands", []) if isinstance(station, dict) else []
                if any(str(b).lower() == band.lower() for b in bands):
                    return station, record.source_path
        first = stations[0]
        if not isinstance(first, dict):
            raise ValueError("first ground station entry is not a mapping")
        return first, record.source_path

    def comms_entry(self, link_type: str) -> tuple[dict[str, Any], str]:
        record = self.read_yaml("data/comms_components.yaml")
        entries = record.data.get("comms_components", [])
        if not isinstance(entries, list):
            raise ValueError("data/comms_components.yaml comms_components is not a list")
        for entry in entries:
            if isinstance(entry, dict) and entry.get("link_type") == link_type:
                return entry, record.source_path
        raise ValueError(f"no comms component for link_type={link_type!r}")


def load_mission(path: Path | str) -> MissionModel:
    mission_path = Path(path)
    resolved_path = str(mission_path.resolve())
    mtime_ns = mission_path.stat().st_mtime_ns if mission_path.exists() else -1
    cache_key = (resolved_path, mtime_ns)
    with _MISSION_CACHE_LOCK:
        cached = _MISSION_CACHE.get(cache_key)
        if cached is not None:
            return cached

    mission = load_validated_mission(str(mission_path))
    with _MISSION_CACHE_LOCK:
        for stale_key in [key for key in _MISSION_CACHE if key[0] == resolved_path and key != cache_key]:
            _MISSION_CACHE.pop(stale_key, None)
        _MISSION_CACHE[cache_key] = mission
        while len(_MISSION_CACHE) > _MISSION_CACHE_MAX_ENTRIES:
            oldest_key = next(iter(_MISSION_CACHE))
            _MISSION_CACHE.pop(oldest_key, None)
    return mission


def clear_mission_cache() -> None:
    with _MISSION_CACHE_LOCK:
        _MISSION_CACHE.clear()


def _runner_selection_for_scenario(scenario: Any) -> dict[str, str]:
    """Adapt a compiled scenario key to the runner's public selection contract."""
    key = scenario.resolved.key
    return {
        "scenario_slug": key.slug,
        "scenario_configuration": key.configuration,
    }


def _selection_for_family_candidates(
    candidates: list[Any], *, concept: str, identity: str
) -> dict[str, str]:
    """Resolve duplicate family identities through one declared family default."""
    if len(candidates) == 1:
        return _runner_selection_for_scenario(candidates[0])

    defaults = [item for item in candidates if item.resolved.instance.family_default]
    if len(defaults) == 1:
        return _runner_selection_for_scenario(defaults[0])

    candidate_keys = [
        f"{item.resolved.key.slug}/{item.resolved.key.configuration}" for item in candidates
    ]
    raise KeyError(
        f"{identity} {concept!r} resolves to {len(candidates)} scenarios "
        f"({candidate_keys}); requires one unambiguous scenario key or exactly one family default"
    )


def selection_for_scenario_family(
    family: str, *, mission_path: Path | str = "MISSION.yaml"
) -> dict[str, str]:
    """Resolve one of the five supported scenario families to its default configuration.

    A family may contain multiple configurations. ``family_default`` is the one
    explicit policy for choosing among them when no configuration key is supplied.
    Legacy factory architecture and mission-concept aliases are deliberately excluded.
    """
    compiled = compile_legacy_scenarios(mission_path)
    normalized_family = str(family).strip()
    candidates = [
        scenario
        for scenario in compiled
        if scenario.resolved.instance.scenario_family == normalized_family
    ]
    if candidates:
        return _selection_for_family_candidates(
            candidates, concept=normalized_family, identity="scenario family"
        )

    raise KeyError(
        f"unknown scenario family {normalized_family!r}; "
        f"valid families: {sorted({item.resolved.instance.scenario_family for item in compiled})}"
    )
