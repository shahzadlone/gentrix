#!/bin/bash
# Build outside the working tree; never modify the Cargo registry or prior fixtures.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
root=$(realpath "${1:?private work directory}")
base=$(realpath "${2:?stock controls build root}")
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
: "${NATIVE_CACHE:?compiler cache from the workspace build}"
bash "$here/../controls/gpui/keyboard.sh" "$root/stock"
bash "$here/../controls/variants.sh" "$base/release" "$root/refs" egui
bash "$here/../controls/qt/build.sh" "$root/refs/release"
for arm in adapter localpatch; do
    out=$root/$arm/release/gpui
    mkdir -p "$out/src"
    cp "$root/stock/release/gpui"/Cargo.{lock,toml} "$out/"
    cp "$root/stock/release/gpui/src/main.rs" "$out/src/"
    if [[ $arm == adapter ]]; then
        cp "$here/gesture.rs" "$out/src/"
        patch --fuzz=0 --batch "$out/src/main.rs" < "$here/gesture.patch"
    else
        crate=$(cargo metadata --format-version 1 --manifest-path "$out/Cargo.toml" --filter-platform x86_64-unknown-linux-gnu --locked |
            jq -er '.packages[] | select(.name=="gpui" and .version=="0.3.0") | .manifest_path')
        cp -R "$(dirname "$crate")" "$root/localpatch/gpui"
        patch --fuzz=0 --batch -d "$root/localpatch/gpui" -p0 < "$here/hit-test.patch"
        printf '\n[patch.crates-io]\ngpui = { path = "../../gpui" }\n' >> "$out/Cargo.toml"
    fi
    cargo build --release --manifest-path "$out/Cargo.toml" --target-dir "$NATIVE_CACHE/gpui/target"
    cp "$NATIVE_CACHE/gpui/target/release/gentrix-gpui" "$out/run"
done
