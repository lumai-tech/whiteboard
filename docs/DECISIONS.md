# Decisions — the constraints that hold

> **Status: FOUNDATION.** This document **binds every change.** Each decision below
> creates a lasting obligation; if a change contradicts one, the decision must be
> superseded here first, not worked around in code.
>
> Companions: [`ARCHITECTURE.md`](ARCHITECTURE.md) (how it works now),
> [`ROADMAP.md`](ROADMAP.md) (what happens next).

## A deliberate deviation from ADR convention

Architecture Decision Records are conventionally one file per decision.
The original six were merged into one document on 2026-08-28, because at this scale the
convention cost more than it bought: a reader had to open six files to learn what
constrains them, and no single file said "these are all of them".

The properties that matter are kept:

- **Immutability.** A decision is never edited to change its meaning. It is
  superseded by a new one appended below, and the old one keeps its number and text.
- **Numbering.** `ADR-000N` identifiers are unchanged, so every existing citation in
  code comments, commit messages and execution logs still resolves.
- **Append-only.** New decisions are added as new sections at the end.

If the count grows past roughly a dozen, split back into a directory — the
convention earns its keep again at that point.

## The decisions

| ADR | Decision |
| :-- | :-- |
| [ADR-0001](#adr-0001-scenario-native-per-body-execution-option-b) | Scenario-native per-body execution (Option B) |
| [ADR-0002](#adr-0002-fail-closed-non-aggregated-maturity-labelled-evidence) | Fail-closed, non-aggregated, maturity-labelled evidence |
| [ADR-0003](#adr-0003-terminal-disposition-is-per-bodypath-explicitly-declared) | Terminal disposition is per body/path, explicitly declared |
| [ADR-0004](#adr-0004-guard-the-shipping-surface-before-retiring-the-legacy-one) | Guard the shipping surface before retiring the legacy one |
| [ADR-0005](#adr-0005-delivery-gates-are-automated-and-quality-baselines-are-ratcheted) | Delivery gates are automated, and quality baselines are ratcheted |
| [ADR-0006](#adr-0006-pipeline-state-is-immutable-inputs-explicit-artefacts-and-a-status-sink) | Pipeline state is immutable inputs, explicit artefacts, and a status sink |
| [ADR-0007](#adr-0007-entry--descent-exploration-is-an-isolated-child-run) | Entry & Descent exploration is an isolated child run |
| [ADR-0008](#adr-0008-controlled-return-outputs-resolve-only-through-the-active-descriptor) | Controlled-return outputs resolve only through the active descriptor |

### Current implementation notes — 2026-09-17

The dated decisions below preserve their original context and measurements; they
are not a current command inventory. These clarifications do not change their
obligations:

- **ADR-0001:** the effective stack overlay is now derived from descriptor
  `wiring.inactive_modules`. Authored instance overlays are rejected as duplicated
  authority (`process/platform/scenario_compiler.py::compile_legacy_scenarios`,
  `tests/platform/test_scenario_stack_overlay.py`).
- **ADR-0002:** the displayed status examples are not the exhaustive enum. Use
  `schema/analysis_contracts.py::AnalysisStatus`. Legacy batch MAUT scoring remains
  a policy/implementation discrepancy; its existence does not amend this decision
  (`process/trade_engine.py::run_trade_engine`).
- **ADR-0005:** Dash deletion retired `test-active` and `nightly.yml`. The current
  three workflows run `test-fast`, UI/contracts and separate baseline/repro gates.
  `verify-cold-warm` remains local. See `Makefile`, `.github/workflows/`, and
  [ARCHITECTURE §3](ARCHITECTURE.md#3-runtime-reproducibility-and-gates).
- **ADR-0006:** its original line counts and migration observations are historical.
  Current publication and remaining multi-writer exceptions are described in the
  handbook and `DEBT.md` TD-057/TD-059; the frozen input wrapper is not a claim of
  recursive immutability (`process/steps/state.py::RunInputs`).
- **ADR-0007:** in-memory child-run isolation is not durable archival storage.
  Whole-store workspace replacement can discard child runs; file writes are not
  atomic publication (`ResultStore.write_json`, scenario selection router).

See the [review](reference/audits/architecture-review-2026-09-17.md) for precise
source/test references and the distinction between verified facts and inferred risks.

## ADR-0001: Scenario-native per-body execution (Option B)

Status: Accepted
Date: 2026-07-23
Owner: platform engineering

### Context

Disposition/deorbit/entry evidence must differ per body (a Bus + Capsule scenario
recovers the capsule to the Azores while the bus disposes destructively). But the
runner builds one `AnalysisContext`/concept per scenario, iterates modules once, and
`ResultStore` rejects duplicate IDs — so singleton domain modules (one
`mission.deorbit_disposal`) cannot represent two bodies. Two mechanisms were weighed:
(A) scoped domain-module invocations with body-suffixed IDs, requiring a cross-cutting
runner/result-store/coverage rewrite; (B) per-body native graph handlers emitting
scoped evidence plus a typed scenario-summary projection.

### Decision

**Option B.** Promote disposition-dependent evidence into native graph handlers
constructed with an immutable `TerminalAnalysisInputs` value (never the mutable
store). Result IDs are `<domain>.<discipline>.<body_id>`. A scenario stack overlay on
`ScenarioInstance` removes superseded singleton modules; claim coverage resolves
body-scoped IDs via a `NativeOutputContract` applied in **both** `build_graph_coverage`
and `validate_claim_coverage`.

### Consequences

Enables correct per-body evidence and side-by-side multibody presentation, reusing the
existing `(body_id, node_id)` graph substrate and avoiding an Option-A rewrite.
Obliges us to: keep handlers deterministic and store-independent; keep the overlay in
`content_hash`; migrate singleton consumers via the evidence-migration matrix before
retiring any singleton; and register a native handler per scenario family.

### Evidence

[MISSION-SCENARIO-DISPOSAL-CONOPS-REMEDIATION-PLAN](reference/archive/MISSION-SCENARIO-DISPOSAL-CONOPS-REMEDIATION-PLAN.md)
(§3.0, WS0–WS2); `process/platform/native_execution.py`, `runner.py`, `wiring.py`;
`tests/platform/test_scenario_wiring.py`, `test_scenario_stack_overlay.py`.
</content>

---

## ADR-0002: Fail-closed, non-aggregated, maturity-labelled evidence

Status: Accepted
Date: 2026-07-23 (records a standing programme principle)
Owner: platform + safety engineering

### Context

The platform's product is evidence that must be defensible to a technical review
board. Two failure modes destroy that value: (1) blending figures into a single score
(radar charts, indices) that hides which input drove a conclusion; and (2) silently
substituting a default or borrowed value when an input is unknown (e.g. reusing the
Azores recovery geometry for a body whose disposition is unknown), which manufactures
false precision.

### Decision

- **No aggregated scores.** Every published number is individually traceable to its
  inputs and provenance; no blended single-figure indices.
- **Explicit maturity.** Every result carries a status (valid / warning / blocked /
  not_applicable) and provenance; screening rungs (F0, U0) are labelled as screening,
  never as qualification.
- **Fail closed.** Missing, draft, revoked, or mismatched inputs produce an explicit
  blocked / non-localised / OPEN state — never a default, borrowed geometry, or
  fabricated value. Unknown disposition → non-localised band, never the recovery marker.

### Consequences

Reviewers can always answer "what drove this number, and how confident is it?".
Obliges us to: encode maturity in the type system and API; keep distinct safety
meanings separate (the inclination-coupled `safety.expected_casualty_ec` stays
non-localised until an authority-approved WS-S package exists); and prefer a visible
"blocked/unknown" to a plausible fabrication. Cost: more states to render and test.

### Evidence

Memory/principles: "no aggregated scores; defensible to a TRB"; WS3 no-leak guard and
regression; WS-S fail-closed loader; `RECOVERY-TARGETING-FIDELITY-ROADMAP` per-rung
phrasing; `tests/platform/test_api.py` fail-closed groundtrack tests.
</content>

---

## ADR-0003: Terminal disposition is per body/path, explicitly declared

Status: Accepted
Date: 2026-07-23
Owner: platform + safety engineering

### Context

"Disposal mode" cannot be a scenario-wide enum: Bus + Capsule is multibody (capsule =
controlled recovery to Azores; bus = destructive disposal). A scenario-level label
would re-leak the recovery zone into the bus. The Hosted and upper-stage descriptors
are also structurally near-identical (single `on_orbit`, `return_objective: data`), so
disposition cannot be reliably *derived* from phase structure.

### Decision

Model a typed **terminal-disposition profile keyed by `(body_id, terminal_node_id)`**
with kinds `controlled_recovery` / `passive_decay` / `burn_dictated_reentry`, declared
explicitly and versioned in each scenario descriptor. The `recovery_zone` reference
lives on the `controlled_recovery` profile (resolved only in the selected body/path
context); the global `MISSION.yaml` `recovery_zone` stays optional source data and is
never conditional on a body.

### Consequences

Enables correct per-body physics, display, ConOps, and safety scoping. Obliges every
scenario to declare its terminal paths (and the legacy single-phase graphs + the bus
disposal branch to carry disposition/decay evidence). Uncontrolled paths have **no aim
point**: they publish a non-localised, inclination-bounded band, not an ellipse or
target. Supersedes the earlier scenario-enum framing in plan revisions v1–v2.

### Evidence

`schema/scenario_model.py` (`TerminalDispositionProfile`); `data/scenarios/*.yaml`;
[MISSION-SCENARIO-DISPOSAL-CONOPS-REMEDIATION-PLAN](reference/archive/MISSION-SCENARIO-DISPOSAL-CONOPS-REMEDIATION-PLAN.md)
§3.1; enforced by [ADR-0001](DECISIONS.md).
</content>

---

## ADR-0004: Guard the shipping surface before retiring the legacy one

Status: Accepted
Date: 2026-08-18
Owner: platform engineering

### Context

An audit of the debt registers against the code found that the platform's planning
and verification apparatus was aimed at the surface being **deleted** and blind to
the surface being **shipped**:

- **13 of 15 import-linter contracts constrained `app/`** (Dash, retired from the
  runtime). None constrained layering inside `process/platform/**`. Executing the
  roadmap's own top retirement item would therefore have deleted the architecture
  gate — leaving `make lint-imports` green and nearly meaningless.
- **23 of 50 TECH-DEBT entries** described `app/` implementation gaps; the active
  FastAPI + React surface had **no entries at all**. `D-004` described retired code
  as live. `STEP_N_CONTAINER` was recorded as "~108 call sites"; it is 10.
- **Two competing forward spines** existed: `docs/ROADMAP.md` (waves,
  React/FastAPI) and `docs/reference/archive/EXECUTION.md`, which was still driving a Gate 5 /
  `wireframes.md` acceptance model over Dash and ended in a pending authorisation
  prompt for Dash view work.
- **The largest god-modules were unregistered.** `process/platform/api/app.py` is
  9,533 lines (224 functions, 23 routes) and `modules/domain_modules.py` is 7,671.
  The roadmap's named HIGH item, `run.py`, is 2,856 — and had *grown* past the
  2,743 recorded for it.
- **Stated invariants were unenforced.** `ARCHITECTURE.md` §4 Domains asserts projections never
  re-derive physics and `ARCHITECTURE.md` §2 System asserts a catalogue-first data model, yet
  `api/app.py` holds uncited economic constants (`_LAUNCH_COST_PER_KG_LOW_GBP`,
  `_HOSTED_ALL_UP_ANCHOR_GBP`, `_UQ_COST_FACTORS`) rendered as evidence. Nothing
  tested the boundary, so it drifted.

At the same time, the entire T2 fidelity track is **externally gated** — provider
state vectors, authority-approved exposure packages, and recession-closure physics
are all absent. There is nothing to build there.

### Decision

**Sequence foundation work ahead of both new capability and legacy deletion**, in
three arcs recorded in [ROADMAP](ROADMAP.md) §4a/§5a:

- **Arc A — make the gates real.** Reconcile the registers to the code; retire the
  competing spine and Gate 5; automate the gates in CI; add contracts and structural
  tests over the *active* surface; resolve the advisory-gate question.
- **Arc B — fix the load-bearing structure.** Decompose `api/app.py`; relocate the
  uncited economic constants into the catalogue; only then delete `app/`.
- **Arc C — then the planned evolution.** The previously-recommended Wave 3
  (programme cost) becomes Arc C, behind A and B.

Two orderings inside this are load-bearing and not negotiable:

1. **Contracts over the active surface precede any deletion.** Removing 51k LOC and
   ~150 test files without them is how invariants are lost silently.
2. **Evicting the shadow cost model precedes the cost-model rebuild.** Wave 3's C1
   ("typed catalogue") would otherwise be built alongside a hardcoded cost model
   that stays live.

Gate 5 is **retired, not rescoped** — it was an acceptance gate over a deleted UI.
Its three live prerequisites are carried into the roadmap (TD-001 σ-citation before
TRB; TD-005 numpy; TD-003 superseded by the Wave 9A React UAT closure).

### Consequences

Enables the `app/` deletion to happen without silently dropping invariants, and
gives the cost-model rebuild a layer worth building on. Obliges us to keep true:

- Every new debt entry is raised against the **active** surface, with its surface
  named. The register's disposition vocabulary (`live` / `re-raise-pending` /
  `superseded-by-decision` / `superseded-by-dash-retirement`) is the mechanism.
- `ROADMAP.md` is the **single** forward-work spine. Nothing else schedules work.
- A boundary asserted in prose is not a boundary. Claims in `ARCHITECTURE.md` §4 Domains and
  `ARCHITECTURE.md` §2 System must be backed by an import-linter contract or a pytest assertion.

Costs: Wave 3 slips by roughly the length of Arcs A and B. Accepted because the
fidelity work it would otherwise compete with is externally blocked anyway — the
foundation window is open *because* of that gating, and will close when the
authority and provider inputs arrive.

Risk accepted: Arc B2 will turn some currently-rendered figures into OPEN/blocked
states once their uncited constants move to the catalogue without sources. That is
fail-closed working as designed ([ADR-0002](DECISIONS.md)),
but it is a visible change to what the boards show and is better discovered before
a TRB than during one.

**2026-08-29 sequencing addendum:** references to “Wave 3” in this dated decision
mean the programme-cost wave as numbered at the time. The roadmap later activated
coupled OED as Wave 03, renumbered the unstarted cost programme Wave 04, and retained
the provider/authority gates for flight-level recovery claims. This addendum changes
the number, not this decision's historical rationale.

### Evidence

[ROADMAP](ROADMAP.md) §4a (resequencing rationale) and §5a (arcs and sprint
exit criteria); [ARC-A-CLOSEOUT](reference/logs/ARC-A-CLOSEOUT.md); the 2026-08-18
triage section in [DEBT](DEBT.md); the archival header on
[EXECUTION.md](reference/archive/EXECUTION.md); `pyproject.toml` active-surface contracts
and `tests/platform/test_api_layer_boundaries.py`; gate posture in
[ADR-0005](DECISIONS.md).

---

## ADR-0005: Delivery gates are automated, and quality baselines are ratcheted

Status: Accepted
Date: 2026-08-18
Owner: platform engineering

### Context

Determinism is this platform's first non-negotiable invariant, and evidence
integrity is its entire value claim. Both were protected only by `make` targets
someone remembered to run.

- **CI ran one job.** `.github/workflows/` contained only `scenario-baseline.yml`.
  `make check` (import contracts + fast tier), `make verify-repro`, the React
  suite, ruff and mypy never ran automatically. `verify-repro` — the determinism
  gate — had **no automation at all**, in a repository with 960 commits from a
  single author in six months and 183 in one week.
- **The advisory baselines were diverging, not converging.** `D-006` asked whether
  to "burn down or promote to blocking" and went unanswered long enough for ruff to
  grow from the recorded ~900 errors to **1,244** (+38%) and `make typecheck` from
  the recorded ~17 to **63** on its own target. An advisory gate that gets worse is
  not a gate; it is noise that trains people to ignore it.
- **The type gate did not cover the shipping surface.** `make typecheck` targeted
  `analyses/`, `process/monte_carlo.py`, and `app/callbacks/step1.py` — the last of
  which retires with Dash — while `process/platform` (25.9k LOC) was absent.
- **The ready gate was slow enough to skip.** `make test-fast` is 12m28s wall with
  `-n auto` already enabled on 8 logical cores.

### Decision

**1. Automate every gate the handbook already declares.** Four workflows:
`ci.yml` (`contracts` = import contracts + lint ceilings; `tests` = the
active-surface tier; `ui` = `tsc -b` build + vitest), `verify-repro.yml`
(path-filtered on the pipeline/schema/catalogue paths `AGENTS.md` already mandates a
manual repro run for, plus nightly), `nightly.yml` (the Dash-inclusive full tier),
and the pre-existing `scenario-baseline.yml`.

**1a. Gate the active surface on pull requests; gate the retiring surface nightly.**
The first CI run measured a standard GitHub runner at **~5.4x slower** than the
workstation on this suite (33 minutes of testing reached 49% of a tier that takes
12:28 locally). The full tier is therefore ~67 minutes per pull request, and ~22% of
that validates the `app/` surface Arc B3 deletes. A 67-minute blocking gate spent
partly on a deleted surface is bad economics, and a gate slow enough to route around
is precisely the failure mode this ADR exists to end. So pull requests run
`make test-active`; `make test-fast` runs nightly until B3 makes them converge.
**Corollary: set CI job timeouts from the measured runner factor, not from local
wall-clock.** The first run was killed by a 35-minute timeout chosen as "headroom"
over 12:28.

**1b. Scale machine-sensitive test budgets by environment; never weaken them.**
Eight tests carry `@pytest.mark.timeout(...)` runaway-solver guards calibrated on
the workstation, and on a 5.4x slower runner they trip for reasons unrelated to a
runaway solver. `conftest.py` multiplies any `timeout` marker by
`PYTEST_TIMEOUT_SCALE` (default `1`, CI `6`). Relative budgets and the guard's
intent survive; the machine-dependence lives in the environment rather than in the
assertion.

**2. Resolve the advisory-baseline question as a *monotonic ceiling*, not a
clean-up and not continued advice.** `make lint-ceilings` (in `check`,
`check-full`, and CI) pins per-path high-water marks. A count may fall and never
rise; for **ruff**, whose counts are environment-stable, a ceiling left stale after
an improvement also fails, so the ratchet cannot slacken back into advisory drift.

**Ceilings are calibrated in a clean environment, never in a working copy.** This is
part of the decision, not a footnote: the first version of this gate was measured in
a working copy at 252 strict-type errors and would have failed on its first CI run,
because identical source reports **285** under a fresh install. The cause is
toolchain sensitivity — mypy 2.3.0 vs 2.3.1 — so `mypy` is now **pinned** in the
`pyproject.toml` dev extras, and a *below*-ceiling mypy result is reported rather
than failed (a low local count usually means toolchain skew, not improvement).
**The checker itself must fail closed.** A successful mypy ceiling result now
requires an expected mypy exit code and a parseable completion summary; a crash,
invocation error, or absent summary is a gate failure, never an apparent count of
zero. Regression coverage for this failure path landed in `f8fbb2e`.

Why a ceiling rather than burning the baseline down:

- Big-bang fixing 115 ruff / 183 mypy errors inside `api/app.py` produces a large
  diff across the exact 9,533-line file Arc B1 is about to decompose. The diff
  would be discarded.
- `ruff --fix` reorders imports in the live pipeline. That can only be signed off
  behind `make verify-repro`, which opens with `make clean`.
- Ceilings are monotonic, and every file B1 rewrites is cleaned as a side effect of
  being rewritten. The debt is paid where the work already is.

**3. Gate the surface that ships.** `make typecheck` is retargeted off
`app/callbacks/step1.py` onto `process/platform` + `schema`. `app/**` (365 ruff
errors) and `tests/**` (422) are deliberately **ungated**: they retire in Arc B3,
and gating work with a known expiry date buys nothing.

**4. Tier the test suite by surface, deriving the marker rather than annotating.**
`make test-platform` (3:47) and `make test-active` (9:41) alongside `test-fast`
(12:28). The `dash_legacy` marker is applied automatically in `conftest.py` to any
test module importing `app` — ~150 modules, none hand-annotated, and the rule stops
matching when `app/` is deleted.

### Consequences

Enables a green `make check` to mean something on the active surface, and makes
determinism regressions visible without anyone remembering a command. Obliges us
to keep true:

- **Ceilings are a debt high-water mark, never a target.** Lower them when the
  count drops; escalate rather than raise one.
- **Every new gate the handbook declares gets a CI job**, or the declaration is
  removed. A documented-but-unautomated gate is what this ADR exists to end.
- `ARCHITECTURE.md` §3 Runtime & gates's gate table carries an "Automated in CI" column, and it must stay
  accurate.

Costs and limits, recorded so they are not mistaken for coverage:

- **A ceiling is not correctness.** 1,244 ruff errors and 285 strict-type errors
  still exist; the gate only stops them multiplying.
- **The structural tests over `api/**` are ratchets over frozen inventories** — 8
  uncited evidence constants and 4 physics-at-projection-time imports are *recorded
  violations*, not absences. Arc B2 empties the first list.
- **Tiering did not deliver a fast gate.** Excluding all ~150 Dash-coupled modules
  cut only 23% (12:28 → 9:41): the cost is the active kernel's physics numerics,
  not the retiring UI. Deleting `app/` will not make the gate quick. The remaining
  lever is a session-scoped fixture in `tests/platform/test_runner_export.py`, which
  runs `PlatformRunner` 33 times across 26 tests with zero fixtures.
- **CI pins Python 3.12.10 while local development is on 3.13.** Both satisfy
  `requires-python >=3.11`. Kept consistent with the pre-existing workflow rather
  than split; align once the first CI run reports.
- **A blocking gate inherits every existing flake.** This surfaced immediately:
  `test_entry_corridor.py::test_corridor_width_positive_for_typical_inputs` (21.6 s
  in isolation, 60 s budget) failed one loaded local run — a load-sensitive timeout,
  **not** nondeterministic physics. Addressed by `PYTEST_TIMEOUT_SCALE` (§1b) rather
  than by raising the literal. The general obligation stands: **making a gate
  blocking means owning every flake it inherits**, and the honest options are to fix
  the flake, scale the environment, or move the test out of the gate — never to
  quietly widen the assertion.
- **Pull requests no longer run `make check` verbatim.** The local ready gate and
  the CI gate have deliberately diverged (active surface vs full tier). That split
  must stay visible in `ARCHITECTURE.md` §3 Runtime & gates's gate table, or the next reader will assume a
  green PR means `check` passed.

This ADR also discharges the "determinism/reproducibility as a blocking gate" item
from the `README.md` backfill list.

### Evidence

`.github/workflows/ci.yml`, `.github/workflows/verify-repro.yml`;
`scripts/lint_ceilings.py`; `Makefile` (`check`, `lint-ceilings`, `test-platform`,
`test-active`, `typecheck`); `conftest.py` (`dash_legacy` derivation);
`tests/platform/test_api_layer_boundaries.py`; gate table and measured timings in
[ARCHITECTURE §3 Runtime & gates](ARCHITECTURE.md); `D-006` closure in
[DEBT §2 Deferred items](DEBT.md); sequencing context in
[ADR-0004](DECISIONS.md);
fail-closed mypy-runner regression coverage in `tests/test_lint_ceilings.py`
(`f8fbb2e`).

---

## ADR-0006: Pipeline state is immutable inputs, explicit artefacts, and a status sink

Status: Accepted
Date: 2026-08-26
Owner: platform engineering

### Context

Arc C1 extracted three clean steps from `process/run.py` and then stopped, because
the measurement said to. `main()` is 1,953 lines carrying 21 `# Step` segments with
**93 cross-step variable dependencies**. The audit's Recommendation 1 asks for steps
with "explicit input/output declarations", which requires first deciding what
pipeline state *is*.

Three measurements shaped this decision. All are reproducible from
`process/run.py` today.

**1. Read-fanout separates shared inputs from per-chain artefacts.** Of 25
top-level names in `main()`:

| Fanout | Names | Character |
| :-- | :-- | :-- |
| ≥6 of 21 steps | `module_status` (19), `mission` (15), `data` (11) | genuinely shared |
| 3–5 steps | `mr_by_arch`, `corridor_results`, `results`, `scenario_features_by_architecture`, `methods`, `nominal_eip_fpa_deg`, `registry`, `deorbit_results`, `driver_closure_table` | flows between specific steps |
| 1–2 steps | 11 names | step-local |

**2. Mutation analysis splits the shared group in two, and this is the load-bearing
finding.** Counting assignments, item/attribute mutations and reads inside `main()`:

| Name | Assigns | Mutations | Reads | Character |
| :-- | --: | --: | --: | :-- |
| `module_status` | 0 | **46** | 5 | write-accumulator (a *sink*) |
| `mission` | 2 | 0 | 44 | read-only after construction |
| `data` | 1 | 0 | 13 | read-only after construction |
| `methods` | 0 | 0 | 11 | read-only |
| `registry` | 3 | 0 | 13 | read-only after construction |
| `corridor_results` | 0 | 1 | 17 | built once, then read |
| `deorbit_results` | 0 | 1 | 9 | built once, then read |

`module_status` has the highest fanout of anything in the module, and it is **not
shared state** — it is 46 writes and 5 reads, a per-step status report accumulating
into one dict. Putting it on a shared context object would make that object mutable,
and every step would then legitimately hold a mutable reference to it. That single
field is enough to turn any "context" into the God object again.

**3. Artefact ownership is already ambiguous.** `outputs/entry_corridor.json` is
written by **two** different step segments (lines 891–1036 and 1116–1226). The
pipeline also re-reads its own artefacts off disk mid-run —
`outputs/trade_study.json` at five separate points before Arc C1 — so "which step
owns this file" currently has no answer.

### Decision

Pipeline state is **three separate things**, and they do not get merged:

**1. `RunInputs` — frozen, shared, read-only.** A frozen dataclass carrying what
steps read but never mutate: `mission`, `data`, `methods`, `registry`, and the
resolved CLI configuration. Constructed once before the first step. Steps receive it
and cannot write to it.

**2. Per-chain artefact dataclasses — explicit, produced by exactly one step.** Each
mid-fanout artefact becomes a typed value returned by its producing step and passed
into its consumers. `corridor_results` becomes an `EntryCorridorArtefact`, not a dict
mutated in place by whoever gets there first.

**3. A status sink — the one mutable thing, with one job.** `module_status` becomes an
explicit collector (`StepStatus`) that steps report into. It is mutable because it is
an accumulator, and it carries **nothing else**. It is passed as its own parameter, so
a reader can see at a glance that a step reports status and does not share state.

**Explicitly rejected: a catch-all `PipelineContext`.** A single mutable object
carrying inputs, artefacts and status would relocate the God object rather than remove
it: every step would take one parameter, the signature would stop describing the
dependency, and the 93 cross-step dependencies would become invisible instead of
resolved. The measurement above is only useful if the structure preserves it.

#### Migration rules

These are stated so they can be checked, not admired.

1. **A step's signature is its measured dependency set.** Compute the free variables
   before extracting; do not add a parameter "for future use" or accept a context to
   avoid the analysis. Arc C1 established this and it holds.
2. **Exactly one step writes any given `outputs/` file.** Where two currently do
   (`entry_corridor.json`), resolving the ownership *is* part of that chain's
   migration, not a follow-up.
3. **No step reads an artefact back off disk that an earlier step produced in the
   same run.** If a value is needed downstream it is passed, not re-parsed. This is
   what closes the AA-R2 residual: typing those reads would harden a coupling that
   should not exist.
4. **`RunInputs` is frozen and never grows a mutable field.** A field that steps
   mutate is an artefact or a sink by definition, and belongs in category 2 or 3.
5. **Migrate a chain, not a step.** A producer extracted without its consumers leaves
   the artefact in `main()`'s locals and buys nothing structurally.
6. **Each migration proves byte-identical outputs** with `make verify-repro` **and**
   `make verify-scenario-baseline`. The latter is locally conformant only on Python
   3.12 with the NumPy/SciPy versions in `constraints/scenario-baseline.txt`; setup
   and the baseline guard enforce that environment (TD-051). See §Consequences.
7. **`ruff --select F821` after every extraction.** An import-time check does not
   prove a runtime path; this has now caught missing names twice (Arc B1's models,
   Arc C1's `json`/`yaml`/`Path`/`dataclasses`).

#### First bounded chain: the entry corridor

`corridor_results` — formerly produced around lines 891–1036, read by 4 later
consumer steps, span 6→15, owning `outputs/entry_corridor.json`. Its former second
writer (the EIP-contact augmentation) is part of completing the one artefact before
that single output write; the four consumers are propulsion trade, groundtrack,
inclination fan-out, and budget enrichment.

Chosen deliberately because it is **not** the easiest one. It exhibits the
split-ownership defect (two segments write its artefact), so migrating it forces rule
2 to be exercised on a real case rather than deferred, and its artefact is in the
14-file byte-stable set, so the result is verifiable. A chain with a single clean
producer would have demonstrated less.

Scope of that first migration: define `RunInputs` and `StepStatus`, define
`EntryCorridorArtefact`, resolve which step owns `entry_corridor.json`, and move the
producing chain plus its four consumers. Nothing else.

#### Second chain: the sweep → corridor → trade order (Arc C4)

Completed 2026-08-28. Recorded here because it exercised rule 3 on a case where the
same-run read was not merely untidy but **unsatisfiable**, and because it shows what
rule 5 ("migrate a chain, not a step") is for.

`process/solution_space.py` read `outputs/entry_corridor.json` at Step 5 to size the
hosted TPS — an artefact Step 7 produces. It therefore read `{}` on a cold run and a
*previous* run's file on a warm one, which is why ANALYSIS-SPEC §3.3–3.6 published
zeroes (TD-054).

The reason it could not simply be reordered looked like a dependency cycle, and was
not. `run_trade_engine()` reads only the sweep parquet; the deorbit step computed
independently and merely appended its results to `trade_study.json`. **That side
effect was the entire constraint** — appending requires the file, so the trade engine
had to precede deorbit, which forced the corridor after both. Separating the
computation from the publication (deorbit returns a value; a named assembly step
writes it) let the chain reorder to:

    sweep → deorbit → corridor → hosted TPS enrichment → trade engine → assembly

Two rules earned their keep:

- **Rule 1 (signature is the measured dependency set).** The sizing became a pure
  function whose parameters are exactly the corridor scalars, the scenario-declared
  inputs and the four row values it reads. A parameter that stopped being used
  (`row_total_mass_kg`) was removed rather than kept "for symmetry".
- **Rule 3.** Closing the read is what made the sizing correct, not just tidier.

Two things this migration did **not** resolve, recorded rather than glossed:
`solution_space.parquet` now has four writers (TD-055) and `trade_study.json` has
**five** — the trade engine, the assembly step, the launch-vehicle trade, the
propulsion trade, and the trade cost step. (This said "four", miscounting the
propulsion trade; the Arc C4 execution log has the correct figure.) Rule 2 remains
open for both. Ownership of a file that several steps enrich needs a decision about
what the file *is*, which is larger than one chain.

**Resolved for the parquet in Arc C5** — see below.

#### Third chain: the solution space is published once (Arc C5)

Completed 2026-08-28, resolving TD-055. This is the rule 2 decision the Arc C4 entry
above deferred, and it needed an answer to a prior question: **what is
`solution_space.parquet`?**

Two defensible answers existed. A *private working table* that successive steps
enrich, which would legitimise several writers and make rule 2 inapplicable to it.
Or a *published artefact*, written once, with the enrichment chain passing values in
memory. **The second is adopted.**

The reason is not tidiness. It is that a file used as the medium of exchange between
steps makes the run order load-bearing *and invisible*: nothing at the read site
says "this only works if step N ran first", so a step scheduled too early reads
either nothing (cold) or a previous run's data (warm). That is precisely the
mechanism of TD-054 and of the Arc C3 blackout defect. Four writers and three
mid-run readers meant the parquet was the pipeline's largest remaining instance of
it.

So the invariant is stated as a property, not a count: **nothing reads
`outputs/solution_space.parquet` during a run.** One writer follows from that;
counting writers is how it is checked, not what it means. Post-run consumers — the
API, `gate_readiness`, scripts — read the finished file, which is what it is for.

What moved: `run_sweep` returns its frame instead of writing it; the hosted TPS
enrichment neither reads nor writes; `run_trade_engine` takes the frame and returns
a `TradeEngineResult` carrying the study payload *and* the scored frame, instead of
reading the parquet and writing `maut_score` back; Step 11's cost injection extends
the frame in place of a read-modify-write; `requirements_gen` and the trade cost step
receive the frame. `process/steps/solution_space_publication.py` performs the one
write.

Rule 1 earned its keep again: `run_sweep`'s `output_path` and the enrichment step's
`parquet_path` both became dead once the write moved, and were removed rather than
retained as harmless.

**Verified data-neutral, with one honest exception.** All 10 other deterministic
outputs are byte-identical to `main`, and the published parquet's *contents* are
identical — same shape, columns, dtypes, `DataFrame.equals` true. Its bytes differ
by one footer field: publication uses `index=False`, so the pandas metadata records
`index_columns: []` where the old Step 11 write recorded a `RangeIndex` descriptor.
That was a deliberate choice over byte-preservation, because Step 11 filters
`programme_sweep` rows *without* resetting the index, and the pandas default would
persist a gapped index as a real `__index_level_0__` field — a latent schema change
in the old form. No fixture or baseline pins the footer.

A migration that calls one helper from two points is worth stating as a pattern: the
sweep calls the sizing with `corridor=None` and the enrichment step calls it with the
real value. That is **not** a rule-2 violation in disguise — it is one implementation
with two call sites, which is what keeps a row's TPS mass and the feasibility flag
derived from it in agreement. It requires the helper to be idempotent, and requires
"not yet available" to be representable (an absent key) distinctly from "measured
zero".

### Consequences

Enables partial re-runs, per-step unit tests with fixture inputs, and eventual DAG
parallelism — the three benefits the audit named — because a step's inputs and outputs
become visible in its signature. Obliges us to keep true:

- **The signature is the contract.** A step that needs a value declares it. Reviewers
  can reject a growing parameter list as a design signal rather than a style nit.
- **`RunInputs` stays frozen.** The moment it acquires a mutable field, this ADR has
  been abandoned in practice whatever the file says.
- **Ownership of each `outputs/` artefact is single and recorded.**

Costs and limits, recorded so they are not discovered as surprises:

- **This is slower than a context object.** Threading explicit artefacts through 21
  segments is more work than passing one parameter. That cost is the point: it is what
  keeps the dependency structure legible.
- **The coupled middle may not fully decompose.** Steps 6/7 around lines 796–1591 are
  the densest region. If a chain there resists explicit typing, the honest outcome is
  to stop and record it — not to reach for a context to make it fit.
- **Conformance has an explicit local environment.** TD-051 established that the
  frozen scenario baseline is portable on Python 3.12 with its pinned numerical
  stack, including macOS. Other environments fail closed rather than presenting
  solver drift as evidence regression. CI remains the independent confirmation.

### Evidence

`process/run.py` (the measurements above are reproducible from it);
[ARC-C1-EXECUTION-LOG](reference/logs/ARC-C1-EXECUTION-LOG.md) §4 (the 93-dependency
analysis, the clean-seam extractions, and the byte-identical harness);
`process/steps/` (the three steps already following rule 1);
[architectural_audit_2026-06-23](reference/audits/architectural_audit_2026-06-23.md)
Recommendation 1; sequencing in
[ADR-0004](DECISIONS.md).

---

## ADR-0007: Entry & Descent exploration is an isolated child run

Status: Accepted
Date: 2026-09-16
Owner: platform engineering

### Context

Entry & Descent selections vary launch products and recovery packages within a
scenario. Treating each selection as the active workspace scenario would allow a
local trade exploration to change Gate Readiness, Mission Closure, or Safety without
an explicit workspace decision. The existing evidence carried a strong immutable
run identity, but stored records were keyed only by body and each new selection
replaced the preceding run.

### Decision

Entry & Descent selection creates an `exploratory_child` `ScenarioRunContext`. Each
child is stored beneath its immutable run ID and may coexist with other recovery-
package or launch-product runs. Exploratory records are ineligible for the active
workspace closure gate until a future explicit promotion operation validates and
adopts them. There is no implicit promotion through selection, recency, body ID, or
display label.

### Consequences

Trade exploration remains available without silently changing workspace decisions.
Every Entry & Descent projection must carry and validate the same typed run context;
mixed-context dependencies fail closed. Gate scoping must exclude exploratory
records and diagnose invalid context metadata. Storage grows with immutable child
runs and therefore needs an explicit lifecycle policy if persistent run volume later
becomes material; deletion or automatic promotion is not introduced here.

### Evidence

`schema/scenario_context.py`,
`process/platform/entry_descent/materialization.py`,
`process/platform/api/_entry_descent.py`,
`process/platform/api/_closure.py`, and focused Entry & Descent materialisation/API
and Gate conclusion tests.

---

## ADR-0008: Controlled-return outputs resolve only through the active descriptor

Status: Accepted
Date: 2026-09-16
Owner: platform engineering

### Context

The native P2–P6 controlled-return chain publishes body-scoped evidence, while
Mission Closure and Re-entry Safety still read legacy singleton records that are
explicitly inactive for migrated scenarios. `native_output_contract` declared the
logical-to-physical record mapping, but availability checks previously proved only
that record IDs existed. They did not reject a mismatched scenario, wrong body, or
missing dependency. Hosted descriptors also exposed P6 through wiring and the API
without binding its logical `mission.coupled_dispersion` output.

Entry/descent propagation and coupled dispersion intentionally have different
sample populations. Treating both counts as an unnamed “evaluated population” would
make a correct 55-lineage P4/P5 result appear inconsistent with its 128-sample P6
uncertainty result.

### Decision

For a migrated scenario, `ScenarioDefinition.native_output_contract` is the
exclusive authority for resolving a logical controlled-return output. Resolution
must match the selected scenario key, require every declared evidence record and its
declared dependencies, and, for body-scoped consumers, require the exact controlled-
recovery body. A direct singleton or same-named record is never an implicit fallback.

The shared decision projection will preserve separately named denominators for the
entry/descent lineage population and the coupled-dispersion population. Mission
Closure, Re-entry Safety and Gate Readiness will consume route-specific views of that
one projection. Entry & Descent exploratory child runs remain governed by ADR-0007
and cannot replace active-workspace evidence without explicit promotion.

Scenarios without a native contract may remain available only through an enumerated
compatibility adapter with exact applicability and visibly weaker authority. No
adapter may masquerade as a native P2–P6 chain.

### Consequences

Missing, cross-scenario, cross-body, or dependency-incomplete native evidence fails
closed before presentation. Descriptor changes affect scenario content identity and
therefore require scenario-baseline and reproducibility evidence at a delivery
boundary. Route migration can proceed incrementally behind one tested resolver,
without duplicating lookup rules in each API builder.

### Evidence

`process/platform/native_outputs.py`,
`process/platform/graph_projection.py`, Hosted controlled-return scenario
descriptors, and focused native-output/controlled-return integration tests.

---
