#!/bin/bash
# Build disposable alternatives. The matrix builds and measured packets stay intact.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
lab=$(realpath "$here/../..")
t=$(realpath "${1:?scratch directory}")
client=${2:?pass slint, egui, iced, vizia or electron}
case $client in
    egui) feature=eframe/wayland;;
    iced) feature=iced/wayland;;
    slint) feature=slint/backend-winit-wayland;;
    vizia) export SKIA_BINARIES_URL=${VIZIA_SKIA:?}; feature=vizia/wayland;;
    electron)
        mkdir -p "$t/variants/electron/electron"
        cp -r "$lab/matrix/electron/." "$t/variants/electron/electron/"
        sed '/appendSwitch(.*force-device-scale-factor/d' "$lab/matrix/electron/main.cjs" > "$t/variants/electron/electron/main.cjs"
        exit;;
    *) exit 2;;
esac
root=$t/$client-port
project=$root/wide/$client
mkdir -p "$project/src/bin" "$root/matrix" "$t/variants/$client"
cp "$lab/matrix/frame.rs" "$root/matrix/"
cp "$lab/wide/$client"/Cargo.{toml,lock} "$project/"
cp "$lab/wide/$client/src/bin/desk.rs" "$project/src/bin/"
export CARGO_TARGET_DIR=$t/target-$client CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_OPT_LEVEL=0 CARGO_PROFILE_DEV_DEBUG=0 RUSTFLAGS='-C codegen-units=16'
cargo build --manifest-path "$project/Cargo.toml" --features "$feature" --bin desk
ln -sf "$CARGO_TARGET_DIR/debug/desk" "$t/variants/$client/desk"
