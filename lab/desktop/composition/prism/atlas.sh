#!/bin/bash
# Build only a diagnostic copy. Do not alter the registry or the candidate.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
out=$(realpath "${1:?scratch directory}")/atlas
project=$here/../../wide/floem
manifest=$project/Cargo.toml
crate=$(cargo metadata --format-version=1 --locked --offline --manifest-path "$manifest" --filter-platform x86_64-unknown-linux-gnu | jq -er '.packages[] | select(.name=="floem-vger" and .version=="0.3.1") | .manifest_path')
mkdir -p "$out"/{wide/floem/src/bin,matrix,release/floem,vger/src}
cp "$project"/Cargo.{toml,lock} "$out/wide/floem/"
cp "$project/src/bin/desk.rs" "$out/wide/floem/src/bin/"
cp "$here/../../matrix/frame.rs" "$out/matrix/"
# Instrument the exact published version; keep everything identical except
# whether an atlas with cached guest images survives to the next frame.
base=$(dirname "$crate")
cp "$crate" "$out/vger/"
cp -r "$base/src/." "$out/vger/src/"
sed -e '/\.add_region(\&image.data, image.width, image.height);/a\        if rect.is_none() { eprintln!("MISS {} {}x{} {}", self.size, image.width, image.height, self.color_atlas.usage()); }' \
    -e '/pub fn check_usage(.*Device) -> bool {/a\        if !self.img_infos.is_empty() \&\& std::env::var_os("PRISM_RESET_IMAGES").is_some() { self.clear(); }' \
    "$base/src/glyphs.rs" > "$out/vger/src/glyphs.rs"
export CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_OPT_LEVEL=0 CARGO_PROFILE_DEV_DEBUG=0 RUSTFLAGS='-C codegen-units=16'
cargo build --offline --manifest-path "$out/wide/floem/Cargo.toml" --bin desk \
    --config "patch.crates-io.floem-vger.path='$out/vger'" --target-dir "$out/target"
ln -sf "$out/target/debug/desk" "$out/release/floem/desk"
