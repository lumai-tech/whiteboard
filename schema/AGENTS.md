# schema/

Pydantic data contracts.

## Local Rules

- Keep `schema/` a first-party leaf: no imports from `analyses`, `missions`,
  `process`, or `supply` (the active import-linter contract).
- Schema changes usually require corresponding catalogue, loader, or test
  updates.
- Prefer explicit typed fields when the data contract is known.
- Treat defaults as behavior: they can affect pipeline, UI, and export output.

## Verification

- Run relevant tests under `tests/schema/` and `tests/loaders/`.
- For mission/catalogue shape changes, also run affected top-level tests.
- Run `make check` before done, or report why it was not run.
