#!/bin/bash
# Build a single shader attachment against the matching desk's dependencies.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
lab=$(realpath "$here/../..")
out=$(realpath "${1:?scratch directory}")
name=${2:?rune, egui, vizia, freya, iced or slint}
project=$lab/wide/$name
args=(--locked)
case $name in
  rune) project=$lab/rune; args=(--features rune/layer-effects,rune/wgsl-compiler);;
  vizia) export SKIA_BINARIES_URL=${VIZIA_SKIA:?};;
  freya) export SKIA_BINARIES_URL=${FREYA_SKIA:?};;
  egui) args+=(-- -L "native=$out");;
  slint) args=(--features slint/renderer-femtovg -- -L "native=$out");;
  iced) args=(--features iced/wgpu);;
  *) exit 2;;
esac
build=$out/project-$name
mkdir -p "$build/src/bin"
cp "$project"/Cargo.{toml,lock} "$build/"
cp "$here/$name.rs" "$build/src/bin/band.rs"
if [[ $name == rune ]]; then cp "$project/src/main.rs" "$build/src/"; fi
if [[ $name == rune || $name == iced ]]; then cp "$here/light.wgsl" "$build/src/bin/"; fi
if [[ $name == vizia || $name == freya ]]; then
  {
    sed -E 's/vec([23])/float\1/g' "$here/light.glsl"
    echo 'uniform float t; half4 main(float2 p){ return half4(prism(p/float2(1120.0,448.0),t),1.0); }'
  } > "$build/src/bin/light.sksl"
fi
export CARGO_TARGET_DIR=$out/target-$name CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_OPT_LEVEL=0 CARGO_PROFILE_DEV_DEBUG=0 RUSTFLAGS='-C codegen-units=16'
cargo rustc --manifest-path "$build/Cargo.toml" --bin band "${args[@]}"
ln -sf "$CARGO_TARGET_DIR/debug/band" "$out/$name"
