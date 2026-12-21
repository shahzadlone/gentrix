#!/bin/sh
set -eu
src=$(cd "$(dirname "$0")" && pwd)
out=${1:?pass an external build directory}
mkdir -p "$out"
prefix=${GHOSTTY_PREFIX:-/usr}
cc -std=gnu11 -O2 -Wall -Wextra -Werror -I"$prefix/include" -c "$src/../terminal/grid.c" -o "$out/grid.o"
cc -std=gnu11 -O2 -Wall -Wextra -Werror -I"$prefix/include" -c "$src/responses.c" -o "$out/responses.o"
rustc --edition 2024 -O "$src/owner.rs" -C "link-arg=$out/grid.o" -C "link-arg=$out/responses.o" \
    -L "native=$prefix/lib" -C "link-arg=-Wl,-rpath,$prefix/lib" -l ghostty-vt -o "$out/owner"
