#!/bin/sh
# Symlink the hejcode launcher into ~/.local/bin so it can be started
# from anywhere with the `hejcode` command. Safe to re-run; replaces an
# existing link pointing at this project but never touches foreign files.
set -e

root="$(dirname "$(readlink -f "$0")")/.."
root="$(readlink -f "$root")"
launcher="$root/runme.sh"
bin_dir="${HOME}/.local/bin"
link="$bin_dir/hejcode"

if [ ! -x "$launcher" ]; then
    echo "error: launcher not found or not executable: $launcher" >&2
    exit 1
fi

mkdir -p "$bin_dir"

if [ -e "$link" ] && [ ! -L "$link" ]; then
    echo "error: $link exists and is not a symlink; remove it first" >&2
    exit 1
fi

ln -sfn "$launcher" "$link"
case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) echo "note: $bin_dir is not on your PATH; add it to your shell rc:" ;;
esac
echo "installed: $link -> $launcher"
echo "run it with: hejcode"
