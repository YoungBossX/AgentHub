#!/usr/bin/env bash
# Offline by default. An explicitly authorized new batch requires both calibration files.
set -euo pipefail
cd "$(dirname "$0")/.."
unset AGENTHUB_EVAL_CI AGENTHUB_ADAPTIVE_TRIAL AGENTHUB_COMPARE AGENTHUB_OPERATIONS_CONFIG PYTEST_ADDOPTS
unset AGENTHUB_HISTORY_BATCH AGENTHUB_HISTORY_AUTH AGENTHUB_HISTORY_CONTROLS AGENTHUB_HISTORY_QUALIFIED
export AGENTHUB_LLM_PLANNER_ENABLED=false AGENTHUB_LLM_PLANNER_PROVIDER=disabled

resolve_input() {
  local path
  path="$(cd "$(dirname "$1")" && pwd -P)/$(basename "$1")"
  if command -v cygpath >/dev/null 2>&1; then path="$(cygpath -m "$path")"; fi
  printf '%s' "$path"
}

preflight() (
  source scripts/python-env.sh
  cd apps/api
  "$AGENTHUB_PYTHON_BIN" -c 'import sys
from pathlib import Path
from benchmarks.verify_history import preflight
preflight(Path(sys.argv[1]), Path(sys.argv[2]))' "$1" "$2"
)

case "${1:-audit}" in
  preflight)
    (( $# == 3 )) || exit 2
    preflight "$(resolve_input "$2")" "$(resolve_input "$3")"
    exit 0 ;;
  audit|report)
    (( $# <= 4 )) || exit 2
    source scripts/python-env.sh
    args=()
    for path in "${@:2}"; do args+=("$(resolve_input "$path")"); done
    if [[ "${1:-audit}" == report ]]; then args+=("--markdown"); fi
    cd apps/api
    exec "$AGENTHUB_PYTHON_BIN" -m benchmarks.verify_history "${args[@]}" ;;
  replay)
    (( $# == 4 )) || exit 2
    AGENTHUB_HISTORY_BATCH="$(cd "$2" && pwd -P)"
    if command -v cygpath >/dev/null 2>&1; then AGENTHUB_HISTORY_BATCH="$(cygpath -m "$AGENTHUB_HISTORY_BATCH")"; fi
    AGENTHUB_HISTORY_CONTROLS="$(resolve_input "$3")"
    AGENTHUB_HISTORY_QUALIFIED="$(resolve_input "$4")"
    export AGENTHUB_HISTORY_BATCH AGENTHUB_HISTORY_CONTROLS AGENTHUB_HISTORY_QUALIFIED
    target=tests/history_replay.py::test_replay ;;
  controls)
    (( $# == 1 )) || exit 2
    target=tests/history_controls.py::test_controls ;;
  smoke|native)
    if [[ "$1" == native ]]; then
      if [[ -n "${CI:-}" || $# != 4 || "${4:-}" != --approved-4-plus-8-per-cli ]]; then
        echo "Explicit per-provider authorization required outside CI." >&2
        exit 2
      fi
      [[ -f "$3" && -f "${CODEX_CLI_PATH:-}" && -f "${CLAUDE_CODE_CLI_PATH:-}" ]] || exit 2
      AGENTHUB_HISTORY_QUALIFIED="$(resolve_input "$3")"
      export AGENTHUB_HISTORY_QUALIFIED AGENTHUB_HISTORY_AUTH=4+8-per-cli
    else
      (( $# == 2 )) || exit 2
    fi
    [[ -f "$2" ]] || exit 2
    AGENTHUB_HISTORY_CONTROLS="$(resolve_input "$2")"
    export AGENTHUB_HISTORY_CONTROLS
    if [[ "$1" == native ]]; then
      preflight "$AGENTHUB_HISTORY_CONTROLS" "$AGENTHUB_HISTORY_QUALIFIED"
    fi
    target="tests/history_trial.py::test_$1" ;;
  *) echo 'Usage: bash scripts/history-eval.sh controls | smoke controls.json | preflight controls.json qualified.json | audit|report [path [controls.json [qualified.json]]] | replay batch-dir controls.json qualified.json | native controls.json qualified.json --approved-4-plus-8-per-cli' >&2; exit 2 ;;
esac
# Reuse this Bash process so Git Bash keeps PATH and TEMP identical across phases.
source scripts/test-api.sh "$target" -q -s --tb=short
