#!/bin/bash
# bash run.sh EXTRACTED_RELEASE NEW_PRIVATE_OUTPUT [client ...]
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
release=$(realpath "${1:?extracted release}")
mkdir "${2:?new private output}"
out=$(realpath "$2")
shift 2
driver=(python3 "$src/probe.py")
if [[ ${1:-} == --peer ]]; then
    # Bring up only the new namespace's loopback; drop setup privileges
    # before starting any study process or release client.
    driver=(--keep-caps sh -ec 'ip link set lo up; exec setpriv --inh-caps=-all --ambient-caps=-all "$@"' peer
        python3 "$src/../../resilience/peer/probe.py")
    shift
fi
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR VK_DRIVER_FILES TRIAL_TEXTURE CODEX_HOME GENTRIX_WESTON_SOCKET WAYLAND_DEBUG \
    GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS
export XDG_RUNTIME_DIR=$out/seat HOME=$out/home XAUTHORITY=$out/auth TMPDIR=$out
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
export XDG_SESSION_TYPE=x11 GSETTINGS_BACKEND=memory PYTHONDONTWRITEBYTECODE=1
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 LIBGL_ALWAYS_SOFTWARE=0
export GENTRIX_BACKEND=gpu RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=off
export QT_QPA_PLATFORM=xcb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1
mkdir "$XDG_RUNTIME_DIR" "$HOME"
cleanup() {
    for pid in ${xserver:-} ${weston:-}; do kill "$pid" 2>/dev/null || :; wait "$pid" || :; done
    rm -rf -- "$HOME" "$XDG_RUNTIME_DIR" "$XAUTHORITY"
}
trap cleanup EXIT
case "${REVIEW_PATH:-xvfb}" in
    gpu)
        screen=775
        lib=$(dirname "$(command -v weston)")/../lib
        if [[ -z ${WESTON_MODULE_MAP:-} && -f $lib/libweston-15/headless-backend.so ]]; then
            export WESTON_MODULE_MAP="headless-backend.so=$lib/libweston-15/headless-backend.so;gl-renderer.so=$lib/libweston-15/gl-renderer.so;kiosk-shell.so=$lib/weston/kiosk-shell.so"
        fi
        weston -B headless --renderer=gl --width=1344 --height=900 --no-config --shell=kiosk-shell.so \
            --idle-time=0 -S review-gl >"$out/weston.log" 2>&1 & weston=$!
        timeout 8 sh -c 'until test -S "$XDG_RUNTIME_DIR/review-gl"; do sleep .04; done' ;;
    xvfb)
        screen=776
        export LIBGL_ALWAYS_SOFTWARE=1 RUNE_CPU_FIRST=only LP_NUM_THREADS=2
        export VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?software Vulkan ICD} GENTRIX_BACKEND=xvfb ;;
    *) exit 1 ;;
esac
[[ ! -e /tmp/.X11-unix/X$screen && ! -e /tmp/.X$screen-lock ]]
export DISPLAY=:$screen GENTRIX_PRIVATE_DISPLAY=:$screen
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
if [[ $GENTRIX_BACKEND == gpu ]]; then
    WAYLAND_DISPLAY=review-gl Xwayland "$DISPLAY" -geometry 1344x900 -auth "$XAUTHORITY" \
        -nolisten tcp -noreset -glamor gl >"$out/xwayland.log" 2>&1 & xserver=$!
else
    Xvfb "$DISPLAY" -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset >"$out/xvfb.log" 2>&1 & xserver=$!
fi
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
glxinfo -B >"$out/gl.txt"
if [[ $GENTRIX_BACKEND == gpu ]]; then grep 'Accelerated: yes' "$out/gl.txt"; else grep llvmpipe "$out/gl.txt"; fi
dbus-run-session --config-file="$src/../../session.conf" -- unshare -Ucn "${driver[@]}" "$out" "$release" "$@"
