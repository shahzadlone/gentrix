#!/bin/bash
# bash run.sh MATRIX_BUILD NEW_PRIVATE_OUTPUT [client ...]
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?matrix build with unpacked release/}")
mkdir "${2:?new private output directory}"
out=$(realpath "$2")
shift 2
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR VK_DRIVER_FILES TRIAL_TEXTURE GENTRIX_WESTON_SOCKET
export XDG_SESSION_TYPE=x11 GSETTINGS_BACKEND=memory PYTHONDONTWRITEBYTECODE=1
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 LIBGL_ALWAYS_SOFTWARE=0
export TRIAL_OWNER=$build/owner GENTRIX_CHAT=$build/chat/dist GENTRIX_SDK=$build/sdk/bundle
export GENTRIX_BACKEND=gpu RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=off
export QT_QPA_PLATFORM=xcb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1
lib=$(dirname "$(command -v weston)")/../lib
if [[ -z ${WESTON_MODULE_MAP:-} && -f $lib/libweston-15/headless-backend.so ]]; then
    export WESTON_MODULE_MAP="headless-backend.so=$lib/libweston-15/headless-backend.so;gl-renderer.so=$lib/libweston-15/gl-renderer.so;kiosk-shell.so=$lib/weston/kiosk-shell.so"
fi

seat() (
    hz=$1 pass=$2; shift 2
    dir=$out/$hz-$pass
    export XDG_RUNTIME_DIR=$dir/seat HOME=$dir/home XAUTHORITY=$dir/auth
    mkdir "$dir" "$XDG_RUNTIME_DIR" "$HOME"
    cleanup() {
        for pid in ${xserver:-} ${weston:-}; do kill "$pid" 2>/dev/null || :; wait "$pid" || :; done
        rm -rf -- "$HOME" "$XDG_RUNTIME_DIR" "$XAUTHORITY"
    }
    trap cleanup EXIT
    weston -B headless --renderer=gl --width=1344 --height=900 --refresh-rate="${hz}000" --no-config \
        --shell=kiosk-shell.so --idle-time=0 -S pacing-gl >"$dir/weston.log" 2>&1 & weston=$!
    timeout 8 sh -c 'until test -S "$XDG_RUNTIME_DIR/pacing-gl"; do sleep .04; done'
    WAYLAND_DISPLAY=pacing-gl wayland-info -i wl_output >"$dir/wayland.log"
    WAYLAND_DISPLAY=pacing-gl timeout 1 stdbuf -oL weston-presentation-shm -f >"$dir/feedback.log" 2>&1 || [[ $? == 124 ]]
    [[ ! -e /tmp/.X11-unix/X752 && ! -e /tmp/.X752-lock ]]
    export DISPLAY=:752 GENTRIX_PRIVATE_DISPLAY=:752
    touch "$XAUTHORITY"
    xauth add "$DISPLAY" . "$(mcookie)"
    WAYLAND_DISPLAY=pacing-gl Xwayland "$DISPLAY" -geometry 1344x900 -auth "$XAUTHORITY" \
        -nolisten tcp -noreset -glamor gl >"$dir/xwayland.log" 2>&1 & xserver=$!
    timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
    glxinfo -B >"$dir/gl.txt"
    grep 'Accelerated: yes' "$dir/gl.txt"
    dbus-run-session --config-file="$src/../../session.conf" -- python3 "$src/measure_pacing.py" "$dir" "$build/release" "$hz" "$pass" "$@"
)
seat 60 1 "$@"
seat 120 1 "$@"
seat 120 2 "$@"
seat 60 2 "$@"
python3 "$src/report.py" "$out"
