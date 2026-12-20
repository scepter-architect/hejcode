#!/usr/bin/env bash
# Wipe every stale __pycache__ (the venv is left alone) and regenerate
# fresh bytecode. Corrupt .pyc files have crashed the app before; this is
# the same clean step install/install.sh performs, without the reinstall.
set -euo pipefail

cd "$(dirname "$0")"
ROOT="$(pwd)"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
[ -x "$PY" ] || PY="python3"

echo "obliterating stale __pycache__ under $ROOT ..."
find "$ROOT" -path "$VENV" -prune -o -type d -name __pycache__ -print0 2>/dev/null | xargs -0 -r rm -rf

echo "rebuilding bytecode with $PY ..."
"$PY" -m compileall -q "$ROOT/hejcode" "$ROOT/main.py"

echo "done."
