#!/usr/bin/env bash
# Run from the private stage containing measured.json and native.json.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
out=$(realpath "${1:?output}")
c++ -std=c++20 -fPIC -O2 -Wall -Wextra -Werror "$here/view.cpp" -o view $(pkg-config --cflags --libs Qt6Widgets Qt6Test)
mkdir "$out/images"
seat=$((1000 + $$ % 20000))
[[ ! -e /tmp/.X11-unix/X$seat && ! -e /tmp/.X$seat-lock ]]
base=(env -i PATH="$PATH" HOME="$PWD" TMPDIR="$PWD" LANG=C.UTF-8 DISPLAY=":$seat" XAUTHORITY="$PWD/auth"
    XDG_RUNTIME_DIR="$PWD" GSETTINGS_BACKEND=memory DBUS_SYSTEM_BUS_ADDRESS="unix:path=$PWD/no-system"
    XDG_SESSION_TYPE=x11 LIBGL_ALWAYS_SOFTWARE=1 QT_QPA_PLATFORM=xcb QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1)
touch auth
"${base[@]}" xauth add ":$seat" . "$(mcookie)"
"${base[@]}" Xvfb ":$seat" -screen 0 1240x660x24 -nolisten tcp -noreset -auth "$PWD/auth" & server=$!
trap 'kill "$server" 2>/dev/null || :; wait "$server" || :; rm -f auth' EXIT
"${base[@]}" timeout 6 sh -ec 'until xdpyinfo >/dev/null 2>&1; do sleep .03; done'
kill -0 "$server"
"${base[@]}" dbus-run-session --config-file="$here/../../../session.conf" -- \
    python3 -B "$here/access.py" "$out"
