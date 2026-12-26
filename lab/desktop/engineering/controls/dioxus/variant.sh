#!/bin/bash
# Patch only private copies of the exact crates from the pinned desktop lock.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
client=${2:-dioxus}
case $client in
    dioxus) crates=(blitz-shell dioxus-native-dom); binary=pick-dioxus;;
    vizia) crates=(vizia_core vizia_winit); binary=vizia-pick
           if [[ -n ${VIZIA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$VIZIA_SKIA; fi;;
    *) exit 2;;
esac
out=${1:?separate output directory}/release/$client
target=${NATIVE_CACHE:-$1}/$client/target
mkdir -p "$out/src"
cp "$here/../../../wide/$client"/Cargo.{toml,lock} "$out"
cp "$here/../$client/main.rs" "$out/src"
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-2} RUSTFLAGS='-C codegen-units=16'
metadata=$(cargo metadata --manifest-path "$out/Cargo.toml" --locked --format-version 1 \
    --filter-platform "$(rustc -vV | sed -n 's/^host: //p')")
printf '\n[patch.crates-io]\n' >> "$out/Cargo.toml"
for crate in "${crates[@]}"; do
    manifest=$(jq -er --arg crate "$crate" '.packages[]|select(.name == $crate)|.manifest_path' <<< "$metadata")
    mkdir -p "$out/$crate"
    cp -R "$(dirname "$manifest")/." "$out/$crate/"
    printf '%s = { path = "%s" }\n' "$crate" "$crate" >> "$out/Cargo.toml"
done
if [[ $client == vizia ]]; then
    # The published Vizia Rust sources use CRLF.
    sed -i 's/\r$//' "$out/vizia_core/src/views/button.rs" "$out/vizia_winit/src/application.rs"
fi
(cd "$out" && git apply --recount "$here/../$client/variant.patch")
# Only the private lock changes to record path overrides.
cargo build --offline --release --manifest-path "$out/Cargo.toml" --target-dir "$target"
cp "$target/release/$binary" "$out/run"
