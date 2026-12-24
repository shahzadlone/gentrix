#!/bin/bash
# Run from the Gentrix root with the staged integrated clients and private Weston.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/endurance/run.sh NEW_OUTPUT_DIR [--epochs N --seconds N --cycles N --idle SEC]}
shift
: "${TRIAL_OWNER:?}" "${TRIAL_CEF:?}" "${TRIAL_QT:?}" "${TRIAL_GPUI:?}" "${TRIAL_RUNE:?}" "${TRIAL_GTK:?}" "${HISTORY_LAVAPIPE:?}" "${GENTRIX_WESTON_SOCKET:?}"
mkdir "$out"
out=$(realpath "$out")
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 PYTHONDONTWRITEBYTECODE=1
unset VK_DRIVER_FILES GENTRIX_SCENE TRIAL_AX TRIAL_BANDS TRIAL_FULL_FRAMES TRIAL_GPUI_REFLOW TRIAL_SYSTEM_EXTENSIONS
measure=lab/desktop/integrated/measure.sh
for client in electron gpui gtk qt rune; do
    GENTRIX_BACKEND=gpu bash "$measure" "$out/gpu-$client" --endurance --clients "$client" "$@"
done
for client in rune qt gtk gpui electron; do
    GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$measure" "$out/xvfb-$client" --endurance --clients "$client" "$@"
done
GENTRIX_BACKEND=gpu bash "$measure" "$out/buttons" --endurance --buttons
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$measure" "$out/parking" --endurance --parking-only
# Fresh short repeats for the two high-pressure timing windows and the
# largest private-dirty jump. Keep these bounded even on a long main run.
for client in gtk gpui rune; do
    GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$measure" "$out/repeat-$client" --endurance --clients "$client"
done
python3 lab/desktop/next/endurance/collect.py "$out"
