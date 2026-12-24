#!/bin/bash
# Run from checkout root after staging the integrated and selection clients.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/resilience/run.sh NEW_OUTPUT_DIR}
: "${TRIAL_OWNER:?}" "${TRIAL_QT:?}" "${TRIAL_GPUI:?}" "${TRIAL_RUNE:?}" "${TRIAL_CEF:?}" "${TRIAL_ELECTRON:?}"
: "${TRIAL_PICK_QT:?}" "${TRIAL_PICK_GPUI:?}" "${TRIAL_PICK_RUNE:?}" "${HISTORY_LAVAPIPE:?}"
: "${GENTRIX_WESTON_SOCKET:?use private 1344×900 Weston}"
export TRIAL_GTK=$PWD/lab/desktop/integrated/gtk/run.sh
mkdir "$out"
measure=lab/desktop/integrated/measure.sh
unset VK_DRIVER_FILES
GENTRIX_BACKEND=gpu bash "$measure" "$out/gpu" --resilience
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$measure" "$out/xvfb" --resilience
GENTRIX_BACKEND=gpu bash "$measure" "$out/repair-gpu" --resilience --repair
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$measure" "$out/repair-xvfb" --resilience --repair
python3 lab/desktop/next/resilience/collect.py "$out"
