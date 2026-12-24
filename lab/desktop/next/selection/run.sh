#!/bin/bash
# Run at checkout root with Rust, Qt 6 Quick, Python GI/GTK4, Xlib, Pillow,
# Electron, jq and the private displays of integrated/measure.sh. No CEF or PTY.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/selection/run.sh NEW_OUTPUT_DIR}
: "${HISTORY_LAVAPIPE:?path to lavapipe ICD JSON}" "${GENTRIX_WESTON_SOCKET:?private headless Weston socket}"
: "${TRIAL_ELECTRON:?absolute path to Electron}"
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1
mkdir "$out"
out=$(realpath "$out")
D=$PWD/lab/desktop
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-$out/target}
export TRIAL_PICK_GPUI=$CARGO_TARGET_DIR/release/pick TRIAL_PICK_QT=$out/pick-qt
export TRIAL_PICK_RUNE=$CARGO_TARGET_DIR/release/selection
g++ -std=c++20 -fPIC -O2 -o "$TRIAL_PICK_QT" "$D/next/selection/pick.cpp" $(pkg-config --cflags --libs Qt6Quick)
cargo build --locked --release --manifest-path "$D/gpui/Cargo.toml" --bin pick
cargo build --locked --release --manifest-path "$D/rune/Cargo.toml" --bin selection
unset VK_DRIVER_FILES
GENTRIX_BACKEND=gpu bash "$D/integrated/measure.sh" "$out/gpu" --selection
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$D/integrated/measure.sh" "$out/xvfb" --selection
jq -s '{gpu:.[0],xvfb:.[1]}' "$out/"{gpu,xvfb}/results.json > "$out/results.json"
