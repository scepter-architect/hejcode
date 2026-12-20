#!/usr/bin/env bash
# hejcode dependency installer.
# Creates a local venv and installs required packages.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
VENV="$ROOT/.venv"

# Always start from scratch: a leftover venv (complete, half-created, or
# created by a different python) makes reruns behave unpredictably, so
# wipe it and rebuild. This keeps every run identical regardless of prior state.
if [ -e "$VENV" ]; then
  echo "removing existing venv at $VENV ..."
  rm -rf "$VENV"
fi

echo "creating venv at $VENV ..."
python3 -m venv "$VENV" || {
  echo "venv creation failed; removing incomplete $VENV" >&2
  rm -rf "$VENV"
  exit 1
}

echo "installing dependencies ..."
"$VENV/bin/pip" install --upgrade pip >/dev/null
"$VENV/bin/pip" install -r "$ROOT/requirements.txt"

# wipe stale bytecode (corrupt .pyc files have crashed the app) and
# regenerate it fresh; the venv is left alone
echo "cleaning stale __pycache__ ..."
find "$ROOT" -path "$VENV" -prune -o -type d -name __pycache__ -print0 2>/dev/null | xargs -0 -r rm -rf
"$VENV/bin/python" -m compileall -q "$ROOT/hejcode" "$ROOT/main.py"

# hejcode refuses to start without a model server list, so seed one from the
# example. An existing models.json is never touched: it holds the user's real
# servers and keys, which is exactly why it is gitignored.
MODELS="$ROOT/models.json"
EXAMPLE="$ROOT/install/models.example.json"
if [ -e "$MODELS" ]; then
  echo "keeping existing models.json (never overwritten)"
else
  cp "$EXAMPLE" "$MODELS"
  echo "created models.json from install/models.example.json"
  echo "edit it to point at your model server(s); api_key may be empty"
fi

echo
echo "done. install the launcher:"
echo "  bash install/link.sh"
echo "then run 'hejcode' from anywhere. without the launcher:"
echo "  $VENV/bin/python main.py"
