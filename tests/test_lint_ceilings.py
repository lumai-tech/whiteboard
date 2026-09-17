"""Regression tests for the active-surface lint/type ceiling runner."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def lint_ceilings_module():  # noqa: ANN201 — dynamically loaded script module
    script = Path(__file__).resolve().parents[1] / "scripts" / "lint_ceilings.py"
    spec = importlib.util.spec_from_file_location("lint_ceilings_under_test", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mypy_ceiling_fails_closed_when_checker_does_not_complete(
    lint_ceilings_module, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mypy crash must not be misreported as zero errors."""
    monkeypatch.setattr(
        lint_ceilings_module,
        "_run",
        lambda _args: subprocess.CompletedProcess(
            _args, returncode=2, stdout="", stderr="mypy: internal error"
        ),
    )

    failures, slack = lint_ceilings_module.check_mypy()

    assert not slack
    assert failures == [
        "  mypy did not produce a valid completion summary (exit 2): mypy: internal error"
    ]


def test_mypy_ceiling_accepts_a_valid_lower_count(
    lint_ceilings_module, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Toolchain-skew counts remain informational after successful completion."""
    monkeypatch.setattr(
        lint_ceilings_module,
        "_run",
        lambda _args: subprocess.CompletedProcess(
            _args, returncode=1, stdout="Found 252 errors in 42 files\n", stderr=""
        ),
    )

    failures, slack = lint_ceilings_module.check_mypy()

    assert not failures
    assert not slack
