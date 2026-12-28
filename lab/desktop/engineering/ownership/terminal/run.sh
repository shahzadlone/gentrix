#!/usr/bin/env bash
# bash run.sh FRESH_OUTPUT [DIRECTORY_OF_PINNED_ARCHIVES]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
out=$(realpath -m "${1:?fresh short output directory}")
mkdir "$out"
work=$(mktemp -d "$out/s.XXXX")
trap 'rm -rf -- "$work"' EXIT
unset DISPLAY WAYLAND_DISPLAY LD_LIBRARY_PATH PYTHONPATH ZIG_LOCAL_CACHE_DIR ZIG_GLOBAL_CACHE_DIR
export CARGO_HOME=${CARGO_HOME:-$HOME/.cargo} RUSTUP_HOME=${RUSTUP_HOME:-$HOME/.rustup}
export HOME=$work TMPDIR=$work XDG_CACHE_HOME=$work/cache
bash "$here/build.sh" "$work" "${2:-}"
cd "$work"
env -i PATH="$PATH" HOME="$work" TMPDIR="$work" LANG=C.UTF-8 \
    python3 -B "$here/measure.py"
bash "$here/seat.sh" "$out"
