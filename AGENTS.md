# AGENTS.md

Codex operating guide. Read `docs/ARCHITECTURE.md` first (the Architecture
Handbook — canonical map) for orientation before editing.

## Commands

Run from the repo root; `Makefile` uses `.venv/bin/python`.

- `make check` — ready gate: `lint-imports` + `lint-ceilings` + `test-fast`.
- `make check-full` — baseline gate: `lint-imports` + `lint-ceilings` + `test-full`.
- `make test-fast` — CI pull-request tier; excludes `slow`, `snapshot`, `ui_dom`, `perf`, `flaky_e2e`, `benchmark`, and `delivery_gate`. Its explicit marker expression does not exclude `phase_lock`.
- `make test-platform` — `tests/platform` with the default pytest exclusions; the inner loop for FastAPI/scenario work.
- `make test-active` is retired with Dash; CI runs `make test-fast`.
- `PYTEST_TIMEOUT_SCALE` — multiplies the 8 wall-clock `@pytest.mark.timeout(...)` guards (default `1`; CI sets `6`). It is also consumed by the controlled-recovery product-runtime assertion, but capped at 2× there so the 60 s serial budget still detects material regressions. Raise it on slow or loaded machines instead of editing the budgets; a GitHub runner measures ~5.4x slower than the dev workstation on this suite.
- `make lint-ceilings` — blocking monotonic ruff/mypy ceilings on the active surface.
- `make test-full` — broader sweep excluding `flaky_e2e`, `benchmark`, `delivery_gate`, and historical `phase_lock` tests.
- Bare pytest inherits `pyproject.toml` exclusions, including `phase_lock`, `slow`, `snapshot`, `ui_dom`, and `perf`; explicit Make `-m` expressions override them.
- `make test` — verbose pytest with coverage on `analyses`.
- `make lint-imports` — import-linter architecture contracts.
- `make run` / `make run-fast` — analysis pipeline.
- `make run-platform` — headless platform/result-store run.
- `make run-platform-api` — FastAPI platform API over the result store.
- `make run-ui-dev` — active FastAPI + React/TypeScript UI dev server.
- `make app` is absent; the Dash `app/` tree was deleted.
- `make verify-repro` — two clean pipeline runs plus SHA-256 comparison of the selected output set; excludes the manifest, v4 exports and platform store (see Makefile).
- `make verify-cold-warm` — compares selected outputs from cold and warm runs to detect hidden prior-output dependencies; local only.
- `make verify-scenario-baseline` — numerical/API/graph conformance plus an isolated batch-export baseline; requires the declared Python 3.12/NumPy/SciPy environment.
- `make verify-hosted-route-matrix` — serial delivery-only generated Hosted route checks, excluded from routine/full tiers.
- `make lint-ruff`, `make typecheck` — uncapped diagnostic sweeps. The *blocking* form is `make lint-ceilings`; current ceilings live in `scripts/lint_ceilings.py`.

## Hard Constraints

- Treat `docs/ARCHITECTURE.md` and `docs/DECISIONS.md`, `pyproject.toml`,
  `Makefile`, current
  source, and tests as current truth. Treat `README.md`, `.planning/`,
  `v*_upgrade/`, `.streamlit/`, and `thermal modelling/` as historical unless
  current source or tests prove otherwise.
- Preserve the six active import-linter contracts in `pyproject.toml`: schema leaf,
  kernel/fast-path isolation, and execution/module separation from the API.
- `app/` and `app/components/` are deleted. Top-level `components/` contains
  hardware components; active UI components are in `ui/src/components/`.
- Numerical parity helpers in `process/mda_kernel.py` remain test oracles;
  `run_mda` itself is deleted. Runtime MDA is `process.mda.MDA.run`.
- Do not edit generated/cache/output files.
- Distinguish input identity from cache freshness: current platform YAML caches
  use mtimes, while scenario identity hashes compiled instance/definition content.
  Do not assume all catalogues or outputs are covered by one manifest/cache key.
- `outputs/whiteboard_export.json` is the canonical v4 pipeline export written by
  `make run`. The `make export` compatibility path and the Step 2 compatibility
  export side effects are retired (see `docs/ARCHITECTURE.md`); do not
  reintroduce them.

## Verification

- Code change: run focused tests first, then `make check`; use `make check-full`
  before final baseline closure.
- Pipeline/export/schema/catalogue/output change: run `make verify-repro`, or
  report why it was not run.
- Primary UI behavior change: run focused React/API/component tests; use
  `make run-platform-api` plus `make run-ui-dev` when browser behavior needs checking.
- For ordinary changes, run focused tests plus relevant architecture/repro checks
  first; reserve full `make check` for delivery gates or when the touched area
  justifies it.
- A full gate is closed only by natural command completion. Interrupted
  `make check`, interrupted `make run-fast`, skipped browser checks, or
  environment-blocked checks are partial evidence and must be reported that way.
- If a check is skipped or fails, report it explicitly.
- **Docs-only pushes to an open PR: put `[skip ci]` in the commit subject.**
  `ci.yml` (~45 min) and `scenario-baseline.yml` (~15 min) run on every push,
  including pure documentation, so a docs-only commit pushed onto an open PR
  costs a full cycle for a change that cannot alter any gate result. Use
  `[skip ci]` only when that is provably true, and never on a commit touching
  source, schema, scenarios, fixtures or generated output.
- Path filters do **not** solve this. For `pull_request` events GitHub evaluates
  `paths`/`paths-ignore` against the **whole PR diff**, not the pushed commit, so
  a filter only skips PRs whose entire diff is documentation. Observed directly:
  `verify-repro.yml` excludes `docs/**` from its allowlist yet still ran on a
  docs-only push to a PR whose wider diff touched `analyses/**`. A `paths-ignore`
  attempt on `ci.yml`/`scenario-baseline.yml` also produced no Actions check-suite
  at all on its own PR, which was never explained — so treat workflow trigger
  filtering as needing its own validated change, not a quick fix.
- Prefer amending a docs-only correction into the commit it documents rather than
  pushing it separately. `ci.yml` sets `cancel-in-progress: true`, so a follow-up
  push cancels the in-flight run for the commit you were waiting on, discarding
  the evidence you were about to record. That happened on PR #28.

## Done

- Requested scope is implemented.
- Relevant checks passed or skipped checks are explained.
- No unrelated files or generated outputs were edited.
- Final response names changed files and verification results.
