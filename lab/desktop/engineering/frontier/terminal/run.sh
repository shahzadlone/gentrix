#!/usr/bin/env bash
# Use a short executable TMPDIR; the second argument names a fresh output tree.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
kit=$(realpath "${1:?workbench build directory}")
out=$(realpath -m "${2:?fresh results directory}")
prefix=${GHOSTTY_PREFIX:?libghostty-vt prefix}
work=$(mktemp -d "${TMPDIR:-/tmp}/vt.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cc -O2 -Wall -Wextra -Werror -fPIC -shared -I"$prefix/include" "$here/ghost.c" \
  "$here/../../../terminal/grid.c" -L"$prefix/lib" -lghostty-vt -o "$work/direct.so"
cd "$work"
env -i HOME="$work" TMPDIR="$work" XDG_RUNTIME_DIR="$work" LANG=C.UTF-8 \
  PATH="$prefix/bin:$PATH" LD_LIBRARY_PATH="${DEFRA_KIT:?DefraDB kit}:$prefix/lib" \
  PYTHONPATH="${PYTHONPATH:-}" python3 -B "$here/trial.py" "$kit" "$out"
LD_LIBRARY_PATH="$prefix/lib" python3 -B "$here/cursor.py" "$work/direct.so" > "$out/cursor.json"
