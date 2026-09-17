#!/usr/bin/env bash
# Run the local FastAPI and React development services as one foreground command.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="$ROOT_DIR/.venv/bin/python"
API_URL="http://127.0.0.1:8060/openapi.json"
API_LOG=""
API_PID=""
STARTED_API=false
RECOVERY_TARGETING_EVIDENCE_ARGS=()

cd "$ROOT_DIR"

if [[ ! -x "$PYTHON" ]]; then
  echo "Missing .venv. Run 'make setup' before starting local development." >&2
  exit 1
fi
if ! command -v npm >/dev/null 2>&1 || [[ ! -d ui/node_modules ]]; then
  echo "Missing React dependencies. Run 'make setup' before starting local development." >&2
  exit 1
fi

if [[ -n "${RECOVERY_TARGETING_EVIDENCE_PATH:-}" ]]; then
  RECOVERY_TARGETING_EVIDENCE_ARGS=(
    --recovery-targeting-evidence
    "$RECOVERY_TARGETING_EVIDENCE_PATH"
  )
fi

api_is_healthy() {
  "$PYTHON" -c "from urllib.request import urlopen; urlopen('$API_URL', timeout=1).read()" \
    >/dev/null 2>&1
}

cleanup() {
  if [[ "$STARTED_API" == true && -n "$API_PID" ]] && kill -0 "$API_PID" 2>/dev/null; then
    echo "Stopping local platform API (pid $API_PID)."
    kill "$API_PID" 2>/dev/null || true
    wait "$API_PID" 2>/dev/null || true
  fi
  if [[ -n "$API_LOG" && -f "$API_LOG" ]]; then
    rm -f "$API_LOG"
  fi
}
trap cleanup EXIT INT TERM

echo "Building a fresh platform result store."
make run-platform

if api_is_healthy; then
  echo "Using existing platform API at http://127.0.0.1:8060."
else
  API_LOG="$(mktemp "${TMPDIR:-/tmp}/lumai-platform-api.XXXXXX.log")"
  echo "Starting platform API at http://127.0.0.1:8060."
  "$PYTHON" process/platform_api.py \
    --store outputs/platform_result_store.json \
    --host 127.0.0.1 \
    --port 8060 \
    "${RECOVERY_TARGETING_EVIDENCE_ARGS[@]}" >"$API_LOG" 2>&1 &
  API_PID=$!
  STARTED_API=true

  for _attempt in $(seq 1 30); do
    if api_is_healthy; then
      break
    fi
    if ! kill -0 "$API_PID" 2>/dev/null; then
      echo "Platform API exited during startup:" >&2
      cat "$API_LOG" >&2
      exit 1
    fi
    sleep 1
  done

  if ! api_is_healthy; then
    echo "Platform API did not become healthy within 30 seconds:" >&2
    cat "$API_LOG" >&2
    exit 1
  fi
fi

echo "Starting React UI at http://127.0.0.1:5173. Press Ctrl-C to stop."
npm --prefix ui run dev -- --host 127.0.0.1 --port 5173
