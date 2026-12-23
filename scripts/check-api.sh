#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "$0")/python-env.sh"
"$AGENTHUB_PYTHON_BIN" "$AGENTHUB_SCRIPT_DIR/check_ai_rules.py"
cd "$(dirname "$0")/../apps/api"
"$AGENTHUB_PYTHON_BIN" -m compileall app tests
