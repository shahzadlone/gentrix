#!/bin/bash
set -euo pipefail
here=$(realpath "$(dirname "$0")")
base=$(realpath "${1:?native build cache}/egui")
root=${2:?scratch directory}
mkdir -p "$root/src"
cp "$base"/Cargo.{toml,lock} "$root/"
cp "$here"/main.rs "$here"/wire.rs "$root/src/"
export RUSTFLAGS='-C codegen-units=16' CARGO_PROFILE_RELEASE_OPT_LEVEL=2
export CARGO_INCREMENTAL=0 CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=3
cargo build --manifest-path "$root/Cargo.toml" --target-dir "$base/target" \
    --release --features eframe/accesskit,eframe/clipboard
cp "$base/target/release/gentrix-egui" "$root/desk"
