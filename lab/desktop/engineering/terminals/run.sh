#!/usr/bin/env bash
# Linux x86_64. Preparation downloads public, pinned build inputs; applications
# are launched only under isolate.sh, with an empty home and no host network.
set -euo pipefail
if [[ $# -gt 1 || ($# -eq 1 && $1 != --views) ]]; then
    echo 'Usage: run.sh [--views]' >&2
    exit 2
fi
here=$(cd -- "$(dirname -- "$0")" && pwd)
base=$here/../../terminal
T=$(mktemp -d "${TMPDIR:-/tmp}/gentrix-terminal.XXXXXXXX")
export T
trap 'rm -rf -- "$T"' EXIT
omp_bin=$(realpath "${OMP_BIN:-$(command -v omp)}")
codex_bin=$(realpath "${CODEX_BIN:-$(command -v codex)}")
cd "$T"
mkdir root tools pkgs native
cp -L "$omp_bin" tools/omp
cp -L "$codex_bin" tools/codex
sha256sum -c --quiet <<'HASHES'
91383cac9bee60ff5c4c8434a4121766828c4b1e2639c5ef4e0a85637c6a725a  tools/omp
3ad531ae35b6619a9a6545d8d337aefb6efe9a63c7595da813a2c1e837944c1f  tools/codex
HASHES
fetch() {
    local pkg=$1 hash=$2 url=$3
    if [[ -n ${TERMINAL_ARCHIVES:-} && -f $TERMINAL_ARCHIVES/$pkg ]]; then
        ln -s "$TERMINAL_ARCHIVES/$pkg" "pkgs/$pkg"
    else
        curl -fsSL "$url" -o "pkgs/$pkg"
    fi
    echo "$hash  pkgs/$pkg" | sha256sum -c --quiet
}
while read -r name version hash; do
    fetch "$name" "$hash" "https://archive.archlinux.org/packages/${name:0:1}/$name/$name-$version-x86_64.pkg.tar.zst"
    bsdtar -xf "pkgs/$name" -C root usr
done < "$here/arch.lock"
fetch desktop-vt 01e22903cee27febfae677e427625e6d7f78116c1fa4e0d54750a3bd56118b62 \
    https://archive.archlinux.org/packages/l/libghostty-vt/libghostty-vt-1.0.2-1-x86_64.pkg.tar.zst
mkdir compat tools/compat
bsdtar -xf pkgs/desktop-vt -C compat usr
cp -L compat/usr/lib/libghostty-vt.so.1 tools/compat/
fetch rio 04e276bc5613a79cb2826a7fe5439c6a6b4bde8560bfd674d79beb5de61a75ac \
    https://codeload.github.com/raphamorim/rio/tar.gz/refs/tags/v0.5.32
fetch wezterm 3f48a24bb0447976585b9b6324fd96d90382283ee3021a111147c1fbd642c3fc \
    https://codeload.github.com/wezterm/wezterm/tar.gz/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630
fetch finl 181c938f6150fa392deebe3f8134a30f07e9b4ab13cf21ce620e4dad90dde311 \
    https://codeload.github.com/wez/finl_unicode/tar.gz/a1892f26245529f2ef3877a9ebd610c96cec07a6
fetch claude 2da49c7c61ec87f27789f9f2e0cbd40b39a1dffa156f10df74c3e674cd83368a \
    https://registry.npmjs.org/@anthropic-ai/claude-code-linux-x64/-/claude-code-linux-x64-2.1.358.tgz
fetch gents c2676f721bd4509602c80f49c2070874ac6f796fb48741cd0ca9eae25307b86f \
    https://github.com/gents-ai/gents/releases/download/v1.0.0-rc8/gents-x86_64-unknown-linux-gnu.tar.gz
for pkg in rio wezterm finl claude gents; do
    mkdir "$pkg"
    tar -xf "pkgs/$pkg" --strip-components=1 -C "$pkg"
done
cp claude/claude gents/gents tools/
sed -i 's|git="https://github.com/wez/finl_unicode.git", branch="no_std"|path="../finl"|' wezterm/Cargo.toml
cp "$base/Cargo.lock" native/
cp "$base/Cargo.toml.in" native/Cargo.toml
cp "$base/replay.rs" native/base.rs
cp "$here/study.rs" native/replay.rs
cc -O2 -fPIC -Wall -Wextra -Werror -Iroot/usr/include -I"$base" -I"$here/../../integrated" \
    -c "$here/probes.c" -o probes.o
cc -shared probes.o -Lroot/usr/lib -lghostty-vt -o tools/probes.so
cc -shared -O2 -fPIC -Wall -Wextra -Werror -Icompat/usr/include -I"$base" -I"$here/../../integrated" \
    "$here/probes.c" -Lcompat/usr/lib -lghostty-vt -o tools/compat/probes.so
cc -O2 -fPIC -Wall -Wextra -Werror -shared "$here/frame.c" -o tools/frame.so -lX11 -lXtst
export CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-2}
export CARGO_TARGET_DIR=${TERMINAL_TARGET:-$T/target}
LD_LIBRARY_PATH="$T/root/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
    cargo rustc --release --locked --manifest-path native/Cargo.toml -- \
    -C link-arg="$T/probes.o" -Lnative="$T/root/usr/lib" -ldylib=ghostty-vt
cp "$CARGO_TARGET_DIR/release/terminal-replay" tools/
if [[ ${1:-} == --views ]]; then
    bash "$here/isolate.sh" python3 /study/views.py
    exit
fi
cc -O2 -Wall -Wextra -Werror "$here/glyphs.c" -o tools/glyphs $(pkg-config --cflags --libs pangocairo)
CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_DEBUG=0 cargo build --manifest-path rio/Cargo.toml \
    -p rioterm --bin rio --locked --no-default-features --features x11
cp "$CARGO_TARGET_DIR/debug/rio" tools/
bash "$here/isolate.sh" python3 /study/measure.py > measurements
bash "$here/isolate.sh" python3 /study/render.py > frames
bash "$here/isolate.sh" python3 /study/bridge.py > bridge
bash "$here/isolate.sh" python3 /study/typography.py > glyphs
jq -s '.[0] + {rio: .[1], bridge: .[2], glyphs: .[3]}' measurements frames bridge glyphs
