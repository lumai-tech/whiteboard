#!/usr/bin/env bash
# Bootstrap a fresh checkout into a reproducible local development environment.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKIP_UI=false

for argument in "$@"; do
  case "$argument" in
    --skip-ui)
      SKIP_UI=true
      ;;
    --help|-h)
      cat <<'EOF'
Usage: scripts/setup.sh [--skip-ui]

Creates .venv, installs the Python development dependencies, installs the React
workspace dependencies, and validates the Python environment. Set PYTHON_BIN to
select a Python interpreter explicitly.
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $argument" >&2
      exit 2
      ;;
  esac
done

cd "$ROOT_DIR"

# The conformance series, not a floor. `constraints/scenario-baseline.txt` pins
# the fixture-authoring environment to 3.12.13 and every CI job pins 3.12.10, so
# 3.13 is not a newer supported option — it is an interpreter on which the
# mandatory `verify-scenario-baseline` gate cannot run at all. Keep this equal to
# `requires-python` in pyproject.toml.
python_is_supported() {
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)' \
    >/dev/null 2>&1
}

find_python() {
  local candidate
  if [[ -n "${PYTHON_BIN:-}" ]]; then
    if command -v "$PYTHON_BIN" >/dev/null 2>&1 && python_is_supported "$PYTHON_BIN"; then
      printf '%s\n' "$PYTHON_BIN"
      return 0
    fi
    echo "PYTHON_BIN must name a Python 3.12 interpreter; received '$PYTHON_BIN'" >&2
    echo "($("$PYTHON_BIN" --version 2>&1))." >&2
    return 1
  fi

  # 3.12 only. TD-051 was originally caused by preferring python3.13 here, which
  # put developer venvs outside the series the frozen baselines were captured in
  # (`constraints/scenario-baseline.txt`); there the `fpa_decel_deg` root-find
  # lands ~0.28% away and reads as an evidence regression. Ordering alone proved
  # insufficient — a 3.13 venv provisioned before that fix was still reused
  # indefinitely — so the predicate is now exact rather than a floor. `python3`
  # stays in the list only because it may itself be 3.12.
  for candidate in python3.12 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && python_is_supported "$candidate"; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done

  echo "Python 3.12 is required and was not found. Every CI job pins 3.12.10 and the" >&2
  echo "scenario baselines were captured on 3.12.13; a newer series cannot verify them." >&2
  echo "Install it (e.g. 'brew install python@3.12' or 'pyenv install 3.12.13'), then" >&2
  echo "rerun 'make setup'." >&2
  return 1
}

# Reuse is validated against the same predicate as creation. It previously only
# required 3.11+, so a venv created before the TD-051 fix was reused forever and
# `make setup` reported "Reusing existing .venv (Python 3.13.12)" as success.
# The fix had been applied to the creation branch alone, which is why it never
# reached an already-provisioned machine.
if [[ -x .venv/bin/python ]]; then
  if ! python_is_supported .venv/bin/python; then
    echo "Existing .venv uses $(.venv/bin/python --version 2>&1), which is outside the" >&2
    echo "Python 3.12 conformance series required by constraints/scenario-baseline.txt." >&2
    echo "The scenario-baseline gate cannot run on it. Rebuild deliberately:" >&2
    echo "  rm -rf .venv && PYTHON_BIN=python3.12 make setup" >&2
    exit 1
  fi
  VENV_PYTHON=.venv/bin/python
  echo "Reusing existing .venv ($($VENV_PYTHON --version))."
else
  PYTHON_COMMAND="$(find_python)"
  echo "Creating .venv with $($PYTHON_COMMAND --version)."
  "$PYTHON_COMMAND" -m venv .venv
  VENV_PYTHON=.venv/bin/python
fi

echo "Installing Python development dependencies."
"$VENV_PYTHON" -m pip install --upgrade pip
# Keep local scenario-baseline runs in the same numerical environment as CI.
# The constraint file deliberately pins only the adaptive-solver stack; project
# dependencies remain declared in pyproject.toml.
"$VENV_PYTHON" -m pip install -c constraints/scenario-baseline.txt -e ".[dev]"

if [[ "$SKIP_UI" == false ]]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "npm is required for the React UI. Install a current Node.js LTS release, or rerun with --skip-ui for API-only use." >&2
    exit 1
  fi
  echo "Installing locked React workspace dependencies."
  npm --prefix ui ci
fi

echo "Validating the Python environment."
make check-env

cat <<'EOF'

Setup complete.

Start the complete local platform with:
  make dev

Run only the headless platform analysis with:
  make run-platform
EOF
