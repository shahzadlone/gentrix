#!/bin/bash
set -euo pipefail
here=$(realpath "$(dirname "$0")")
cache=$(realpath "${1:?native cache}/gpui")
out=${2:?scratch directory}
mkdir -p "$out/src"
cp "$cache"/Cargo.{toml,lock} "$out/"
cp "$here"/*.rs "$out/src/"
export RUSTFLAGS='-C codegen-units=16' CARGO_PROFILE_RELEASE_OPT_LEVEL=2
export CARGO_INCREMENTAL=0 CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=3
cargo build --release --locked --manifest-path "$out/Cargo.toml" --target-dir "$cache/target"
cp "$cache/target/release/gentrix-gpui" "$out/desk"
