# process/

Pipeline orchestration, export, gates, Monte Carlo, MDA, and reproducibility.

## Key Files

- `run.py` — batch pipeline entrypoint used by `make run` (segment-walker MDA).
- `mda.py` — sequential MDA walker; convergence belongs to mission segments.
  `mda_kernel.py` retains private numerical parity helpers for tests;
  the public `run_mda()` stub was deleted.
- `solution_space.py`, `monte_carlo.py`, `trade_engine.py` — generated analysis
  products.
- `export.py` — whiteboard export assembly.
- `gate.py`, `gate_readiness.py` — gate/readiness logic.
- `platform/` — FastAPI platform API (`platform/api/`: `app`, `models`,
  `compatibility`, `conops`, `uq`, `plots`) and module evaluators
  (`platform/modules/`), launched via `platform_api.py`. Domain modules and
  enumerated execution modules must not import the API layer (import-linter).
- `platform_run.py` writes the interactive result store and separate platform
  exports. `run.py` writes batch artefacts and the canonical v4 export, not that store.
- `biology/` — biology requirement-envelope resolution for the payload
  survival stack.

## Local Rules

- Keep output ordering and serialization deterministic.
- Preserve `Pool.map` ordering patterns where used for reproducible row order.
- Use sorted JSON keys for generated JSON where existing writers do so.
- Do not change export shape without updating locking tests/fixtures when shape
  changes intentionally.

## Verification

- Run focused tests for touched modules.
- Run `make run` or `make run-fast` for pipeline behavior changes.
- Run `make verify-repro` for run-loop, export, deterministic-output, or
  generated-artifact changes.
- Run `make check` before done, or report why it was not run.
