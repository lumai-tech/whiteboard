"""
Root conftest — project-wide pytest configuration.

Arc B3 emptied this file of its two previous jobs, both of which existed only for
the retired Dash surface:

  * The numpoly/numpy compatibility shim (`app.domain.uq._numpy_compat`) was
    imported here so it ran before any test module. It patched `np.bool` and
    `numpy.reshape` for numpoly 1.3.4, which reached the tree via chaospy — and
    chaospy, numpoly, UQpy and SALib were used *only* inside `app/domain/uq/`.
    With `app/` deleted, nothing needs the patch and those four dependencies are
    gone from `pyproject.toml`. Note that the shim's presence here meant the
    entire test suite depended on the `app/` package tree at collection time,
    which was the hard prerequisite blocking B3.

  * The derived `dash_legacy` marker, which tagged any test module importing
    `app` so `make test-active` could exclude it. There are no such modules left,
    so the rule matched nothing and the `test-active` tier has converged with
    `test-fast`.

The `PYTEST_TIMEOUT_SCALE` hook stays: those wall-clock budgets are a property of
the machine, not of the Dash surface, and CI still runs ~5.4x slower than the
development workstation.
"""

from __future__ import annotations

import os

import pytest

from tests.platform.baseline_environment import skip_without_baseline_environment

# ── PYTEST_TIMEOUT_SCALE ──────────────────────────────────────────────────
#
# Several tests carry wall-clock `@pytest.mark.timeout(...)` budgets as
# runaway-solver guards, calibrated on an 8-logical-core workstation. A GitHub
# standard runner measures ~5.4x slower on this suite, so budgets set for local
# hardware trip on CI for reasons that have nothing to do with a runaway solver.
#
# Scaling them preserves the relative budgets and the guard's purpose, and puts
# the machine-dependence in the environment rather than in the assertion.
# Default 1 (unchanged locally); CI sets PYTEST_TIMEOUT_SCALE=6.


def _timeout_scale() -> float:
    raw = os.environ.get("PYTEST_TIMEOUT_SCALE", "1")
    try:
        scale = float(raw)
    except ValueError:
        return 1.0
    return scale if scale > 0 else 1.0


def pytest_collection_modifyitems(items) -> None:  # noqa: ANN001 — pytest hook
    scale = _timeout_scale()
    if scale == 1.0:
        return
    for item in items:
        marker = item.get_closest_marker("timeout")
        if marker is None or not marker.args:
            continue
        try:
            budget = float(marker.args[0])
        except (TypeError, ValueError):
            continue
        if budget > 0:
            # append=False is load-bearing: pytest-timeout reads
            # `item.get_closest_marker("timeout")`, and add_marker's default
            # (append=True) would leave the original budget closest, silently
            # discarding the scale. Verified by probe.
            item.add_marker(pytest.mark.timeout(budget * scale), append=False)


@pytest.fixture(autouse=True)
def _require_scenario_baseline_environment(request: pytest.FixtureRequest) -> None:
    """Keep unverifiable baseline checks out of the failure count.

    This used to call `require_baseline_environment()`, which failed once per
    selected test. Under the prescribed command that is 29 identical failures,
    and in `make check-full` it was 10 — the same number as a real fixture drift,
    which is exactly how a genuine drift survived four OED phase closures. The
    failure now belongs to `test_scenario_baseline_environment_is_conformant`
    alone; everything else skips, so the summary distinguishes "not verified"
    from "verified and wrong".

    The `baseline_env_owner` exemption is load-bearing rather than cosmetic. An
    autouse skip with no exemption also skips the test that owns the failure, so
    the prescribed command reported `30 skipped` and exit 0 on a non-conformant
    interpreter — a fail-open gate, which is the outcome this guard exists to
    prevent. Verified by running the gate on an off-series venv before and after.
    """
    if request.node.get_closest_marker("baseline_env_owner") is not None:
        return
    if os.environ.get("SCENARIO_BASELINE") == "1":
        skip_without_baseline_environment()
