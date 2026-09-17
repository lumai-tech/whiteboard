# Lumai Analysis Platform (LAP)

Local engineering decision support for space-mission architecture, payload survival,
data/sample return, safety and programme evidence.

Start with the **[Architecture Handbook](docs/ARCHITECTURE.md)** for the current
component map, execution paths, contracts, limitations and safe-change guidance.
The [documentation index](docs/README.md) distinguishes current contracts from plans
and history. The [2026-09-17 architecture review](docs/reference/audits/architecture-review-2026-09-17.md)
records findings and verification scope.

## Get running

Use Python **3.12.x**, Node **22.17.1** and Git. Run from the repository root:

```bash
make setup
make dev
```

`setup` creates/reconciles `.venv` and installs constrained Python and locked React
dependencies. `dev` generates the default platform result store, starts or reuses
FastAPI at `127.0.0.1:8060`, then serves React at `127.0.0.1:5173`.
See [runtime and gates](docs/ARCHITECTURE.md#3-runtime-reproducibility-and-gates) and
[`scripts/setup.sh`](scripts/setup.sh), [`scripts/dev.sh`](scripts/dev.sh).

## Choose an execution path

| Task | Command | Output |
| :-- | :-- | :-- |
| Generate evidence for the interactive UI | `make run-platform` | `outputs/platform_result_store.json` and separate platform exports |
| Serve that store / start UI separately | `make run-platform-api` / `make run-ui-dev` | Local FastAPI / Vite processes |
| Generate batch analysis and canonical v4 export | `make run` | Batch artefacts and `outputs/whiteboard_export.json` |
| Check a change | `make check` | Import contracts, lint/type ceilings and fast pytest tier |
| Generate review reports | `make report-mcr`, `make report-codr`, `make report-srr` | Quarto reports; requires a separate Quarto installation |

These are separate publication paths; `make run` does not refresh the interactive
store. `make clean` deletes output JSON/parquet/PDF files, including that store.
The exact command definitions are in [`Makefile`](Makefile); evidence, schema and
UI changes need the additional checks described in [`AGENTS.md`](AGENTS.md).

## Contribute safely

Read [`AGENTS.md`](AGENTS.md) and subtree instructions before editing.
[DECISIONS.md](docs/DECISIONS.md) records architectural constraints;
[ROADMAP.md](docs/ROADMAP.md) alone sequences future work;
[DEBT.md](docs/DEBT.md) records known limitations.

The supported UI is React in `ui/`. 
The batch runtime uses `process.mda.MDA.run`, with convergence inside mission
segments; `process/mda_kernel.py` remains only as a private numerical parity oracle.
See the [component map](docs/ARCHITECTURE.md#component-and-dependency-map) before
following older `.planning/`, upgrade, Dash or archived design documents.
