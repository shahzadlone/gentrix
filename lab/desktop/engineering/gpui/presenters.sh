#!/bin/bash
# Reuse the same Rust keeper and scene. These are not the native widget controls.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
root=$(realpath "${1:?private work directory}")
: "${NATIVE_CACHE:?workspace build cache}"
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
bash "$here/../hosts/build.sh" "$root/refs" qt
for name in gpui egui; do
    arm=stock
    extra=()
    if [[ $name == egui ]]; then arm=refs; extra=(--features eframe/accesskit); fi
    dest=$root/$arm/release/$name
    mkdir -p "$dest" "$root/host-$name/src"
    cp "$dest"/Cargo.{toml,lock} "$root/host-$name/"
    cp "$here/../hosts/$name.rs" "$root/host-$name/src/main.rs"
    cp "$here/../hosts/pipe.rs" "$root/host-$name/src/"
    target=$NATIVE_CACHE/$name/target
    cargo build --release --locked --manifest-path "$root/host-$name/Cargo.toml" --target-dir "$target" "${extra[@]}"
    cp "$target/release/gentrix-$name" "$dest/desk"
done
