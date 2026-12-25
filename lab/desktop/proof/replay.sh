#!/bin/bash
# From the Gentrix checkout on Linux, after staging the workspace matrix:
# bash lab/desktop/proof/replay.sh MATRIX NEW_PRIVATE_DIR RESIDENT_SAMPLES.jsonl
# Export TRIAL_ELECTRON, HISTORY_LAVAPIPE and the matrix library paths first.
# Requires the pinned offline Cargo sources, storage fetch tools, python-xlib,
# Pillow with WebP, DejaVu, XTEST, XComposite, Weston, Xwayland and Xvfb.
set -euo pipefail
umask 077
M=$(realpath "${1:?matrix build}")
mkdir "${2:?new short private scratch path}"
R=$(realpath "$2")
monitor=$(realpath "${3:?ongoing or completed 15-presenter monitor}")
d=lab/desktop
live=$d/composition/live/run.sh
reverse=(tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui)
unset FOCUS_REFERENCE PRISM_RESET_IMAGES DAMAGE_PROXY DAMAGE_PATH
bash lab/storage/fetch.sh "$R/kit"
# Each seat has its own server. Never point a runner at an existing display.
seat() {
    local path=$1 first=$2 mask=$3 guarded=$4
    shift 4
    export LIVE_PATH=$path
    FOCUS_REFERENCE=unchecked bash "$live" "$M" "$R/$first" --focus "$R/kit" "$@"
    bash "$live" "$M" "$R/$mask" --veil "$@"
    bash "$live" "$M" "$R/$guarded" --focus "$R/kit" "$@"
}
seat xvfb fallback maskx checkedx "${reverse[@]}" & soft=$!
seat gpu primary mask checked & gl=$!
wait "$soft"
wait "$gl"
# Test two independent scratch builds. Keep stock mismatches in the export.
mkdir "$R/atlas"
bash "$d/composition/prism/atlas.sh" "$R/atlas"
bash "$d/boundaries/checkpoint/slots.sh" "$R/atlas" "$M"
for build in control slots; do
    trial=$R/atlas/$build
    out=$R/$build
    mkdir "$out"
    LIVE_PATH=gpu bash "$live" "$trial" "$out/focus" --focus "$R/kit" floem
    REVIEW_PATH=gpu bash "$d/proof/review/run.sh" "$trial/release" "$out/review" floem
    if ! bash "$d/proof/damage/run.sh" "$trial/release" "$out/damage" floem; then
        jq -e '.runs | length == 3 and all(.error == "TimeoutError" and .stage == "L")' "$out/damage/results.json"
    fi
done
python3 -B "$d/proof/collect.py" "$R" "$monitor" "$R/export"
# Review results and sample images before publication. Never publish the scratch directory.
