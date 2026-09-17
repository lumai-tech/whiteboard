"""Phase 29 / P53.1 — Archive isolation (SYS2-08, retired in P53.1).

P53.1 (2026-06-22) — `app/views/system_design/_archive_phase28/`
removed. Originally retained for one-milestone diff-ability after
the Phase 29 collapse from 8 sub-views to 3 (Functional / Logical
/ Physical). The legacy modules are now fully retired; the v2
builders + the Plan 29-04/05/06 view tests preserve the
phantom-DOM cross-walk coverage; this file flips from "archive
exists + isolated" to "archive is GONE" — the stronger contract.

The test that previously asserted no app/ file imports the archive
becomes a no-op invariant (no file to import from); the second
test asserts the directory is absent.
"""
from __future__ import annotations

import re
from pathlib import Path

_APP_ROOT = Path(__file__).parent.parent / "app"
_TESTS_ROOT = Path(__file__).parent
_FORBIDDEN_RE = re.compile(
    r"from\s+app\.views\.system_design\._archive_phase28|"
    r"import\s+app\.views\.system_design\._archive_phase28"
)


def test_archive_directory_removed() -> None:
    """The `_archive_phase28/` directory must NOT exist. P53.1
    deletion is the canonical state; any re-introduction would be
    a regression."""
    archive = _APP_ROOT / "views" / "system_design" / "_archive_phase28"
    assert not archive.exists(), (
        f"{archive} re-appeared after P53.1 deletion. The 8 Phase 28 "
        f"sub-view modules are retired — Phase 29-04/05/06 v2 builders "
        f"are the canonical surface. If this directory needs to come "
        f"back temporarily, it must be tracked as a deliberate phase "
        f"action (not a stray git commit)."
    )


def test_archive_not_imported_from_app() -> None:
    """Defensive: no file under app/ imports from the (now-absent)
    archive path. With the directory gone an import would fail at
    runtime anyway, but this test catches the stale-import case
    statically — clearer error than a Python ImportError on app boot."""
    violations = []
    for p in sorted(_APP_ROOT.rglob("*.py")):
        text = p.read_text()
        if _FORBIDDEN_RE.search(text):
            violations.append(str(p))
    assert not violations, (
        "Stale references to the retired _archive_phase28/ package in "
        "app/:\n  " + "\n  ".join(violations) + "\n"
        "These would fail at import time on app boot. Either remove "
        "the import or restore the missing v2 equivalent."
    )


def test_archive_not_imported_from_tests() -> None:
    """Symmetric check for tests/. Catches test-suite stale references
    that would surface as a collection error rather than a test failure."""
    violations = []
    for p in sorted(_TESTS_ROOT.rglob("*.py")):
        text = p.read_text()
        if _FORBIDDEN_RE.search(text):
            violations.append(str(p))
    assert not violations, (
        "Stale references to the retired _archive_phase28/ package in "
        "tests/:\n  " + "\n  ".join(violations) + "\n"
        "These would fail at pytest collection time. Either remove "
        "the import or migrate to the v2 equivalent."
    )
