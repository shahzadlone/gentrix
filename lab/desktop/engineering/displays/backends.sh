#!/bin/bash
# Enable each native feature independently. Never mutate the measured source locks.
set -euo pipefail
umask 077
src=$(realpath "$(dirname "$0")/../hosts")
base=$(realpath "${1:?hosts/build.sh output}")
mkdir "${2:?new scratch directory}"
out=$(realpath "$2")
export CARGO_NET_OFFLINE=true CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-3} RUSTFLAGS='-C codegen-units=16'
for name in egui iced slint vizia; do
    case $name in
        egui) feature=eframe/wayland;;
        iced) feature=iced/wayland;;
        slint) feature=slint/backend-winit-wayland;;
        vizia) feature=vizia/wayland; export SKIA_BINARIES_URL=${VIZIA_SKIA:?};;
    esac
    target=$out/$name
    mkdir -p "$target/src"
    cp "$base/$name"/Cargo.{toml,lock} "$target/"
    cp "$src/pipe.rs" "$target/src/"
    cp "$src/$name.rs" "$target/src/main.rs"
    cargo build --release --offline --manifest-path "$target/Cargo.toml" --features "$feature" --target-dir "$base/$name/target"
    cp "$base/$name/target/release/$(sed -nE 's/^name = "(.*)"/\1/p' "$target/Cargo.toml")" "$target/desk"
    (cd "$target";sha256sum Cargo.lock)
done
