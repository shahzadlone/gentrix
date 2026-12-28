#!/usr/bin/env bash
set -euo pipefail
if (( $# != 1 )); then
    echo "usage: $0 OUTPUT" >&2
    exit 2
fi
modules=(Qt6Widgets Qt6Network)
flags=()
if [[ ${GENTRIX_WEB:-0} == 1 ]]; then
    modules+=(Qt6WebEngineWidgets)
    flags+=(-DGENTRIX_WEB)
fi
qt=$(pkg-config --cflags --libs "${modules[@]}")
# shellcheck disable=SC2086 # pkg-config emits separate compiler and linker flags.
exec "${CXX:-c++}" -std=c++17 -O2 -fPIC -Wall -Wextra "${flags[@]}" "$(dirname "$0")/window.cpp" -o "$1" $qt
