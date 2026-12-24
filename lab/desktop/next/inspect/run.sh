#!/bin/bash
# From the checkout root, after sourcing next/selection/build.sh. Private displays only.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/inspect/run.sh NEW_OUTPUT_DIR}
: "${TRIAL_ELECTRON:?}" "${TRIAL_PICK_GPUI:?}" "${TRIAL_PICK_QT:?}" "${TRIAL_PICK_RUNE:?}"
: "${HISTORY_LAVAPIPE:?}" "${GENTRIX_WESTON_SOCKET:?}"
mkdir "$out"
out=$(realpath "$out")
D=$PWD/lab/desktop
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 PYTHONDONTWRITEBYTECODE=1
unset VK_DRIVER_FILES
GENTRIX_BACKEND=gpu bash "$D/integrated/measure.sh" "$out/gpu" --inspect
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$D/integrated/measure.sh" "$out/xvfb" --inspect
cp "$out/gpu/"*.webp "$out/"
python3 "$D/next/inspect/collect.py" "$out"
