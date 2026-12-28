#!/usr/bin/env bash
# build.sh PRIVATE_STAGE [VT_ARCHIVE_DIRECTORY]
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
mkdir -p "${1:?private stage}" "$1/lib"
stage=$(realpath "$1")
export DEFRA_KIT=$(realpath "${DEFRA_KIT:?see lab/storage/fetch.sh}")
(cd "$DEFRA_KIT" && sha256sum -c - <<'PINS'
d56b613f43ccec406e4b19187eb3643f10dee0a446bd352d1f3e8b155b256381  defra.h
64ee011709b74e688352456a0ebf6f2ac28b0f6b110ca9e101fb7393ea1cd934  libdefra_ffi.so
PINS
)
cp "$DEFRA_KIT/libdefra_ffi.so" "$stage/lib/"
(
    kit="$stage/keeper-kit"
    if [[ ! -f $kit/owner-candidate ]]; then
        mkdir -p "$kit"
        bash "$here/../ownership/terminal/build.sh" "$kit" "${2:-}"
    fi
    # Keep the historical fixed-size keeper intact for earlier experiments.
    cp -r "$kit/keeper/." "$kit/elastic"
    patch -d "$kit/elastic" -p1 --fuzz=0 < "$here/grow.patch"
    GHOSTTY_PREFIX="${VT_BUILDS:-$kit}/candidate" cargo build --release --locked \
        --manifest-path "$kit/elastic/Cargo.toml" --target-dir "$stage/elastic-target"
    cp "$stage/elastic-target/release/gentrix-keeper-lab" "$stage/owner-candidate"
    cp -L "${VT_BUILDS:-$kit}/candidate/lib/libghostty-vt.so.1" "$stage/lib/"
) & keeper=$!
(
    cargo build --release --locked --manifest-path "$here/Cargo.toml" --target-dir "$stage/target"
    cp "$stage/target/release/"{runtime,decision-owner,gateway} "$stage/"
) & native=$!
c++ -std=c++20 -fPIC -O2 -Wall -Wextra -Werror "$here/window.cpp" -o "$stage/window" \
    $(pkg-config --cflags --libs Qt6Widgets Qt6Network) & ui=$!
failed=0
for job in "$keeper" "$native" "$ui"; do wait "$job" || failed=1; done
(( failed == 0 ))
