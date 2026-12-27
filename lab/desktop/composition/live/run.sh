#!/bin/bash
# bash run.sh MATRIX_BUILD NEW_OUTPUT_DIR [client ...]; LIVE_PATH=gpu (default) or xvfb
# Same runtime prerequisites as the matrix plus Weston GL and Xwayland/glamor.
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?matrix build directory}")
mkdir "${2:?new private output directory}"
out=$(realpath "$2")
shift 2
driver=$src/probe.py
case "${1:-}" in
    --checkpoint) driver=$src/../../boundaries/checkpoint/probe.py; shift ;;
    --residency) driver=$src/../../boundaries/residency.py; shift ;;
    --focus) driver=$src/../../proof/focus/probe.py; shift ;;
    --veil) driver=$src/../../proof/veil.py; shift ;;
    --hit) driver=$src/../../resilience/hit/probe.py; shift ;;
    --gesture) driver=$src/../../assurance/gesture/probe.py; shift ;;
    --reverse) driver=$src/../../assurance/motion/probe.py; shift ;;
    --zoom) driver=$src/../../adaptation/zoom/probe.py; shift ;;
    --stream) driver=$src/../../adaptation/stream/probe.py; shift ;;
    --resident) driver=$src/../../engineering/endurance/probe.py; shift ;;
    --stage) driver=$src/../../engineering/workspace/probe.py; shift ;;
    --marathon) driver=$src/../../engineering/workspace/marathon.py; shift ;;
    --exchange) driver=$src/../../engineering/workspace/exchange.py; shift ;;
    --pace) driver=$src/../../engineering/workspace/pace.py; shift ;;
    --accept) driver=$src/../../engineering/workspace/acceptance.py; shift ;;
    --relay) driver=$src/../../engineering/workspace/relay.py; shift ;;
    --rotation) driver=$src/../../engineering/workspace/rotation.py; shift ;;
    --prompt) driver=$src/../../engineering/workspace/prompt.py; shift ;;
    --marker) driver=$src/../../engineering/endurance/marker.py; shift ;;
    --controls) driver=$src/../../engineering/controls/probe.py; shift ;;
    --release-order) driver=$src/../../engineering/gpui/order.py; shift ;;
    --roam) driver=$src/../../engineering/specialization/roam/drive.py; shift ;;
    --pressure) driver=$src/../../engineering/specialization/pressure/drive.py; shift ;;
    --specialize) driver=$src/../../engineering/specialization/drive.py; shift ;;
    --regions) driver=$src/../../engineering/specialization/regions.py; shift ;;
    --surface) driver=$src/../../engineering/surface/stage.py; shift ;;
    --dress) driver=$src/../../engineering/dress/stage.py; shift ;;
    --colors) driver=$src/../../engineering/dress/colors.py; shift ;;
    --crowd) driver=$src/../../engineering/controls/crowd.py; shift ;;
    --traversal) driver=$src/../../engineering/controls/traversal.py; shift ;;
esac
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR VK_DRIVER_FILES TRIAL_TEXTURE CODEX_HOME GENTRIX_WESTON_SOCKET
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
case "${LIVE_PATH:-gpu}" in
    gpu)
        timing=()
        if [[ -n ${GENTRIX_REFRESH_MHZ:-} ]]; then timing=(--refresh-rate="$GENTRIX_REFRESH_MHZ"); fi
        weston -B headless --renderer=gl "${timing[@]}" --width=1344 --height=900 --no-config --shell=kiosk-shell.so \
            --idle-time=0 -S live-gl >"$out/weston.log" 2>&1 & weston=$!
        timeout 8 sh -c 'until test -S "$XDG_RUNTIME_DIR/live-gl"; do sleep .04; done'
        screen=${GENTRIX_LIVE_DISPLAY:-754}
        [[ $screen =~ ^75[45]$ ]] ;;
    xvfb)
        screen=${GENTRIX_LIVE_DISPLAY:-842}
        [[ $screen =~ ^84[235]$ || ( $driver == */marathon.py && $screen =~ ^8(5[0-9]|6[0-5])$ ) ]] || exit 2
        export LIBGL_ALWAYS_SOFTWARE=1 RUNE_CPU_FIRST=only LP_NUM_THREADS=2
        export VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?software Vulkan ICD} GENTRIX_BACKEND=xvfb ;;
    *) exit 1 ;;
esac
[[ ! -e /tmp/.X11-unix/X$screen && ! -e /tmp/.X$screen-lock ]]
export DISPLAY=:$screen GENTRIX_PRIVATE_DISPLAY=:$screen
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
if [[ $GENTRIX_BACKEND == gpu ]]; then
    WAYLAND_DISPLAY=live-gl Xwayland "$DISPLAY" -geometry 1344x900 -auth "$XAUTHORITY" \
        -nolisten tcp -noreset -glamor gl >"$out/xwayland.log" 2>&1 & xserver=$!
else
    Xvfb "$DISPLAY" -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset >"$out/xvfb.log" 2>&1 & xserver=$!
fi
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
glxinfo -B >"$out/gl.txt"
if [[ $GENTRIX_BACKEND == gpu ]]; then
    grep 'Accelerated: yes' "$out/gl.txt"
    if [[ -n ${GENTRIX_REFRESH_MHZ:-} ]]; then
        python3 "$src/../../engineering/gpui/clock.py" > "$out/mode.json"
    fi
else
    grep 'llvmpipe' "$out/gl.txt"
fi
dbus-run-session --config-file="$src/../../session.conf" -- python3 "$driver" "$out" "$build/release" "$@"
