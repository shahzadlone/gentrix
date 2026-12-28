#!/usr/bin/env bash
# Usage: bash run.sh NEW_OUTPUT_DIR [DIR_OF_PINNED_ARCHIVES]
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
prior=$here/../../continuity/terminal
out=$(realpath -m "${1:?fresh output directory}")
archives=${2:+$(realpath "$2")}
mkdir "$out"
work=$(mktemp -d "$out/build.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
export HOME="$work" TMPDIR="$work" XDG_CACHE_HOME="$work/cache"
unset DISPLAY WAYLAND_DISPLAY ZIG_LOCAL_CACHE_DIR ZIG_GLOBAL_CACHE_DIR LD_LIBRARY_PATH PYTHONPATH
cd "$work"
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
src=${archives:-$work}
tar xf "$src/zig-x86_64-linux-0.17.1.tar.xz"
tar xf "$src/libghostty-vt-1.1.0-deps.tar.gz"
zig=$work/zig-x86_64-linux-0.17.1/zig
mkdir source
cd source
tar xzf "$src/libghostty-vt-1.1.0.tar.gz" --strip-components=1
for arm in published cursor candidate; do
    # Cumulative source changes, separate output prefixes and loader processes.
    case $arm in
        cursor) patch -p1 --fuzz=0 < "$prior/saved-cursor.patch" ;;
        candidate) patch -p1 --fuzz=0 < "$here/plain-gap.patch" ;;
    esac
    prefix=$work/$arm
    "$zig" build -j4 --system ../libghostty-vt-1.1.0-deps -Dsimd=false \
        -Doptimize=ReleaseFast -Dcpu=baseline --prefix "$prefix"
    cc -O2 -Wall -Wextra -Werror -shared -fPIC -I"$prefix/include" "$here/watch.c" \
        "$here/../../../terminal/grid.c" -L"$prefix/lib" -lghostty-vt -o "$work/$arm.so"
    env -i HOME="$HOME" TMPDIR="$TMPDIR" PATH="$PATH" LANG=C.UTF-8 LD_LIBRARY_PATH="$prefix/lib" \
        python3 -B "$here/trial_history.py" "$work/$arm.so" > "$work/$arm.json"
done
python3 -B "$here/collect.py" "$work" > "$out/results.json"
