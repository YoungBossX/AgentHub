#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "$0")/python-env.sh"
cd "$AGENTHUB_REPO_ROOT/apps/api"
exec "$AGENTHUB_PYTHON_BIN" -m benchmarks.ci_qualification "$@"
