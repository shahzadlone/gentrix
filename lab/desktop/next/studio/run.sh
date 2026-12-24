#!/bin/bash
# After building the shared owner and CEF, start a private accelerated Weston
# socket per desktop-trial.md. From the repo root, pass a NEW private output path.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/studio/run.sh NEW_OUTPUT_DIR}
: "${TRIAL_OWNER:?}" "${TRIAL_CEF:?}" "${HISTORY_LAVAPIPE:?absolute lavapipe ICD JSON}" "${GENTRIX_WESTON_SOCKET:?}"
mkdir "$out"
out=$(realpath "$out")
D=$PWD/lab/desktop
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-$out/target}
cargo build --locked --release --manifest-path "$D/gpui/Cargo.toml" --bin gentrix-gpui
export TRIAL_GPUI=$CARGO_TARGET_DIR/release/gentrix-gpui
unset GENTRIX_SCENE TRIAL_AX TRIAL_BANDS TRIAL_FULL_FRAMES TRIAL_GPUI_REFLOW TRIAL_SYSTEM_EXTENSIONS
for backend in gpu xvfb; do
    export GENTRIX_BACKEND=$backend
    unset VK_DRIVER_FILES
    if [[ $backend == xvfb ]]; then export VK_DRIVER_FILES=$HISTORY_LAVAPIPE; fi
    bash "$D/integrated/measure.sh" "$out/runs-$backend" --clients gpui
    bash "$D/integrated/measure.sh" "$out/frames-$backend" --bridge --modes gpui gpui-live gpui-full gpui-noax
    bash "$D/integrated/measure.sh" "$out/pressure-$backend" --load --clients gpui
done
jq -cs '.' "$out"/runs-*/*/record.json >"$out/journeys.json"
jq -cs '.' "$out"/frames-*/*/record.json >"$out/drags.json"
jq -s '.' "$out"/pressure-*/results.json >"$out/load.json"
