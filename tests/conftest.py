"""pytest configuration — ensure CWD is project root for relative data/ paths."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import re

import pytest


@pytest.fixture(autouse=True)
def set_project_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """Change working directory to project root so data/ relative paths resolve."""
    project_root = Path(__file__).parent.parent
    monkeypatch.chdir(project_root)


# Verify-round v2 fix (2026-06-05): if dash / flask aren't installed in the
# active Python interpreter (developer runs `pytest` outside the venv, or
# some CI shard lacks frontend deps), IGNORE every test file that imports
# app.* or dash at module-load time instead of letting pytest error out at
# collection. The alternative — sprinkling pytest.importorskip("dash") at
# the top of every affected file — touches dozens of files. `collect_ignore_glob`
# fires before collection so we never even try to import the offending files.
_DASH_AVAILABLE = importlib.util.find_spec("dash") is not None
_FLASK_AVAILABLE = importlib.util.find_spec("flask") is not None

if not _DASH_AVAILABLE or not _FLASK_AVAILABLE:
    # Paths relative to this conftest.py. Patterns use single-star globs
    # because pytest evaluates them via pathlib.PurePath.match() which does
    # NOT support `**` recursive glob — `views/**/*.py` silently matches
    # nothing. Explicit one-level-deep + two-level-deep patterns instead.
    collect_ignore_glob = [
        # Top-level test files that import app.* / dash.
        "test_app_*.py",
        "test_view_*.py",
        "test_views_*.py",
        "test_callbacks_*.py",
        "test_components_*.py",
        "test_navigation_e2e.py",
        "test_phase*.py",
        "test_layout*.py",
        "test_mission_design_*.py",
        "test_system_design_*.py",
        # Two-level-deep test files.
        "views/test_*.py",
        "views/system_design/test_*.py",
        # Phase 30 / Plan 09 — defensive entry. Plan 30-09 does not yet add a
        # test file inside the regulatory_posture package, but future Wave-3
        # maintenance may. Single-star pattern only (Phase 29-10 lesson — `**`
        # is silently ignored by pathlib.PurePath.match()).
        "views/regulatory_posture/test_*.py",
        "callbacks/test_*.py",
        "components/sysml/test_*.py",
        # Loader tests that pull in app.app.
        "loaders/test_djf*.py",
        "loaders/test_m1_set*.py",
        # Phase 30 / Plan 09 — Plan 30-03's regulatory loader tests pull in
        # app.views._loaders which transitively imports dash.
        "loaders/test_regulatory_*.py",
        "loaders/test_todo_xref*.py",
    ]


# Historical phase/bundle lock tests (Pxx + Phasexx) are
# preserved but moved out of default sweeps. They remain runnable via:
#   pytest -m phase_lock
_PHASE_LOCK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^tests/test_p[0-9]{2}(?:_[0-9]+)?_"),
    re.compile(r"^tests/test_phase[0-9]+_"),
)


def _is_phase_lock_path(path: Path) -> bool:
    rel = path.as_posix()
    if "/tests/" in rel:
        rel = rel.split("/tests/", 1)[1]
        rel = f"tests/{rel}"
    return any(p.search(rel) for p in _PHASE_LOCK_PATTERNS)


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item],  # noqa: ARG001
) -> None:
    markexpr = (config.option.markexpr or "").strip()
    include_phase_lock = (
        "phase_lock" in markexpr and "not phase_lock" not in markexpr
    )

    phase_lock = pytest.mark.phase_lock(
        reason=(
            "Historical phase/bundle lock test. Excluded from default "
            "sweeps; run with -m phase_lock."
        )
    )
    deselected: list[pytest.Item] = []
    kept: list[pytest.Item] = []
    for item in items:
        path = getattr(item, "path", None)
        if path is None:
            path = Path(str(item.fspath))
        if _is_phase_lock_path(path):
            item.add_marker(phase_lock)
            if not include_phase_lock:
                deselected.append(item)
                continue
        kept.append(item)

    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = kept


# Phase 19 SUPPLY-04 — registry fixtures (added by Plan 19-03)
@pytest.fixture(scope="session")
def catalogue_dir() -> Path:  # type: ignore[return]
    return Path(__file__).parent.parent / "data" / "catalogue"


@pytest.fixture(scope="session")
def registry(catalogue_dir: Path):  # type: ignore[no-untyped-def,return]
    from supply.registry import SupplyRegistry
    return SupplyRegistry(catalogue_dir)
