#!/usr/bin/env bash
# run.sh NEW_OUTPUT — standalone; accepts the same staged Xvfb/Python as run.sh above.
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
mkdir "${1:?fresh output}"
out=$(realpath "$1")
work=$(mktemp -d "${TMPDIR:-/tmp}/coop.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
if [[ -n ${GHOSTTY_PREFIX:-} ]]; then
    export PATH="$GHOSTTY_PREFIX/bin:$PATH"
    export PYTHONPATH="$GHOSTTY_PREFIX/lib/python3.14/site-packages"
fi
cd "$work"
"${CXX:-c++}" -std=c++20 -fPIC -Wall -Wextra "$here/host.cpp" -o desk $(pkg-config --cflags --libs Qt6Widgets Qt6Network)
env -i PATH="$PATH" PYTHONPATH="${PYTHONPATH:-}" HOME="$PWD" XDG_RUNTIME_DIR="$PWD" LANG=C.UTF-8 \
    "${PHONE_PYTHON:-python3}" -Bu "$here/trial.py" "$out"
