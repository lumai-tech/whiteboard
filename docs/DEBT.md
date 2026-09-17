# Debt — what is known to be wrong

> **Status: REGISTER.** This document does **not** bind a change — it is the
> inventory of known defects and deferred work. It binds *scheduling*: an item here
> is either owned by a wave in [`ROADMAP.md`](ROADMAP.md) or explicitly parked.
>
> Use the live detail sections below as the inventory. Historical triage counts
> describe their dates, not the current checkout.

Merged 2026-08-28 from `DEBT.md` (TD-NNN, technical debt) and
`DEBT.md` §2 Deferred items (D-NNN, deferred cross-cutting items). They were two
registers answering one question, and a reader had to check both.

Detail for closed items, deleted scope, and items dispositioned against the retired
Dash surface lives in
[`reference/archive/DEBT-ARCHIVE.md`](reference/archive/DEBT-ARCHIVE.md) — 48
entries. **For audit purposes the register is this file plus that archive**; nothing
was deleted, and all 59 TD identifiers remain present across the two.

## Contents

| § | |
| :-- | :-- |
| [1 Technical debt (TD-NNN)](#1-technical-debt-td-nnn) | Live items and dated triage records |
| [2 Deferred cross-cutting items (D-NNN)](#2-deferred-cross-cutting-items-d-nnn) | items parked outside the closed remediation programme |

---

## 1 Technical debt (TD-NNN)

> **Status: REGISTER — live.** The authoritative list of known defects and deferred
> work. Current live items have detail sections below, including later additions.
> Split 2026-08-28: detail for closed / deleted-scope / retired-surface entries
> moved to [TECH-DEBT-ARCHIVE.md](reference/archive/DEBT-ARCHIVE.md) (48 entries).
>
> **The two files together are the register** for audit purposes — see the closure
> protocol note below. Nothing was deleted; all 59 IDs remain.

Tracking artefact created at Gate 4 closure (2026-06-18). Surfaces
items deliberately deferred so they do not silently accumulate or
inject risk into the platform.

Each entry carries:
- **ID** — stable identifier (TD-NNN).
- **Severity** — HIGH (blocks TRB or carries correctness implication) ·
  MEDIUM (hidden risk that could surface in production) ·
  LOW (hygiene / nice-to-have).
- **Status** — `open` · `acknowledged` · `planned` · `closed`.
- **Identified at** — commit hash where the trade-off was made.
- **Trigger** — concrete event that must address it (e.g. before TRB,
  before production, before Stage 5).
- **Resolution sketch** — not "TBD"; the actual path forward.

Closure protocol:
- Status `closed` requires a closing commit hash + brief evidence
  (e.g. "TD-001 closed at <hash>: σ-citation campaign complete; see
  data/uncertainty_models.yaml `source:` fields").
- Do NOT remove closed entries; they remain in the register as
  historical record (audit trail for TRB / CAA evidence).
- **2026-08-28 clarification of that rule.** Closed and superseded *detail
  sections* now live in [TECH-DEBT-ARCHIVE.md](reference/archive/DEBT-ARCHIVE.md). This is a
  split, **not a removal**: the audit trail is complete across the two files and
  every one of the 59 IDs is still present. The rule's intent — nothing disappears —
  holds. Its letter said "remain in the register", so for the avoidance of doubt:
  **the register is `DEBT.md` + [`DEBT-ARCHIVE.md`](reference/archive/DEBT-ARCHIVE.md).** Cite both when
  presenting the trail. The split was made because the file had reached 1,946 lines
  of which 1,634 described work that no longer exists, which made the live 10
  effectively unreadable.

---

### Register triage 2026-08-18

The register was authored against the Dash surface (`app/`) during Stages 4–5 and
had drifted: of 50 entries, 23 described implementation gaps in a UI that is
retired from the runtime and scheduled for deletion, while the active
FastAPI + React surface had **no entries at all**. This triage restates every
open entry's disposition so the register describes the shipping product. Per the
closure protocol, **no entry was removed** — bodies are retained verbatim as
historical record and each carries its `Prior status`.

Disposition vocabulary:

| Disposition | Meaning | Action |
| :-- | :-- | :-- |
| `live (active surface)` | Still true of `analyses/`, `process/`, `schema/`, `data/`, or `ui/` | Schedule normally |
| `re-raise-pending` | The product need may persist, but the entry describes `app/` substrate | Must be restated against the active surface before it can be worked |
| `superseded-by-decision` | A later decision deleted the scope | None; cross-reference recorded |
| `superseded-by-dash-retirement` | Implementation gap in `app/` with no active-surface equivalent | **All 23 closed 2026-08-25** when Arc B3 deleted `app/` |
| `closed` | Pre-existing closure (untouched by this triage) | None |

Counts at triage: **5 live · 5 re-raise-pending · 4 superseded-by-decision ·
23 superseded-by-dash-retirement · 13 closed** = 50. Actionable backlog was
therefore **10 items**, not 50.

**Updated 2026-08-25:** Arc B3 deleted `app/`, closing all 23
`superseded-by-dash-retirement` entries in one disposition (36 closed of 50). The
five `re-raise-pending` entries describe `app/` substrate that is now gone — they
survive only as the *product questions* they named, and must be restated against
the active surface before any of them can be worked.

#### Live (active surface)

| ID | Sev | Item | Surface | Trigger |
| :-- | :-- | :-- | :-- | :-- |
| TD-001 | HIGH | σ-citation campaign | `data/uncertainty_models.yaml` | before TRB |
| TD-005 | MEDIUM | numpy 2.0 migration | dependency pins | blocks numpoly/chaospy upgrades |
| TD-009 | LOW | PCE dormant at linear-Gaussian limit | `analyses/` UQ | **cost half superseded** by Wave 04; link-margin/decay half live |
| TD-029 | LOW | μg + ADCS per-platform vibe-test campaign | `data/catalogue/**` | per-platform rollout |
| TD-033 | LOW | TPS-capability catalogue | `data/catalogue/**` | TPS recession closure (adjacent) |

#### Re-raise-pending

Each of these describes a real engineering gap whose *substrate* was Dash-side.
Restating them is a scoped task, not a judgement call to make during deletion.

| ID | Item | What survives | What does not |
| :-- | :-- | :-- | :-- |
| TD-004 | Three SENTINEL drivers never promoted | `analyses/regulatory/{checklist,driver_list}.py` carry the predicates | the `app/domain/closure.py` resolver + `_PREDICATE_DISPATCH` path |
| TD-024 | Dispersion-MC footprint wrapper | the analyses-layer MC pipeline | `app.domain.entry_physics` wrapper + tile resolver |
| TD-026 | PCE daily budget + exact FORM β | the UQ question a regulator may ask | `app.domain.uq.*` wrappers and the §3.2/§3.4 cards |
| TD-027 | Claim-scope cross-track propagation | the product question (Ec threshold varies by claim scope) | `APP_SELECTION_STORE` capture and Dash resolvers |
| TD-040 | Interface matrix internal interfaces uncatalogued | the catalogue gap (`schema/system_architecture_schema.py` is active) | the Dash matrix/inspector renderers |

Verification for this triage: `dispersion_footprint`, `iadc`, `claim_scope`,
`form_reliability`, and `compute_decay_pce` return **zero** matches across
`process/platform/`, `analyses/`, `schema/`, and `ui/src/` — they are Dash-only
concepts. `STEP_N_CONTAINER` (TD-019) resolves to 10 sites, all under `app/` plus
two Dash tests — not the "~108 call sites, before Gate 5" the roadmap claimed.

#### Arc B3 closure record — 2026-08-25

`app/` is deleted (142 modules, 51,290 lines) along with 151 test files. The **23**
entries carrying `superseded-by-dash-retirement` are therefore **closed**: they
described implementation gaps in a surface that no longer exists, and none required
independent work. Closing commit: the `feat(platform)!: delete the legacy Dash
surface` commit on `arc-b3/prepare-dash-retirement`.

Per the register's closure protocol these entries are **retained in place** as
historical record, each carrying its `Prior status`. This is a single bulk
disposition with one rationale rather than 23 individual closures, which is what
the Arc A triage set them up for.

Also closed in B3: `D-001`, `D-002`, `D-003`, `D-005` in
[DEBT §2 Deferred items](DEBT.md).

**What deleting `app/` did *not* close.** TD-009 and TD-026 described UQ machinery
(PCE, FORM β) as *dormant*. It is now **absent**: the 2,702-line implementation in
`app/domain/uq/` went with the surface, and with it `chaospy`, `numpoly`, `UQpy` and
`SALib`. Those entries are restated below rather than closed, because the underlying
questions — whether the platform should model uncertainty, and how — remain open and
are now unambiguous: **the platform performs no uncertainty quantification.** Its
four UQ modes select a label and a display scalar (TD-053).

---

#### Raised by Arc B1 (2026-08-25)

Two items found while decomposing the projection layer. Both are recorded here
because they are properties of the shipping surface, which is what the triage above
said this register had been missing.

| ID | Sev | Item | Why it matters | Disposition |
| :-- | :-- | :-- | :-- | :-- |
| TD-051 | MEDIUM | Scenario baseline appeared unportable | **CLOSED 2026-08-27 — and the original diagnosis was wrong.** This was recorded as a macOS-versus-CI-linux divergence. It is not: it is a **Python series mismatch**. The fixtures were captured on 3.12.13 and CI pins 3.12.10, but `scripts/setup.sh` preferred `python3.13`, so developer venvs landed outside the conformance series — where the entry-corridor root-find lands ~0.28% away on `fpa_decel_deg`, beyond every reviewed tolerance in the comparator and indistinguishable from a real evidence regression. **All 29 baseline checks pass on Python 3.12.13 on macOS.** Fixed at the cause (`setup.sh` now prefers 3.12) plus a fail-closed guard in `test_scenario_result_baseline.py` that names the mismatch instead of reporting drift. The byte-identical claim is untouched — its scope is simply stated. **Re-closed 2026-09-04: the 2026-08-27 fix was incomplete in two ways, both since corrected.** (1) It changed only `setup.sh`'s *creation* branch; the *reuse* branch still accepted any 3.11+ venv, so a venv provisioned before the fix was reused indefinitely and `make setup` reported it as success. Both branches now require the 3.12 series, and `requires-python` was narrowed from `>=3.11` to `>=3.12,<3.13` to match what CI actually verifies. (2) The guard failed once per selected test, so the mismatch produced 29 failures under the prescribed command and 10 under `make check-full` — the same count as a genuine fixture drift, which is how the OED P2 `available_concepts` drift survived four phase closures until CI ran the gate. The failure now belongs to a single `baseline_env_owner` test while the unverifiable checks skip. | Baselines are re-captured on a newer Python series. | `PYTHON_BIN=python3.12 make setup`; `make verify-scenario-baseline` |
| TD-054 | MEDIUM | ANALYSIS-SPEC §3.3–3.6 HARLEM sizing was inert | **CLOSED 2026-08-28 — and the "circular dependency" in the original entry was wrong.** Cause (a) stands: the corridor artefact is keyed by *active-concept* name ("Hosted Demonstrator") while the parquet carries the *mission-concept* name ("Hosted_IOD"), so no single key spelling could match — the join is on `architecture`. Cause (b) was **not** a computational cycle: `run_trade_engine()` reads only the sweep parquet, and the deorbit step computed independently and merely *appended* to `trade_study.json`. That detachable side effect was the only thing pinning the trade engine ahead of the corridor, and the corridor behind the sweep. Detaching it reordered the chain to sweep → deorbit → corridor → hosted TPS enrichment → trade engine → trade-study assembly. The sizing moved to **one** pure helper (`process/steps/hosted_tps.py`) called by both the sweep (`corridor=None`) and the enrichment step — not duplicated. 42 hosted rows now carry `tps_mass_kg` 0.01203–0.01620, `tps_thickness_m` 0.004455–0.006002, bondline ratio **1.629–2.194**; cold == warm. `feasible` is unchanged (30 T / 12 F), as predicted. Unsized rows omit the fields rather than publishing 0. | Closed. See [ARC-C4-EXECUTION-LOG](reference/logs/ARC-C4-EXECUTION-LOG.md); guarded by `tests/test_hosted_tps_sizing.py` (16 tests, incl. chain-order and one-implementation guards) |
| TD-056 | MEDIUM | The hosted bondline is penetrated at every swept altitude, and feasibility ignores it by declaration | Now that TD-054 publishes a real `bondline_penetration_ratio` (1.629–2.194 instead of 0), the evidence says the bondline penetration exceeds the TPS thickness by 63–119% across the whole hosted sweep. `bondline_feasible` stays `True` because `MISSION.yaml` declares `physics_check.bondline_feasibility_gate: false` for this concept, with the documented rationale that a permanent gate failure "would hide the science-window dimension". That rationale is defensible, but the override is now visible against a real number rather than against a 0 — a reader previously saw "no bondline problem" | **live — an engineering decision, not a code defect.** Either the HARLEM bondline model is wrong for a 20 cm hosted capsule, or the concept needs a thicker TPS / different ablator, or the gate override needs a stated acceptance rationale on the board rather than only in a code comment. Should be resolved before the hosted concept is presented as feasible evidence |
| TD-055 | LOW | `outputs/solution_space.parquet` had four writers | **CLOSED 2026-08-28 (Arc C5).** The decision the entry asked for was made: the parquet is a **published artefact written once**, not a working table. The chain now passes DataFrames in memory — `run_sweep` returns its frame, the hosted enrichment takes and returns one, `run_trade_engine` returns a `TradeEngineResult` carrying the study payload *and* the scored frame instead of writing `maut_score` back, Step 11 extends the frame, and `requirements_gen` / trade cost receive it. `process/steps/solution_space_publication.py` performs the single write. The invariant is stated as a property, not a count: **nothing reads the file during a run** — one writer follows from that. Verified: the 10 other deterministic outputs are byte-identical and the parquet's *contents* are identical (98×47, same dtypes, `DataFrame.equals` true). Its bytes differ by one footer field, deliberately: publication uses `index=False`, because Step 11 filters `programme_sweep` rows without resetting the index and the pandas default would persist a gapped index as a real `__index_level_0__` column. | Closed. See [ARC-C5-EXECUTION-LOG](reference/logs/ARC-C5-EXECUTION-LOG.md); guarded by `tests/test_solution_space_single_writer.py` (13 tests, four structural guards mutation-probed) |
| TD-058 | MEDIUM | Eight requirement stubs published "TBD - source data not available" while the data existed | **CLOSED 2026-08-28 (Arc C6).** `requirements_gen` looked corridor records up by *mission-concept* name ("Free_Flyer_Bus") in an artefact keyed by *active-concept* name ("Bus + Capsule Return") — the **same key mismatch as TD-054**, in a second consumer. It then compounded it: `EntryCorridorArtefact.record_for` returns a `MappingProxyType`, so the reader's `isinstance(c_block, dict)` guard was False for every real record, and the peak-heat-flux branch could not run even once the key was fixed. Measured before: **10 of 10** corridor-derived stubs `not_computed`. After: **8 derived**, 2 correctly `not_computed` (`Free_Flyer_Tug` has no corridor record — 4 records for 5 concepts). The published requirements now carry real peak heat flux (1.96–3.02 MW/m²) and corridor width (1.97–2.38°). | Closed. Join extracted to `process/steps/concept_naming.py` — **one** implementation shared with the hosted TPS chain, since the same mismatch caused both. Guarded by `tests/test_requirements_gen.py::TestFrozenCorridorRecords` (probed) and `tests/test_run_corridor.py` |
| TD-059 | MEDIUM | `requirements_gen` reads three more same-run artefacts off disk | It loads `trade_study.json`, `visibility.json` and `monte_carlo.parquet` at Step 8, all produced earlier in the same run — ADR-0006 rule 3, the same class as the corridor read closed by TD-058. **This corrects a claim in ARC-C3-EXECUTION-LOG §6 and in my own advice:** the corridor read was described as "the last one of its class" and as a single residual. There were four. | **live.** Each needs its producer's value threaded to Step 8, as the corridor's now is. Worth doing together, since all three consumers sit in `_derive_physics_stubs`. Note the corridor case shows the risk is not only staleness: a mis-keyed or wrongly-typed read yields plausible "not computed" evidence rather than an error |
| TD-057 | LOW | `outputs/trade_study.json` has five writers | The trade engine creates it; the deorbit assembly step, the launch-vehicle trade, the propulsion trade and the trade cost step each append to it. ADR-0006 rule 2 wants one. Raised as its own entry now that TD-055 has settled the precedent for what a pipeline output *is* | **live**, and harder than TD-055 was: unlike the parquet, this file is **legitimately read mid-run** — the Monte Carlo step consumes `ranked_points` via `_extract_nominal_mc_inputs`. That read has to become a passed value before the writes can collapse into one publication. Not a blocker for `Cost C0` |
| TD-053 | MEDIUM | A UQ *display mode* silently rescales cost, schedule and margin figures | Fixed multipliers (cost x1.0/1.1/1.2/1.3, schedule x1.0/1.15/1.25/1.35, margin x1.0/1.05/1.1/1.2) keyed on the selected UQ display mode, so the same scenario renders different numbers depending on a view setting. No source could ever justify them, so Arc B2 deliberately did **not** catalogue them — cataloguing an invented multiplier would record it in sourced-shaped fields. Renamed to `_UQ_MODE_*_DISPLAY_SCALARS` and quarantined in `api/_constants.py`; classified as `_MODELLING_ARTEFACTS` by `test_api_layer_boundaries.py` | **live** — Wave 04's two-edge cost band is the replacement (derives a band from inputs rather than scaling an output). Removing them before that lands would change rendered figures with nothing to put in their place |
| TD-052 | LOW | `system.comms_payload_ops` is computed but never published | `domain_modules.py` emits the record and `MissionPage.tsx` reads the field, but no projection declares or publishes it, so the UI's reader is always undefined. A domain module computing evidence nothing surfaces | **live** — wire it (changes the v2 surface) or retire the module and the UI reader together. Code isolated in `api/_legacy.py` |

---

#### Known gap this triage does not fix

The active surface had no entries of its own at triage time. Since then Arc B1
closed the largest one — `process/platform/api/app.py` is 428 lines, not 9,533 —
and raised TD-051/TD-052 above. Still tracked in
[`../architecture/roadmap.md`](ROADMAP.md) rather than here:
`domain_modules.py` (7,671 lines), `MissionPage.tsx` (3,000), and the eight uncited
economic constants, now consolidated in `api/_constants.py` awaiting Arc B2.

---

### Live item detail

Detail sections for items still open. Entries that are closed, deleted scope, or
dispositioned against the retired Dash surface moved to
[TECH-DEBT-ARCHIVE.md](reference/archive/DEBT-ARCHIVE.md) on 2026-08-28 (48 entries, 1,634
lines) — see that file for why.

#### TD-001 — σ-citation campaign across uncertainty_models.yaml

- **Severity:** HIGH
- **Status:** live (active surface)
- **Prior status:** acknowledged (before the 2026-08-18 register triage)
- **Identified at:** P49 closer (`dffc28c`, 2026-06-17).
- **Trigger:** before TRB submission.
- **Description:** Every uncertainty σ value populated during Stage 4
  is flagged `assumption_class: first_pass_scoping` and carries a
  `pending:` field naming the refinement path. None cite a primary
  source. The numbers are engineering-reasonable but not
  TRB-defensible without source documentation + sensitivity analysis.

  Affected fields in `data/uncertainty_models.yaml`:
  - `link_budget.atmospheric_loss_db` (0.5 dB σ — needs ITU-R P.676)
  - `link_budget.pointing_db` (0.3 dB σ — needs ADCS spec)
  - `link_budget.antenna_gain_db` (0.5 dB σ — needs vendor sheet)
  - `link_budget.polarisation_db` (0.5 dB σ — needs GS catalogue)
  - `cost.wbs_default_pct` (30% σ — NASA CEH cited; needs per-WBS-line
    decomposition from learning-curve + procurement quotes)
  - Mass / power / thermal σ entries (cited in earlier phase comments
    but never traced to primary sources)
  - Per-arch catalogue numerics for M2/M3 (mass envelopes, power
    availability, ICD limits — all first_pass_scoping)

- **Resolution sketch:** Standalone mini-phase between Gate 4 and S5
  P50 OR campaign during S5 with parallel-track resourcing. Each
  σ entry gets:
  1. Primary-source citation (ITU-R / vendor sheet / NASA CEH page)
  2. Sensitivity analysis showing programme decision robustness
  3. `assumption_class` upgraded `first_pass_scoping` →
     `tim_confirmed` / `vendor_documented` / `analytically_derived`

- **Why deferred:** User direction at Gate 4 to proceed into Stage 5
  with sensible-but-uncited values; UAT post-S5 will surface which
  σs the platform is most sensitive to (informs prioritisation).

---

#### TD-005 — numpy 2.0 migration re-evaluation

- **Severity:** MEDIUM
- **Status:** live (active surface)
- **Prior status:** acknowledged (before the 2026-08-18 register triage)
- **Identified at:** Gate 4 closure (this commit).
- **Trigger:** post-Stage-5 (concurrent with TD-003 UAT pass).
- **Description:** Per `../platform/implementation_plan.md §11.1` (PR11),
  numpy 2.0 migration was deferred at Gate 1 pending UQ-pin
  stabilisation. UQ pins are now stable (Chaospy + UQpy + SALib
  consumed across P40 / P42 / P48 / P49). Decision: stay on 1.x
  for the duration of Stage 5; re-evaluate post-S5 alongside the
  UAT pass.
- **Resolution sketch:** Trial branch with
  `numpy>=2.0,<3.0` + run the full sweep (P36-P49 + cascade).
  Most likely failure points: Chaospy moment computations, UQpy
  FORM iteration. If clean, merge; otherwise file a fix-up plan.
- **Why deferred:** New domain modules + view sections at Stage 4
  are freshly-landed. Mixing a numpy major-version change with
  Stage 5 UI rework doubles the integration risk window.

#### TD-009 — PCE machinery dormant at linear-Gaussian limit

**Restated 2026-08-25 (Arc B3).** No longer *dormant* — **absent**. The PCE machinery lived in `app/domain/uq/surrogate.py` and was deleted with `app/`, along with `chaospy`/`numpoly`. The honest position is now stronger than the original entry's: the platform does not compute a distribution at all. Resolution option (2) in the sketch below ("simplify the compute path to closed-form-only") has effectively happened by deletion; option (1) would mean building it new.

- **Severity:** LOW (informational)
- **Status:** live (active surface)
- **Prior status:** acknowledged (before the 2026-08-18 register triage)
- **Identified at:** P48 Bundle A (`dd253f2`) + P49 Bundle A
  (`ea7b417`).
- **Trigger:** when non-Gaussian extensions land.
- **Description:** Both P48 (link margin) and P49 (cost) substrates
  collapse to the closed-form Gaussian sum-of-variances under the
  linear-in-Gaussian limit case. The Chaospy PCE machinery exists
  but its output IS the closed-form result. Honest position:
  PCE-as-future-proofing, not PCE-as-active-value.
- **Resolution sketch:** Either:
  (1) Add the non-Gaussian extensions that justify PCE (learning-
      curve multiplicative factor for cost; non-Gaussian atmospheric
      attenuation for link margin) when domain knowledge supports
      them.
  (2) Simplify the compute path to closed-form-only if PCE machinery
      proves persistent overhead.
  Recommended: defer the decision until the σ-citation campaign
  (TD-001) surfaces which σs are actually non-Gaussian.
- **Why deferred:** Substrate is correct; PCE costs nothing at
  runtime (one-time fit, then analytical mean/std/quantiles).

#### TD-029 — μg + ADCS per-platform vibe-test campaign (P56.2/P56.3)

- **Severity:** LOW
- **Status:** live (active surface)
- **Prior status:** acknowledged (deferred from P56.2 + P56.3). (before the 2026-08-18 register triage)
- **Identified at:** P56.2 + P56.3 (2026-06-23).
- **Trigger:** when a host platform commits to a specific bus and
  the science envelope demands per-bus μg + pitch-rate numbers
  rather than industry-typical band defaults.
- **Description:** Two related catalogue gaps surfaced during
  P56.2 + P56.3:
  - (a) **μg numeric per band.** P56.2 maps the categorical
    science_envelope catalogue band (steady / perturbed / N/A) to
    indicative μg numerics via `_MU_G_BAND_NUMERIC` (steady→1e-4,
    perturbed→1e-2). These are industry-typical first-order
    values; a per-platform vibe-test campaign would yield
    per-host numbers.
  - (b) **Pitch-rate envelope per platform.** P56.3 added a
    `pitch_rate_envelope_deg_s` catalogue field to MISSION.yaml
    M1.vehicle.geometry_layout with a typical CubeSat ADCS spec
    of ±2.1 deg/s. Each cubesat_platforms entry should carry its
    own ADCS detumble envelope (ENPULSION IFM Nano, AAC Clyde
    Space PM200, etc. all have different residual-rate specs).
- **Resolution sketch:**
  1. Add `cubesat_platforms[*].adcs_envelope` block in
     MISSION.yaml with `residual_pitch_rate_deg_s` + `μg_floor_g`
     + `pointing_accuracy_deg`. Each platform's datasheet
     supplies these.
  2. Update `_MU_G_BAND_NUMERIC` (or rather the resolver) to
     prefer the per-platform value when populated and fall back
     to the band mapping otherwise.
  3. Update the 6-DoF stability card + μg sub-card to consume
     the per-platform values.
- **Why LOW:** Defaults are defensible first-order values flagged
  in the source_footer / reference fields as such; the per-
  platform refinement is a hygiene upgrade, not a correctness
  gate.


#### TD-033 — TPS-capability catalogue (P57.5)

- **Severity:** LOW
- **Status:** live (active surface)
- **Prior status:** acknowledged (deferred from P57.5). (before the 2026-08-18 register triage)
- **Identified at:** P57.5 (2026-06-23).
- **Trigger:** when a non-M1 architecture's TPS capability needs
  to surface, or when the PICA-family per-vendor variation
  matters.
- **Description:** P57.5 surfaces the peak-q > TPS warning banner
  using a hardcoded `_TPS_CAPABILITY_W_M2` map in
  app/callbacks/mission_design_subviews.py (PICA_family 1.3e7,
  Avcoat 5.0e7, SIRCA 8.0e6). These are first-order industry-
  typical values. Per-vendor TPS variation (e.g., PICA-X vs PICA-
  Family) and per-architecture catalogue overrides should live in
  a proper catalogue file.
- **Resolution sketch:**
  1. Move the map to `data/catalogue/tps/capability.yaml`.
  2. Per-mission override via MISSION.yaml mission_block.<id>.
     tps_capability_W_m2 takes priority over the catalogue.
  3. Load via a new `compute_*` wrapper that resolves the
     effective limit per (mission, TPS material).


#### TD-052 — `system.comms_payload_ops` computed but never published

- **Severity:** LOW
- **Status:** live (active surface)
- **Identified at:** Arc B1 (2026-08-25).
- **Description:** `process/platform/modules/domain_modules.py` emits the record
  and `ui/src/views/MissionPage.tsx` reads the field, but **no projection declares
  or publishes it**, so the UI's reader is always `undefined`. A domain module
  computing evidence that nothing surfaces.
- **Disposition:** wire it (changes the v2 surface, so it needs a reviewed contract
  change) **or** retire the module and the UI reader together. Code is isolated in
  `process/platform/api/_legacy.py`.
- **Owner:** Wave 05.

#### TD-053 — a UQ *display mode* silently rescales cost, schedule and margin

- **Severity:** MEDIUM
- **Status:** live (active surface) — **owned by Wave 04**
- **Identified at:** Arc B2 (2026-08-26).
- **Description:** fixed multipliers keyed on the selected UQ display mode — cost
  ×1.0/1.1/1.2/1.3, schedule ×1.0/1.15/1.25/1.35, margin ×1.0/1.05/1.1/1.2 — so
  **the same scenario renders different numbers depending on a view setting.** No
  source could justify them, so Arc B2 deliberately did *not* catalogue them:
  cataloguing an invented multiplier would record it in sourced-shaped fields.
  Renamed to `_UQ_MODE_*_DISPLAY_SCALARS` and quarantined in
  `process/platform/api/_constants.py`; consumed in `api/_entry.py`; classified as
  `_MODELLING_ARTEFACTS` by `tests/platform/test_api_layer_boundaries.py`.
- **Disposition:** Wave 04 owns the full lifecycle —
  **characterised** at `Cost C0` item 6 (a test proving the current mode is a global
  factor, so its replacement is an intentional contract change), **replaced** at
  `Cost C4` by the two-edge band, **removed** at `Cost C5` item 11. Removing them
  earlier would change rendered figures with nothing to put in their place.
- **Owner:** Wave 04. See
  [`waves/04-programme-cost/PLAN.md`](waves/04-programme-cost/PLAN.md) §A2.

#### TD-056 — the hosted bondline is penetrated at every swept altitude

- **Severity:** MEDIUM
- **Status:** live — **an engineering decision, not code work**
- **Identified at:** Arc C4 (2026-08-28), as a consequence of closing TD-054.
- **Description:** now that the HARLEM sizing actually runs, the published
  `bondline_penetration_ratio` reads **1.629–2.194** across all 42 hosted sweep
  rows — penetration exceeds TPS thickness by 63–119% at every altitude.
  `bondline_feasible` nonetheless stays `True`, because `MISSION.yaml` declares
  `physics_check.bondline_feasibility_gate: false` for this concept, with the
  documented rationale that a permanent gate failure "would hide the
  science-window dimension".

  That rationale is intact and defensible. What changed is that the override now
  sits against a **real number** instead of a published `0`. A reader previously
  saw a ratio of 0 and an open gate, which reads as "no bondline problem".
- **Disposition:** one of — the HARLEM bondline model is wrong for a 20 cm hosted
  capsule; or the concept needs a thicker TPS / different ablator; or the gate
  override needs a stated acceptance rationale **on the board** rather than only in
  a code comment. Should be resolved **before the hosted concept is presented as
  feasible evidence**.
- **Owner:** engineering decision. Blocks no delivery tranche.

#### TD-057 — `outputs/trade_study.json` has five writers

- **Severity:** LOW
- **Status:** live (active surface)
- **Identified at:** Arc C5 (2026-08-28).
- **Description:** the trade engine creates it; the deorbit assembly step, the
  launch-vehicle trade, the propulsion trade and the trade cost step each append.
  ADR-0006 rule 2 wants exactly one writer per output.
- **Why it is harder than TD-055 was:** unlike `solution_space.parquet`, this file
  is **legitimately read mid-run** — the Monte Carlo step consumes `ranked_points`
  via `_extract_nominal_mc_inputs`. That read has to become a passed value before
  the writes can collapse into one publication, so this is a chain migration rather
  than a mechanical change.
- **Owner:** Wave 05.

#### TD-059 — `requirements_gen` reads three more same-run artefacts off disk

- **Severity:** MEDIUM
- **Status:** live (active surface)
- **Identified at:** Arc C6 (2026-08-28).
- **Description:** `process/requirements_gen.py` loads `trade_study.json`,
  `visibility.json` and `monte_carlo.parquet` at Step 8 — all produced earlier in
  the same run. ADR-0006 rule 3 forbids it: a value needed downstream is passed,
  not re-parsed.
- **Corrects an earlier claim:** `ARC-C3-EXECUTION-LOG` §6 recorded the
  `entry_corridor.json` read as one of two residuals, and it was repeated as "the
  last of its class". **There were four.** One is closed (TD-058); these three
  remain.
- **Why the severity is MEDIUM rather than LOW:** the corridor case showed the risk
  is not only staleness. That read was *also* mis-keyed and type-guarded on `dict`
  against a frozen `Mapping`, so it produced plausible **"not computed"** evidence
  rather than an error — surviving every gate and every review of the output. Eight
  requirement stubs published "source data not available" while the data existed.
  The same failure mode is available to these three.
- **Disposition:** thread each producer's value into Step 8, as the corridor's now
  is. Worth doing together — all three consumers sit in `_derive_physics_stubs`.
- **Owner:** Wave 05.

### Stage-pace acknowledgement (not a debt item)

Stage 4 landed all 14 phases (P38–P49) in a single session of
~60 commits on 2026-06-17. The test sweep (542 contract + cascade
tests across P36–P49) is robust, but pace itself is a risk factor
that doesn't appear in the technical-debt register. Mitigation:
the unstructured-use UAT pass (TD-003) is the primary catch-net
for integration issues that wouldn't surface under unit-level
testing.

---

### Closed items

13 entries carry `Status: closed` inline and are retained in place as historical
record: TD-018, TD-038, TD-039, TD-041, TD-042, TD-043, TD-044, TD-045, TD-046,
TD-047, TD-048, TD-049, TD-050. (The former "none yet" note here was stale; the
closures were recorded on the entries themselves, never mirrored into this
section.) Entries superseded by the 2026-08-18 triage are **not** listed as
closed — see [Register triage](#register-triage-2026-08-18).

---

### TD-060 — deorbit and entry are spliced through two scalars, with a heuristic targeting reserve

- **Severity:** HIGH
- **Status:** live — partially remediated. Wave 03 OED P1–P7 replaced the splice for
  the selected `hosted_reentry:controlled_land_recovery` chain and the Pioneer capsule
  at architecture-envelope fidelity; the legacy two-scalar path below remains
  authoritative for every unmigrated scenario. Closure requires F1/F2 promotion, not
  a silent extension of the two migrated F0 paths.
- **Identified at:** Arc C6 documentation-architecture review (2026-08-28).
- **Description:** there is no unified deorbit→entry trajectory. `compute_deorbit_budget`
  solves a tangential, impulsive Hohmann transfer and emits **EIP velocity and FPA
  only**; the entry-corridor path consumes those two scalars. No burn-state vector,
  epoch, inertial position or covariance crosses the interface. Consequences:

  1. an entry result cannot be attributed to a **dated** deorbit opportunity;
  2. dispersion cannot be transported from the burn into the entry;
  3. **there is no geographic propagation to a ground impact point** — `integrate_3dof`
     is a 4-EOM *longitudinal* solve `(V, γ, h, downrange)` carrying no latitude or
     longitude, with rotating-frame Coriolis terms intentionally omitted, and the
     nominal entry trajectory uses a Smith closed-form approximation. The ground-track
     arc is a separate nominal circular projection, not an integrated trajectory.

  A claim of the form "propagated to land inside this polygon" is therefore **not
  supportable** by the current trajectory stack.

- **Remediation delivered so far (Wave 03, selected scenario only):** OED P1 added the
  typed epoch/frame/state/covariance and shared-EIP contracts; P2–P3 added dated
  opportunity screening and a finite-burn post-burn state; P4 added rotating-Earth
  WGS-84 geographic 3-DoF entry with retained loads; P5 added canopy descent to
  touchdown. Consequences 1–3 above are therefore resolved *for that one scenario* at
  architecture-envelope fidelity. They remain fully live for `integrate_3dof`, the
  Smith nominal trajectory, the circular ground-track projection and every scenario
  still served by them. No landing-containment claim is published: the Australian
  recovery package is `open`, so P5 emits `recovery_geometry_open` and blocks both
  containment and its recovery-linked EIP envelope.

- **Secondary defect in the same code:** the ΔV budget applies
  `targeting = max(0.05·(altitude_dv + plane_dv), 10.0) m/s`, declared in-source as a
  *fixed heuristic*, then `margin = 0.15·(…)` on top.
  **Retirement rule — both halves required:** the heuristic stays, and stays
  **labelled an F0 planning reserve**, until F1 replaces it with a sourced
  burn-execution allocation; and when it does, that allocation must **not be
  double-counted against the existing 15% margin**. The 15% is MCR programme
  contingency; the allocation is a physical error budget. Stacking them silently
  inflates the budget and makes the ΔV claim unfalsifiable.
  **Second half now structurally enforced on the new path:** OED P3 made
  `PhysicalExecutionAllocation` and `ProgrammeContingency` separate immutable
  contracts, and the pure finite-burn kernel cannot read the contingency — proven by
  `test_p3_programme_contingency_does_not_change_physical_burn_state`. The first half
  is unchanged: the P3 execution cases are `declared_screening`, not sourced
  calibration, so the F0 heuristic remains in place and labelled for every record it
  still backs.
- **Disposition:** incorporated into the active
  [Wave 03 coupled OED plan](waves/03-coupled-oed/PLAN.md). The interface contract it
  demanded — state epoch and frame, impulsive vs finite burn, mass depletion, one
  shared EIP event definition, uncertainty/correlation transport, and which outputs
  are valid at each rung — is defined and implemented for the selected CubeSat chain.
  OED P6 now carries declared correlated draws through burn, EIP, entry and descent
  with retained lineage and an explicit output-based footprint budget. Formal closure
  or restatement is **OED P7**, which owns capsule adoption, consumer migration and
  removal of the superseded singleton modules. Detail:
  [`workstreams/recovery-targeting/DC-001-deorbit-entry-coupling.md`](workstreams/recovery-targeting/DC-001-deorbit-entry-coupling.md).
- **Owner:** recovery-targeting workstream. No longer blocks the OED sequence
  (P1–P6 and CP3 are complete). It still blocks any model-based landing-containment claim, any
  F1/F2 promotion, and any use of the legacy path for a geographic landing statement.
  The 2026-09-10 F1-R design records the minimum viable next step: a source-traceable,
  correlation-preserving deterministic control allocation and P3 → P5 verifier. The
  existing synthetic EIP-only prototype is explicitly non-closing evidence; see
  [`workstreams/recovery-targeting/F1-R-ROBUST-CONTROL-ALLOCATION-PLAN.md`](workstreams/recovery-targeting/F1-R-ROBUST-CONTROL-ALLOCATION-PLAN.md).

## 2 Deferred cross-cutting items (D-NNN)

Short register for items intentionally left outside the closed remediation
program. These are not active wave tasks.

**Triage 2026-08-18.** Reconciled against the code alongside the TECH-DEBT
register triage. `D-004` was **stale and is closed** (the paths it describes as
writing compatibility files are already retired). `D-001`, `D-003`, and `D-005`
are scoped entirely to the Dash surface (`app/`) and close with its deletion
(roadmap Arc B) — they need no independent work; `D-001`'s successor concern is
browser verification of the **React** UI, which is a new item, not this one.
`D-002` (`run_mda` disposition) is **overdue** — its decision was due ~2026-07-22
per `PHASE-8-RETIREMENT-SCHEDULE.md`. `D-006` is **resolved** as a monotonic
ceiling (Arc A3 — see its row). `D-007` was activated and transferred to the coupled
OED plan on 2026-08-29; its flight/provider evidence promotion remains externally
data-gated.

**Arc B3 (2026-08-25) closed four more.** `D-001`, `D-003` and `D-005` are moot —
the Dash code they describe is deleted. `D-002` is retired: the `run_mda` stub is
gone, though the module is kept as the segment walkers' parity oracle.

Net: of 7 entries, **all 7 are closed or resolved**. `D-007` is resolved as a
deferred scheduling item because the roadmap now owns its active sequence; this does
not promote the implemented F0 evidence.

| ID | Item | Class | Current status | Reopen trigger | Smallest validation |
|---|---|---|---|---|---|
| `D-001` | Browser-capable Dash verification | Runtime stabilization | **CLOSED 2026-08-25 (Arc B3) — moot.** The Dash surface it refers to is deleted. Browser verification of the **React** UI is a separate concern and a new item, not this one; the `ui` CI job currently covers `tsc -b` + vitest, not a browser. | n/a | n/a |
| `D-002` | Legacy MDA compatibility API disposition | Migration | **CLOSED 2026-08-25 (Arc B3) — retired.** The decision was overdue since ~2026-07-22. `run_mda()` had already been reduced to a stub that raised; Arc B3 deleted it and its test. The **module is kept** because it is not dead: `_solve_orbital_loop`, `_solve_entry_loop` and `_resolve_entry_method` are the frozen parity oracle that `missions/segments/*` are verified against, and its docstring now says so instead of advertising a public entry point that no longer exists. | Loop bodies change — that is a behaviour change to the parity claim, not a refactor. | `tests/test_segment_{on_orbit,entry}.py`, `tests/test_trajectory.py` |
| `D-003` | Remaining direct Dash reads of `MISSION.yaml` and `data/catalogue/` | Architectural restructuring | **CLOSED 2026-08-25 (Arc B3) — moot.** The Dash readers are deleted. | n/a | n/a |
| `D-004` | Compatibility export disposition | Migration | **CLOSED 2026-08-18 — the register entry was stale.** The compatibility paths are already retired, not writing: `make export` prints "compatibility path is retired" and `exit 1`; `process/export.py` raises `CompatibilityExportRetired`; the only live assembler is `assemble_export_v4`, and `outputs/whiteboard_export.json` is the canonical v4 export from `make run`. Matches `AGENTS.md` and `docs/ARCHITECTURE.md`. | None — reopening would mean reintroducing a retired path, which `AGENTS.md` forbids. | n/a (verified by inspection: `Makefile:58-61`, `process/export.py:27`, zero non-test callers of `assemble_export`). |
| `D-005` | Sidebar mission bootstrap helper with keyed `mission_block` | Residual cleanup | **CLOSED 2026-08-25 (Arc B3) — moot.** `app/layout.py` is deleted. | n/a | n/a |
| `D-006` | Advisory tooling and warning baseline | Documentation/control cleanup | **RESOLVED 2026-08-18 (Arc A3; closing series `954786c`, `d3b6b4a`, `f8fbb2e`).** Promoted to blocking as a *monotonic ceiling* rather than burned down: `make lint-ceilings` (in `check`, `check-full`, and CI) pins ruff at `process/platform` 115 / `schema` 17 / `analyses` 135 and mypy `--strict` at **285** on the active surface (measured in a clean environment; `mypy` is pinned in `pyproject.toml` because the count moves between patch releases). Counts may fall, never rise; for ruff a stale ceiling after an improvement also fails. The final follow-up (`f8fbb2e`) makes mypy execution fail closed: no valid completion summary is never counted as zero. `make lint-ruff` / `make typecheck` remain uncapped sweeps for information. `app/**` + `tests/**` ungated (retire in B3). Pytest warnings (1,142) remain untriaged. | A ceiling needs *raising* — which the gate forbids; escalate instead. | `make lint-ceilings`; `tests/test_lint_ceilings.py` |
| `D-007` | Controlled-recovery targeting fidelity progression | Engineering-fidelity roadmap | **RESOLVED 2026-08-29 — activated and transferred.** F0 geometric containment screening remains the implemented warning-state rung; its 18.3% sample-containment result is not a qualified landing probability. The bounded architecture-envelope sequence is now active as Wave 03. | n/a for scheduling; provider state/covariance, approved recovery geometry and qualification evidence remain promotion gates in the recovery workstream. | Follow [`waves/03-coupled-oed/PLAN.md`](waves/03-coupled-oed/PLAN.md); OED P1 incorporates `DC-001`, and the F1–F4 claim boundaries remain in [`FIDELITY-LADDER.md`](workstreams/recovery-targeting/FIDELITY-LADDER.md). |
