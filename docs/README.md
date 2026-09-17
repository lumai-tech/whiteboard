# Documentation

## The authority model

Three things are distinct, and conflating them was the previous structure's flaw:

| | Means | Where |
| :-- | :-- | :-- |
| **Governance and navigation** | Architecture and ADR constraints, scheduling, debt and orientation have distinct roles | `docs/` root — the five documents below |
| **Authoritative plan** | The canonical description of a piece of work. **Binds in two cases:** when [`ROADMAP.md`](ROADMAP.md) activates it as future scope, **or** when it records an already-**implemented, scoped contract** — then it binds changes *within that scope only*. 

**A plan can be canonical without being binding, and can bind narrowly without being
governance.** A planned `F2` fidelity rung is the authoritative description of future
work and constrains nothing today. `workstreams/scenario-correctness/WIRING-SPEC.md`
is the opposite case: it records an *implemented* analysis→presentation contract, so
it binds any change to **that** contract — and nothing else. Neither is platform
governance, which is why neither sits at root. The earlier rule — "anything under `reference/` is
non-binding" — was elegant but wrong, because it filed substantive roadmap material
as though it were disposable ideas.

**Only [`ROADMAP.md`](ROADMAP.md) activates and sequences work.** Nothing else does.

## Start here — governance and orientation

| # | Document | Answers |
| :-- | :-- | :-- |
| 1 | **[ARCHITECTURE.md](ARCHITECTURE.md)** | **How does it work now?** Purpose, boundaries, runtime, gates, domains, critical flows |
| 2 | **[DECISIONS.md](DECISIONS.md)** | **What constrains me?** Accepted ADRs, including run isolation and descriptor-owned outputs |
| 3 | **[ROADMAP.md](ROADMAP.md)** | **What next, in what order?** The only document that schedules |
| 4 | **[DEBT.md](DEBT.md)** | **What is wrong?** Live items, each with owner, trigger and disposition |
| 5 | this file | Where do I start? |

For technical leads, start with the handbook's boundaries and risks. For new
contributors, start with its runtime, component map and traced flows.
The [2026-09-17 review and documentation audit](reference/audits/architecture-review-2026-09-17.md)
provides the evidence ledger, documentation inventory and prioritized follow-up
plan. It is a dated review, not another architecture authority or scheduling spine.

## What the platform is

A deterministic, headless **MDA kernel** (`analyses/`, `process/`, `schema/`) turns
declared mission scenarios and sourced catalogues into typed, provenance-bearing
evidence. A **FastAPI v2** read/query API projects it; a **React/TypeScript UI**
(`ui/`) presents it for engineering review. The product is not throughput — it is
**evidence defensible to a technical review board**: every number traceable, every
uncertainty explicit, nothing aggregated into a false single score.

The following controls support those properties. Their scopes differ; passing a
check is not a proof that every file, input or runtime path satisfies the property:

| Property | Gate |
| :-- | :-- |
| Named Python layering boundaries | `make lint-imports` — CI |
| Active lint/type ceilings | `make lint-ceilings` — CI |
| Selected output reproducibility / numerical conformance | `make verify-repro`, `make verify-scenario-baseline` — CI with different triggers |
| Detect cold/warm output differences | `make verify-cold-warm` — **local only** |

Exact exclusions, known implementation exceptions and the difference between batch
and platform exports are documented in [ARCHITECTURE §3](ARCHITECTURE.md#3-runtime-reproducibility-and-gates).

