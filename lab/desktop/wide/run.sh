#!/bin/bash
# Usage: bash lab/desktop/wide/run.sh BUILD NEW_OUTPUT xvfb|gpu [client ...]
set -euo pipefail
umask 077
bin=$(realpath "${1:?build directory}")/bin
out=${2:?new output directory}
export GENTRIX_BACKEND=${3:?xvfb or gpu}
shift 3
if (($# == 0)); then set -- egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk; fi
here=$(cd "$(dirname "$0")" && pwd)
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1
export GENTRIX_CHAT=${GENTRIX_CHAT:-$here/gents/dist}
case $GENTRIX_BACKEND in
    xvfb) export VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?supply the software Vulkan ICD};;
    gpu) unset VK_DRIVER_FILES;;
    *) exit 2;;
esac
for client; do
    case $client in
        gtk) continue;;
        electron) test -x "${TRIAL_ELECTRON:?use an absolute Electron path}";;
        *) test -x "$bin/$client"; export "TRIAL_PICK_${client^^}=$bin/$client";;
    esac
done
runner=$here/../integrated/measure.sh
if [[ -n ${FOCUS_PROBE:-} ]]; then
    export GENTRIX_PRESENTERS="$*"
    exec bash "$runner" "$out" --wide --focus-probe "$FOCUS_PROBE"
fi
if [[ -n ${REMAP_PROBE:-} ]]; then
    export GENTRIX_PRESENTERS="$*"
    exec bash "$runner" "$out" --wide --remap "$REMAP_PROBE"
fi
if [[ -n ${RATE_ROUNDS:-} ]]; then
    export GENTRIX_PRESENTERS="$*"
    exec bash "$runner" "$out" --wide --rates "$RATE_ROUNDS"
fi
if [[ -n ${SOAK_SECONDS:-} ]]; then
    export GENTRIX_PRESENTERS="$*"
    exec bash "$runner" "$out" --wide --soak "$SOAK_SECONDS" --interval "${SOAK_INTERVAL:-120}"
fi
mkdir "$out"
failed=0
for client; do
    export GENTRIX_PRESENTERS=$client
    mkdir "$out/$client"
    # Mixed Focus needs its own 2304×900 display; see replay.sh.
    for test in ${CASES:-selection inspect remote relocation wide}; do
        log=$out/$client/$test.log
        args=()
        if [[ $test == mixed ]]; then
            export GENTRIX_MIXED_HOST=electron
            args=(--rounds 1)
        fi
        if timeout -k 10 160 bash "$runner" "$out/$client/$test" "--$test" "${args[@]}" >"$log" 2>&1; then
            echo "$client $test ok"
        else
            echo "$client $test failed: $log" >&2
            failed=1
        fi
    done
done
exit "$failed"
