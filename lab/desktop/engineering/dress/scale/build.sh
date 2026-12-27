#!/bin/bash
# Add native Wayland without changing the surface clients, lock or shared target.
set -euo pipefail
umask 077
src=$(realpath "${1:?surface build directory}/egui")
mkdir "${2:?new private build directory}"
out=$(realpath "$2")
cp -R "$src"/{Cargo.toml,Cargo.lock,src} "$out/"
if [[ -n ${3:-} ]]; then
    cp -a --reflink=auto "$3/egui/target" "$out/target"
fi
export RUSTFLAGS='-C codegen-units=16' CARGO_PROFILE_RELEASE_OPT_LEVEL=2
export CARGO_INCREMENTAL=0 CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=3
cargo build --manifest-path "$out/Cargo.toml" --target-dir "$out/target" \
    --locked --release --features eframe/accesskit,eframe/clipboard,eframe/wayland
cp "$out/target/release/gentrix-egui" "$out/desk"
