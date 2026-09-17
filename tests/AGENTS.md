# tests/

Pytest suites, fixtures, architecture guards, frozen-output checks, and view /
callback / domain tests.

## Local Rules

- Root `conftest.py` owns timeout scaling and the scenario-baseline environment
  guard. The Dash/NumPy shim and derived `dash_legacy` marker are deleted.
- Default pytest excludes `flaky_e2e`, `benchmark`, `delivery_gate`, `phase_lock`,
  `slow`, `snapshot`, `ui_dom`, and `perf` via `pyproject.toml`.
- Make targets with explicit `-m` expressions override those defaults; see
  `Makefile` and the handbook's delivery-gate table.
- Prefer focused tests for changed behavior before broad sweeps.
- Encode architecture or behavior invariants as tests/import-linter contracts,
  not comments.
- Update frozen-output or locked-baseline fixtures only for intentional behavior
  changes.

## Commands

- Focused: `.venv/bin/python -m pytest path/to/test_file.py -q`
- Fast delivery tier: `make test-fast`
- Broader baseline tier: `make test-full`
- Ready gate: `make check`

## Notes

- Use explicit marker selection only when debugging excluded marker paths.
- If regenerating a baseline fixture, keep the regeneration path documented in
  the test file.
