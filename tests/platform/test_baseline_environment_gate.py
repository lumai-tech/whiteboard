"""The single owner of the scenario-baseline conformance failure.

Every other conformance-dependent check skips when the interpreter cannot verify
it (see `baseline_environment`). This module is the one place that turns the same
condition into a failure, so "I cannot verify conformance" stays a failure
without inflating the count into something that looks like fixture drift.
"""

from __future__ import annotations

import pytest

from tests.platform.baseline_environment import (
    BASELINE_NUMERICAL_VERSIONS,
    BASELINE_PYTHON_SERIES,
    baseline_environment_mismatch,
)


@pytest.mark.baseline_env_owner
@pytest.mark.slow
@pytest.mark.snapshot
def test_scenario_baseline_environment_is_conformant() -> None:
    """Fail once when baselines cannot be verified in this environment.

    `baseline_env_owner` exempts this test from the autouse skip in the root
    `conftest.py`. Without it the skip would also apply here and the prescribed
    gate command would exit 0 with everything skipped.
    """
    mismatch = baseline_environment_mismatch()
    if mismatch is not None:
        pytest.fail(mismatch)


def test_mismatch_reason_names_the_required_environment_and_its_debt_item() -> None:
    """A developer reading only the failure must be able to act on it."""
    reason = baseline_environment_mismatch()
    if reason is None:
        pytest.skip("environment is conformant; the reason text is exercised off-series")
    series = f"{BASELINE_PYTHON_SERIES[0]}.{BASELINE_PYTHON_SERIES[1]}"
    assert series in reason
    assert BASELINE_NUMERICAL_VERSIONS["numpy"] in reason
    assert BASELINE_NUMERICAL_VERSIONS["scipy"] in reason
    assert "TD-051" in reason
    assert "make setup" in reason


def test_conformance_helpers_agree_on_the_current_environment() -> None:
    """The skip path and the failure path must never disagree."""
    from tests.platform.baseline_environment import (
        require_baseline_environment,
        skip_without_baseline_environment,
    )

    mismatch = baseline_environment_mismatch()
    if mismatch is None:
        # Both helpers must be no-ops on a conformant interpreter.
        skip_without_baseline_environment()
        require_baseline_environment()
        return
    with pytest.raises(Exception, match="scenario baselines require Python"):
        require_baseline_environment()
