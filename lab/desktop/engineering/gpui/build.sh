#!/bin/bash
# Build the same Gentrix controls against an upstream snapshot or Herdr's GPUI tree.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
root=$(realpath "${1:?private work directory}")
flavor=${2:?upstream or vendor}
revision=4e6c8b3b3a146925aeae9069d4c06d328c2c44a1
if [[ ! -f $root/herdr/Cargo.lock ]]; then
    mkdir "$root/herdr"
    curl -fsSL "https://codeload.github.com/herdrdev/herdr-app/tar.gz/$revision" | tar xz -C "$root/herdr" --strip-components=1
fi
cd "$root"
case $flavor in upstream|vendor) ;; *) exit 2;; esac
out=$flavor/release/gpui
mkdir -p "$out/src"
cp herdr/Cargo.lock "$out/"
cp "$here/../controls/gpui/main.rs" "$out/src/"
patch --batch --forward --fuzz=0 "$out/src/main.rs" < "$here/../controls/gpui/keyboard.patch"
# This snapshot opens a window synchronously, before GPUI switched to a task.
mkdir -p "$out/src/bin"
cp "$here/../hosts/pipe.rs" "$out/src/"
sed -e 's/^mod pipe;/#[path = "..\/pipe.rs"] mod pipe;/' \
    -e 's/\.detach_and_log_err(cx)/.expect("open workspace")/' "$here/../hosts/gpui.rs" > "$out/src/bin/desk.rs"
sed -i 's/\.detach_and_log_err(cx)/.expect("open controls")/' "$out/src/main.rs"
cat > "$out/Cargo.toml" <<'EOF'
[package]
name = "gentrix-gpui-compare"
version = "0.1.0"
edition = "2024"
publish = false

[dependencies]
image = { version = "0.25", default-features = false }
async-channel = "2"
gpui = { package = "gpui-pre", version = "=0.3.14" }
gpui_platform = { package = "gpui-pre-platform", version = "=0.3.14", features = ["font-kit", "x11", "wayland", "runtime_shaders"] }

[profile.release]
strip = "symbols"
EOF
if [[ $flavor == vendor ]]; then
    # Pull in the same production capture features as Herdr, not its app or JS runtime.
    cat >> "$out/Cargo.toml" <<'EOF'
[target.'cfg(target_os = "linux")'.dependencies]
gpui_linux = { package = "gpui-pre-linux", version = "=0.3.14", features = ["render-to-image"] }
[patch.crates-io]
EOF
    for name in gpui-pre{,-linux,-wgpu,-apple,-macos,-windows} zed-xim xim-ctext; do
        echo "$name = { path = \"../../../herdr/vendor/$name\" }" >> "$out/Cargo.toml"
    done
fi
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
cargo build --manifest-path "$out/Cargo.toml" --release --target-dir "$root/target"
cp "$root/target/release/gentrix-gpui-compare" "$out/run"
cp "$root/target/release/desk" "$out/desk"
sha256sum "$out/Cargo.lock" "$out/src/main.rs" "$out/run" "$out/desk"
