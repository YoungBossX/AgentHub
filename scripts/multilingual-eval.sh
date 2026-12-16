#!/usr/bin/env bash
# Offline historical exercises. No model or dependency installation.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/python-env.sh
export PYTHONUTF8=1
if [[ $# == 3 && ( "$1" == export || "$1" == score ) ]]; then
  folder="$(cd "$(dirname "$3")" && pwd -P)/$(basename "$3")"
  if command -v cygpath >/dev/null 2>&1; then folder="$(cygpath -m "$folder")"; fi
  set -- "$1" "$2" "$folder"
fi
cd apps/api
exec "$AGENTHUB_PYTHON_BIN" -m benchmarks.multilingual_trial "$@"
