#!/bin/bash
# Start with the private build from composition/prism/atlas.sh; preserve its
# binary for the paired stock and reset controls. Never edit registry sources.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
root=$(realpath "${1:?path passed to atlas.sh}")
base=$root/atlas
out=$root/slots
mkdir "$out"
mkdir -p "$out/release/floem"
# Cargo replaces the target binary. Keep the control independent of that symlink.
mkdir -p "$root/control/release/floem"
cp "$base/release/floem/desk" "$root/control/release/floem/desk"
cp -r "$base"/{vger,wide,matrix} "$out/"
for name in owner sdk chat; do
    ln -s "${2:?matrix build}/$name" "$out/$name"
    ln -s "$2/$name" "$root/control/$name"
done
# All ordinary glyphs and images still use the original path. Mark just the
# two streaming image producers, instead of hashing every allocation by blob.
sed -e '/^struct Surface {/a\    stream: u8,' \
    -e 's/hash: \&image.data.id().to_ne_bytes(),/hash: \&[b\x27G\x27, b\x27X\x27, self.stream],/' \
    -e 's/^fn pane(width:/fn pane(stream: u8, width:/' \
    -e '/let image = Surface {/a\        stream,' \
    -e 's/= pane(move || split.get()/= pane(0, move || split.get()/' \
    -e 's/= pane(move || 1120/= pane(1, move || 1120/' \
    "$base/wide/floem/src/bin/desk.rs" > "$out/wide/floem/src/bin/desk.rs"
sed -e '/^pub struct Atlas {/a\    streams: [Option<Rect>; 2],' \
    -e '/^impl Atlas {/r '"$here/slot.rs" \
    -e '/^            new_data: vec!\[\],/a\            streams: [None; 2],' \
    -e '/^    pub fn clear(\&mut self) {/a\        self.streams = [None; 2];' \
    "$base/vger/src/atlas.rs" > "$out/vger/src/atlas.rs"
sed '/pub fn get_image_mask(.*AtlasInfo {/a\        if let [71, 88, slot @ 0..=1] = hash {\n            let rect = self.color_atlas.stream(*slot as usize, image_fn());\n            return AtlasInfo { rect: Some(rect), left: 0, top: 0, colored: true };\n        }' \
    "$base/vger/src/glyphs.rs" > "$out/vger/src/glyphs.rs"
export CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_OPT_LEVEL=0 CARGO_PROFILE_DEV_DEBUG=0 RUSTFLAGS='-C codegen-units=16'
cargo build --offline --manifest-path "$out/wide/floem/Cargo.toml" --bin desk \
    --config "patch.crates-io.floem-vger.path='$out/vger'" --target-dir "$base/target"
cp "$base/target/debug/desk" "$out/release/floem/desk"
