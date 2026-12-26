#!/bin/bash
# M: unpacked matrix tree, W: presenter build, R: new private directory, S: monitor JSONL.
set -euo pipefail
umask 077
M=$(realpath "${1:?matrix build}")
W=$(realpath "${2:?wide build}")
mkdir "${3:?fresh scratch path}"
R=$(realpath "$3")
S=$(realpath "${4:?wide presenter samples.jsonl}")
s=$(realpath "$(dirname "$0")")
d=$(dirname "$s")
reverse=(tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui)
focus() {
    local seat=$1 mode=$2 output=$3; shift 3
    GENTRIX_LAB_DISPLAY=$seat FOCUS_PROBE=$mode bash "$d/wide/run.sh" "$W" "$R/$output" xvfb "$@"
}
(
    focus 809 request prior & a=$!
    focus 810 verified guarded "${reverse[@]}"
    wait "$a"
    focus 811 pair paira slint freya gpui iced egui floem vizia rune & a=$!
    focus 812 pair pairb dioxus qt gtk electron swing imgui tk
    wait "$a"
) & keys=$!
V=$R/variants
bash "$d/resilience/hit/build.sh" "$V" iced rune swing imgui
for app in egui slint gpui dioxus freya floem vizia electron qt gtk tk; do
    ln -s "$M/release/$app" "$V/release/$app"
done
bash "$s/gesture/grip.sh" "$V" "$R/grip"
live() {
    local display=$1 tree=$2 folder=$3; shift 3
    LIVE_PATH=$display bash "$d/composition/live/run.sh" "$tree" "$R/$folder" "$@"
}
press() {
    local seat=$1 suffix=$2 tag=$3; shift 3
    live "$seat" "$V" "gesture$suffix" --gesture "$@"
    live "$seat" "$V" "repeat$tag" --gesture rune electron
    live "$seat" "$V" "title$tag" --gesture electron rune --header --paced
    live "$seat" "$R/grip" "grip$tag" --gesture "$@" --header --paced
    for n in 1 2 3; do
        order=(fast slow)
        if (( n==2 )); then order=(slow fast); fi
        for speed in "${order[@]}"; do
            options=()
            if [[ $speed == slow ]]; then options=(--paced); fi
            live "$seat" "$V" "rate-$seat-$n-$speed" --gesture rune "${options[@]}"
        done
    done
}
press gpu '' g & a=$!
press xvfb x x "${reverse[@]}"
wait "$a"; wait "$keys"
live gpu "$M" motionPilot --reverse qt
frames=$R/motionPilot/frames
live gpu "$M" motion --reverse --frames "$frames" & a=$!
live xvfb "$M" motionx --reverse "${reverse[@]}" --frames "$frames"
wait "$a"
mkdir "$R/bench"
bash "$d/composition/prism/atlas.sh" "$R/bench"
bash "$d/boundaries/checkpoint/slots.sh" "$R/bench" "$M"
for v in control slots; do
    live gpu "$R/bench/$v" "$v" --reverse floem --frames "$frames"
done
python3 -B "$s/collect.py" "$R" "$R/export" "$S"
