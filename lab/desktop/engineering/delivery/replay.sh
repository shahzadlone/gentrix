#!/bin/bash
# bash replay.sh MATRIX_PACKED NEW_PRIVATE_OUTPUT
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
platforms=$(realpath "$here/../../effects/platforms")
release=$(realpath -e "${1:?matrix package directory}")
mkdir "${2:?new output outside the repository}"
out=$(realpath "$2")
: "${TRIAL_ELECTRON:?}" "${HISTORY_LAVAPIPE:?}" "${LAB_LICENSES:?}" "${IMGUI_ROOT:?}" "${JAVA_HOME:?}"
export TMPDIR=$(mktemp -d "$out/private.XXXXXXXX") GENTRIX_LAB_DISPLAY=836
trap 'rm -rf -- "$TMPDIR"' EXIT
# Inherit the console gate's Xauthority, isolated home, private bus and teardown.
export DELIVERY_PLATFORM=$platforms DELIVERY_DRIVER=$here/study.py
sed -e 's|^here=.*|here=$DELIVERY_PLATFORM|' -e 's|"$here/smoke.py"|"$DELIVERY_DRIVER"|' \
    "$platforms/xvfb.sh" > "$TMPDIR/display.sh"
timeout 480 bash "$TMPDIR/display.sh" "$release" "$out/results.json" 2>"$out/local.log"
python3 -B "$here/notices.py" "$out/results.json"
