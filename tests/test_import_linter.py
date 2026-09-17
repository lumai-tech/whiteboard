"""REORG-03: smoke test that import-linter is installed and all contracts pass."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_lint_imports_passes() -> None:
    """import-linter must be installed and all contracts must pass.

    This test catches both "import-linter not installed" (returncode != 0
    with error about missing module) and "contract violation" (returncode 1
    with violation report).
    """
    # Resolve the lint-imports binary from the same venv as the running Python
    venv_bin = Path(sys.executable).parent
    lint_imports_bin = venv_bin / "lint-imports"

    result = subprocess.run(
        [str(lint_imports_bin)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        "import-linter contract violation or tool not installed.\n"
        f"stdout: {result.stdout}\n"
        f"stderr: {result.stderr}"
    )
