#!/usr/bin/env bash
# From runtime: bash field/run.sh NEW_OUT
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
mkdir -- "${1:?new output directory}"
out=$(realpath "$1")
mkdir "$out/images"
work=$(mktemp -d "$out/.field.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
# Neither browser has access to the workstation profile or an external route.
env -i HOME="$work" TMPDIR="$work" XDG_RUNTIME_DIR="$work" LANG=C.UTF-8 PATH="$PATH" \
    PYTHONPATH="${GHOSTTY_PREFIX:+$GHOSTTY_PREFIX/lib/python3.14/site-packages}" \
    PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:?staged browsers}" \
    unshare -Ucn --pid --fork --mount-proc --kill-child --keep-caps -- sh -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
' isolated "${PHONE_PYTHON:?Playwright Python}" -Bu "$here/exercise.py" "$out"
