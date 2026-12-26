#!/bin/bash
set -eu
here=$(realpath "$(dirname "$0")")
dest=${1:?separate output directory}/release/slint
target=${NATIVE_CACHE:-$1}/slint/target
mkdir -p "$dest/src"
cp "$here"/../../../wide/slint/Cargo.{toml,lock} "$dest"
patch --batch --forward --fuzz=0 -o "$dest/src/main.rs" "$here/main.rs" "$here/keyboard.patch"
cargo build --locked --release --manifest-path "$dest/Cargo.toml" --target-dir "$target"
cp "$target/release/gentrix-slint" "$dest/run"
