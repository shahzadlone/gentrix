#!/bin/bash
# From the checkout root. Requires a private Weston output 2304×900, not a user desktop.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/mixed/run.sh NEW_OUTPUT_DIR}
: "${TRIAL_PICK_QT:?}" "${TRIAL_PICK_GPUI:?}" "${TRIAL_PICK_RUNE:?}" "${HISTORY_LAVAPIPE:?}"
: "${TRIAL_ELECTRON:?}" "${TRIAL_OWNER:?}" "${TRIAL_QT:?}" "${TRIAL_RUNE:?}" "${TRIAL_GPUI:?}" "${TRIAL_CEF:?}"
: "${GENTRIX_WESTON_SOCKET:?absolute private Weston socket}"
export TRIAL_GTK=$PWD/lab/desktop/integrated/gtk/run.sh
mkdir "$out"
measure=lab/desktop/integrated/measure.sh
unset VK_DRIVER_FILES
GENTRIX_BACKEND=gpu bash "$measure" "$out/gpu" --mixed
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$measure" "$out/xvfb" --mixed
python3 lab/desktop/next/mixed/collect.py "$out"
