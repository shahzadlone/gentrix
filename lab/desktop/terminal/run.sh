#!/usr/bin/env bash
# Linux x86_64, Bash, curl, sha256sum, GNU tar with zstd, GCC, libhwy.so.1,
# Cargo/Rust and Node. All downloads and build products stay outside the checkout.
set -euo pipefail
src=$(cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/terminal-replay.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"

unpack() {
    local dir=$1 strip=$2 sha=$3 url=$4
    curl -fsSL "$url" -o package
    printf '%s  package\n' "$sha" | sha256sum --check --status
    mkdir -p "$dir"
    tar xf package --strip-components="$strip" -C "$dir"
}

arch=https://archive.archlinux.org/packages
unpack ghostty 0 8e252c91b81b8f9987ae36c1b3970bfb99a9cf6b4402baff54839ec0f0fc8071 \
    "$arch/l/libghostty-vt/libghostty-vt-1.1.0-1-x86_64.pkg.tar.zst"
unpack ghostty 0 467877939c1cb41d40b7c8b6621d7c79d5743a09ac766f0244c45f6c8fdc58b6 \
    "$arch/s/simdutf/simdutf-9.3.3-1-x86_64.pkg.tar.zst"
unpack wezterm 1 3f48a24bb0447976585b9b6324fd96d90382283ee3021a111147c1fbd642c3fc \
    https://codeload.github.com/wezterm/wezterm/tar.gz/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630
unpack finl 1 181c938f6150fa392deebe3f8134a30f07e9b4ab13cf21ce620e4dad90dde311 \
    https://codeload.github.com/wez/finl_unicode/tar.gz/a1892f26245529f2ef3877a9ebd610c96cec07a6
# Use WezTerm's own locked revision, not the current tip of its no_std branch.
sed -i 's|git="https://github.com/wez/finl_unicode.git", branch="no_std"|path="../finl"|' wezterm/Cargo.toml
unpack node_modules/@xterm/headless 1 07e4970b1674e7ef6cbd57c8c17746eaadcd41aa7df5b33695fd649e6ec4d78a \
    https://registry.npmjs.org/@xterm/headless/-/headless-6.0.0.tgz
unpack node_modules/@xterm/addon-unicode-graphemes 1 293ff2ccc3f8fb0297606f2a135e7649fb20bc6d99806f8615d3a19fbcf16fc6 \
    https://registry.npmjs.org/@xterm/addon-unicode-graphemes/-/addon-unicode-graphemes-0.4.0.tgz

mkdir native data
cp "$src"/{replay.rs,Cargo.lock} native/
cp "$src/Cargo.toml.in" native/Cargo.toml
cp "$src"/{measure.cjs,vim.json} .
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-$work/target}
export LD_LIBRARY_PATH="$work/ghostty/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
cc -O2 -Wall -Wextra -Werror -Ighostty/usr/include -c "$src/grid.c" -o grid.o
cargo rustc --jobs 5 --release --locked --manifest-path native/Cargo.toml -- \
    -C link-arg="$work/grid.o" -Lnative="$work/ghostty/usr/lib" -ldylib=ghostty-vt
node measure.cjs "$work/data" "$CARGO_TARGET_DIR/release/terminal-replay"
