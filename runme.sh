#!/bin/sh
# hejcode launcher: works from any directory, including via symlink,
# because readlink -f resolves this script to its real location.
# The launch directory is preserved (file tools operate on the user's cwd).
root="$(dirname "$(readlink -f "$0")")"
exec "$root/.venv/bin/python" "$root/main.py" "$@"
