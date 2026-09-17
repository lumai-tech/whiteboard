from __future__ import annotations

import os
from pathlib import Path
import time

from process.platform import data_access
from process.platform import stack as stack_loader


def _ensure_mtime_change(path: Path) -> None:
    before = path.stat().st_mtime_ns
    for _ in range(8):
        os.utime(path, None)
        if path.stat().st_mtime_ns > before:
            return
        time.sleep(0.002)
    raise AssertionError(f"failed to advance mtime for {path}")


def test_load_mission_reuses_cached_model(monkeypatch, tmp_path: Path) -> None:
    mission_path = tmp_path / "MISSION.yaml"
    mission_path.write_text("missions: []\n")
    data_access.clear_mission_cache()

    calls = {"count": 0}
    first_model = object()

    def _stub_loader(path: str) -> object:
        calls["count"] += 1
        return first_model

    monkeypatch.setattr(data_access, "load_validated_mission", _stub_loader)

    first = data_access.load_mission(mission_path)
    second = data_access.load_mission(mission_path)

    assert first is first_model
    assert second is first_model
    assert calls["count"] == 1
    data_access.clear_mission_cache()


def test_load_mission_cache_invalidates_when_source_changes(monkeypatch, tmp_path: Path) -> None:
    mission_path = tmp_path / "MISSION.yaml"
    mission_path.write_text("missions: []\n")
    data_access.clear_mission_cache()

    calls = {"count": 0}
    loaded_models: list[object] = []

    def _stub_loader(path: str) -> object:
        calls["count"] += 1
        marker = {"call": calls["count"], "path": path}
        loaded_models.append(marker)
        return marker

    monkeypatch.setattr(data_access, "load_validated_mission", _stub_loader)

    first = data_access.load_mission(mission_path)
    mission_path.write_text("missions: []\nshared:\n  orbit_alt_km: 525\n")
    _ensure_mtime_change(mission_path)
    second = data_access.load_mission(mission_path)

    assert calls["count"] == 2
    assert first is loaded_models[0]
    assert second is loaded_models[1]
    assert first is not second
    data_access.clear_mission_cache()


def test_load_stack_reuses_cached_stack_and_invalidates_on_mtime(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\nname: first\nmodules:\n  mission:\n    orbital_lifetime: mission.orbital_lifetime.low\n"
    )
    stack_loader.clear_stack_cache()

    first = stack_loader.load_stack(stack_path)
    cached = stack_loader.load_stack(stack_path)
    assert first is cached
    assert first.name == "first"

    stack_path.write_text(
        "schema_version: '1.0'\nname: updated\nmodules:\n  mission:\n    orbital_lifetime: mission.orbital_lifetime.low\n"
    )
    _ensure_mtime_change(stack_path)
    updated = stack_loader.load_stack(stack_path)

    assert updated is not first
    assert updated.name == "updated"
    stack_loader.clear_stack_cache()


def test_catalogue_service_caches_yaml_by_mtime_and_returns_defensive_copies(
    monkeypatch, tmp_path: Path
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    payload_path = data_dir / "sample.yaml"
    payload_path.write_text("value: 1\nitems:\n  - alpha\n")

    service = data_access.CatalogueService(tmp_path)
    calls = {"count": 0}
    original_safe_load = data_access.yaml.safe_load

    def _counting_safe_load(content: str):
        calls["count"] += 1
        return original_safe_load(content)

    monkeypatch.setattr(data_access.yaml, "safe_load", _counting_safe_load)

    first = service.read_yaml("data/sample.yaml")
    second = service.read_yaml("data/sample.yaml")

    assert calls["count"] == 1
    assert first.data == second.data
    assert first.data is not second.data

    first.data["value"] = 99
    third = service.read_yaml("data/sample.yaml")
    assert third.data["value"] == 1
    assert calls["count"] == 1

    payload_path.write_text("value: 2\nitems:\n  - alpha\n  - beta\n")
    _ensure_mtime_change(payload_path)
    refreshed = service.read_yaml("data/sample.yaml")
    assert refreshed.data["value"] == 2
    assert refreshed.data["items"] == ["alpha", "beta"]
    assert calls["count"] == 2
