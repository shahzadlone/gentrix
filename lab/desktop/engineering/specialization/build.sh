#!/bin/bash
# Build bounded region readers next to the original unmodified presenter builds.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
base=$(realpath "${1:?workspace build from hosts/build.sh}")
root=${2:?new scratch directory}
mkdir -p "$root/release"
root=$(realpath "$root")
rustc --edition 2024 -O "$here/relay.rs" -o "$root/relay"
mkdir -p "$root/release/"{qt,quick}
patch --batch --fuzz=0 -o "$root/stage.cpp" "$here/../hosts/qt.cpp" < "$here/qt.patch"
g++ -std=c++20 -O2 -fPIC -o "$root/release/qt/desk" "$root/stage.cpp" $(pkg-config --cflags --libs Qt6Widgets)
g++ -std=c++20 -O2 -fPIC -DQUICK -o "$root/release/quick/desk" "$root/stage.cpp" $(pkg-config --cflags --libs Qt6Quick)
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-3} RUSTFLAGS='-C codegen-units=16'
for name in egui gpui; do
    src=$root/$name
    mkdir -p "$src/src" "$root/release/$name"
    cp "$base/$name"/Cargo.{toml,lock} "$src/"
    cat "$here/strip.rs" > "$src/src/pipe.rs"
    sed -n '/^pub fn key/,$p' "$here/../hosts/pipe.rs" >> "$src/src/pipe.rs"
    patch --batch --fuzz=0 -o "$src/src/main.rs" "$here/../hosts/$name.rs" < "$here/$name.patch"
    flags=()
    if [[ $name == egui ]]; then flags+=(--features eframe/accesskit); fi
    cargo build --release --manifest-path "$src/Cargo.toml" --target-dir "$base/$name/target" "${flags[@]}"
    cp "$base/$name/target/release/gentrix-$name" "$root/release/$name/desk"
done
