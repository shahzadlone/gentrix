#!/bin/bash
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
work=$(realpath "${1:?build directory}")
out=${2:?new output directory}
mkdir "$out"
out=$(realpath "$out")
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
e=$work/followup/release/egui
g=$work/followup/release/gpui
mkdir -p "$g/src" "$e/src"
cp "$work/refs/release/egui"/Cargo.{toml,lock} "$e/"
cp "$here/../controls/egui/main.rs" "$e/src/"
patch --batch --fuzz=0 "$e/src/main.rs" < "$here/egui.patch"
cargo build --release --locked --features eframe/accesskit --manifest-path "$e/Cargo.toml" --target-dir "$NATIVE_CACHE/egui/target"
cp "$NATIVE_CACHE/egui/target/release/gentrix-egui" "$e/run"
cp "$work/adapter/release/gpui"/Cargo.{toml,lock} "$g/"
cp "$work/adapter/release/gpui/src/"*.rs "$g/src/"
crate=$(cargo metadata --format-version 1 --manifest-path "$g/Cargo.toml" --filter-platform x86_64-unknown-linux-gnu --locked |
    jq -er '.packages[] | select(.name=="gpui_platform_linux" and .version=="0.3.0") | .manifest_path')
cp -R "$(dirname "$crate")" "$work/followup/linux"
patch --batch --fuzz=0 -d "$work/followup/linux" -p0 < "$here/cadence.patch"
printf '\n[patch.crates-io]\ngpui_platform_linux = { path = "../../linux" }\n' >> "$g/Cargo.toml"
cargo build --release --manifest-path "$g/Cargo.toml" --target-dir "$NATIVE_CACHE/gpui/target"
cp "$NATIVE_CACHE/gpui/target/release/gentrix-gpui" "$g/run"
mkdir "$g/src/bin"
cp "$here/../hosts/pipe.rs" "$g/src/"
sed 's/^mod pipe;/#[path = "..\/pipe.rs"] mod pipe;/' "$here/../hosts/gpui.rs" > "$g/src/bin/desk.rs"
cargo build --release --locked --bin desk --manifest-path "$g/Cargo.toml" --target-dir "$NATIVE_CACHE/gpui/target"
cp "$NATIVE_CACHE/gpui/target/release/desk" "$g/desk"
unset GENTRIX_LIVE_DISPLAY
run() {
    local seat=$1 name=$2
    shift 2
    LIVE_PATH=$seat bash "$here/../../composition/live/run.sh" "$work/followup" "$out/$name" "$@" gpui egui
}
run gpu order --release-order
run xvfb keyboard --traversal
run gpu pointer --controls --interrupt
run gpu assist --controls --interrupt --assist-first --reverse
run gpu forward --controls
run gpu reverse --controls --reverse
run xvfb software --controls
LIVE_PATH=gpu bash "$here/../../composition/live/run.sh" "$work/followup" "$out/pace" --pace \
    "${3:?shared workspace pictures}" gpui
