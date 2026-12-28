#!/usr/bin/env bash
# Usage: GHOSTTY_PREFIX=/path/to/usr bash run.sh /empty/output/directory
set -euo pipefail
src=$(cd -- "$(dirname -- "$0")" && pwd)
root=${GHOSTTY_PREFIX:?prefix containing libghostty-vt 1.0.2 and Xvfb}
mkdir -p -- "$1"
out=$(realpath "$1")
work=$(mktemp -d "${TMPDIR:-/tmp}/surface.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
cc -O2 -Wall -Wextra -Werror -I"$root/include" -c "$src/../../../terminal/grid.c" -o grid.o
c++ -O2 -fPIC -std=c++20 -Wall -Wextra -Werror -I"$root/include" "$src/surface.cpp" grid.o \
    -L"$root/lib" -Wl,-rpath-link,"$root/lib" -lghostty-vt $(pkg-config --cflags --libs Qt6Widgets Qt6Test) -o run
touch authority
env -i HOME="$work" TMPDIR="$work" XDG_RUNTIME_DIR="$work" LANG=C.UTF-8 \
    PATH="$root/bin:/usr/bin" LD_LIBRARY_PATH="$root/lib" QT_QPA_PLATFORM=xcb QT_SCALE_FACTOR=1 \
    DBUS_SESSION_BUS_ADDRESS=disabled: xvfb-run -d -w 0 -f "$work/authority" \
    -s "-auth $work/authority -screen 0 1024x600x24 -noreset" ./run > results.json
cp results.json selected.png updated.png alternate.png "$out/"
