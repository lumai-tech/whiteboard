"""Repo-wide guard: no streamlit imports anywhere (DASH-01).

This test fails if any future commit reintroduces a streamlit import. It also
fails if pyproject.toml's [project] dependencies block contains streamlit.
"""
from __future__ import annotations

import re
from pathlib import Path

SCAN_ROOTS = ["app", "knowledge", "process", "schema", "tests"]
IMPORT_RE = re.compile(r"^\s*(import streamlit\b|from streamlit\b)")


def _iter_py_files() -> list[Path]:
    files: list[Path] = []
    for root in SCAN_ROOTS:
        root_path = Path(root)
        if not root_path.exists():
            continue
        files.extend(root_path.rglob("*.py"))
    return files


def test_no_streamlit_import_anywhere() -> None:
    """Fail if any tracked .py file contains an import streamlit statement."""
    offenders: list[str] = []
    for fp in _iter_py_files():
        # Skip __pycache__ and any .pyc-shadowed files (rglob returns only .py).
        try:
            text = fp.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue  # comment lines don't import anything
            if IMPORT_RE.match(line):
                offenders.append(f"{fp}:{lineno}: {line.rstrip()}")
    assert not offenders, (
        "Streamlit imports detected — Phase 10 forbids streamlit anywhere:\n  "
        + "\n  ".join(offenders)
    )


def test_no_streamlit_in_pyproject() -> None:
    """pyproject.toml [project] dependencies must not list streamlit."""
    text = Path("pyproject.toml").read_text(encoding="utf-8")
    # Strip comments line-by-line, then check for any 'streamlit' substring.
    body_lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    body = "\n".join(body_lines)
    assert "streamlit" not in body.lower(), "pyproject.toml mentions streamlit — must be removed"


def test_dashboard_state_theme_files_deleted() -> None:
    """The three legacy Streamlit entry-point files must not exist."""
    for legacy in ("app/dashboard.py", "app/state.py", "app/theme.py"):
        assert not Path(legacy).exists(), f"legacy file still present: {legacy}"


def test_orphan_view_files_deleted() -> None:
    """v2.0 orphan view files (never wired to the router) must be deleted."""
    for orphan in (
        "app/views/solution_space.py",
        "app/views/risk_register.py",
        "app/views/requirements.py",
    ):
        assert not Path(orphan).exists(), f"orphan file still present: {orphan}"
