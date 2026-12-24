#!/bin/bash
# Run from Gentrix root after preparing next/selection/build.sh and private Weston.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/remote/run.sh NEW_OUTPUT_DIR}
: "${HISTORY_LAVAPIPE:?path to lavapipe ICD JSON}" "${GENTRIX_WESTON_SOCKET:?private headless Weston socket}"
: "${TRIAL_ELECTRON:?}" "${TRIAL_PICK_GPUI:?}" "${TRIAL_PICK_RUNE:?}" "${TRIAL_PICK_QT:?}"
export TRIAL_BAY=${TRIAL_BAY:-$PWD/../bay/target/release/bay}
[[ -x $TRIAL_BAY ]] || { echo 'Set TRIAL_BAY to an offline Process Draft capable Rust Bay executable.' >&2; exit 1; }
mkdir "$out"
out=$(realpath "$out")
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 PYTHONDONTWRITEBYTECODE=1
unset VK_DRIVER_FILES
measure=lab/desktop/integrated/measure.sh
GENTRIX_BACKEND=gpu bash "$measure" "$out/gpu" --remote
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$measure" "$out/xvfb" --remote
python3 lab/desktop/next/remote/scale.py "$out"
python3 lab/desktop/next/remote/collect.py "$out"
