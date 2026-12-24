#!/bin/sh
# From the repo root: sh lab/desktop/browser/run.sh /tmp/browser-results
set -eu
ulimit -c 0
out=${1:?output directory required}
shift
mkdir -p "$out"
here=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
unset WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS SESSION_MANAGER XDG_CURRENT_DESKTOP \
      QTWEBENGINE_REMOTE_DEBUGGING QTWEBENGINE_CHROMIUM_FLAGS QTWEBENGINE_DISABLE_SANDBOX \
      WEBKIT_INSPECTOR_SERVER WEBKIT_INSPECTOR_HTTP_SERVER WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS \
      ELECTRON_RUN_AS_NODE HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy
export HOME="$work" XDG_RUNTIME_DIR="$work" XDG_CACHE_HOME="$work/cache" XDG_DATA_HOME="$work/data" \
       XDG_CONFIG_HOME="$work/config" XDG_SESSION_TYPE=x11 DISPLAY=:189 GDK_BACKEND=x11 GTK_A11Y=none \
       GSK_RENDERER=cairo QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1
if [ "$*" = gpui ]; then DISPLAY=:179; fi
if [ -z "${BROWSER_AUTH:-}" ]; then
    export XAUTHORITY="$work/auth"
    touch "$XAUTHORITY"
    xauth add "$DISPLAY" . "$(mcookie)"
else
    export XAUTHORITY="$BROWSER_AUTH"
fi
if [ "$#" = 0 ]; then set -- electron qt gtk; fi
for stack in "$@"; do
    if [ "$stack" = qt ]; then
        g++ -std=c++20 -fPIC "$here/qt.cpp" -o "$work/qt" $(pkg-config --cflags --libs Qt6WebEngineWidgets)
    fi
done
dbus-run-session --config-file="$here/../session.conf" -- python3 "$here/probe.py" "$out" "$@"
