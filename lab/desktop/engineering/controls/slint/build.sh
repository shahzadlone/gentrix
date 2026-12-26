#!/bin/bash
set -eu
here=$(realpath "$(dirname "$0")")
dest=${1:?external build directory}/slint
target=${NATIVE_CACHE:-$1}/slint/target
mkdir -p "$dest/src"
cp "$here"/../../../wide/slint/Cargo.{toml,lock} "$dest"
cp "$here/main.rs" "$dest/src"
cargo build --locked --release --manifest-path "$dest/Cargo.toml" --target-dir "$target"
cp "$target/release/gentrix-slint" "$dest/run"
