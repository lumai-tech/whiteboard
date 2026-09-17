"""Fail-closed environment requirement for scenario-baseline conformance.

The conformance claim is only defined against the environment the fixtures were
captured in, so a mismatched interpreter cannot verify it. That is a failure, not
a pass — but it must be *one* failure.

Between OED P2 and P5 this guard fired once per selected test, so a stale 3.13
developer venv produced ten identical environment failures. The real fixture
drift at the time was also ten tests. `make check-full` reported "10 failed"
either way, the phase logs recorded it as the known TD-051 block, and a genuine
metadata drift stayed hidden for four phase closures until CI ran the gate on its
pinned 3.12. A count that mimics evidence is not a usable signal, so the arity is
now part of the contract:

  * `baseline_environment_mismatch()` reports the reason without deciding what to
    do about it. Conformance-dependent tests skip on it, which reads correctly in
    a summary as "these were not verified".
  * exactly one test — `test_scenario_baseline_environment_is_conformant` —
    converts that same reason into a failure, so the gate is never quietly
    absent and the summary line is `1 failed, N skipped` rather than `N failed`.
"""

from __future__ import annotations

import sys

import numpy
import pytest
import scipy

BASELINE_PYTHON_SERIES = (3, 12)
BASELINE_NUMERICAL_VERSIONS = {"numpy": "1.26.4", "scipy": "1.17.1"}


def baseline_environment_mismatch() -> str | None:
    """Return why this environment cannot verify baselines, or None if it can."""
    actual = sys.version_info[:2]
    actual_versions = {"numpy": numpy.__version__, "scipy": scipy.__version__}
    if actual == BASELINE_PYTHON_SERIES and actual_versions == BASELINE_NUMERICAL_VERSIONS:
        return None
    return (
        "scenario baselines require Python "
        f"{BASELINE_PYTHON_SERIES[0]}.{BASELINE_PYTHON_SERIES[1]}.x; this "
        f"interpreter is {actual[0]}.{actual[1]}; and NumPy "
        f"{BASELINE_NUMERICAL_VERSIONS['numpy']} / SciPy "
        f"{BASELINE_NUMERICAL_VERSIONS['scipy']}; installed versions are "
        f"NumPy {actual_versions['numpy']} / SciPy {actual_versions['scipy']}. The fixtures "
        "were captured on 3.12.13 (constraints/scenario-baseline.txt) and CI pins "
        "3.12.10; a different environment shifts adaptive-solver output (~0.28% on "
        "fpa_decel_deg) and the failure is indistinguishable from an evidence regression. "
        "Rebuild the venv with PYTHON_BIN=python3.12 make setup, or run this gate in CI. "
        "This is TD-051, not a drift in your change."
    )


def skip_without_baseline_environment() -> None:
    """Skip a conformance-dependent test when its environment cannot verify it.

    The accompanying failure is owned by
    `test_scenario_baseline_environment_is_conformant`, so skipping here does not
    make the gate absent — it keeps the unverifiable checks out of the failure
    count where they used to be mistaken for fixture drift.
    """
    mismatch = baseline_environment_mismatch()
    if mismatch is not None:
        pytest.skip(mismatch)


def require_baseline_environment() -> None:
    """Fail when a scenario-baseline command lacks its conformance environment."""
    mismatch = baseline_environment_mismatch()
    if mismatch is not None:
        pytest.fail(mismatch)
