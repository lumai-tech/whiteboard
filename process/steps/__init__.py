"""Pipeline steps extracted from `process/run.py` (Arc C1 / audit AA-R1).

`process/run.py` is a 2,856-line module whose `main()` is 2,269 of those lines,
carrying 24 `# Step N` segments in implicit positional order. The architectural
audit's Recommendation 1 asks for each step to become a named callable with
explicit inputs and outputs, so that partial re-runs, isolated unit tests and
future DAG parallelism become possible.

This package holds the steps whose seams are clean. "Clean" is measured, not
judged: for each `# Step N` segment the free variables it reads from `main()`'s
scope were computed, and only segments needing a handful of them — and containing
no `return`/`break`/`continue` — were extracted. The signature of each function
below *is* that measured dependency set.

**What is not here, and why.** A dependency analysis across the 24 segments found
**93 cross-step variable dependencies**. The middle of the pipeline (notably the
Step 6/7 blocks around lines 791-1585, and the Step 10 block at 2162-2471, which
alone reads 18 outer names) shares too much local state to extract without first
deciding how pipeline state should be represented — a `PipelineContext` object, or
explicit per-step dataclasses. That is a design decision worth taking deliberately
rather than implying by a mechanical move, so it is recorded in
docs/reference/logs/ARC-C1-EXECUTION-LOG.md rather than guessed at here.

Every extraction is verified byte-identical: the 14 deterministic pipeline outputs
are hashed before and after. (`jacobian_cache.json`, `run_manifest.json` and
`whiteboard_export.json` are not byte-stable across two identical runs and are
excluded — the same exclusions `make verify-repro` applies.)
"""
