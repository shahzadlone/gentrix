#!/bin/bash
# Run at the checkout root with Rust, Qt 6 Quick, Python Xlib, Pillow, jq and
# the private display prerequisites of integrated/measure.sh. No CEF or PTY.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/selection/run.sh NEW_OUTPUT_DIR}
: "${HISTORY_LAVAPIPE:?path to lavapipe ICD JSON}" "${GENTRIX_WESTON_SOCKET:?private headless Weston socket}"
mkdir "$out"
out=$(realpath "$out")
D=$PWD/lab/desktop
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-$out/target}
export TRIAL_PICK_GPUI=$CARGO_TARGET_DIR/release/pick TRIAL_PICK_QT=$out/pick-qt
g++ -std=c++20 -fPIC -O2 -o "$TRIAL_PICK_QT" "$D/next/selection/pick.cpp" $(pkg-config --cflags --libs Qt6Quick)
cargo build --locked --release --manifest-path "$D/gpui/Cargo.toml" --bin pick
unset VK_DRIVER_FILES
GENTRIX_BACKEND=gpu bash "$D/integrated/measure.sh" "$out/gpu" --selection
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$D/integrated/measure.sh" "$out/xvfb" --selection
jq -s '{gpu:.[0],xvfb:.[1]}' "$out/"{gpu,xvfb}/results.json > "$out/results.json"
