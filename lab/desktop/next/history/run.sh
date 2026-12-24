#!/usr/bin/env bash
# Run one historical GPUI study into a new, private directory. Never use a login display.
set -euo pipefail
umask 077
ulimit -c 0
D=$(realpath "$(dirname "$0")/../..")
out=$(realpath -m "${1:?new output directory}")
mode=${2:?launch-x|launch-w|motion-x|motion-w|motion-gpu|browser|input|workspace}
: "${TRIAL_GPUI:?GPUI release binary}" "${TRIAL_CEF:?unmodified CEF sidecar}"
export PYTHONDONTWRITEBYTECODE=1 XDG_SESSION_TYPE=x11 LIBGL_ALWAYS_SOFTWARE=1
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS \
  SESSION_MANAGER XDG_CURRENT_DESKTOP XDG_CACHE_HOME XDG_DATA_HOME XDG_CONFIG_HOME XDG_STATE_HOME \
  HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy TRIAL_TEXTURE TRIAL_BANDS TRIAL_AX \
  XMODIFIERS XAUTHORITY VK_DRIVER_FILES VK_ICD_FILENAMES
if [[ $mode == motion-gpu ]]; then
    unset LIBGL_ALWAYS_SOFTWARE
elif [[ -n ${HISTORY_LAVAPIPE:-} ]]; then
    export VK_DRIVER_FILES=$HISTORY_LAVAPIPE
fi
case $mode in
    input) exec bash "$D/input/run.sh" "$out" gpui ;;
    browser) mkdir "$out"; exec bash "$D/browser/run.sh" "$out" gpui ;;
    workspace) n=178 ;;
    launch-x|motion-x) n=177 ;;
    launch-w|motion-w) n=181 ;;
    motion-gpu) n=193 ;;
    *) echo 'unknown study' >&2; exit 1 ;;
esac
[[ ! -e /tmp/.X11-unix/X$n && ! -e /tmp/.X$n-lock ]] || { echo "display :$n busy" >&2; exit 1; }
[[ ! -e $out ]] || { echo 'use a new output directory' >&2; exit 1; }
home=$(mktemp -d)
export HOME=$home XDG_RUNTIME_DIR=$home XAUTHORITY=$home/auth
pids=()
cleanup() {
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || :; done
    wait || :
    rm -rf -- "$home"
}
trap cleanup EXIT
trap 'exit 1' HUP TERM INT
touch "$XAUTHORITY"
xauth add ":$n" . "$(mcookie)"
start_weston() {
    LD_LIBRARY_PATH=${HISTORY_WESTON_LIBS:+$HISTORY_WESTON_LIBS:}${LD_LIBRARY_PATH:-} \
        "${WESTON:-weston}" --no-config --width=1100 --height=680 --shell=kiosk -S history -i 0 "$@" &
    pids+=("$!")
    timeout 8 sh -c 'until test -S "$XDG_RUNTIME_DIR/history"; do sleep .04; done'
}
if [[ $n == 193 ]]; then
    start_weston -B headless --renderer=gl --fake-seat
    WAYLAND_DISPLAY=history Xwayland :193 -geometry 1100x680 -auth "$XAUTHORITY" -nolisten tcp -noreset &
else
    geometry=1100x680x24
    if [[ $n == 178 ]]; then geometry=1520x960x24; fi
    "${XVFB:-Xvfb}" ":$n" -screen 0 "$geometry" -nolisten tcp -auth "$XAUTHORITY" -noreset &
fi
server=$!
pids+=("$server")
timeout 8 sh -c 'until xdpyinfo -display "$1" >/dev/null 2>&1; do sleep .04; done' sh ":$n"
kill -0 "$server"
run() { dbus-run-session --config-file="$D/session.conf" -- python3 "$@"; }
args=(--screen ":$n" --out "$out")
case $n in
    178) DISPLAY=:178 run "$D/workspace/run.py" --gpui "$out"; exit ;;
    181) DISPLAY=:181 start_weston -B x11 --renderer=pixman; args+=(--wayland history) ;;
    193) DISPLAY=:193 glxinfo -B; args+=(--hardware) ;;
esac
case $mode in
    launch-*) run "$D/trial.py" --pty "${TRIAL_PTY:?build desktop/pty.rs}" "${args[@]}" --rounds "${ROUNDS:-4}" gpui ;;
    motion-gpu) run "$D/motion.py" "${args[@]}" --rounds "${ROUNDS:-3}" --capabilities gpui gpui-texture ;;
    motion-*) run "$D/motion.py" "${args[@]}" --rounds "${ROUNDS:-3}" --capabilities gpui ;;
esac
