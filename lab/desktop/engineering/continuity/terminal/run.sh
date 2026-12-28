#!/usr/bin/env bash
# Run from a checkout. Argument: a NEW directory on an executable Linux filesystem.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
out=$(realpath -m "${1:?fresh output directory}")
mkdir "$out"
work=$(mktemp -d "$out/build.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
export HOME="$work" XDG_CACHE_HOME="$work/cache" TMPDIR="$work"
unset DISPLAY WAYLAND_DISPLAY ZIG_LOCAL_CACHE_DIR ZIG_GLOBAL_CACHE_DIR
cd "$work"
fetch() {
    local file=${1##*/}
    curl -qfsSL "$1" -o "$file"
    printf '%s  %s\n' "$2" "$file" | sha256sum -c -
}
arch=https://archive.archlinux.org/packages
vt=https://release.files.ghostty.org/libghostty-vt/1.1.0
fetch "$arch/l/libghostty-vt/libghostty-vt-1.0.2-1-x86_64.pkg.tar.zst" 01e22903cee27febfae677e427625e6d7f78116c1fa4e0d54750a3bd56118b62
fetch "$arch/s/simdutf/simdutf-9.3.3-1-x86_64.pkg.tar.zst" 467877939c1cb41d40b7c8b6621d7c79d5743a09ac766f0244c45f6c8fdc58b6
fetch "$vt/libghostty-vt-1.1.0.tar.gz" e6bc7f1299b57c74c61fbf8d8a05cc102974d0a848731dae568bb7a362eee570
fetch "$vt/libghostty-vt-1.1.0-deps.tar.gz" a4165a3ad16193a0740eb77d1b1379d43cfd90f42d42a89bf74ce21794eb5ac8
fetch https://ziglang.org/download/0.17.1/zig-x86_64-linux-0.17.1.tar.xz 3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a
mkdir original
for pkg in *.pkg.tar.zst; do tar -xf "$pkg" -C original --strip-components=1 usr; done
tar -xf zig-x86_64-linux-0.17.1.tar.xz
tar -xf libghostty-vt-1.1.0-deps.tar.gz
zig=$work/zig-x86_64-linux-0.17.1/zig
build() (
    mkdir "src-$1"
    tar xzf libghostty-vt-1.1.0.tar.gz --strip-components=1 -C "src-$1"
    cd "src-$1"
    opts=(-j4 --system ../libghostty-vt-1.1.0-deps -Dsimd=false)
    if [[ $1 == fixed ]]; then
        patch -p1 --fuzz=0 < "$here/saved-cursor.patch"
        "$zig" build test-lib-vt "${opts[@]}" -Dtest-filter='resize while 1049' --summary all 2>"$out/zig-test.log" || {
            cat "$out/zig-test.log" >&2; exit 1;
        }
    fi
    "$zig" build "${opts[@]}" -Doptimize=ReleaseFast -Dcpu=baseline --prefix "$work/$1"
)
build release &
pid=$!
build fixed || { wait "$pid"; exit 1; }
wait "$pid"
for arm in original release fixed; do
    prefix=$work/$arm
    cc -O2 -Wall -Wextra -Werror -shared -fPIC -I"$prefix/include" "$here/probe.c" \
        "$here/../../../terminal/grid.c" -L"$prefix/lib" -lghostty-vt -o "$work/$arm.so"
    mkdir "$arm-home"
    (cd "$arm-home"; env -i LANG=C.UTF-8 TERM=xterm-256color HOME="$PWD" TMPDIR="$PWD" \
        PATH="$PATH" LD_LIBRARY_PATH="$prefix/lib" \
        python3 -B "$here/trial.py" "$work/$arm.so" > "$arm.json")
done
python3 -B "$here/assemble.py" "$work" "$out"
