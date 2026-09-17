"""Structural guard for retiring scenario-name dispatch during P2."""
from __future__ import annotations

import ast
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCOPES = (
    "analyses",
    "process/platform",
    "process/run.py",
    "missions",
)
_ARCHITECTURE_NAMES = {
    "stage_ride",
    "hosted_cubelab_iod",
    "free_flyer_tug",
    "free_flyer_bus",
    "free_flyer_inhouse",
}
_PREFIXES = {"hosted_", "free_flyer_"}

# Every entry is a reviewed legacy compatibility owner from the P0 inventory.
# The set must shrink as P2 replaces the corresponding predicate; a new branch
# fails this test instead of silently joining the migration window.
_COMPATIBILITY_ALLOWLIST: set[tuple[str, int, str, str]] = set()


def _files() -> list[Path]:
    files: list[Path] = []
    for relative in _SCOPES:
        path = _REPO_ROOT / relative
        files.extend([path] if path.is_file() else path.rglob("*.py"))
    return sorted(files)


def _dispatches(path: Path) -> set[tuple[str, int, str, str]]:
    relative = path.relative_to(_REPO_ROOT).as_posix()
    tree = ast.parse(path.read_text(), filename=relative)
    found: set[tuple[str, int, str, str]] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "startswith"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value in _PREFIXES
        ):
            found.add((relative, node.lineno, "startswith", node.args[0].value))
        if isinstance(node, ast.Compare):
            for operand in (node.left, *node.comparators):
                if isinstance(operand, ast.Constant) and operand.value in _ARCHITECTURE_NAMES:
                    found.add((relative, node.lineno, "compare", operand.value))
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            if node.slice.value in _ARCHITECTURE_NAMES:
                found.add((relative, node.lineno, "subscript", node.slice.value))
    return found


def test_scenario_name_dispatch_matches_the_shrinking_compatibility_allowlist() -> None:
    found = set().union(*(_dispatches(path) for path in _files()))
    assert found == _COMPATIBILITY_ALLOWLIST
