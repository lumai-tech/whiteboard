"""Frozen snapshot of the public v2 API surface (Arc B1 safety net).

Arc B1 decomposes `process/platform/api/app.py` (9,533 lines, all 23 routes
defined inside a single 1,598-line `create_app` closure) into per-board routers.
The refactor's whole claim is **no behaviour change**, and nothing in the suite
pinned the API surface: `test_api_contract_parity.py` checks a handful of
response models field-by-field against the TypeScript client, but no test would
notice a dropped route, a changed status code, a renamed query parameter, or a
response model losing a field.

So this snapshot is the safety net, captured *before* the decomposition. It pins
the generated OpenAPI document — paths, methods, operation parameters, request
and response schemas, status codes — as a single frozen artefact.

It is deliberately a blunt instrument. A legitimate API change is expected to
fail it; the fix is to call `_regenerate_api_surface()` and review the resulting
fixture diff as part of that change. Regeneration is opt-in and manual, following
the convention in `test_scenario_result_baseline.py` — an unreviewed diff here
means the surface moved when someone believed they were only moving code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from process.platform.api import create_app

_SNAPSHOT = Path("tests/fixtures/api_surface/openapi_v2.json")

# The exact public surface as of the Arc B1 baseline. Kept as an explicit literal
# as well as inside the OpenAPI snapshot: a reader reviewing a decomposition PR
# should be able to see the route list in the diff without rendering JSON.
_EXPECTED_ROUTES: set[tuple[str, str]] = {
    ("GET", "/"),
    ("GET", "/healthz"),
    ("GET", "/api/v2/run/summary"),
    ("GET", "/api/v2/scenarios"),
    ("GET", "/api/v2/workspace/selection-options"),
    ("POST", "/api/v2/scenario/select"),
    ("GET", "/api/v2/modules"),
    ("GET", "/api/v2/results"),
    ("GET", "/api/v2/results/{result_id}"),
    ("GET", "/api/v2/closure"),
    ("GET", "/api/v2/conops"),
    ("GET", "/api/v2/architecture/compatibility"),
    ("GET", "/api/v2/mission/terminal-dispositions"),
    ("GET", "/api/v2/mission/closure-evidence"),
    ("GET", "/api/v2/mission/orbit-access"),
    ("GET", "/api/v2/mission/burn-execution"),
    ("GET", "/api/v2/mission/state-vector-targeting"),
    ("GET", "/api/v2/mission/control-allocation"),
    ("GET", "/api/v2/mission/insertion-acceptance"),
    ("GET", "/api/v2/mission/synthetic-targeting-campaign"),
    ("GET", "/api/v2/mission/synthetic-targeting-campaign/raw"),
    ("GET", "/api/v2/mission/geographic-entry"),
    ("GET", "/api/v2/mission/geographic-descent"),
    ("GET", "/api/v2/mission/coupled-dispersion"),
    ("GET", "/api/v2/mission/entry-descent/options"),
    ("POST", "/api/v2/mission/entry-descent/select"),
    ("GET", "/api/v2/mission/entry-descent"),
    ("GET", "/api/v2/mission/entry-descent/cases"),
    ("GET", "/api/v2/mission/entry-descent/cases/{case_id}"),
    ("GET", "/api/v2/mission/entry-descent/tps"),
    ("GET", "/api/v2/safety/reentry-evidence"),
    ("GET", "/api/v2/programme/evidence"),
    ("GET", "/api/v2/entry/tps-evidence"),
    ("GET", "/api/v2/system/physical-evidence"),
    ("GET", "/api/v2/payload/survival-evidence"),
    ("GET", "/api/v2/payload/science-return"),
    ("GET", "/api/v2/payload/thermal-case/{case_id}"),
    ("GET", "/api/v2/plots/mission/groundtrack"),
    ("GET", "/api/v2/plots/mission/orbit-access"),
    ("GET", "/api/v2/plots/mission/finite-burn-access"),
    ("GET", "/api/v2/plots/mission/insertion-acceptance"),
    ("GET", "/api/v2/plots/mission/synthetic-targeting-campaign"),
    ("GET", "/api/v2/plots/mission/geographic-entry"),
    ("GET", "/api/v2/plots/mission/geographic-descent"),
    ("GET", "/api/v2/plots/mission/corridor-overlap"),
    ("GET", "/api/v2/plots/mission/coupled-dispersion"),
    ("GET", "/api/v2/plots/mission/entry-descent/{figure_id}"),
    ("GET", "/api/v2/plots/mission/entry-profile"),
    ("GET", "/api/v2/plots/mission/trajectory-story"),
    ("GET", "/api/v2/plots/safety/reentry-dispersion"),
}


def _actual_routes() -> set[tuple[str, str]]:
    app = create_app()
    routes: set[tuple[str, str]] = set()
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", "")
        if not methods or path.startswith(("/openapi", "/docs", "/redoc")):
            continue
        for method in methods:
            if method in {"HEAD", "OPTIONS"}:
                continue
            routes.add((method, path))
    return routes


def _current_schema() -> dict[str, Any]:
    return create_app().openapi()


def test_route_inventory_is_unchanged() -> None:
    """The public routes, by method and path.

    Checked separately from the OpenAPI snapshot so that a dropped or moved route
    produces a short, readable failure rather than a large JSON diff.
    """
    actual = _actual_routes()
    missing = _EXPECTED_ROUTES - actual
    added = actual - _EXPECTED_ROUTES
    assert not missing, f"routes disappeared from the public surface: {sorted(missing)}"
    assert not added, (
        f"routes added to the public surface: {sorted(added)}. If intentional, add them "
        "to _EXPECTED_ROUTES and regenerate the OpenAPI snapshot in the same change."
    )
    assert len(actual) == 50, f"expected 50 public routes, found {len(actual)}"


def _regenerate_api_surface() -> None:
    """Rewrite the frozen snapshot. Deliberately opt-in; call by hand and review.

    Same posture as `_regenerate_baselines()` in `test_scenario_result_baseline.py`:
    routine runs compare only, so a surface change cannot be absorbed silently by a
    test run.
    """
    _SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    _SNAPSHOT.write_text(json.dumps(_current_schema(), indent=2, sort_keys=True) + "\n")


def test_openapi_schema_matches_frozen_snapshot() -> None:
    """Full OpenAPI document parity — parameters, schemas, status codes.

    This is what makes "the decomposition changed no behaviour" a checkable claim
    rather than an assertion.
    """
    schema = _current_schema()

    assert _SNAPSHOT.is_file(), (
        f"missing API surface snapshot at {_SNAPSHOT}. Capture it by calling "
        "`_regenerate_api_surface()` and reviewing the fixture."
    )
    expected = json.loads(_SNAPSHOT.read_text())

    # Compare component-wise: a whole-document assert produces an unreadable diff
    # for a schema this size, and the failure message should say *what* moved.
    assert {key: value for key, value in schema.items() if key not in {"paths", "components"}} == {
        key: value for key, value in expected.items() if key not in {"paths", "components"}
    }, "top-level OpenAPI metadata changed"

    assert sorted(schema.get("paths", {})) == sorted(expected.get("paths", {})), "the set of documented paths changed"

    for path in sorted(expected.get("paths", {})):
        assert schema["paths"][path] == expected["paths"][path], f"operation contract changed for {path}"

    actual_models = schema.get("components", {}).get("schemas", {})
    expected_models = expected.get("components", {}).get("schemas", {})
    assert {key: value for key, value in schema.get("components", {}).items() if key != "schemas"} == {
        key: value for key, value in expected.get("components", {}).items() if key != "schemas"
    }, "non-schema OpenAPI components changed"
    assert sorted(actual_models) == sorted(expected_models), "the set of response/request models changed"
    for name in sorted(expected_models):
        assert actual_models[name] == expected_models[name], f"model schema changed: {name}"
