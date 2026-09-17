# data/

Mission inputs and YAML catalogues.

## Local Shape

- Repository-root `MISSION.yaml` — current programme/mission inputs and scenario instances.
- `scenarios/` — referenced scenario definitions, terminal paths and wiring.
- `catalogue/` — mission, system, safety-case, programme, launch, propulsion,
  thermal (incl. host optics and node/coupling params), TPS, comms, ADCS,
  biology (requirement envelopes, science-return assumptions), power (kit
  budgets), and regulatory catalogues.
- Other root YAML files support analysis inputs.

## Local Rules

- Preserve existing YAML shapes unless updating the consuming schema/loader/tests.
- Treat intentional nulls as meaningful unless the loader/schema says otherwise.
- Prefer structured fields over parsing prose claim strings.
- Do not hand-edit generated derivatives; use the relevant Make target.

## Verification

- Run relevant loader/schema tests under `tests/loaders/` and `tests/schema/`.
- For output-affecting data changes, run `make test-fast` and
  `make verify-repro`, or report why either was not run.
- Regenerate `CAA/ec_evidence_table.md` with `make render-ec-table` when its
  source YAML changes.
