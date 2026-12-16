#!/usr/bin/env bash
# Offline by default. An explicitly authorized new batch requires both calibration files.
set -euo pipefail
cd "$(dirname "$0")/.."
unset AGENTHUB_EVAL_CI AGENTHUB_ADAPTIVE_TRIAL AGENTHUB_COMPARE AGENTHUB_OPERATIONS_CONFIG PYTEST_ADDOPTS
unset AGENTHUB_REPO_AUTH AGENTHUB_REPO_CONTROLS AGENTHUB_REPO_QUALIFIED
export AGENTHUB_LLM_PLANNER_ENABLED=false AGENTHUB_LLM_PLANNER_PROVIDER=disabled

resolve_input() {
  local path
  path="$(cd "$(dirname "$1")" && pwd -P)/$(basename "$1")"
  if command -v cygpath >/dev/null 2>&1; then path="$(cygpath -m "$path")"; fi
  printf '%s' "$path"
}

case "${1:-audit}" in
  audit|report)
    (( $# <= 2 )) || exit 2
    source scripts/python-env.sh
    args=()
    if (( $# == 2 )); then args+=("$(resolve_input "$2")"); fi
    if [[ "${1:-audit}" == report ]]; then args+=("--markdown"); fi
    cd apps/api
    exec "$AGENTHUB_PYTHON_BIN" -m benchmarks.verify_repo "${args[@]}" ;;
  controls)
    (( $# == 1 )) || exit 2
    target=tests/repo_controls.py::test_controls ;;
  smoke|native)
    if [[ "$1" == native ]]; then
      if [[ -n "${CI:-}" || $# != 4 || "${4:-}" != --approved-6-plus-6-per-cli ]]; then
        echo "Explicit per-provider authorization required outside CI." >&2
        exit 2
      fi
      [[ -f "$3" && -f "${CODEX_CLI_PATH:-}" && -f "${CLAUDE_CODE_CLI_PATH:-}" ]] || exit 2
      AGENTHUB_REPO_QUALIFIED="$(resolve_input "$3")"
      export AGENTHUB_REPO_QUALIFIED AGENTHUB_REPO_AUTH=6+6-per-cli
    else
      (( $# == 2 )) || exit 2
    fi
    [[ -f "$2" ]] || exit 2
    AGENTHUB_REPO_CONTROLS="$(resolve_input "$2")"
    export AGENTHUB_REPO_CONTROLS
    if [[ "$1" == native ]]; then
      source scripts/python-env.sh
      (cd apps/api && "$AGENTHUB_PYTHON_BIN" -c 'from benchmarks.verify_repo import check_qualification, read, Path
import os
check_qualification(*(read(Path(os.environ["AGENTHUB_REPO_" + key])) for key in ("CONTROLS","QUALIFIED")))')
    fi
    target="tests/repo_trial.py::test_$1" ;;
  *) echo 'Usage: bash scripts/repo-eval.sh controls | smoke controls.json | audit|report [path] | native controls.json qualified.json --approved-6-plus-6-per-cli' >&2; exit 2 ;;
esac
exec bash scripts/test-api.sh "$target" -q -s --tb=short
