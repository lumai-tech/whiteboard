# analyses/

Packaged headless engineering and physics primitives.

## Local Shape

- Discipline code lives under `analyses/<discipline>/`.
- `analyses/fast_path/` is a retained re-export bridge used by mission/step
  callers, including destructive entry and hosted TPS sizing. Dash is deleted.

## Local Rules

- Keep this layer independent of Dash/UI code.
- Do not import orchestration (`process`) or `supply`; keep the narrower
  fast-path and thermal import-linter contracts intact.
- If editing `analyses/fast_path/`, run `make lint-imports`.

## Verification

- Run the relevant `tests/test_<area>.py` files first.
- Run `make check` before done, or report why it was not run.
- If output values may change generated artifacts, run `make verify-repro` or
  report why it was not run.
