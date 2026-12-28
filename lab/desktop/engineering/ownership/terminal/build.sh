#!/usr/bin/env bash
# STAGE [DIRECTORY_OF_ARCHIVES]. Run in fresh scratch only.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
lab=$(realpath "$here/../../../..")
prior=$here/../../resumption/terminal
stage=$(realpath "${1:?fresh stage}")
archives=${2:+$(realpath "$2")}
cd "$stage"
if [[ -z ${VT_BUILDS:-} ]]; then
    fetch() {
        local file=${1##*/}
        if [[ -n $archives ]]; then
            file=$archives/$file
        else
            curl -qfsSL "$1" -o "$file"
        fi
        printf '%s  %s\n' "$2" "$file" | sha256sum -c -
    }
    vt=https://release.files.ghostty.org/libghostty-vt/1.1.0
    fetch "$vt/libghostty-vt-1.1.0.tar.gz" e6bc7f1299b57c74c61fbf8d8a05cc102974d0a848731dae568bb7a362eee570
    fetch "$vt/libghostty-vt-1.1.0-deps.tar.gz" a4165a3ad16193a0740eb77d1b1379d43cfd90f42d42a89bf74ce21794eb5ac8
    fetch https://ziglang.org/download/0.17.1/zig-x86_64-linux-0.17.1.tar.xz 3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a
    src=${archives:-$stage}
    tar xf "$src/zig-x86_64-linux-0.17.1.tar.xz"
    tar xf "$src/libghostty-vt-1.1.0-deps.tar.gz"
    mkdir source
    tar xf "$src/libghostty-vt-1.1.0.tar.gz" -C source --strip-components=1
    cd source
    for arm in published cursor candidate; do
        case $arm in
            cursor) patch -p1 --fuzz=0 < "$here/../../continuity/terminal/saved-cursor.patch" ;;
            candidate) patch -p1 --fuzz=0 < "$prior/plain-gap.patch" ;;
        esac
        "$stage/zig-x86_64-linux-0.17.1/zig" build -j4 --system ../libghostty-vt-1.1.0-deps \
            -Dsimd=false -Doptimize=ReleaseFast -Dcpu=baseline --prefix "$stage/$arm"
    done
    VT_BUILDS=$stage
    cd "$stage"
fi
mkdir -p keeper desktop/terminal
cp -r "$lab/keeper/"{Cargo.toml,Cargo.lock,src,build.rs,bridge.c} keeper/
cp "$lab/desktop/terminal/grid.c" desktop/terminal/
cd keeper
patch -p1 --fuzz=0 < "$here/keeper.patch"
cp "$here/history.rs" src/
printf '\n#undef NDEBUG\n#include "%s/watch.c"\n#include "%s/observe.c"\n' "$prior" "$here" >> bridge.c
for arm in published cursor candidate; do
    GHOSTTY_PREFIX="$VT_BUILDS/$arm" cargo build --release --locked --target-dir "$stage/target"
    cp "$stage/target/release/gentrix-keeper-lab" "$stage/owner-$arm"
done
