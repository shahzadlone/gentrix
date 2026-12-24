#!/bin/bash
# Run from the checkout root with staged presenters and a disposable Weston socket.
set -euo pipefail
umask 077
ulimit -c 0
out=${1:?bash lab/desktop/next/relocation/run.sh NEW_OUTPUT_DIR}
: "${HISTORY_LAVAPIPE:?lavapipe ICD JSON}" "${GENTRIX_WESTON_SOCKET:?private headless Weston socket}"
: "${TRIAL_ELECTRON:?}" "${TRIAL_PICK_GPUI:?}" "${TRIAL_PICK_RUNE:?}" "${TRIAL_PICK_QT:?}"
export TRIAL_BAY=${TRIAL_BAY:-$PWD/../bay/target/release/bay}
export BAY_MSB=${BAY_MSB:-$PWD/../bay/.build/runtime/msb}
export BAY_IMAGE=${BAY_IMAGE:-$PWD/../bay/.build/rust-guest-image/shell.tar}
[[ -x $TRIAL_BAY && -x $BAY_MSB && -r $BAY_IMAGE && -w /dev/kvm ]] || { echo 'Requires Rust Bay, paired MSB and offline shell image, and KVM.' >&2; exit 1; }
mkdir "$out"
out=$(realpath "$out")
lab=lab/desktop/next/relocation
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 PYTHONDONTWRITEBYTECODE=1
unset VK_DRIVER_FILES
systemd-run --user --scope --quiet -p MemoryMax=6G -p MemorySwapMax=0 -p TasksMax=512 python3 "$lab/guest.py" "$out/guest.json"
measure=lab/desktop/integrated/measure.sh
GENTRIX_BACKEND=gpu bash "$measure" "$out/gpu" --relocation
GENTRIX_BACKEND=xvfb VK_DRIVER_FILES=$HISTORY_LAVAPIPE bash "$measure" "$out/xvfb" --relocation
python3 "$lab/collect.py" "$out"
