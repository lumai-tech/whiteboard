.PHONY: setup dev run run-fast run-platform run-platform-api run-platform-api-fresh refresh-recovery-targeting-evidence profile-scenario-switch ui-install run-ui-dev run-ui-test verify-platform-export-parity verify-platform-export-parity-strict verify-platform-convergence verify-scenario-baseline verify-hosted-route-matrix scenario-baseline-collection test test-fast test-full test-phase-lock check check-full typecheck lint lint-ruff lint-imports check-env clean report-mcr report-codr report-srr reset-repro verify-repro verify-cold-warm export render-ec-table

PYTHON := .venv/bin/python
WORKERS ?= $(shell python3 -c "import os; print(max(1, (os.cpu_count() or 2) - 1))" 2>/dev/null || echo 4)
RECOVERY_TARGETING_EVIDENCE_PATH ?=
APP_DEBUG ?= 0
REPRO_WORKERS ?= 1
PROFILE_SCENARIOS ?= Free_Flyer_Bus,Hosted_IOD,Free_Flyer_Bus
PYTEST_XDIST_ARGS := $(shell $(PYTHON) -c "import importlib.util; print('-n auto' if importlib.util.find_spec('xdist') else '')" 2>/dev/null)

export PYTHONPATH := $(shell pwd)

setup:
	./scripts/setup.sh

dev:
	./scripts/dev.sh

run:
	$(PYTHON) process/run.py --workers $(WORKERS)

run-fast:
	MC_SHOTS=10 $(PYTHON) process/run.py --workers $(WORKERS)

run-platform:
	$(PYTHON) process/platform_run.py --mission MISSION.yaml --stack data/analysis_stacks/default.yaml --out outputs/platform_result_store.json

run-platform-api:
	$(PYTHON) process/platform_api.py --store outputs/platform_result_store.json --host 127.0.0.1 --port 8060 $(if $(RECOVERY_TARGETING_EVIDENCE_PATH),--recovery-targeting-evidence $(RECOVERY_TARGETING_EVIDENCE_PATH))

run-platform-api-fresh:
	$(MAKE) run WORKERS=$(WORKERS)
	$(PYTHON) process/platform_run.py --mission MISSION.yaml --stack data/analysis_stacks/default.yaml --out outputs/platform_result_store.json --selection-from-export outputs/whiteboard_export.json
	$(PYTHON) process/platform_api.py --store outputs/platform_result_store.json --host 127.0.0.1 --port 8060 $(if $(RECOVERY_TARGETING_EVIDENCE_PATH),--recovery-targeting-evidence $(RECOVERY_TARGETING_EVIDENCE_PATH))

# Maintainer-only regeneration of the reviewed, bundled recovery-targeting evidence.
# Normal platform/API startup loads the committed evidence and never performs this run.
refresh-recovery-targeting-evidence:
	$(PYTHON) process/targeting_campaign.py --campaign-version synthetic-site-vehicle-v1 --scenario data/scenarios/hosted_reentry.controlled_recovery_koonibba_targeting_synthetic.yaml --scenario data/scenarios/hosted_reentry.controlled_recovery_azores_targeting_synthetic.yaml --raan-deg 0 --raan-deg 30 --raan-deg 60 --raan-deg 90 --raan-deg 120 --raan-deg 150 --raan-deg 180 --raan-deg 210 --raan-deg 240 --raan-deg 270 --raan-deg 300 --raan-deg 330 --coarse-delta-v-pointing-only --out data/evidence/recovery-targeting/site-vehicle-screening-v1.json

profile-scenario-switch:
	$(PYTHON) process/platform_profile.py --mission MISSION.yaml --stack data/analysis_stacks/default.yaml --concept-sequence "$(PROFILE_SCENARIOS)" --out outputs/platform_scenario_profile.json

ui-install:
	npm --prefix ui ci

run-ui-dev:
	npm --prefix ui run dev -- --host 127.0.0.1 --port 5173

run-ui-test:
	npm --prefix ui run test:run

verify-platform-export-parity:
	$(PYTHON) -m process.platform.parity --canonical outputs/whiteboard_export.json --adapter outputs/whiteboard_export.platform_adapter.json

verify-platform-export-parity-strict:
	$(PYTHON) -m process.platform.parity --canonical outputs/whiteboard_export.json --adapter outputs/whiteboard_export.platform_adapter.json --strict-semantic

verify-platform-convergence:
	$(MAKE) run
	$(PYTHON) process/platform_run.py --mission MISSION.yaml --stack data/analysis_stacks/default.yaml --out outputs/platform_result_store.json --selection-from-export outputs/whiteboard_export.json
	$(MAKE) verify-platform-export-parity-strict

export:
	@echo "make export compatibility path is retired."
	@echo "Use canonical pipeline export via 'make run' (outputs/whiteboard_export.json)."
	@exit 1

test:
	$(PYTHON) -m pytest $(PYTEST_XDIST_ARGS) tests/ -v --cov=analyses --cov-report=term-missing

# Fast local gate: excludes heavy suites (slow/snapshot/ui_dom/perf)
# plus flaky_e2e + benchmark. Use during iterative remediation to keep
# feedback cycles short.
test-fast:
	$(PYTHON) -m pytest $(PYTEST_XDIST_ARGS) tests/ -m "not flaky_e2e and not benchmark and not delivery_gate and not slow and not snapshot and not ui_dom and not perf" -q

# ── Test tiers ────────────────────────────────────────────────────────────
#
# `test-fast` is ~12.5 min wall on 8 logical cores WITH `-n auto` already
# enabled — parallelism was never the missing lever, tiering was.
#
# Arc B3 note: `test-active` is gone. It excluded the auto-marked `dash_legacy`
# modules, and with `app/` deleted there are none, so it had converged with
# `test-fast`. CI's pull-request job now runs `test-fast` directly.
#
# Measured caveat, recorded so nobody re-derives it: excluding the ~150
# Dash-coupled modules only ever cut 12:28 -> 9:41. The tier's cost is dominated
# by the ACTIVE kernel (physics numerics), so deleting `app/` did not by itself
# make the gate quick. The remaining lever is a session-scoped fixture in
# tests/platform/test_runner_export.py, which runs PlatformRunner 33 times across
# 26 tests with no fixtures.
test-platform:
	$(PYTHON) -m pytest $(PYTEST_XDIST_ARGS) tests/platform -q

# Baseline parity sweep: all default suites except quarantined flaky_e2e,
# benchmark, historical phase_lock, and explicitly one-shot delivery gates.
test-full:
	$(PYTHON) -m pytest $(PYTEST_XDIST_ARGS) tests/ -m "not flaky_e2e and not benchmark and not delivery_gate and not phase_lock" -q

# Historical phase/bundle lock tier (excluded from default sweeps).
test-phase-lock:
	$(PYTHON) -m pytest $(PYTEST_XDIST_ARGS) tests/ -m "phase_lock" -q

# Mandatory behaviour-preservation rail for P1–P3 scenario work.  This keeps
# the expensive consumed-artifact baselines out of the iteration gate while
# making their phase-delivery command explicit and complete.
verify-scenario-baseline:
	$(MAKE) scenario-baseline-collection
	SCENARIO_BASELINE=1 $(PYTHON) -m pytest tests/platform/test_baseline_environment_gate.py tests/platform/test_scenario_result_baseline.py tests/platform/test_scenario_api_projection_baseline.py tests/platform/test_batch_export_isolation.py::test_batch_export_matches_p0_baseline tests/platform/test_graph_projection.py -m "slow or snapshot or graph_snapshot" -q

# Phase/delivery-only generated matrix. It is deliberately absent from every
# routine tier and runs serially so five numerical scenario runs do not contend.
verify-hosted-route-matrix:
	$(PYTHON) -m pytest tests/platform/test_hosted_cross_route_delivery_matrix.py -m delivery_gate -q

scenario-baseline-collection:
	$(PYTHON) -m pytest tests/ -m "not flaky_e2e and not benchmark and not delivery_gate and not slow and not snapshot and not ui_dom and not perf" --collect-only -q

# Iteration check: import contracts + lint ceilings + fast test tier.
#
# Arc A3 (2026-08-18) resolved D-006: `lint-ruff` and `typecheck` remain
# uncapped sweeps for information, but their ACTIVE-SURFACE counts are now
# blocking via `lint-ceilings` — a monotonic high-water mark that can fall
# and never rise. The old comment here claimed "~900 ruff / ~17 mypy"
# pre-existing errors; the real figures on 2026-08-18 were 1,244 and 63,
# i.e. the advisory baseline had been quietly diverging for weeks. That is
# the failure mode the ceiling replaces.
check: lint-imports lint-ceilings test-fast
	@echo "=== check passed: import-linter + lint ceilings + fast test tier all green ==="
	@echo "=== use 'make check-full' for baseline parity sweep ==="
	@echo "=== quicker inner loop: 'make test-platform' ==="

# Baseline check: import contracts + full default suite.
check-full: lint-imports lint-ceilings test-full
	@echo "=== check-full passed: import-linter + lint ceilings + full default suite all green ==="

# Prove outputs/ is not an input: run cold, then warm, and compare (Arc C3).
# verify-repro cannot catch this — it cleans before BOTH runs, so both are cold.
# Two full pipeline runs; not part of `check`.
verify-cold-warm:
	$(PYTHON) scripts/verify_cold_warm.py $(WORKERS)

# Blocking, monotonic ceilings on the active surface. See the script header.
lint-ceilings:
	$(PYTHON) scripts/lint_ceilings.py

# Uncapped strict sweep over the active surface, for information.
typecheck:
	$(PYTHON) -m mypy --strict analyses/ process/monte_carlo.py process/steps process/platform schema

lint: lint-ruff lint-imports

lint-ruff:
	$(PYTHON) -m ruff check .

# Phase 27 / v6.0 import-linter contracts (CONTEXT D-28)
# Enforces v6 layering: SysML isolation, schema independence, view-resolver discipline.
.PHONY: lint-imports
lint-imports:
	.venv/bin/lint-imports --no-cache

# P40B (locked at activation 2026-06-15, D3=c discipline):
# regenerate CAA/ec_evidence_table.md from
# data/catalogue/regulatory/ec_evidence_summary.yaml via the
# deterministic render script. Run this any time the YAML changes;
# the Markdown is over-written in place (do NOT hand-edit it).
render-ec-table:
	$(PYTHON) tools/render_ec_table.py

check-env:
	$(PYTHON) -c "import fastapi, uvicorn, pydantic, yaml, numpy, scipy, nrlmsise00, pandas, pyarrow, kaleido, plotly, tabulate, pytest; print('Environment OK')"

clean:
	rm -rf outputs/*.json outputs/*.parquet outputs/*.pdf

report-mcr:
	@git diff --quiet && git diff --cached --quiet || \
	  (echo "Working tree dirty — commit before rendering gate pack." && exit 1)
	QUARTO_PYTHON=.venv/bin/python quarto render reports/mcr_pack.qmd

report-codr:
	QUARTO_PYTHON=.venv/bin/python quarto render reports/codr_pack.qmd --to html

report-srr:
	QUARTO_PYTHON=.venv/bin/python quarto render reports/srr_pack.qmd --to html

reset-repro:
	$(PYTHON) -c "import hashlib, glob, json; h={f: hashlib.sha256(open(f,'rb').read()).hexdigest() for f in sorted(glob.glob('outputs/*.parquet') + [x for x in glob.glob('outputs/*.json') if 'run_manifest' not in x and 'repro_baseline' not in x and 'whiteboard_export' not in x and 'jacobian_cache' not in x and 'driver_closure_table' not in x and 'platform_result_store' not in x and 'platform_export' not in x and 'platform_adapter' not in x])}; open('outputs/repro_baseline.json','w').write(json.dumps(h, indent=2)); print('Golden master captured to outputs/repro_baseline.json')"
	@echo "Baseline reset. Run 'make verify-repro' to confirm reproducibility."

verify-repro:
	@echo "=== Reproducibility check: pre-clean ==="
	$(MAKE) clean
	@echo "=== Reproducibility check: Run 1 ==="
	$(MAKE) run WORKERS=$(REPRO_WORKERS)
	$(PYTHON) -c "import hashlib, glob, json; h={f: hashlib.sha256(open(f,'rb').read()).hexdigest() for f in sorted(glob.glob('outputs/*.parquet') + [x for x in glob.glob('outputs/*.json') if 'run_manifest' not in x and 'repro_baseline' not in x and 'whiteboard_export' not in x and 'jacobian_cache' not in x and 'driver_closure_table' not in x and 'platform_result_store' not in x and 'platform_export' not in x and 'platform_adapter' not in x])}; open('/tmp/repro_run1.json','w').write(json.dumps(h, indent=2)); print('Run 1 hashes written to /tmp/repro_run1.json')"
	@echo "=== Reproducibility check: Run 2 ==="
	$(MAKE) clean
	$(MAKE) run WORKERS=$(REPRO_WORKERS)
	$(PYTHON) -c "import hashlib, glob, json; h={f: hashlib.sha256(open(f,'rb').read()).hexdigest() for f in sorted(glob.glob('outputs/*.parquet') + [x for x in glob.glob('outputs/*.json') if 'run_manifest' not in x and 'repro_baseline' not in x and 'whiteboard_export' not in x and 'jacobian_cache' not in x and 'driver_closure_table' not in x and 'platform_result_store' not in x and 'platform_export' not in x and 'platform_adapter' not in x])}; open('/tmp/repro_run2.json','w').write(json.dumps(h, indent=2)); print('Run 2 hashes written to /tmp/repro_run2.json')"
	$(PYTHON) -c "import json, sys; r1=json.load(open('/tmp/repro_run1.json')); r2=json.load(open('/tmp/repro_run2.json')); diffs=[f for f in set(list(r1)+list(r2)) if r1.get(f)!=r2.get(f)]; print('REPRODUCIBILITY OK: all outputs byte-identical') if not diffs else (print('REPRODUCIBILITY FAILED: differing files:', diffs), sys.exit(1))"
