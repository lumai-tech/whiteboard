# Architecture — how lumai-whiteboard works now

> **Status: FOUNDATION.** Canonical current-system map. Read with
> [DECISIONS.md](DECISIONS.md) (constraints), [ROADMAP.md](ROADMAP.md) (sequencing),
> and [DEBT.md](DEBT.md) (known limitations).
>
> Reconciled against source and focused tests on **2026-09-17**. The
> [review and documentation audit](reference/audits/architecture-review-2026-09-17.md)
> records evidence, corrections, verification scope and unresolved risks. Historical
> gate results are not evidence that the present checkout passes a full gate.

## Contents

| Section | Reader's question |
| :-- | :-- |
| [1 Orientation](#1-orientation) | What does it do, and where should I start? |
| [2 System boundaries and principles](#2-system-boundaries-and-principles) | What may depend on what? |
| [3 Runtime reproducibility and gates](#3-runtime-reproducibility-and-gates) | How do I run and verify it? |
| [4 Domains and responsibilities](#4-domains-and-responsibilities) | Where does a change belong? |
| [5 Critical flows](#5-critical-flows) | How do inputs become decision evidence? |
| [6 Interfaces and configuration](#6-interfaces-and-configuration) | What crosses each boundary? |
| [7 Safe changes and remaining risks](#7-safe-changes-and-remaining-risks) | What needs particular care? |

## 1 Orientation

lumai-whiteboard is a local engineering decision-support workbench for early
space-mission architectures, including biological payload survival, data return and
controlled sample return. Engineers select a declared scenario and reviewed inputs,
inspect Mission, Payload, System, Safety and Programme evidence, and review blockers
at Gate Readiness. The product expresses evidence maturity; it does not operate a
spacecraft or grant recovery authority. See `ScenarioDefinition` in
[`schema/scenario_model.py`](../schema/scenario_model.py), the declared
[`MISSION.yaml`](../MISSION.yaml) scenario instances, and
[`ui/src/router.tsx`](../ui/src/router.tsx).

There are **two execution paths sharing engineering code**:

- **Batch:** `process.run.main` evaluates representative mission configurations,
  performs sweeps/trades and publishes files including the canonical v4
  `outputs/whiteboard_export.json`.
- **Interactive platform:** `PlatformRunner.run` executes one selected scenario's
  graph and effective module stack. `process.platform_run.main` or a selection POST
  writes its `ResultStore`; FastAPI v2 and React present that evidence.

These paths are not interchangeable: the batch command does **not** write the
platform result store. The platform's v4-shaped adapter export is a separate file.
Evidence: [`process/run.py`](../process/run.py) `main`,
[`process/platform_run.py`](../process/platform_run.py) `main`,
[`process/platform/export.py`](../process/platform/export.py)
`assemble_platform_canonical_export`, and
[`tests/platform/test_batch_export_isolation.py`](../tests/platform/test_batch_export_isolation.py).

### Start here

| Audience / task | Read next | Inspect next |
| :-- | :-- | :-- |
| Technical lead | §§2, 5, 7 and the [review findings](reference/audits/architecture-review-2026-09-17.md#architectural-findings) | Import contracts, native-output and gate-scope tests |
| New contributor | §§3–6 | `PlatformRunner.run`, then the selected descriptor and focused tests |
| Scenario or evidence change | [Capability matrix](reference/SCENARIO-CAPABILITY-MATRIX.md), [wiring contract](workstreams/scenario-correctness/WIRING-SPEC.md) | `MISSION.yaml` instance → `data/scenarios/` definition → compiler/handler |
| Physics change | §4 and the domain's workstream | `analyses/` kernel and numerical tests; then its callers |
| API/UI change | §6 and wiring contract | Router → projection → Pydantic/TypeScript models → view/test |
| Future work | [ROADMAP.md](ROADMAP.md) | Activated plan; completion of a prior phase does not activate another |

## 2 System boundaries and principles

### Component and dependency map

Ownership below means code responsibility, not an assigned person. Individual
maintainers are not established by this review.

| Subsystem | Owns | Main dependencies / evidence |
| :-- | :-- | :-- |
| `schema/` | Mission, scenario, analysis, run-context and engineering contracts | First-party leaf; `MissionModel`, `ScenarioDefinition`, `AnalysisResultRecord`, `ScenarioRunContext` |
| `analyses/` | Physics and engineering kernels: orbit/entry, thermal/TPS, power, comms, mass, regulatory, cost and trades | Schema and numerical libraries; no `process` or `supply` imports; `pyproject.toml` contracts |
| `core/`, `components/`, `supply/` | Batch vehicle/state objects, bound hardware components, product/supplier catalogue lookup | `core.state.MissionState`, `core.vehicle.Vehicle`, `components.base.Component`, `supply.registry.SupplyRegistry` |
| `missions/` + `process/mda.py` | Mission factories and sequential segment walker; convergence inside segments | `MDA.run`, `missions.segments.on_orbit.OnOrbit`, `missions.segments.entry.Entry`; kernels and supply |
| `process/run.py`, `process/steps/` | Batch orchestration, sweep/enrichment/publication, export and status | `RunInputs`, `StepStatus`, `publish_solution_space`; MDA, native batch handlers, catalogues |
| `process/platform/` execution | Compile descriptors, schedule graph, run per-body handlers and module dependencies, store results | `compile_legacy_scenarios`, `ScenarioGraphExecutor`, `NativeScenarioExecutionRegistry`, `PlatformRunner.run` |
| `process/platform/modules/` | Standard module applicability, input adaptation, evaluation and result records | `AnalysisModule` protocol, `AnalysisRegistry`, kernels, `AnalysisContext` |
| `process/platform/api/` | HTTP contracts, projections, selection orchestration and figures | `create_app`, `routers/`, per-domain builders, `ResultStore`; enumerated legacy computation exceptions below |
| `ui/` | Workspace selections, route state, loading/error handling and evidence presentation | `AppShell`, `WorkspaceContext`, `PlatformApiClient`, `useApiResource`; v2 HTTP API |
| `tests/`, `.github/workflows/`, `scripts/` | Structural, numerical, contract and delivery verification | §3; tests distinguish accepted evidence from mere execution success |

Paths in this map are navigable through the [traceability index](reference/audits/architecture-review-2026-09-17.md#traceability-and-verification).
The wheel declares only `analyses`, `process`, `schema`; checkout-relative data and
other first-party packages are used at runtime. Treat repository-root execution as
the supported workflow, not the wheel alone as a verified deployment unit
([`pyproject.toml`](../pyproject.toml) `tool.hatch.build.targets.wheel`,
[`process/mda.py`](../process/mda.py) imports,
[`process/platform/runner.py`](../process/platform/runner.py) `CatalogueService(".")`).

### Non-negotiable invariants

These are design obligations. Their enforcement scope and known exceptions matter:

1. **Repeatable engineering evidence.** Deterministic artefacts are compared by the
   gates in §3. Timestamps and execution timings are intentionally not byte-stable;
   neither all files nor all possible inputs are covered by one check.
2. **No blended score as decision authority.** ADR-0002 requires individually
   defensible evidence. Legacy MAUT scoring still exists in batch trades and cost
   selection; that is an unresolved policy/implementation discrepancy, not proof
   that the invariant holds everywhere (§7).
3. **Explicit status and provenance.** `AnalysisStatus` has seven values:
   `valid`, `warning`, `failed`, `not_applicable`, `not_run`, `blocked`, `unsupported`.
   `AnalysisResultRecord` carries values, units, warnings, assumptions, provenance
   and dependencies. Its payload/provenance dictionaries are open and default
   empty; domain validators and tests supply stronger guarantees.
4. **Fail closed at authority boundaries.** Controlled-return output resolution
   requires descriptor bindings, dependencies and the correct body. Active closure
   excludes exploratory or mismatched run contexts. This does not imply every
   legacy loader rejects every missing field.
5. **Terminal disposition is per body/path.** Descriptors declare
   `controlled_recovery`, `passive_decay` or `burn_dictated_reentry`; recovery
   geometry must not leak into an uncontrolled path.
6. **Keep computation separate from presentation.** New engineering derivation
   belongs in the kernel/execution layer. The API boundary test ratchets an explicit
   existing import inventory; it is not a proof of zero API physics. React may
   format units and construct display layouts, but authoritative engineering
   conclusions belong on the server.

Evidence: [ADRs 0001–0003, 0007–0008](DECISIONS.md),
[`schema/analysis_contracts.py`](../schema/analysis_contracts.py),
[`native_outputs.py`](../process/platform/native_outputs.py) `resolve_native_output`,
[`controlled_return.py`](../process/platform/controlled_return.py)
`build_controlled_return_decision_evidence`,
[`_closure.py`](../process/platform/api/_closure.py) `_gate_scoped_records`,
[`test_api_layer_boundaries.py`](../tests/platform/test_api_layer_boundaries.py),
[`test_gate_conclusion.py`](../tests/platform/test_gate_conclusion.py).

### Enforced Python boundaries

The six import-linter contracts in [`pyproject.toml`](../pyproject.toml) prohibit:

| Source | Forbidden dependencies |
| :-- | :-- |
| `analyses.fast_path` | `missions`, `process`, `supply` |
| `analyses.thermal_orbital` | `process`, `missions` |
| `process.platform.modules` | `process.platform.api` |
| Enumerated scenario execution modules | `process.platform.api` |
| `analyses` | `process`, `supply` |
| `schema` | `analyses`, `missions`, `process`, `supply` |

These are named package fences, not a universal purity or acyclic-import proof.
They do not cover TypeScript, filesystem I/O, or every package in the repository.
`app/` was deleted; there is no supported Dash runtime. The remaining
`process/mda_kernel.py` private loops are numerical parity oracles, not a callable
`run_mda` entry point. Evidence: [`test_no_dash_imports.py`](../tests/platform/test_no_dash_imports.py),
[`process/mda_kernel.py`](../process/mda_kernel.py) module contract,
[`test_segment_entry.py`](../tests/test_segment_entry.py).

## 3 Runtime reproducibility and gates

### Local setup and operation

Use **Python 3.12.x** and **Node 22.17.1**. `make setup` validates the interpreter,
installs Python development dependencies with numerical constraints and locked UI
dependencies. `PYTHON_BIN` selects an explicit 3.12 interpreter;
`./scripts/setup.sh --skip-ui` supports Python-only setup.
Evidence: [`scripts/setup.sh`](../scripts/setup.sh),
[`pyproject.toml`](../pyproject.toml) `requires-python`,
[`constraints/scenario-baseline.txt`](../constraints/scenario-baseline.txt),
[`ui/.node-version`](../ui/.node-version).

```bash
make setup
make dev
```

`make dev` first replaces the platform store with the default
`hosted_reentry/data_only` run, then reuses an API answering `/openapi.json` or starts
one at `127.0.0.1:8060`, and starts Vite at `127.0.0.1:5173`. It cleans up the API
process it started when it exits. This probe checks responsiveness, not evidence
validity; `/healthz` is also only liveness. See [`scripts/dev.sh`](../scripts/dev.sh),
[`process/platform_run.py`](../process/platform_run.py) `main`,
[`routers/meta.py`](../process/platform/api/routers/meta.py) `register`.

| Command | Effect / workflow |
| :-- | :-- |
| `make run` / `make run-fast` | Batch publication; fast sets `MC_SHOTS=10` |
| `.venv/bin/python process/run.py --dry-run` | Mission/scenario validation before execution or output writes |
| `make run-platform` | Default scenario → store, platform export, v4-shaped adapter export |
| `.venv/bin/python process/platform_run.py --scenario-slug hosted_reentry --scenario-configuration data_only` | Explicit selected scenario; both identity arguments required together |
| `make run-platform-api` | Serve an existing store; no initial numerical run |
| `make run-ui-dev` | Vite client; `/api` proxy to port 8060 |
| `make profile-scenario-switch` | Profile declared scenario switches to a JSON report |
| `make report-mcr`, `report-codr`, `report-srr` | Quarto gate-pack reports; MCR requires a clean Git tree |
| `make clean` | Deletes `outputs/*.json`, `*.parquet`, `*.pdf`; includes the active store |
| `make export` | Deliberate retirement error; use the batch export via `make run` |

Sources: [`Makefile`](../Makefile), [`ui/vite.config.ts`](../ui/vite.config.ts),
[`process/platform_api.py`](../process/platform_api.py) `main`.
`run-platform-api-fresh` and `verify-platform-convergence` currently pass the batch
v4 export to an option expecting platform `run_metadata.selected_scenario`.
That contract mismatch is unresolved; use the separate commands above
([review F2](reference/audits/architecture-review-2026-09-17.md#architectural-findings)).

### Delivery gates

| Gate | Actual scope | Automation |
| :-- | :-- | :-- |
| `make check` | `lint-imports` + `lint-ceilings` + `test-fast` | `ci.yml` splits these across contracts/tests jobs |
| `make test-fast` | Excludes `flaky_e2e`, `benchmark`, `delivery_gate`, `slow`, `snapshot`, `ui_dom`, `perf`; does **not** explicitly exclude `phase_lock` | CI PR and main push |
| `make test-platform` | `tests/platform`, inheriting pytest default exclusions | Local inner loop |
| `make check-full` | Contracts/ceilings plus `test-full`: excludes `flaky_e2e`, `benchmark`, `delivery_gate`, `phase_lock` | Local baseline closure |
| `make verify-scenario-baseline` | Collection guard + selected scenario result, API, graph and **isolated batch export** baselines | `scenario-baseline.yml`: PR/main push/manual |
| `make verify-hosted-route-matrix` | Expensive generated Hosted cross-route matrix, serial | Explicit delivery target; excluded from routine/full tiers |
| `make verify-repro` | Two clean batch runs; hashes selected JSON/parquet outputs | `verify-repro.yml`: path-filtered PR/nightly/manual |
| `make verify-cold-warm` | Cold batch run followed by warm run; compares its own selected output set | Local only |
| `make run-ui-test` + `npm --prefix ui run build` | Vitest + TypeScript/Vite build | `ci.yml` UI job |
| `make lint-ruff`, `make typecheck` | Uncapped diagnostic sweeps | Blocking ceiling implementation is `scripts/lint_ceilings.py` |

Bare pytest has a narrower default marker expression than `test-fast`; an explicit
`-m` replaces that default. Do not infer a tier from its name or copy old test counts.
The exact selectors live in [`Makefile`](../Makefile) and
[`pyproject.toml`](../pyproject.toml) `tool.pytest.ini_options`. The three workflows
are [`ci.yml`](../.github/workflows/ci.yml),
[`scenario-baseline.yml`](../.github/workflows/scenario-baseline.yml),
[`verify-repro.yml`](../.github/workflows/verify-repro.yml).

`verify-repro` excludes JSON names containing `run_manifest`, `repro_baseline`,
`whiteboard_export`, `jacobian_cache`, `driver_closure_table`,
`platform_result_store`, `platform_export`, or `platform_adapter`. It therefore does
not prove byte identity for the v4 export or interactive store. The cold/warm script
has a different `_EXCLUDED` set. Neither comparison proves the absence of every
possible undeclared input. The isolated batch export baseline removes timestamp and
snapshot hash and compares content with explicit tolerances.
Evidence: [`Makefile`](../Makefile) `verify-repro`,
[`scripts/verify_cold_warm.py`](../scripts/verify_cold_warm.py) `_hash_outputs`,
[`test_batch_export_isolation.py`](../tests/platform/test_batch_export_isolation.py)
`_capture_batch_export`, `_compare_batch_values`.

Numerical baseline conformance requires the Python series and NumPy/SciPy versions
checked in [`tests/platform/baseline_environment.py`](../tests/platform/baseline_environment.py).
The dedicated environment-owner test fails on mismatch; dependent checks can skip.
`conftest.py` scales timeout markers through `PYTEST_TIMEOUT_SCALE`; CI sets 6.
A completed gate, an environment skip and an interrupted run are different evidence.
No full gate was rerun for this documentation-only reconciliation (see review ledger).

## 4 Domains and responsibilities

### Analysis kernel and batch state

`MDA.run` walks mission segments in order and passes `MissionState` between them.
Orbital and entry convergence are segment-internal. The batch pipeline also has
native graph handlers for multibody return paths; it is not one universal dual-loop
call. Extracted chains use frozen `RunInputs`, explicit produced artefacts and the
mutable `StepStatus` sink (ADR-0006). Frozen dataclasses are not recursively immutable:
embedded mission objects and mappings still require read-only discipline.
Evidence: [`process/mda.py`](../process/mda.py) `MDA.run`,
[`process/native_batch.py`](../process/native_batch.py),
[`process/run.py`](../process/run.py) `_execute_native_batch_scenario`,
[`process/steps/state.py`](../process/steps/state.py).

### Scenario execution

`compile_legacy_scenarios` is the **active compiler despite its name**. It validates
`MISSION.yaml` instances and referenced definitions, requires one family default,
checks mission/factory compatibility, derives stack exclusions from descriptor
wiring, and hashes canonical instance/definition content. That hash does not include
all referenced catalogue file bytes. `PlatformRunner.run` resolves selection,
validates the effective stack, constructs native inputs, executes the graph, and
then evaluates dependency-ready standard modules. An evaluator exception becomes
`failed`; unresolved provider dependencies become `blocked`; missing features become
`not_applicable`.
Evidence: [`scenario_compiler.py`](../process/platform/scenario_compiler.py)
`compile_legacy_scenarios`, [`runner.py`](../process/platform/runner.py)
`PlatformRunner.run`, `_evaluate_module`,
[`test_scenario_compiler.py`](../tests/platform/test_scenario_compiler.py),
[`test_scenario_stack_overlay.py`](../tests/platform/test_scenario_stack_overlay.py).

`ScenarioGraphExecutor` schedules predecessors first with stable declaration order,
validates handler results before committing node state, blocks descendants of failed
nodes and permits independent branches to continue. Separation checks declared state
conservation. Native handlers receive `TerminalAnalysisInputs` and predecessor states,
not the mutable store. Module evaluators subsequently receive `AnalysisContext`
containing the store for dependency reads.
Evidence: [`scenario_graph.py`](../process/platform/scenario_graph.py)
`ScenarioGraphExecutor.execute`, `SeparationTransitionHandler`,
[`native_execution.py`](../process/platform/native_execution.py),
[`context.py`](../process/platform/context.py),
[`test_scenario_graph.py`](../tests/platform/test_scenario_graph.py).

### Evidence projection and engineering domains

| Domain | Current ownership / important limit | Detailed evidence |
| :-- | :-- | :-- |
| Controlled return | Native per-body orbit access → burn → geographic entry → descent/containment → coupled dispersion. Shared decision projection distinguishes entry lineages from correlated samples. OPEN recovery authority is not landing qualification | `hosted_controlled_recovery.py`, `bus_capsule_return.py`, `controlled_return.py`; [capability matrix](reference/SCENARIO-CAPABILITY-MATRIX.md) |
| Entry & Descent exploration | Validated Q1 insertion, Q2 population, TPS and Q3 propulsion requirement group; immutable child-run namespace, isolated from workspace gates | `entry_descent/materialization.py`; [backend contract](workstreams/recovery-targeting/ENTRY-DESCENT-BACKEND-END-STATE.md), [delivery state](workstreams/recovery-targeting/ENTRY-DESCENT-IMPLEMENTATION-PLAN.md) |
| Terminal disposition / ConOps | Body/path ownership and declared phase/trace bindings; no recovery template for passive data-only missions | `terminal_disposition.py`, `scenario_conops.py`, API `conops.py`; [wiring contract](workstreams/scenario-correctness/WIRING-SPEC.md) |
| Visibility / science return | Visibility owns sampled contact geometry; `system.science_return` owns operational cadence. API validates their join rather than treating sample totals as daily service | `api/operational_contact.py::project_operational_contact_basis`; `test_operational_contact.py`, `test_conops.py` |
| Payload / system | Biology requirement envelopes, thermal control and power coupling, mass/pointing/link budgets. Shared thermal projection distinguishes absolute temperatures from temperature differences | `process/biology/envelopes.py`, `modules/domain_modules.py`, API `_thermal_interface.py`; `test_thermal_projection_units.py` |
| Programme | Current cost/schedule modules and projections; placeholder cost anchors and display-mode multipliers remain. Wave 04 target model is paused | `api/_programme.py`, `api/_cost_anchors.py`; [DEBT](DEBT.md) TD-053, [Wave 04](waves/04-programme-cost/README.md) |
| Uncontrolled exposure | Pure `evaluate_uncontrolled_exposure` validates numeric samples and nonempty references. No result-store caller found. It does **not** verify package signatures, digests or authority approval | `analyses/astrodynamics/uncontrolled_exposure.py`; `tests/test_uncontrolled_exposure.py`; [authority-gated plan](workstreams/uncontrolled-entry-exposure/IMPLEMENTATION-PLAN.md) |

The native controlled-return contract is complete only when all six required outputs
are bound. Mira and the two integrated-return configurations retain explicit
`controlled_return_v1` authority; deleting an adapter declaration alone cannot migrate
them. Mixed-body passive decay still lacks body-owned decay inputs. See
[`controlled_return.py`](../process/platform/controlled_return.py)
`resolve_controlled_return_projection`,
[`test_native_outputs.py`](../tests/platform/test_native_outputs.py)
`test_legacy_controlled_return_boundary_has_exactly_three_unmigrated_consumers`,
[`terminal_disposition.py`](../process/platform/terminal_disposition.py), and the
[capability matrix](reference/SCENARIO-CAPABILITY-MATRIX.md).

## 5 Critical flows

### Flow: batch run → evidence → export

```mermaid
flowchart LR
    I[MISSION.yaml and data] --> V[Validate and resolve batch scenarios]
    V --> M[Segment walker or native batch graph]
    M --> S[Sweep and deorbit]
    S --> E[Entry corridor and hosted TPS enrichment]
    E --> T[Trade engine and downstream budgets]
    T --> P[Publish solution space and supporting artefacts]
    P --> R[Run manifest]
    R --> X[Canonical whiteboard_export.json v4]
```

`process.run.main` validates before writes, threads the sweep frame and corridor
through extracted chains, publishes the parquet once, then writes the manifest and
attempts v4 export. Many later steps catch exceptions and record status rather than
abort. The manifest is serialized **before** `export_v4` status is added; a successful
process exit alone does not certify a complete export. No arrow here writes the
platform store. Evidence: [`process/run.py`](../process/run.py) `main`,
[`solution_space_publication.py`](../process/steps/solution_space_publication.py)
`publish_solution_space`,
[`test_solution_space_single_writer.py`](../tests/test_solution_space_single_writer.py),
[`test_batch_export_isolation.py`](../tests/platform/test_batch_export_isolation.py).

### Flow: scenario selection → evidence projection

```mermaid
sequenceDiagram
    participant UI as React AppShell
    participant API as POST /api/v2/scenario/select
    participant Runner as PlatformRunner
    participant Store as JSON result store
    UI->>API: Family + scenario identity + reviewed choices (query parameters)
    API->>API: Validate choices; acquire process-local selection lock
    alt Cached selection
        API->>API: Restore cached payload
    else Recompute
        API->>Runner: Compile descriptor; execute native graph then module DAG
        Runner-->>API: ResultStore with status, context and execution profile
    end
    API->>Store: Replace whole file
    API-->>UI: RunSummaryV2Response
    UI->>API: GET route evidence for refreshed workspace
    API->>Store: Load and validate stored payload
    API-->>UI: Typed projection / explicit error
```

The cache key includes selection, mission/stack paths and mtimes, and compiled
scenario content hash. TTL/size limits apply; this is not full catalogue
content-addressing. `_load_store` can enrich internal compatibility metadata; public
v2 models exclude `selected_architecture`. Unknown selection is generally 400;
missing store/result and identity conflicts have route-specific error handling.
Evidence: [`routers/scenario.py`](../process/platform/api/routers/scenario.py)
`scenario_select`, [`_support.py`](../process/platform/api/_support.py)
`_selection_cache_key`, `_load_store`,
[`ui/src/shell/AppShell.tsx`](../ui/src/shell/AppShell.tsx),
[`test_api_contract_parity.py`](../tests/platform/test_api_contract_parity.py).

### Flow: native controlled-return evidence → shared decisions

```mermaid
flowchart LR
    D[Descriptor body and output bindings] --> H[Native handler and OED kernels]
    H --> R[Body-scoped records plus dependencies]
    R --> V[Native resolver and controlled-return group validation]
    D --> V
    V --> M[Mission Closure]
    V --> S[Re-entry Safety]
    V --> G[Gate Readiness]
    C[Active workspace context] --> V
```

The shared `ControlledReturnDecisionEvidence` resolves the scenario/body and active
run context, checks lineage counts, computes a group digest and names the distinct
sample populations. Native Mission/Safety routes
must not fall back to inactive singleton records or legacy plots. OPEN recovery
geometry yields a gate blocker tied to the exact containment record. Unmigrated
scenarios resolve only through declared adapters; data-only/burn-dictated scenarios
resolve controlled-return safety as not applicable.
Evidence: [`native_outputs.py`](../process/platform/native_outputs.py),
[`controlled_return.py`](../process/platform/controlled_return.py),
[`test_native_outputs.py`](../tests/platform/test_native_outputs.py),
[`test_gate_conclusion.py`](../tests/platform/test_gate_conclusion.py)
`test_open_native_recovery_geometry_holds_gate_on_exact_containment_record`,
[`test_cross_route_semantic_matrix.py`](../tests/platform/test_cross_route_semantic_matrix.py).

### Flow: exploratory Entry & Descent → isolated child run

```mermaid
flowchart LR
    S[Stable scenario/body/launch/recovery selection] --> R[Resolve immutable context]
    R --> B[Build and validate Q1/Q2/TPS/Q3 group]
    B --> N[mission.entry_descent_v2.runs.RUN_ID records]
    N --> P[Read projection with expected_run_id and digest]
    N --> F[Gate scope filter]
    F --> X[Exploratory evidence excluded]
```

Materialisation builds the complete group before `replace_record_group`; validation
failure leaves the in-memory group unchanged. GET projections do not run the
numerical builder. Selection POST holds the same lock as workspace selection and
then writes the file. Multiple child runs coexist **within that store**; a fresh
workspace run/store replacement is not an archival operation and can discard them.
No promotion or durable retention policy is implemented here.
Evidence: [`materialization.py`](../process/platform/entry_descent/materialization.py)
`materialize_entry_descent_run`, [`result_store.py`](../process/platform/result_store.py)
`replace_record_group`, [`routers/entry_descent.py`](../process/platform/api/routers/entry_descent.py)
`select_entry_descent_run`,
[`test_entry_descent_materialization.py`](../tests/platform/test_entry_descent_materialization.py),
[ADR-0007](DECISIONS.md#adr-0007-entry--descent-exploration-is-an-isolated-child-run).

### Flow: passive-decay ConOps timeline

`hosted_reentry/data_only` declares science → deorbit → passive decay → destructive
entry, with no physical sample-return objective. `compile_scenario_conops` preserves
body, predecessors, roles and services; API ConOps joins declared trace bindings to
stored evidence. A selected scenario cannot use the unscoped `mission_phases_v1`
template. Geometry samples and daily operational contacts keep separate meanings.
Evidence: [`hosted_reentry.data_only.yaml`](../data/scenarios/hosted_reentry.data_only.yaml),
[`scenario_conops.py`](../process/platform/scenario_conops.py),
[`api/conops.py`](../process/platform/api/conops.py),
[`test_scenario_conops.py`](../tests/platform/test_scenario_conops.py),
[`test_conops.py`](../tests/platform/test_conops.py).

## 6 Interfaces and configuration

### Contracts crossing boundaries

| Boundary | Contract and consumer | Change guidance |
| :-- | :-- | :-- |
| Mission / descriptor YAML | `MissionModel`, `ScenarioInstance`, `ScenarioDefinition`; validated mission loader and compiler | Change instances, descriptors, wiring and schema together; include malformed-input tests |
| Module registration | `AnalysisModule.spec`, `applies_to`, `evaluate`; registry rejects duplicate IDs/output providers | Register in `default_modules`; declare dependencies, fidelity, features and outputs |
| Result persistence | `ResultStorePayload` schema `1.0`; ordered records with unique IDs | Typed envelope, open per-record values/provenance; validate domain payloads explicitly |
| Run identity | Frozen `ScenarioRunContext`; active workspace vs exploratory child | Preserve context/digests through projections; never infer identity from labels |
| HTTP v2 | Pydantic `api/models.py`, routers and OpenAPI; TypeScript `api/contracts.ts` | Review snapshot + client parity and affected page tests together |
| Batch export | `process.export.ExportPayloadV4`, schema `4.0` | Timestamp + manifest hash; no `run_metadata` field; isolated batch baseline |
| Platform exports | `platform_export.json` includes run metadata; `whiteboard_export.platform_adapter.json` is a v4-shaped adapter | Separate publication/contract from canonical batch export |
| Programme supplement | API can read `outputs/trade_study.json` separately from store | Check freshness/selection; not all API inputs are store records |
| Local reports | Quarto `reports/*.qmd` via Make targets | Toolchain and output verification separate from API/UI gates |

Evidence: [`schema/mission_model.py`](../schema/mission_model.py),
[`schema/scenario_model.py`](../schema/scenario_model.py),
[`schema/analysis_contracts.py`](../schema/analysis_contracts.py),
[`schema/scenario_context.py`](../schema/scenario_context.py),
[`types.py`](../process/platform/types.py), [`registry.py`](../process/platform/registry.py),
[`api/models.py`](../process/platform/api/models.py),
[`ui/src/api/contracts.ts`](../ui/src/api/contracts.ts),
[`process/export.py`](../process/export.py),
[`platform/export.py`](../process/platform/export.py),
[`routers/programme.py`](../process/platform/api/routers/programme.py).

The route inventory is intentionally maintained once in
[`test_api_surface_contract.py`](../tests/platform/test_api_surface_contract.py)
`_EXPECTED_ROUTES` and its OpenAPI snapshot. Key entry points are
`GET /api/v2/run/summary`, `/scenarios`, `/workspace/selection-options`, `/results`,
`/closure`, `/conops`, per-domain `*-evidence` routes, and the two selection POSTs
shown in §5. POST inputs are **query parameters**, not JSON request bodies.
Raw Entry & Descent reads carry `expected_run_id`; the page response exposes an ETag
digest. See the client methods in [`client.ts`](../ui/src/api/client.ts).

### Persistence, integrations and runtime configuration

`ResultStore.write_json` uses direct `Path.write_text`; it has no temporary-file
rename, database transaction or cross-process lock. The API's selection lock protects
writers only within that application instance; ordinary readers do not acquire it.
Concurrent read/write and multiple-writer safety are therefore **not established**.
The supported startup is a local Uvicorn process, with WebSockets disabled and no
configured durable job queue or authenticated multi-user service. Numerical POSTs
execute synchronously in the request path; batch sweeps/Monte Carlo use local worker
pools. Evidence: [`result_store.py`](../process/platform/result_store.py) `write_json`,
[`api/app.py`](../process/platform/api/app.py) `create_app`,
[`process/platform_api.py`](../process/platform_api.py) `main`,
[`process/solution_space.py`](../process/solution_space.py),
[`process/monte_carlo.py`](../process/monte_carlo.py).

| Setting / integration | Owner / behavior |
| :-- | :-- |
| `MISSION.yaml`, `data/analysis_stacks/default.yaml` | Default mission and module stack; run from repository root |
| `WORKERS`, `REPRO_WORKERS`, `MC_SHOTS` | Make/batch parallelism and Monte Carlo size; repro defaults to one worker |
| `VITE_API_BASE_URL` | Client API base override; otherwise `/api/v2`; Vite dev proxy targets port 8060 |
| `RECOVERY_TARGETING_EVIDENCE_PATH` | Make/dev script override forwarded to API `--recovery-targeting-evidence` |
| `LUMAI_RECOVERY_TARGETING_EVIDENCE_PATH` | API environment override; explicit argument wins, then environment, then bundled evidence |
| `data/evidence/recovery-targeting/site-vehicle-screening-v1.json` | Committed campaign package; normal startup loads it, maintainer refresh target recomputes it |
| Python numerical libraries / NRLMSISE-00 | Local computation dependencies declared in `pyproject.toml` |
| Plotly CDN | React fetches `plotly-2.35.2.min.js`; offline chart rendering is not guaranteed |
| Provider / recovery / exposure authority inputs | Offline reviewed inputs; no live provider acquisition found in the traced execution paths |

Sources: [`Makefile`](../Makefile), [`api/app.py`](../process/platform/api/app.py)
`create_app`, [`client.ts`](../ui/src/api/client.ts) `normalizeBaseUrl`,
[`PlotlyFigure.tsx`](../ui/src/components/charts/PlotlyFigure.tsx) `loadPlotly`,
[`process/targeting_campaign.py`](../process/targeting_campaign.py),
[recovery input request](workstreams/recovery-targeting/RECOVERY-TARGETING-INPUT-REQUEST.md).
React also maintains in-memory resource caches and selection state; it has no durable
evidence store (`useApiResource`, `AppShell`, `workspaceContext.ts`).

## 7 Safe changes and remaining risks

Follow [`AGENTS.md`](../AGENTS.md) and the relevant subtree instructions. For a module
change, trace one producer, one failure case and one downstream decision consumer.
For scenario changes, verify descriptor wiring, body ownership, run identity and
native/legacy exclusivity before regenerating baselines. For API changes, update the
Pydantic and TypeScript contracts plus the frozen OpenAPI fixture deliberately.
For physics/output changes, add the relevant baseline/repro gates to focused tests;
for presentation changes, use the repository UI skills and React/API/browser checks.
These checks are grounded in §§2–6 and the repository operating guide.

The highest-leverage seams are `ScenarioDefinition`/compiler/wiring,
`PlatformRunner`/native handlers, `controlled_return.py`/closure, the broad
`modules/domain_modules.py`, and batch `run.py`/export. Changes there fan out to many
routes or artefacts. The [review](reference/audits/architecture-review-2026-09-17.md#architectural-findings)
separates observed defects from inferred risks: export handoff mismatch, publication
failure reporting, persistence concurrency/retention, incomplete cache provenance,
remaining MAUT/API derivation, packaging assumptions and unverified external authority.
It proposes follow-up decisions; it does not activate new implementation work.

Keep current architecture here, decisions in [DECISIONS.md](DECISIONS.md), scheduling
in [ROADMAP.md](ROADMAP.md), and dated audit/run evidence under `reference/`.
The detailed domain/workstream contracts remain linked from §4; do not use archived
plans or generated output as proof of present runtime behavior.
