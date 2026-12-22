#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "$0")/python-env.sh"
agenthub_configure_pytest_basetemp api
AGENTHUB_API_TEST_RUN_ROOT="$AGENTHUB_PYTEST_BASETEMP"
AGENTHUB_PYTEST_BASETEMP="$AGENTHUB_API_TEST_RUN_ROOT/pytest"
AGENTHUB_API_TEST_DATABASE="$AGENTHUB_API_TEST_RUN_ROOT/runtime.sqlite3"
if command -v cygpath >/dev/null 2>&1; then
  AGENTHUB_API_TEST_DATABASE="$(cygpath -m "$AGENTHUB_API_TEST_DATABASE")"
fi
# Never inherit a product URL, even from an otherwise valid developer shell.
export AGENTHUB_DATABASE_URL="sqlite:///$AGENTHUB_API_TEST_DATABASE"
trap 'AGENTHUB_API_TEST_EXIT=$?; trap - EXIT; echo "API test evidence retained: $AGENTHUB_API_TEST_RUN_ROOT" >&2; exit "$AGENTHUB_API_TEST_EXIT"' ERR
cd "$(dirname "$0")/../apps/api"
"$AGENTHUB_PYTHON_BIN" -m app.db
if [[ "${AGENTHUB_EVAL_CI:-}" == "1" ]]; then
  set -- -p benchmarks.agent_eval --eval-observe "$@"
fi
"$AGENTHUB_PYTHON_BIN" -m pytest --basetemp="$AGENTHUB_PYTEST_BASETEMP" --junitxml="$AGENTHUB_API_TEST_RUN_ROOT/results.xml" "$@"
if [[ -n "${AGENTHUB_CI_ACCEPTANCE:-}" ]]; then
  "$AGENTHUB_PYTHON_BIN" -m benchmarks.ci_acceptance "$AGENTHUB_CI_ACCEPTANCE" "$AGENTHUB_API_TEST_RUN_ROOT/results.xml"
fi
if [[ "${AGENTHUB_EVAL_CI:-}" == "1" && -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  cat "$AGENTHUB_API_TEST_RUN_ROOT/agent-eval.md" >> "$GITHUB_STEP_SUMMARY"
fi
echo "API test database and JUnit evidence: $AGENTHUB_API_TEST_RUN_ROOT"
