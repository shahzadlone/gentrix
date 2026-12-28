#!/usr/bin/env bash
# Usage: DEFRA_KIT=/absolute/kit GHOSTTY_PREFIX=/usr bash build.sh OUTPUT
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
export DEFRA_KIT=$(realpath "${DEFRA_KIT:?use lab/storage/fetch.sh}")
mkdir -p "${1:?private build directory}"
out=$(realpath "$1")
(cd "$DEFRA_KIT" && sha256sum -c - <<'PINS'
d56b613f43ccec406e4b19187eb3643f10dee0a446bd352d1f3e8b155b256381  defra.h
64ee011709b74e688352456a0ebf6f2ac28b0f6b110ca9e101fb7393ea1cd934  libdefra_ffi.so
PINS
)
export CARGO_TARGET_DIR="$out/target"
bash "$here/window.sh" "$out/window" & ui=$!
cargo build --locked --release --manifest-path "$here/../keeper/Cargo.toml"
cargo build --locked --release --manifest-path "$here/Cargo.toml"
wait "$ui"
for app in gentrix-keeper-lab gentrix-workbench panes lens; do
    ln -sfn "target/release/$app" "$out/$app"
done
