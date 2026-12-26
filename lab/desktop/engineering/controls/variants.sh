#!/bin/bash
# Keep original lockfiles and adapters untouched. Reuse compiler outputs only.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
base=$(realpath "${1:?baseline release folder}")
mkdir -p "${2:?separate output directory}/release"
out=$(realpath "$2/release")
shift 2
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-2} RUSTFLAGS='-C codegen-units=16'
for name; do
    case $name in
        egui) feature=eframe/accesskit;;
        slint) feature=slint/renderer-femtovg;;
        iced) feature=iced/wgpu;;
        *) exit 2;;
    esac
    folder=$out/$name
    target=${NATIVE_CACHE:-$base}/$name/target
    mkdir -p "$folder/src"
    cp "$base/$name"/Cargo.{toml,lock} "$folder"
    cp "$here/$name/main.rs" "$folder/src"
    # Cargo resolves the added feature in this private copy, never in the reference project.
    cargo build --manifest-path "$folder/Cargo.toml" --release --features "$feature" --target-dir "$target"
    cp "$target/release/gentrix-$name" "$folder/run"
    (cd "$folder" && sha256sum Cargo.lock)
done
