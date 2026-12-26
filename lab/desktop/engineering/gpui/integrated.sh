#!/bin/bash
# Reuse the real workspace and guest fixtures; record any incomplete run rather than replaying silently.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
work=$(realpath "${1:?private build directory}")
keeper=$(realpath "${2:?keeper executable}")
out=${3:?output folder}
matrix=$(realpath "${4:?matrix fixtures with chat/dist and sdk/bundle}")
mkdir -p "$out"
out=$(realpath "$out")
# The sidecar intentionally has a private /tmp; the test seat must be visible.
if [[ $out == /tmp/* || $matrix == /tmp/* ]]; then
    echo 'Choose a private output directory and matrix outside /tmp for the isolated guest.' >&2
    exit 2
fi
run() {
    local arm=$1 kind=$2
    shift 2
    local clients=(gpui)
    if [[ $arm == refs ]]; then clients=(egui qt); fi
    local file=$out/$arm-$kind
    echo "$arm · $kind"
    LIVE_PATH=gpu bash "$here/../../composition/live/run.sh" "$out/build-$arm" "$file" "$@" "${clients[@]}" >"$file.log" 2>&1 || {
        tail -15 "$file.log" >&2
        exit 1
    }
}
unset GENTRIX_LIVE_DISPLAY
for arm in adapter refs stock vendor upstream; do
    mkdir "$out/build-$arm"
    ln -s "$work/$arm/release" "$matrix/chat" "$matrix/sdk" "$out/build-$arm/"
    for hz in 60000 144000; do
        GENTRIX_REFRESH_MHZ=$hz run "$arm" "$hz" --controls
    done
done
for arm in vendor stock upstream refs; do
    picture=gpui
    if [[ $arm == refs ]]; then picture=egui; fi
    run "$arm" stage --stage --pictures "$picture" --guests "$keeper"
    run "$arm" pace --pace "$out/vendor-stage/pictures"
done
