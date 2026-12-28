#!/usr/bin/env bash
# BINARIES STAGE SCRATCH NEW_OUTPUT
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
kit=${DEFRA_KIT:?verified DefraDB kit}
vt=${GHOSTTY_PREFIX:?libghostty-vt prefix}
work=$(mktemp -d "${3:?short private scratch directory}/g.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
# Keep the guest-hosting candidate out of ordinary workbench builds.
src="$here/../../../../workbench"
patch -o "$work/window.cpp" "$src/window.cpp" <"$here/dock.patch"
c++ -std=c++17 -O2 -fPIC -Wall -Wextra -I"$src" "$work/window.cpp" \
    $(pkg-config --cflags --libs Qt6Widgets Qt6Network) -o "$work/dock"
unshare -Ucn --keep-caps -- sh -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
' isolated env -i PATH="$vt/bin:$PATH" HOME="$work" TMPDIR="$work" LANG=C.UTF-8 \
    LD_LIBRARY_PATH="$kit:$vt/lib" OMP_THREAD_LIMIT=1 PYTHONPATH="$vt/lib/python3.14/site-packages" \
    python3 -B "$here/trial.py" "$(realpath "$1")" "$(realpath "$2")" "$work" "${4:?new output directory}"
