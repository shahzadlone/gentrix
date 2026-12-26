#!/bin/bash
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
work=$(realpath "${1:?private build directory}")
out=${2:?output directory}
scenes=$(realpath "${3:?workspace stage pictures}")
mkdir -p "$out" "$work/wayland/release/egui"
out=$(realpath "$out")
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
# The X11-only control build cannot establish direct Wayland support.
cp -R "$work/host-egui" "$work/wayland/host-egui"
cargo build --release --manifest-path "$work/wayland/host-egui/Cargo.toml" --features eframe/accesskit,eframe/wayland --target-dir "${NATIVE_CACHE:?}/egui/target"
cp "$NATIVE_CACHE/egui/target/release/gentrix-egui" "$work/wayland/release/egui/desk"
ln -s "$work/refs/release/qt" "$work/wayland/release/qt"
for arm in stock upstream vendor wayland; do
    clients=(gpui)
    if [[ $arm == wayland ]]; then clients=(egui qt); fi
    bash "$here/../displays/run.sh" "$work/$arm/release" "$out/$arm" "${clients[@]}" --scenes "$scenes"
done
