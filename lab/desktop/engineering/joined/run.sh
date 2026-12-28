#!/usr/bin/env bash
# BINARIES SCRATCH GENTS DEST. Use a short local scratch path (Unix sockets).
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
python=${PHONE_PYTHON:?Playwright Python 3.14 interpreter}
kit=${DEFRA_KIT:?verified DefraDB kit}
vt=${GHOSTTY_PREFIX:?libghostty-vt prefix}
work=$(mktemp -d "${2:?private scratch}/j.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
unshare -Ucn --keep-caps -- sh -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
' joined env -i PATH="$vt/bin:$PATH" HOME="$work" TMPDIR="$work" LANG=C.UTF-8 \
    DEFRA_KIT="$kit" GHOSTTY_PREFIX="$vt" LD_LIBRARY_PATH="$kit:$vt/lib" \
    PYTHONPATH="$kit/wheels:$vt/lib/python3.14/site-packages:/usr/lib/python3.14/site-packages" PYTHONDONTWRITEBYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:?staged Chromium}" \
    "$python" -B "$here/trial.py" "$1" "$work" "$3" "$4"
