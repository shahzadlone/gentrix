#!/bin/bash
# Usage: bash replay.sh MATRIX_ROOT NEW_PRIVATE_DIR MONITOR_JSONL
# See the report for dependencies. Only use disposable seats and offline build caches.
set -euo pipefail
umask 077
M=$(realpath "${1:?unpacked matrix tree}")
mkdir "${2:?new private directory}"
R=$(realpath "$2")
S=$(realpath "${3:?wide monitor JSONL}")
s=$(realpath "$(dirname "$0")")
d=$(dirname "$s")
reverse=(tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui)
export CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-3}
(
    mkdir "$R/bench"
    bash "$d/composition/prism/atlas.sh" "$R/bench"
    bash "$d/boundaries/checkpoint/slots.sh" "$R/bench" "$M"
    bash "$s/scale/run.sh" "$R/bench/control/release" "$R/atlas-stock" floem
    bash "$s/scale/run.sh" "$R/bench/slots/release" "$R/atlas-alt" floem
    bash "$s/scale/run.sh" "$R/bench/slots/release" "$R/quiet-slots" floem --quiet
) & atlas=$!
(
    for name in electron egui iced slint vizia; do bash "$d/composition/ports/variant.sh" "$R" "$name"; done
    bash "$s/scale/run.sh" "$R/variants" "$R/backends" egui iced slint vizia electron
    bash "$s/scale/run.sh" "$R/variants" "$R/quiet-alt" egui iced slint vizia electron --quiet
    export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
    for name in egui iced slint vizia; do
        case $name in
            egui) feature=eframe/wayland;;
            iced) feature=iced/wayland;;
            slint) feature=slint/backend-winit-wayland;;
            vizia) feature=vizia/wayland; export SKIA_BINARIES_URL=${VIZIA_SKIA:?};;
        esac
        cargo build --release --offline --locked --bin desk --features "$feature" \
            --manifest-path "$R/$name-port/wide/$name/Cargo.toml" --target-dir "$R/target-$name"
        mkdir -p "$R/optimized/$name"
        ln -s "$R/target-$name/release/desk" "$R/optimized/$name/desk"
    done
    bash "$s/scale/run.sh" "$R/optimized" "$R/optscale" egui iced slint vizia
    bash "$s/scale/run.sh" "$R/optimized" "$R/optquiet" egui iced slint vizia --quiet
    bash "$s/scale/run.sh" "$R/variants" "$R/delayed" electron --quiet
    bash "$s/scale/run.sh" "$R/optimized" "$R/opt-repeat" slint iced
    bash "$s/scale/run.sh" "$R/variants" "$R/dev-repeat" slint iced
) & variants=$!
bash "$s/scale/run.sh" "$M/release" "$R/quiet" --quiet & quiet=$!
(
    bash "$s/imgui-scale.sh" "$R"
    for mode in passive redraw; do
        bash "$s/scale/run.sh" "$R/$mode" "$R/$mode-main" imgui
        bash "$s/scale/run.sh" "$R/$mode" "$R/$mode-idle" imgui --quiet
    done
    for mode in redraw passive; do
        bash "$s/scale/run.sh" "$R/$mode" "$R/$mode-again" imgui
        bash "$s/scale/run.sh" "$R/$mode" "$R/$mode-still" imgui --quiet
    done
) & redraw=$!
runner=$d/composition/live/run.sh
LIVE_PATH=gpu bash "$runner" "$M" "$R/pilot" --zoom qt
frames=$R/pilot/frames
lane(){
    local seat=$1 tag=$2;shift 2
    LIVE_PATH=$seat bash "$runner" "$M" "$R/z$tag" --zoom "$@" --frames "$frames"
    LIVE_PATH=$seat bash "$runner" "$M" "$R/identities$tag" --stream "$@"
}
lane gpu g & gpu=$!
lane xvfb x "${reverse[@]}"
wait "$gpu"; wait "$atlas"
for k in control slots;do
    LIVE_PATH=gpu bash "$runner" "$R/bench/$k" "$R/$k" --zoom floem --frames "$frames"
done
wait "$variants"; wait "$quiet"; wait "$redraw"
python3 -B "$s/collect.py" "$R" "$R/export" "$S"
