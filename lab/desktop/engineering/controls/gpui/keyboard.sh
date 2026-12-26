#!/bin/bash
# bash keyboard.sh NEW_BUILD_ROOT; keep the measured baseline untouched.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:?separate build root}/release/gpui
target=${NATIVE_CACHE:-$1}/gpui/target
mkdir -p "$out/src"
cp "$here"/../../../gpui/Cargo.{toml,lock} "$out/"
cp "$here/main.rs" "$out/src/"
patch --batch --forward --fuzz=0 "$out/src/main.rs" < "$here/keyboard.patch"
cargo build --manifest-path "$out/Cargo.toml" --locked --release --target-dir "$target"
trap 'rm -f "$out/run.$$"' EXIT
cp "$target/release/gentrix-gpui" "$out/run.$$"
mv -f "$out/run.$$" "$out/run"
