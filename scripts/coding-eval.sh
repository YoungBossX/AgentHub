#!/usr/bin/env bash
# Operator-only coding-v1. No networked execution by default or in CI.
set -euo pipefail
cd "$(dirname "$0")/.."
unset AGENTHUB_EVAL_CI AGENTHUB_ADAPTIVE_TRIAL AGENTHUB_COMPARE AGENTHUB_OPERATIONS_CONFIG PYTEST_ADDOPTS
unset AGENTHUB_CODING_AUTH AGENTHUB_CODING_QUALIFIED
export AGENTHUB_LLM_PLANNER_ENABLED=false AGENTHUB_LLM_PLANNER_PROVIDER=disabled

absolute_path() {
  local path
  path="$(cd "$(dirname "$1")" && pwd -P)/$(basename "$1")"
  if command -v cygpath >/dev/null 2>&1; then path="$(cygpath -m "$path")"; fi
  printf '%s' "$path"
}

case "${1:-audit}" in
  audit|report)
    if (( $# > 2 )); then exit 2; fi
    source scripts/python-env.sh
    args=()
    if (( $# == 2 )); then args+=("$(absolute_path "$2")"); fi
    if [[ "${1:-audit}" == "report" ]]; then args+=("--markdown"); fi
    cd apps/api
    exec "$AGENTHUB_PYTHON_BIN" -m benchmarks.verify_coding "${args[@]}" ;;
  qualify)
    if (( $# != 1 )); then exit 2; fi
    test_name=test_qualification ;;
  native)
    if [[ -n "${CI:-}" || $# != 3 || "${3:-}" != "--approved-codex=12,claude_code=12" ]]; then
      echo "Native execution requires explicit approval for 12 calls per provider outside CI." >&2
      exit 2
    fi
    if [[ ! -f "$2" || ! -f "${CODEX_CLI_PATH:-}" || ! -f "${CLAUDE_CODE_CLI_PATH:-}" ]]; then
      echo "Provide qualified.json and local CODEX_CLI_PATH and CLAUDE_CODE_CLI_PATH." >&2
      exit 2
    fi
    AGENTHUB_CODING_QUALIFIED="$(absolute_path "$2")"
    export AGENTHUB_CODING_QUALIFIED AGENTHUB_CODING_AUTH=codex=12,claude_code=12
    test_name=test_native ;;
  *) echo "Usage: bash scripts/coding-eval.sh audit|report [report-or-directory] | qualify | native qualified.json --approved-codex=12,claude_code=12" >&2; exit 2 ;;
esac
exec bash scripts/test-api.sh "tests/coding_trial.py::$test_name" -q -s --tb=short
