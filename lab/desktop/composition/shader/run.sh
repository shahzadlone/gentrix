#!/bin/bash
# Usage: bash run.sh MATRIX_BUILD NEW_OUTPUT_DIR [client ...]
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?pass the matrix build directory}")
mkdir "${2:?pass a new private output directory}"
out=$(realpath "$2")
shift 2
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR VK_DRIVER_FILES TRIAL_TEXTURE
export XDG_RUNTIME_DIR=$out/seat HOME=$out/home XAUTHORITY=$out/auth
export XDG_SESSION_TYPE=x11 GSETTINGS_BACKEND=memory PYTHONDONTWRITEBYTECODE=1
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 LIBGL_ALWAYS_SOFTWARE=0
export TRIAL_OWNER=$build/owner GENTRIX_CHAT=$build/chat/dist GENTRIX_SDK=$build/sdk/bundle
export GENTRIX_BACKEND=gpu RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=off
export QT_QPA_PLATFORM=xcb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1
lib=$(dirname "$(command -v weston)")/../lib
if [[ -z ${WESTON_MODULE_MAP:-} && -f $lib/libweston-15/headless-backend.so ]]; then
    export WESTON_MODULE_MAP="headless-backend.so=$lib/libweston-15/headless-backend.so;gl-renderer.so=$lib/libweston-15/gl-renderer.so;kiosk-shell.so=$lib/weston/kiosk-shell.so"
fi
mkdir "$XDG_RUNTIME_DIR" "$HOME"
cleanup() {
    for pid in ${xserver:-} ${weston:-}; do kill "$pid" 2>/dev/null || :; wait "$pid" || :; done
    rm -rf -- "$HOME" "$XDG_RUNTIME_DIR" "$XAUTHORITY"
}
trap cleanup EXIT
# Reuse the original producer, GL and packet helpers verbatim; replace the consumer and main only.
sed '/^static void consume(/,$d' "$src/../../effects/texture/relay.cpp" >"$out/broker.hpp"
c++ -std=c++17 -O2 -Wall -Wextra -I"$out" "$src/render.cpp" -o "$out/render" \
    $(pkg-config --cflags --libs epoxy libdrm xcb xcb-composite xcb-dri3)
weston -B headless --renderer=gl --width=1344 --height=900 --no-config --shell=kiosk-shell.so \
    --idle-time=0 -S shader-gl >"$out/weston.log" 2>&1 & weston=$!
timeout 8 sh -c 'until test -S "$XDG_RUNTIME_DIR/shader-gl"; do sleep .04; done'
[[ ! -e /tmp/.X11-unix/X751 && ! -e /tmp/.X751-lock ]]
export DISPLAY=:751 GENTRIX_PRIVATE_DISPLAY=:751
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
WAYLAND_DISPLAY=shader-gl Xwayland "$DISPLAY" -geometry 1344x900 -auth "$XAUTHORITY" \
    -nolisten tcp -noreset -glamor gl >"$out/xwayland.log" 2>&1 & xserver=$!
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
glxinfo -B >"$out/gl.txt"
grep 'Accelerated: yes' "$out/gl.txt"
dbus-run-session --config-file="$src/../../session.conf" -- python3 "$src/trial_shader.py" "$out" "$build/release" "$@"
