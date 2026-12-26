#!/bin/bash
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=$1/floem
target=${NATIVE_CACHE:-$1}/floem/target
mkdir -p "$out/src"
cp "$here"/../../../wide/floem/Cargo.{toml,lock} "$out/"
cp "$here/main.rs" "$out/src/"
cargo build --manifest-path "$out/Cargo.toml" --locked --release --target-dir "$target"
trap 'rm -f "$out/run.$$"' EXIT
cp "$target/release/gentrix-floem" "$out/run.$$"
mv -f "$out/run.$$" "$out/run"
