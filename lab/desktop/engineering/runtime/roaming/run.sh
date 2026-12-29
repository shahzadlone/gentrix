#!/usr/bin/env bash
# From runtime: bash roaming/run.sh NEW_OUT
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
mkdir -- "${1:?new output directory}"
out=$(realpath "$1")
mkdir "$out/images"
work=$(mktemp -d "$out/.roaming.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkfifo link ack
# Only the link switch needs capabilities. It lives in this disposable
# namespace with the service and browsers; PID 1 exiting stops it too.
env -i HOME="$work" TMPDIR="$work" XDG_RUNTIME_DIR="$work" LANG=C.UTF-8 PATH="$PATH" \
    PYTHONPATH="${GHOSTTY_PREFIX:+$GHOSTTY_PREFIX/lib/python3.14/site-packages}" \
    PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:?staged browsers}" \
    unshare -Ucn --pid --fork --mount-proc --kill-child --keep-caps -- sh -ec '
    ip link set lo up
    exec 3<>link 4<>ack
    rm link ack
    (
        while read -r state <&3; do
            case $state in up|down) ;; *) exit 1 ;; esac
            ip link set lo "$state"
            echo "$state" >&4
        done
    ) &
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
' isolated "${PHONE_PYTHON:?Playwright Python}" -Bu "$here/exercise.py" "$out"
