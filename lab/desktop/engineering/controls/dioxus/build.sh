#!/bin/bash
set -eu
here=$(realpath "$(dirname "$0")")
client=${2:-dioxus}
case $client in
    dioxus) bin=pick-dioxus;;
    freya) bin=pick-freya; if [[ -n ${FREYA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$FREYA_SKIA; fi;;
    vizia) bin=vizia-pick; if [[ -n ${VIZIA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$VIZIA_SKIA; fi;;
    *) exit 2;;
esac
dst=${1:?external build directory}/$client
target=${NATIVE_CACHE:-$1}/$client/target
mkdir -p "$dst/src"
cp "$here/../../../wide/$client"/Cargo.{toml,lock} "$dst"
cp "$here/../$client/main.rs" "$dst/src"
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-3} RUSTFLAGS='-C codegen-units=16'
cargo build --locked --release --manifest-path "$dst/Cargo.toml" --target-dir "$target"
cp "$target/release/$bin" "$dst/run"
