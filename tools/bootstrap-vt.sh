#!/usr/bin/env bash
# Run once before Cargo. Optionally supply a directory with all three archives.
set -euo pipefail
umask 077
if (( $# > 1 )) || [[ $(uname -sm) != 'Linux x86_64' ]]; then
    echo 'usage: tools/bootstrap-vt.sh [ARCHIVE_DIR] (Linux x86_64)' >&2
    exit 2
fi
root=$(realpath "$(dirname "$0")/..")
native=$root/target/native
mkdir -p "$native"
work=$(mktemp -d "$(realpath "${TMPDIR:-/tmp}")/ghostty-build.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
archives=${1:-$work}

fetch() {
    local file=$archives/${1##*/}
    if [[ $archives == "$work" ]]; then
        curl -qfsSL --proto '=https' "$1" -o "$file"
    fi
    printf '%s  %s\n' "$2" "$file" | sha256sum -c -
}
vt=https://release.files.ghostty.org/libghostty-vt/1.1.0
fetch "$vt/libghostty-vt-1.1.0.tar.gz" e6bc7f1299b57c74c61fbf8d8a05cc102974d0a848731dae568bb7a362eee570
fetch "$vt/libghostty-vt-1.1.0-deps.tar.gz" a4165a3ad16193a0740eb77d1b1379d43cfd90f42d42a89bf74ce21794eb5ac8
fetch https://ziglang.org/download/0.17.1/zig-x86_64-linux-0.17.1.tar.xz 3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a

mkdir "$work/source"
tar xf "$archives/libghostty-vt-1.1.0.tar.gz" -C "$work/source" --strip-components=1
tar xf "$archives/libghostty-vt-1.1.0-deps.tar.gz" -C "$work"
tar xf "$archives/zig-x86_64-linux-0.17.1.tar.xz" -C "$work"
cd "$work/source"
# Narrow downstream fixes for stock 1.1.0. Drop each patch as soon as the
# unmodified upstream release passes the corresponding Rust regression.
# https://github.com/ghostty-org/ghostty/pull/14458 covers the live cursor,
# not the separate saved insertion point used by an alternate screen.
patch -p1 --fuzz=0 < "$root/tools/vt/saved-cursor.patch"
patch -p1 --fuzz=0 < "$root/tools/vt/plain-gap.patch"
# Zig 0.17 --system needs a clean global cache, not a user's package cache.
export ZIG_GLOBAL_CACHE_DIR=$work/zig-cache
export ZIG_LOCAL_CACHE_DIR=$work/local-cache
"$work/zig-x86_64-linux-0.17.1/zig" build -j4 --system ../libghostty-vt-1.1.0-deps \
    -Dsimd=false -Doptimize=ReleaseFast -Dcpu=baseline --prefix "$work/stage"
dest=$native/ghostty
mkdir -p "$dest/lib"
cp -R "$work/stage/include" "$dest/"
install -Dm644 -t "$dest/share/licenses/libghostty-vt" LICENSE deps/libghostty-vt-third-party.json
# Replace the file, never truncate a library mapped by a live keeper.
install -m755 "$work/stage/lib/libghostty-vt.so.1.1.0" "$dest/lib/.vt-$$"
mv -T "$dest/lib/.vt-$$" "$dest/lib/libghostty-vt.so.1.1.0"
ln -sfn libghostty-vt.so.1.1.0 "$dest/lib/libghostty-vt.so.1"
ln -sfn libghostty-vt.so.1 "$dest/lib/libghostty-vt.so"
