#!/bin/bash
# Compile the trial-only reader/writer in a fresh private directory. No checkout edits.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
source_dir="$here/../../../../workbench"
mkdir -- "$1"
cp -R "$source_dir"/{Cargo.toml,Cargo.lock,build.rs,src} "$1/"
patch -s --fuzz=0 -d "$1" -p1 < "$here/shape.patch"
cargo build --offline --locked --release --manifest-path "$1/Cargo.toml" \
    --bin gentrix-workbench --target-dir "$1/target"
