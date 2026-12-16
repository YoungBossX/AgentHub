#!/usr/bin/env bash
# Offline developer exercise. No provider calls.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/python-env.sh
export PYTHONUTF8=1
if [[ ($# == 3 && ( $1 == export || $1 == score )) || ($# == 2 && $1 == rehearse) ]]; then
  folder="$(cd "$(dirname "${!#}")" && pwd -P)/$(basename "${!#}")"
  if command -v cygpath >/dev/null 2>&1; then folder="$(cygpath -m "$folder")"; fi
  set -- "${@:1:$#-1}" "$folder"
fi
cd apps/api
exec "$AGENTHUB_PYTHON_BIN" -m benchmarks.compound_trial "$@"
