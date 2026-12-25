#!/bin/bash
# Keep the extracted release intact and test a single correction in a scratch build.
set -euo pipefail
lab=$(realpath "$(dirname "$0")/../..")
out=$(realpath "${1:?variant workspace}")
mkdir -p "$out"/{variants/dioxus,logical/matrix,logical/wide/dioxus/src/bin}
project=$out/logical/wide/dioxus
cp "$lab/wide/dioxus"/Cargo.{toml,lock} "$project/"
cp "$lab/matrix/frame.rs" "$out/logical/matrix/"
# Same winit conversion as Blitz's ordinary event path, using this window's
# current scale. Convert before rounding, not after rounding physical pixels.
sed -e 's/LogicalSize, PhysicalPosition/LogicalSize/' \
    -e 's/cursor: PhysicalPosition/cursor: LogicalPosition/g' \
    -e 's/self.cursor = position.cast()/self.cursor = position.to_logical(self.shell.windows[\&id].window.scale_factor())/' \
    "$lab/wide/dioxus/src/bin/desk.rs" > "$project/src/bin/desk.rs"
export CARGO_TARGET_DIR=$out/target-dioxus CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_DEBUG=0 RUSTFLAGS='-C codegen-units=16'
cargo build --manifest-path "$project/Cargo.toml" --offline --locked --bin desk
ln -sf "$CARGO_TARGET_DIR/debug/desk" "$out/variants/dioxus/desk"
mkdir -p "$out/optimized/dioxus"
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2
cargo build --release --manifest-path "$project/Cargo.toml" --offline --locked --bin desk
ln -sf "$CARGO_TARGET_DIR/release/desk" "$out/optimized/dioxus/desk"
