#!/usr/bin/env bash
# Offline only. The isolated API wrapper owns the temporary database and JUnit directory.
set -euo pipefail
cd "$(dirname "$0")/.."
unset AGENTHUB_EVAL_CI
case "${1:-run}" in
  run) split=regression ;;
  reserve) split=reserve ;;
  evidence)
    source scripts/python-env.sh
    args=()
    if (( $# == 4 )); then
      candidate="$(cd "$(dirname "$2")" && pwd -P)/$(basename "$2")"
      if command -v cygpath >/dev/null 2>&1; then candidate="$(cygpath -m "$candidate")"; fi
      args=("$candidate" "$3" "$4")
    elif (( $# != 1 )); then
      echo 'Usage: bash scripts/agent-eval.sh evidence [candidate.json time-percent token-percent]' >&2
      exit 2
    fi
    cd apps/api
    exec "$AGENTHUB_PYTHON_BIN" -m benchmarks.agent_eval "${args[@]}" ;;
  *) echo 'Usage: bash scripts/agent-eval.sh [run|reserve|evidence] [baseline.json [max-increase-percent]]' >&2; exit 2 ;;
esac
if (( $# > 3 )); then exit 2; fi
options=()
if [[ -n "${2:-}" ]]; then
  baseline="$(cd "$(dirname "$2")" && pwd -P)/$(basename "$2")"
  if command -v cygpath >/dev/null 2>&1; then baseline="$(cygpath -m "$baseline")"; fi
  options+=(--eval-baseline "$baseline")
fi
if [[ -n "${3:-}" ]]; then options+=(--max-increase-pct "$3"); fi
unset AGENTHUB_ADAPTIVE_TRIAL AGENTHUB_COMPARE AGENTHUB_OPERATIONS_CONFIG PYTEST_ADDOPTS
export AGENTHUB_LLM_PLANNER_ENABLED=false AGENTHUB_LLM_PLANNER_PROVIDER=disabled
exec bash scripts/test-api.sh -p benchmarks.agent_eval --agent-eval-split "$split" -q --tb=short "${options[@]}"
