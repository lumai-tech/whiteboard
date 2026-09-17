# data/catalogue/regulatory/M1/

M1 (Hosted IOD) Regulatory Posture catalogue. Populated in **Phase 30 ✅ 2026-06-06**.
Extended in **Phase 30 Safety Case refactor ✅ 2026-06-07** (Wave R1) with
`spectrum.yaml` (see "Safety Case refactor" section below).

Source: **CAA PRE-APPLICATION MEETING PACK.md — Draft 0.2**. All verbatim blocks
(Q1–Q5, outcomes A/B/C/D, the top-of-page callout, and OSA §5.7) carry a
`source_sha` field that is the SHA-256 hex prefix (12 chars) of the
verbatim text. The loader (Plan 30-03) recomputes the hash at load time
and fails-load on mismatch — CRIT-7 transcription-drift mitigation
(CONTEXT D-06).

## Files

- `operator_posture.yaml` — `OperatorPosture` singleton (CAA §2.6 + §3.1, paraphrased per D-03) **[audit trail]**
- `licensing_questions.yaml` — `list[LicensingQuestion]` (CAA §3.1 Q1–Q5, verbatim + SHA) **[audit trail]**
- `osa_applicability.yaml` — `OsaApplicability` (CAA §5.7, verbatim + SHA) + cross-ref to Q5 **[audit trail]**
- `outcomes.yaml` — `list[OutcomeOption]` (CAA §3.1 outcomes A/B/C/D, verbatim + SHA) plus `outcomes_top_callout` Verbatim **[audit trail]**
- `open_items.yaml` — `list[OpenItem]` (CAA §5.1 / §5.3 / §5.5 / §5.6 / §5.7 / §5.10, structured) **[audit trail]**
- `spectrum.yaml` — `SpectrumPosture` (M1 RF/spectrum analysis; OfCom SRG2229 question set) **[Safety Case Tab 3 data source]**

## Safety Case refactor

The 5-tab "Regulatory Posture" view layer was refactored on 2026-06-07 into
a physics-driven 3-tab **Safety Case** section per
[`CAA/regulator_implementation_plan.md`](../../../../CAA/regulator_implementation_plan.md):

- Tab 1 — Re-Entry & Ground Safety (Ec, fragments, trajectory, footprint)
- Tab 2 — Orbital Sustainability (IADC 25-year, deorbit ΔV, debris)
- Tab 3 — Spectrum & Frequency (RF allocation, ground station, interference)

The five original verbatim YAML files (`operator_posture.yaml`,
`licensing_questions.yaml`, `osa_applicability.yaml`, `outcomes.yaml`,
`open_items.yaml`) are **retained in the catalogue as an audit trail**: the
verbatim transcriptions, SHA hashes, lumai_position records, and OSA / open
items analysis remain available for regulatory submission and traceability.
They are simply no longer loaded by the view layer; the Safety Case views
load `spectrum.yaml` and selected fields from `operator_posture.yaml` (for
the Tab 1 mission posture banner) instead.

`spectrum.yaml` is the only new data file introduced by the refactor;
its schema (`SpectrumEntry`, `SpectrumPosture`) lives alongside the
existing 7 models in `schema/regulatory_posture_schema.py`.

## Cross-track links

`open_items.yaml` carries `system_links: list[str]` referencing System Design
Decision IDs (`DJ-XX`) from `data/catalogue/system/M1/decisions.yaml` when
a semantically matching decision exists in the live catalogue. Unresolved
candidates use the `TODO_xref:<slug>` prefix per the Phase 21c convention;
the loader (Plan 30-03) tracks these against a baseline file so the count
cannot regress across phases.

Resolved DJ-XX references in this catalogue:

| open_item | system_links            | resolves to                                      |
| --------- | ----------------------- | ------------------------------------------------ |
| OI-M1-01  | DJ-01, DJ-02            | Hosted-Payload Mission Form / Host De-orbit Auth |
| OI-M1-02  | DJ-03                   | SU Treated as Passive Through EDL                |

All other `system_links:` entries use `TODO_xref:` prefixes pending
publication of those System Design / Mission Design IDs in future phases.

## Authoring discipline

DO NOT paraphrase any text in a `verbatim:` block. If the CAA pack is
updated:

1. Edit the corresponding string constant in
   `tests/schema/_compute_m1_source_shas.py`.
2. Re-run `python tests/schema/_compute_m1_source_shas.py` to print the
   new SHA values.
3. Update the YAML `verbatim.text` AND `verbatim.source_sha` atomically.

The loader fails-load on mismatch; partial edits will crash the app on the
next reload.

## Pack version

CAA pack pinned at **Draft 0.2** for Phase 30. Later drafts may renumber
questions or amend the outcomes table — see the migration note in CONTEXT
§risks #2.

## M2 / M3 stub status

Per CONTEXT D-01, `data/catalogue/regulatory/M2/` and
`data/catalogue/regulatory/M3/` remain README-only stubs until Phases 33
and 36 respectively (this catalogue's schema and patterns are reused
unchanged for M2 and M3).
