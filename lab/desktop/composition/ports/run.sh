#!/bin/bash
# Usage: bash run.sh EXTRACTED_RELEASE NEW_OUTPUT_DIR [client ...]
# Weston 15 headless GL + kiosk + screenshooter, Xwayland, xauth, xdpyinfo,
# matrix Python/runtime dependencies and TRIAL_ELECTRON. No desktop input.
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
release=$(realpath "${1:?extracted release}")
mkdir "${2:?new private output directory}"
out=$(realpath "$2")
shift 2
: "${TRIAL_ELECTRON:?native Electron binary}"
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR VK_DRIVER_FILES TRIAL_TEXTURE WAYLAND_DEBUG GENTRIX_WESTON_SOCKET \
    WINIT_UNIX_BACKEND QT_WAYLAND_RECONNECT ELECTRON_OZONE_PLATFORM_HINT SLINT_BACKEND
export XDG_RUNTIME_DIR=$out/seat HOME=$out/home XAUTHORITY=$out/auth
export GSETTINGS_BACKEND=memory PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
unset GDK_SCALE GDK_DPI_SCALE
export LIBGL_ALWAYS_SOFTWARE=0 RUNE_CPU_FIRST=off WINIT_X11_SCALE_FACTOR=1
mkdir "$XDG_RUNTIME_DIR" "$HOME"
trap 'rm -rf -- "$HOME" "$XDG_RUNTIME_DIR" "$XAUTHORITY"' EXIT
# Locally unpacked Weston may still look up modules under its compiled-in prefix.
lib=$(dirname "$(command -v weston)")/../lib
if [[ -z ${WESTON_MODULE_MAP:-} && -f $lib/libweston-15/headless-backend.so ]]; then
    export WESTON_MODULE_MAP="headless-backend.so=$lib/libweston-15/headless-backend.so;gl-renderer.so=$lib/libweston-15/gl-renderer.so;kiosk-shell.so=$lib/weston/kiosk-shell.so"
fi
screen=${GENTRIX_PORTS_DISPLAY:-835}
[[ $screen =~ ^(83[5-9]|756)$ && ! -e /tmp/.X11-unix/X$screen && ! -e /tmp/.X$screen-lock ]]
export GENTRIX_PRIVATE_DISPLAY=:$screen
touch "$XAUTHORITY"
xauth add ":$screen" . "$(mcookie)"
dbus-run-session --config-file="$src/../../session.conf" -- python3 "$src/weston.py" "$release" "$out" "$@"
