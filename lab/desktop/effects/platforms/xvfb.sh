#!/bin/bash
# bash xvfb.sh RELEASE OUT.json [--clients ...]; never attach to an existing server.
set -euo pipefail
umask 077
ulimit -c 0
here=$(cd "$(dirname "$0")" && pwd)
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR
screen=${GENTRIX_LAB_DISPLAY:-783}
[[ $screen =~ ^[2-9][0-9][0-9]$ && ! -e /tmp/.X11-unix/X$screen && ! -e /tmp/.X$screen-lock ]] || exit 1
export DISPLAY=:$screen GENTRIX_PRIVATE_DISPLAY=:$screen GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1
export XDG_RUNTIME_DIR=$(mktemp -d)
export XAUTHORITY=$XDG_RUNTIME_DIR/auth HOME=$XDG_RUNTIME_DIR XDG_SESSION_TYPE=x11 GSETTINGS_BACKEND=memory
export PYTHONDONTWRITEBYTECODE=1 WINIT_X11_SCALE_FACTOR=1 RUNE_UNIX_BACKEND=x11 QT_QPA_PLATFORM=xcb
export LIBGL_ALWAYS_SOFTWARE=1 RUNE_CPU_FIRST=only LP_NUM_THREADS=2
if [[ -n ${HISTORY_LAVAPIPE:-} ]]; then export VK_DRIVER_FILES=$HISTORY_LAVAPIPE; fi
trap 'if [[ -n ${server:-} ]]; then kill "$server" 2>/dev/null || :; wait "$server" || :; fi; rm -rf -- "$XDG_RUNTIME_DIR"' EXIT
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
Xvfb "$DISPLAY" -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset & server=$!
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .05; done'
dbus-run-session --config-file="$here/../../session.conf" -- python3 "$here/smoke.py" "$@"
