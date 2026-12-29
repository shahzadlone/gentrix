#!/usr/bin/env bash
# build.sh PRIVATE_STAGE — keep the X11 guest prototype out of the normal client.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
mkdir -p "${1:?private native stage}"
work=$(mktemp -d "$1/guests.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
patch --batch --fuzz=0 -o "$work/window.cpp" "$here/../window.cpp" <"$here/guest.patch"
c++ -std=c++20 -fPIC -O2 -Wall -Wextra -Werror -I"$here" -I"$here/.." "$work/window.cpp" \
    -o "$1/guests-window" $(pkg-config --cflags --libs Qt6Widgets Qt6Network Qt6WebEngineWidgets xcb)
